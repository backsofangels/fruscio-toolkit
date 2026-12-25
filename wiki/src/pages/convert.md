---
layout: ../layouts/Doc.astro
title: Convert
description: Turn a file into another format. For now, an EPUB comic into a CBZ.
---

Choose **Convert** and add your files. Each one is saved in the new format and your original is not touched. More conversions will be added here.

## EPUB comic to CBZ

Some comics come as EPUB, one picture per page. The toolkit takes the pictures in reading order and writes them to a CBZ, `comic.epub` becoming `comic.cbz`. The pictures are copied as they are, with no change of size or quality. To make them smaller for a screen, add the CBZ to **Shrink comics** afterwards.

The pictures are found from the pages of the book, in the order the book reads them, and each one is kept once. An EPUB with no pictures is refused and nothing is written.

Only the pictures are kept. Text pages, pop-up panels and other layout of a fixed-layout EPUB are lost. A picture drawn as a CSS background or inside an `object` tag is not found.
