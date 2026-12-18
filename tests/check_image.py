"""Run inside a fresh, network-isolated Wallabag container via smoke.sh."""
import http.cookiejar
import io
import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile

seed = r"""<?php
require 'vendor/autoload.php';
$kernel = new AppKernel('prod', false);
$kernel->boot();
$em = $kernel->getContainer()->get('doctrine')->getManager();
$user = $em->getRepository(Wallabag\UserBundle\Entity\User::class)->findOneByUsername('wallabag');
$client = new Wallabag\ApiBundle\Entity\Client($user);
$client->setName('integration test');
$client->setAllowedGrantTypes(['password']);
$em->persist($client);
$articles = [];
foreach ([
    ['mp.weixin.qq.com', '<section><p>' . str_repeat('测试正文', 800)
        . '</p><h2>第二节</h2><p>文章结尾</p></section>'],
    ['example.org', '<p>Other publisher</p>'],
    ['mp.weixin.qq.com', '<table><tr><td>Table</td></tr></table>'],
] as $index => [$host, $content]) {
    $entry = new Wallabag\CoreBundle\Entity\Entry($user);
    $entry->setUrl("https://$host/s/$index");
    $entry->setTitle("Sample $index");
    $entry->setDomainName($host);
    $entry->setContent($content);
    $em->persist($entry);
    $articles[] = $entry;
}
$em->flush();
echo json_encode([$client->getPublicId(), $client->getSecret(), array_map(fn($a) => $a->getId(), $articles)]);
"""
client_id, secret, ids = json.loads(subprocess.check_output(["php"], input=seed.encode()))
base = "http://localhost"
browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def request(path, fields=None, token=None):
    data = urllib.parse.urlencode(fields).encode() if fields else None
    headers = {"Authorization": "Bearer " + token} if token else {}
    return browser.open(urllib.request.Request(base + path, data, headers), timeout=35)


def check(response, optimized):
    assert response.headers.get_content_type() == "application/epub+zip"
    with zipfile.ZipFile(io.BytesIO(response.read())) as book:
        assert book.testzip() is None
        if optimized:
            assert "测试正文" in book.read("EPUB/article.xhtml").decode()
            assert "文章结尾" in book.read("EPUB/chapter-1.xhtml").decode()
            assert b'chapter-1.xhtml#' in book.read("EPUB/nav.xhtml")
            assert b'chapter-1.xhtml#' in book.read("EPUB/toc.ncx")
            assert book.read("EPUB/book.css")
        else:
            assert "OEBPS/book.opf" in book.namelist()
            assert "EPUB/article.xhtml" not in book.namelist()


api = f"/api/entries/{ids[0]}/export.epub"
try:
    request(api)
except urllib.error.HTTPError as error:
    assert error.code in (401, 403)
else:
    raise AssertionError("Unauthenticated export succeeded")
token = json.load(request("/oauth/v2/token", dict(
    grant_type="password", username="wallabag", password="wallabag",
    client_id=client_id, client_secret=secret,
)))["access_token"]
for i, entry in enumerate(ids):
    check(request(f"/api/entries/{entry}/export.epub", token=token), i == 0)
assert "测试正文" in json.load(request(f"/api/entries/{ids[0]}.json", token=token))["content"]
page = request("/login").read().decode()
csrf = re.search('name="_csrf_token"[^>]*value="([^"]+)"', page)[1]
request("/login_check", dict(_username="wallabag", _password="wallabag", _csrf_token=csrf))
for i, entry in enumerate(ids):
    check(request(f"/export/{entry}.epub"), i == 0)
check(request("/export/all.epub"), False)
print("Verified API and web EPUBs, authorization, ordinary pages, unsupported layouts, JSON and bulk exports.")
