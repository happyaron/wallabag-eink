import unittest
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from wechat_epub import MIN_CHAPTERED_CHARS, build


PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNoAAAAggCB"
    "d81ytgAAAABJRU5ErkJggg=="
)
TITLE = "合成文章——副标题"
SOURCE = "https://mp.weixin.qq.com/s/synthetic"
NS = {
    "x": "http://www.w3.org/1999/xhtml",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "epub": "http://www.idpf.org/2007/ops",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
}


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.source = directory / "wallabag.epub"
        self.output = directory / "article.epub"

    def write_export(self, url=SOURCE, before="", content=None):
        if content is None:
            content = (
                '<p class="layout">开头<strong>重点</strong>和<em>强调</em>。</p>'
                '<p><strong>（一）小节</strong></p>'
                '<p><img src="assets/chart.png" alt="原图说明"/></p>'
                '<p>图 1：合成图表</p>'
                '<img src="assets/divider.png" alt="分隔图"/>'
                '<p>结尾</p>'
            )
        with ZipFile(self.source, "w") as book:
            book.writestr(
                "OEBPS/entry_cover.html",
                f'<html xmlns="{NS["x"]}"><body><h1>{TITLE}</h1>'
                f'<p><a href="{url}">原文</a></p></body></html>',
            )
            book.writestr(
                "OEBPS/entry.html",
                f'<html xmlns="{NS["x"]}"><body><section><section>{before}'
                f'{content}</section></section></body></html>',
            )
            for stem in ("chart", "divider"):
                book.writestr(f"OEBPS/assets/{stem}.png", PNG)

    def test_builds_epub_with_article_and_navigation(self):
        self.write_export()
        build(self.source, self.output, {})

        with ZipFile(self.output) as book:
            mimetype = book.infolist()[0]
            self.assertEqual(mimetype.filename, "mimetype")
            self.assertEqual(mimetype.compress_type, ZIP_STORED)
            self.assertEqual(book.read(mimetype), b"application/epub+zip")
            container = ET.fromstring(book.read("META-INF/container.xml"))
            package_path = container.find(".//container:rootfile", NS).get("full-path")
            package = ET.fromstring(book.read(package_path))
            self.assertEqual(package.get("version"), "3.0")
            manifest = {
                item.get("href"): item for item in package.findall("opf:manifest/opf:item", NS)
            }
            for href, media_type in {
                "article.xhtml": "application/xhtml+xml",
                "nav.xhtml": "application/xhtml+xml",
                "toc.ncx": "application/x-dtbncx+xml",
                "book.css": "text/css",
                "images/01.png": "image/png",
                "images/02.png": "image/png",
            }.items():
                self.assertEqual(manifest[href].get("media-type"), media_type)
                self.assertTrue(book.read("EPUB/" + href))
            self.assertEqual(manifest["nav.xhtml"].get("properties"), "nav")
            spine_item = package.find("opf:spine/opf:itemref", NS)
            self.assertEqual(spine_item.get("idref"), manifest["article.xhtml"].get("id"))
            for tag, value in {"language": "zh-Hans", "title": TITLE, "source": SOURCE}.items():
                self.assertEqual(package.findtext(f"opf:metadata/dc:{tag}", namespaces=NS), value)
            article = ET.fromstring(book.read("EPUB/article.xhtml"))
            nav = ET.fromstring(book.read("EPUB/nav.xhtml"))
            ncx = ET.fromstring(book.read("EPUB/toc.ncx"))
            self.assertEqual(book.read("EPUB/images/01.png"), PNG)
            self.assertEqual(book.read("EPUB/images/02.png"), PNG)

        for page in (article, nav):
            self.assertEqual(page.get("lang"), "zh-Hans")
            self.assertEqual(page.get("{http://www.w3.org/XML/1998/namespace}lang"), "zh-Hans")
            self.assertEqual(page.find("x:head/x:link[@rel='stylesheet']", NS).get("href"), "book.css")
        body = article.find("x:body", NS)
        self.assertEqual(
            [child.tag.rsplit("}", 1)[-1] for child in body],
            ["h1", "p", "h2", "figure", "figure", "p", "footer"],
        )
        title, intro, heading, chart, divider, ending, footer = body
        self.assertEqual(title.text, "合成文章")
        self.assertEqual(title.findtext("x:span", namespaces=NS), "——副标题")
        self.assertEqual("".join(intro.itertext()), "开头重点和强调。")
        self.assertEqual(intro.findtext("x:strong", namespaces=NS), "重点")
        self.assertEqual(intro.findtext("x:em", namespaces=NS), "强调")
        self.assertIsNone(intro.get("class"))
        self.assertEqual(heading.findtext("x:strong", namespaces=NS), "（一）小节")
        self.assertEqual(chart.get("class"), "chart")
        self.assertEqual(chart.findtext("x:figcaption", namespaces=NS), "图 1：合成图表")
        self.assertEqual(chart.find("x:img", NS).attrib, {"src": "images/01.png", "alt": "图 1：合成图表"})
        self.assertEqual(divider.find("x:img", NS).get("alt"), "分隔图")
        self.assertEqual(ending.text, "结尾")
        self.assertEqual(footer.find("x:a", NS).get("href"), SOURCE)
        toc = nav.find(".//x:nav[@epub:type='toc']", NS)
        links = [(a.get("href"), a.text) for a in toc.findall("x:ol/x:li/x:a", NS)]
        expected = [
            (f"article.xhtml#{title.get('id')}", TITLE),
            (f"article.xhtml#{heading.get('id')}", "（一）小节"),
        ]
        self.assertEqual(links, expected)
        points = ncx.findall("ncx:navMap/ncx:navPoint", NS)
        self.assertEqual([
            (point.find("ncx:content", NS).get("src"), point.findtext("ncx:navLabel/ncx:text", namespaces=NS))
            for point in points
        ], expected)

    def test_image_notes_override_role_and_label_and_add_navigation(self):
        self.write_export()
        build(self.source, self.output, {"divider": {"role": "chapter", "label": "下一章"}})

        with ZipFile(self.output) as book:
            article = ET.fromstring(book.read("EPUB/article.xhtml"))
            nav = ET.fromstring(book.read("EPUB/nav.xhtml"))
        divider = article.find(".//x:figure[@class='chapter']", NS)
        self.assertEqual(divider.find("x:img", NS).get("alt"), "下一章")
        links = nav.findall(".//x:nav/x:ol/x:li/x:a", NS)
        self.assertEqual((links[-1].text, links[-1].get("href")),
                         ("下一章", f"article.xhtml#{divider.get('id')}"))

    def test_rejects_non_wechat_export(self):
        self.write_export(url="https://example.com/article")
        with self.assertRaisesRegex(ValueError, "Expected a WeChat article"):
            build(self.source, self.output, {})
        self.assertFalse(self.output.exists())

    def test_existing_heading_ids_do_not_collide_with_generated_targets(self):
        self.write_export(before='<h2 id="start">介绍</h2><p id="section-2">段落</p>')
        build(self.source, self.output, {})
        with ZipFile(self.output) as book:
            article = ET.fromstring(book.read("EPUB/article.xhtml"))
            nav = ET.fromstring(book.read("EPUB/nav.xhtml"))
        ids = [node.get("id") for node in article.iter() if "id" in node.attrib]
        self.assertEqual(len(ids), len(set(ids)))
        targets = [a.get("href").split("#")[1] for a in nav.findall(".//x:a", NS)]
        self.assertEqual(targets, [n.get("id") for n in article.iter()
                                   if n.tag in {f'{{{NS["x"]}}}h1', f'{{{NS["x"]}}}h2'}])

    def read_chapters(self):
        with ZipFile(self.output) as book:
            opf = ET.fromstring(book.read("EPUB/book.opf"))
            files = {e.get("id"): e.get("href") for e in opf.findall("opf:manifest/opf:item", NS)}
            spine = [files[e.get("idref")] for e in opf.findall("opf:spine/opf:itemref", NS)]
            self.assertEqual(len(set(spine)), len(spine))
            pages = [ET.fromstring(book.read("EPUB/" + path)) for path in spine]
            nav = ET.fromstring(book.read("EPUB/nav.xhtml"))
            ncx = ET.fromstring(book.read("EPUB/toc.ncx"))
            links = [a.get("href") for a in nav.findall(".//x:a", NS)]
            self.assertEqual(links, [p.get("src") for p in ncx.findall(".//ncx:content", NS)])
            for path, page in zip(spine, pages):
                self.assertEqual(page.find("x:head/x:link", NS).get("href"), "book.css")
                self.assertEqual(page.get("lang"), "zh-Hans")
                for img in page.findall(".//x:img", NS):
                    self.assertEqual(book.read("EPUB/" + img.get("src")), PNG)
            for href in links:
                target, ident = href.split("#")
                self.assertIn(ident, [el.get("id") for el in pages[spine.index(target)].iter()])
            self.assertEqual(list(dict.fromkeys(h.split("#")[0] for h in links)), spine)
            return [p.find("x:body", NS) for p in pages]

    def test_split_text_and_image_chapters_with_cross_references(self):
        self.write_export(content=(
            '<p id="intro"><a href="#end">前往结尾</a>' + '文' * MIN_CHAPTERED_CHARS + '</p>'
            '<p><strong>（一）小节</strong></p>'
            '<img src="assets/chart.png"/><p>图1：图表</p>'
            '<img src="assets/divider.png"/>'
            '<p id="end"><a href="#intro">返回</a><a href="#end">本节</a></p>'
        ))
        build(self.source, self.output, {"divider": {"role": "chapter", "label": "下一章"}})
        intro, first, last = self.read_chapters()
        self.assertEqual(intro.find(".//x:a", NS).get("href"), "chapter-2.xhtml#end")
        self.assertEqual(first[0].tag, f'{{{NS["x"]}}}h2')
        self.assertEqual(first.findtext("x:figure/x:figcaption", namespaces=NS), "图1：图表")
        self.assertEqual(last[0].get("class"), "chapter")
        self.assertEqual([a.get("href") for a in last.findall(".//x:a", NS)],
                         ["article.xhtml#intro", "#end", SOURCE])
        self.assertIsNone(intro.find("x:footer", NS))
        self.assertIsNone(first.find("x:footer", NS))

    def test_keep_title_and_adjacent_headings_with_content(self):
        self.write_export(content=(
            '<img src="assets/divider.png"/><p>' + '文' * MIN_CHAPTERED_CHARS + '</p>'
            '<h2>章节</h2><h3>小节</h3><p>正文</p><h2>尾声</h2>'
        ))
        build(self.source, self.output, {"divider": {"role": "chapter", "label": "序章"}})
        first, second = self.read_chapters()
        self.assertEqual(first[1].get("class"), "chapter")
        self.assertEqual(len(first.findtext("x:p", namespaces=NS)), MIN_CHAPTERED_CHARS)
        self.assertEqual("".join(second.itertext()), "章节小节正文尾声微信原文")

    def test_keep_unheaded_and_short_articles_in_one_document(self):
        for content in ('<p>' + '文' * MIN_CHAPTERED_CHARS + '</p>',
                        '<p>甲</p><h2>乙</h2><p>' + '文' * (MIN_CHAPTERED_CHARS - 2) + '</p>'):
            self.write_export(content=content)
            build(self.source, self.output, {})
            self.assertEqual(len(self.read_chapters()), 1)
            self.output.unlink()
