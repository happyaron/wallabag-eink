"""Build an offline EPUB 3 from a single simplified-Chinese Wallabag 2.6 WeChat export."""
import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image

XHTML = "http://www.w3.org/1999/xhtml"
EPUB = "http://www.idpf.org/2007/ops"
DC = "http://purl.org/dc/elements/1.1/"
OPF = "http://www.idpf.org/2007/opf"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
LANG = "zh-Hans"
# Avoid forcing page breaks in short articles.
MIN_CHAPTERED_CHARS = 3000
CONTAINER = b"""<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="EPUB/book.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
ET.register_namespace("dc", DC)
ET.register_namespace("epub", EPUB)


def xml(node):
    return ET.tostring(node, encoding="utf-8", xml_declaration=True)


def read_html(book, name):
    root = ET.fromstring(book.read(name))
    for node in root.iter():
        node.tag = node.tag.removeprefix("{" + XHTML + "}")
    return root.find("body")


def page(title):
    html = ET.Element("html", xmlns=XHTML, lang=LANG, **{"xml:lang": LANG})
    head = ET.SubElement(html, "head")
    ET.SubElement(head, "title").text = title
    ET.SubElement(head, "link", rel="stylesheet", href="book.css", type="text/css")
    return html, ET.SubElement(html, "body")


def blocks(wrapper):
    if (wrapper.text or "").strip():
        raise ValueError("Text outside paragraphs needs review")
    for node in wrapper:
        if node.tag in {"section", "div"}:
            yield from blocks(node)
        elif node.tag == "p" and node.find("img") is not None:
            yield from blocks(node)
        else:
            yield node
        if (node.tail or "").strip():
            raise ValueError("Trailing text outside paragraphs needs review")


def article(book, source, title, url, notes):
    existing_ids = {n.get("id") for n in source.iter() if n.get("id")}

    def new_id(name):
        while name in existing_ids:
            name = "_" + name
        existing_ids.add(name)
        return name

    body = ET.Element("body")
    start = new_id("start")
    heading = ET.SubElement(body, "h1", id=start)
    lead, dash, subtitle = title.partition("——")
    heading.text = lead
    if dash:
        ET.SubElement(heading, "span").text = dash + subtitle
    toc = [(start, title)]
    images = {}
    # Retain paragraph order and inline emphasis, but remove WeChat's layout wrappers.
    for node in blocks(source):
        if node.tag == "img":
            path = node.get("src")
            data = book.read("OEBPS/" + path)
            note = notes.get(Path(path).stem, {})
            role = note.get("role", "chart")
            label = note.get("label", node.get("alt", ""))
            ext = Path(path).suffix.lower()
            if ext == ".webp":
                # Use a core EPUB image type for older readers.
                png = BytesIO()
                with Image.open(BytesIO(data), formats=["WEBP"]) as image:
                    image.save(png, format="PNG")
                data = png.getvalue()
                ext = ".png"
            name = f"images/{len(images)+1:02}{ext}"
            images[name] = data
            figure = ET.SubElement(body, "figure", {"class": role})
            if role == "chapter":
                ident = new_id(f"section-{len(toc)}")
                figure.set("id", ident)
                toc.append((ident, label))
            ET.SubElement(figure, "img", src=name, alt=label)
            continue

        if node.tag not in {"p", "h1", "h2", "h3", "h4"}:
            raise ValueError("Unsupported block in this export; review before conversion")
        for child in node.iter():
            if child is not node and child.tag not in {
                "strong", "em", "br", "a", "span", "b", "i", "u", "sup", "sub", "code", "s"
            }:
                raise ValueError("Unsupported inline element in this export")
            for name in list(child.attrib):
                if name not in {"href", "title", "id", "lang", "dir"}:
                    del child.attrib[name]
        text = "".join(node.itertext()).strip()
        if not text:
            continue
        if node.tag != "p" or (re.match(r"^（[一二三四五六七八九十]+）", text)
                                and node.find(".//strong") is not None):
            node.tag = "h2"
            ident = node.get("id") or new_id(f"section-{len(toc)}")
            node.set("id", ident)
            toc.append((ident, text))
        elif (re.match(r"^图\s*\d+\s*[:：]", text) and body[-1].tag == "figure"
              and body[-1].find("figcaption") is None):
            node.tag = "figcaption"
            body[-1].append(node)
            body[-1].find("img").set("alt", text)
            continue
        elif text.startswith("声明："):
            node.set("class", "notice")
        elif re.match(r"^——\d{4}\.", text):
            node.set("class", "date")
        elif text == "END":
            node.set("class", "end")
        body.append(node)

    if len(body) == 1:
        raise ValueError("Empty article")
    footer = ET.SubElement(body, "footer")
    ET.SubElement(footer, "a", href=url).text = "微信原文"
    return body, images, toc


def chapter_starts(body, labels):
    """Break before a heading only when the content on both sides warrants a page."""
    starts = [0]
    chars = sum(len("".join(p.itertext()).strip()) for p in body.findall("p"))
    if chars < MIN_CHAPTERED_CHARS:
        return starts

    # Keep the title with the first chapter, and consecutive headings together.
    has_content = False
    for index, block in enumerate(body):
        if block.get("id") in labels:
            if has_content:
                starts.append(index)
                has_content = False
        elif block.tag != "footer":
            has_content = True
    if not has_content and len(starts) > 1:
        starts.pop()  # A trailing heading and source link do not need a page of their own.
    return starts


def chapter_documents(body, toc):
    labels = dict(toc)
    starts = chapter_starts(body, labels)
    documents = {}
    locations = {}
    for i, (start, end) in enumerate(pairwise([*starts, len(body)])):
        name = f"chapter-{i}.xhtml" if i else "article.xhtml"
        html, chapter = page(labels[body[start].get("id")])
        chapter.extend(body[start:end])
        documents[name] = html
        for element in chapter.iter():
            if "id" in element.attrib:
                locations[element.get("id")] = name

    # Local links can point forwards or backwards across the new chapter files.
    for name, html in documents.items():
        for link in html.iter("a"):
            href = link.get("href", "")
            if href.startswith("#"):
                target = locations.get(unquote(href[1:]))
                if target and target != name:
                    link.set("href", target + href)
    return {name: xml(html) for name, html in documents.items()}, locations


def navigation(toc, uid, locations):
    html, body = page("目录")
    nav = ET.SubElement(body, "nav", {"{%s}type" % EPUB: "toc"})
    ET.SubElement(nav, "h1").text = "目录"
    items = ET.SubElement(nav, "ol")
    ncx = ET.Element("ncx", xmlns=NCX, version="2005-1")
    ET.SubElement(ET.SubElement(ncx, "head"), "meta", name="dtb:uid", content=uid)
    ET.SubElement(ET.SubElement(ncx, "docTitle"), "text").text = toc[0][1]
    points = ET.SubElement(ncx, "navMap")
    for i, (ident, title) in enumerate(toc, 1):
        href = locations[ident] + "#" + ident
        ET.SubElement(ET.SubElement(items, "li"), "a", href=href).text = title
        pt = ET.SubElement(points, "navPoint", id=ident, playOrder=str(i))
        ET.SubElement(ET.SubElement(pt, "navLabel"), "text").text = title
        ET.SubElement(pt, "content", src=href)
    return xml(html), xml(ncx)


def build(src, dest, notes):
    with ZipFile(src) as book:
        cover, = [n for n in book.namelist() if n.endswith("_cover.html")]
        meta = read_html(book, cover)
        title = meta.findtext("h1")
        url = meta.find(".//a").get("href")
        if not url.startswith(("https://mp.weixin.qq.com/", "http://mp.weixin.qq.com/")):
            raise ValueError("Expected a WeChat article")
        source = read_html(book, cover.removesuffix("_cover.html") + ".html")
        body, images, toc = article(book, source, title, url, notes)

    uid = uuid.uuid5(uuid.NAMESPACE_URL, url).urn
    documents, locations = chapter_documents(body, toc)
    nav, ncx = navigation(toc, uid, locations)
    package = ET.Element("package", xmlns=OPF, version="3.0", **{"unique-identifier": "uid"})
    meta = ET.SubElement(package, "metadata")
    ET.SubElement(meta, "{%s}identifier" % DC, id="uid").text = uid
    for tag, value in (("title", title), ("language", LANG), ("source", url)):
        ET.SubElement(meta, "{%s}%s" % (DC, tag)).text = value
    ET.SubElement(meta, "meta", property="dcterms:modified").text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = ET.SubElement(package, "manifest")
    spine = ET.SubElement(package, "spine", toc="toc")
    for path in documents:
        ET.SubElement(spine, "itemref", idref=Path(path).stem)
    files = {**documents, "nav.xhtml": nav, "toc.ncx": ncx,
             "book.css": Path(__file__).with_name("book.css").read_bytes(), **images}
    types = {".xhtml": "application/xhtml+xml", ".ncx": "application/x-dtbncx+xml",
             ".css": "text/css", ".png": "image/png", ".jpeg": "image/jpeg", ".jpg": "image/jpeg",
             ".gif": "image/gif"}
    for path in files:
        p = Path(path)
        item = ET.SubElement(manifest, "item", id="i"+p.stem if p.parent.name == "images" else p.stem,
                             href=path, **{"media-type": types[p.suffix]})
        if path == "nav.xhtml":
            item.set("properties", "nav")
    with ZipFile(dest, "x", compression=ZIP_DEFLATED) as out:
        out.writestr("mimetype", b"application/epub+zip", compress_type=ZIP_STORED)
        out.writestr("META-INF/container.xml", CONTAINER)
        out.writestr("EPUB/book.opf", xml(package))
        for name, data in files.items():
            out.writestr("EPUB/" + name, data)


def filter_export():
    """Process an authorized Wallabag export on anonymous files supplied by PHP."""
    import resource
    import signal

    signal.alarm(25)
    resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2,) * 2)
    path = Path(__file__).with_name("image-notes.json")
    notes = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    build(sys.stdin.buffer, sys.stdout.buffer, notes)


if __name__ == "__main__":
    if sys.argv[1:] == ["--filter"]:
        filter_export()
        sys.exit(0)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--notes", type=Path, help="Optional image labels and roles by original image stem")
    args = parser.parse_args()
    build(args.source, args.output, json.loads(args.notes.read_text()) if args.notes else {})
