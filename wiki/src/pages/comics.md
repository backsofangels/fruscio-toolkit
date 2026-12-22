---
layout: ../layouts/Doc.astro
title: Shrink comics
description: Make a CBZ smaller for a tablet by resizing its pages to the screen.
---

Choose **Shrink comics** and add your CBZ files. Pages bigger than the device screen are resized and saved again as JPEG at quality 85. The pages stay in natural order. The result for `comic.cbz` is `comic_nexus7.cbz`.

It needs Pillow: install the `cbz` extra, as in [Install](../install/).

## WebP

Tick the WebP option to save pages as WebP at quality 80. The files come out about a third smaller than JPEG. Use it only if your reader supports WebP.

One real comic went from 942 MB to 68 MB as JPEG and 48 MB as WebP.

## Devices

The only profile today is the Nexus 7, 800 by 1280 pixels. A portrait page is fitted into 800 by 1280 and a landscape page into 1280 by 800.

## What it does not do

It does not read CBR or PDF files. It resizes and re-encodes pages and nothing else: it does not crop margins, split double pages or change the reading order. A page that already fits is kept as it is, and so is any page whose smaller version would be larger than the original.
