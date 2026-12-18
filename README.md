# WeChat EPUBs for Wallabag

Generate reflowable, offline EPUBs for Simplified Chinese WeChat articles. The
book opens at the article title and includes a stylesheet, a link to the source,
and both EPUB 3 and NCX navigation. Readers can choose their own font. No
KOReader stylesheet is required.

The project includes a standalone Python converter and a Docker image based on
**Wallabag 2.6.19**. Both use the same converter. The image adds a Symfony
response subscriber without patching upstream files.

## What gets converted

After Wallabag authorizes a single-article EPUB download, the subscriber checks
for the host `mp.weixin.qq.com` on the entry. It handles both the web download
and the API endpoint used by KOReader. It leaves other domains, categories,
bulk exports and other formats alone. It never writes back to the article.

The converter uses the text and images in Wallabag's export. It makes no
network requests. Enable **Internal Settings → misc → Download images locally**
(`/settings` under the Wallabag base URL) before saving illustrated articles.
Existing articles with remote image links need their images cached separately.
Reloading the original URL can lose content if WeChat serves a CAPTCHA.

- The book keeps the original article text, emphasis and source link. It omits
  the generated cover, metadata page and Wallabag notices.
- The converter flattens layout wrappers, promotes headings, groups numbered
  captions with figures, and converts WebP to PNG for older devices.
- The style and `zh-Hans` language tag assume Simplified Chinese. Image-only
  headings need manual labels for navigation.
- Unsupported input such as a table or an uncached image causes the server to
  return the original Wallabag EPUB. Check Wallabag's logs for
  `Keeping original Wallabag EPUB`. The standalone converter reports the error.
- Existing files on a reader may be newer than the entry timestamp. To refresh
  an old copy, keep the entry unread, move the local EPUB outside the plugin's
  download directory and sync again. Save a copy of any annotations first,
  since the new chapter structure changes reading positions.

## Chapter breaks and KOReader

For articles with at least 3,000 characters of paragraph text, the converter
starts a separate XHTML file at each recognized heading or labeled chapter
image. The introduction stays with the title. If the article starts with a
heading, its first chapter shares the title page. Consecutive headings stay
together. Short articles and articles without chapter breaks remain continuous.
Both tables of contents and internal links follow the new file boundaries.

Each new file can start a new page. In return, KOReader can reflow just the
current chapter after a font change. Its **Enable partial renderings** setting
requires at least two content fragments and a working book cache. Even a
multi-chapter book can be too small to cache.

## Try a local export

Use Python 3.11+ with Pillow and WebP support (Debian package `python3-pil`).
Start with a single unmodified EPUB from Wallabag. Choose a new output filename.

```sh
python3 wechat_epub.py original.epub reading-copy.epub
python3 -B -m unittest discover -s tests
```

### Optional image labels

Copy `image-notes.example.json` to `image-notes.json`. Each key is the image's
original filename without the directory or extension. List these names with
`unzip -Z1 original.epub 'OEBPS/images/*'`. Supported roles are `chapter`,
`chart`, `photo`, `seal` and `author`. Chapter labels supply table-of-contents
text. The mappings depend on the filenames in that Wallabag installation.

```sh
python3 wechat_epub.py --notes image-notes.json original.epub labeled.epub
```

### Optional KOReader rendering check

Use a chaptered EPUB larger than 64 KiB. With the Linux release unpacked, run
the following from its `lib/koreader` directory. Use an empty, writable directory
for the test cache. The check loads the book, changes the font size and checks
crengine's actual partial render count. Tested with KOReader v2026.07.1.

```sh
./luajit /path/to/wallabag-eink/tests/check_rendering.lua /path/to/test-cache /path/to/book.epub
```

## Build and test the server image

Run from the repository root. The Dockerfile pins the upstream image by digest.
The build context includes only the Dockerfile, subscriber, converter and CSS.
The image needs Alpine package access at build time.

```sh
image="local/wallabag-wechat:2.6.19-$(git rev-parse --short HEAD)"
docker build -t "$image" .
tests/smoke.sh "$image"
```

The smoke test starts a disposable container with no external networking, no
published ports and a fresh SQLite database. It checks unauthorized access,
web and API downloads, ordinary sites, unsupported markup, JSON and bulk export.
It then stops the test container. Test each new upstream release before rollout.
The integration depends on the Symfony routes, subscriber discovery and EPUB
layout of the pinned version.

If the target host cannot pull images, build on a machine with a matching CPU
architecture and transfer the tested image over SSH. Replace `my-server` with
the SSH host alias.

```sh
docker save "$image" | gzip -1 | ssh my-server 'docker load'
docker image inspect "$image" --format '{{.Id}}'
ssh my-server "docker image inspect '$image' --format '{{.Id}}'"
```

## Deploy to an existing installation

1. Back up the database, cached images, launch configuration and previous image
   reference. Keep the previous container stopped while the replacement runs.
2. Change only the Wallabag image in the existing launch configuration. Retain
   the same environment, database, image volume, network, port bindings and
   proxy configuration. Keep secrets and local paths outside this repository.
3. Optionally bind the private notes file read-only at
   `/opt/wechat-epub/image-notes.json`. The PHP worker must be able to read it.
   For Docker Compose, the service override looks like this. Omit the volume if
   using automatic formatting alone.

   ```yaml
   services:
     wallabag:
       image: ${WALLABAG_WECHAT_IMAGE}
       volumes:
         - ./image-notes.json:/opt/wechat-epub/image-notes.json:ro
   ```

4. Recreate the service with the tested image. If using a custom base path,
   ensure the Docker health check requests the correct internal path to
   `/api/info` and allows container loopback access.
5. Download a known WeChat article via the usual client. Verify that
   `unzip -Z1 downloaded.epub` includes `EPUB/article.xhtml`, `EPUB/book.css`
   and any expected images. Run EPUBCheck on the resulting book. A non-WeChat
   export should retain Wallabag's original `OEBPS/book.opf`.

To roll back, stop the replacement and start the previous container using the
same data volumes. The converter requires no schema migration. Keep the current
database to retain articles added since deployment.
