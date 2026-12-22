---
layout: ../layouts/Doc.astro
title: What it does not do
description: The limits of the toolkit, so you know what to expect.
---

- It does not read PDFs. Step L is for EPUBs that were already converted from PDF.
- It does not rebuild what a file lost. Italics, dialogue and notes that are missing stay missing.
- It does not read CBR files, only CBZ.
- It does not change the text. A step that alters the letters or digits of a book is discarded.
- It is alpha software. The suite has only been run on Windows with Python 3.14.
- It has six screen resolutions for comics, not one profile per device model. For a screen between two of them, the larger one keeps every pixel your screen can show.
- Step L leaves verse alone and books whose printed lines are shorter than 55 characters, and a book that restarts its page numbers in every part keeps them.
- The online lookup can match the wrong book. See [Fill in details online](../online/).

On the three books the project tests against, the result has no epubcheck messages. Your books may differ.

Found a problem? [Open an issue on GitHub](https://github.com/backsofangels/fruscio-toolkit/issues).
