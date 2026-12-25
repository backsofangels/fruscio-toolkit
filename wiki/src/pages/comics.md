---
layout: ../layouts/Doc.astro
title: Shrink comics
description: Make a CBZ smaller for a tablet by resizing its pages to the screen.
---

Choose **Shrink comics** and add your CBZ or CBR files. For an EPUB comic, convert it to CBZ first with **Convert**. Pages bigger than the device screen are resized and saved again as JPEG at quality 85. The pages stay in natural order. The result for `comic.cbz` is `comic_800x1280.cbz`, named after the screen you chose.

It needs Pillow: install the `cbz` extra, as in [Install](../install/).

## WebP

Tick the WebP option to save pages as WebP at quality 80. The files come out about a third smaller than JPEG. Use it only if your reader supports WebP.

One real comic went from 942 MB to 68 MB as JPEG and 48 MB as WebP.

## Screens

There is no list of device models. Pick the resolution closest to your screen, in portrait:

| Resolution | Typical screen |
|------------|----------------|
| 720 by 1280 | Phone or small tablet |
| 800 by 1280 | 7-inch tablet. The default |
| 1080 by 1920 | Full HD phone or 8-inch tablet |
| 1200 by 1920 | 10-inch tablet |
| 1536 by 2048 | 4:3 tablet |
| 1600 by 2560 | High-resolution 10-inch tablet |

A portrait page is fitted into the chosen size and a landscape page into the same size turned sideways, so 800 by 1280 also covers 1280 by 800. A bigger screen keeps more detail and makes a bigger file.

## Before you start

Once a file is added, the list says how many of its pages are bigger than the screen you chose, for example "58 of 224 pages are larger than this screen." It reads only the image headers, so it is quick, and it changes when you pick another screen. It does not guess a file size. A CBR gets no count, because it has to be unpacked first.

## CBR files

A CBR is a RAR archive. The toolkit unpacks it with the first of these it finds: 7-Zip (`7z` or `7zz`), UnRAR, or bsdtar. On Windows 10 and later the built-in `tar.exe` is bsdtar, so it works with nothing to install. Without one of them the card says so and names 7-Zip. Many files named `.cbr` are really ZIP archives, and those need no tool. The result is always a CBZ, named like the one a CBZ would get.

## What it does not do

It does not read PDF files. It resizes and re-encodes pages and nothing else: it does not crop margins, split double pages or change the reading order. A page that already fits is kept as it is, and so is any page whose smaller version would be larger than the original.
