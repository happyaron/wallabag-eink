# WeChat EPUBs for e-ink readers

Build a standalone, reflowable reading copy from a single Simplified Chinese WeChat
article exported by Wallabag 2.6.19. The EPUB opens at the article and includes CSS,
navigation, cached images, the original link and Chinese language metadata. It
respects the reader's font selection. No KOReader plugin or stylesheet is required
to read the file.

## Local conversion

Use Python 3.11+ and Pillow with WebP support (Debian package `python3-pil`). Enable **Download images locally**
in Wallabag before saving articles. The converter reads the existing EPUB offline.

```sh
python3 wechat_epub.py original.epub reading-copy.epub
python3 -B -m unittest discover -s tests
```

Choose a new output filename. The converter handles paragraphs, emphasis, section
headings, and pictures with numbered captions. It omits Wallabag's cover, metadata
and notices pages. Unsupported structures such as tables require review.

For illustrated chapter headings, copy `image-notes.example.json` to
`image-notes.json` and key each entry by the original image's filename without the
directory or extension. Supported roles are `chapter`, `chart`, `photo`, `seal` and
`author`. Chapter labels are added to both EPUB navigation formats. Pass
`--notes image-notes.json` to use this private mapping.
