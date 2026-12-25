---
layout: ../layouts/Doc.astro
title: The web page
description: Fix, shrink or check books in your browser. The server runs on your computer and nothing leaves it.
---

Start it with `fruscio-toolkit --serve`. Your browser opens a page served from your own computer.

## How it works

1. Pick a job on the left: **Fix books**, **Shrink comics**, **Convert** or **Check books**.
2. Add files with **Pick files** or drop them on the page. You can add up to 50 at a time. Each file is uploaded as soon as you add it.
3. Put the files in the order you want, by dragging a row or with **Move up** and **Move down**. **Remove** takes a file out and deletes its copy.
4. Set the options, then press the button. Each book gets its own card.
5. Download each result from its card, or press **Download all** for a zip.
6. **Clear results** deletes the results and the uploaded copies from your computer without stopping the server. Download what you want first: they cannot be recovered.

Every card shows what was wrong before, what is wrong after, the steps with how long each took, and a stamp: Done, Done with warnings, Stopped or Failed. **Stop** ends the run and marks the books still waiting as stopped. Each card also links to a report with the details of the run.

## Your files

The page uploads a copy of each file to a server on your computer when you add it. The result is a new file, so your original is never touched. The copies live in a temporary folder that is deleted when you stop the server.

The server listens on `127.0.0.1` only, so nothing else on your network can reach it. The address carries a random token, and requests with another `Host` header are refused. The port is 8737 when it is free, so the page keeps your settings between runs; `--port` picks another one.

The only network use is the optional [online lookup](../online/), and it is off unless you turn it on.

## Options

The page remembers your options and the last job you used, in your browser. The online lookup is the exception: it starts off every time, because it sends data to another service.

**Fix books**

| Option | What it does |
|--------|--------------|
| Book language | Italian, English, French or Spanish. Fills the language only when the book has none, and sets the typography rules |
| Contents levels | How many levels the table of contents keeps. 0 keeps all. Default 3 |
| Fill in missing cover and details online | Asks Open Library. See [the online lookup](../online/) |
| Also replace the author when it differs | A wrong match overwrites a correct author |
| Check the result with epubcheck | Needs Java |
| Save as EPUB 2 | Writes EPUB 2.0.1 for readers that cannot open EPUB 3 |

**Shrink comics** has the screen resolution and a WebP choice, and the list tells you how many pages are bigger than the screen. **Convert** has no options yet. **Check books** has no options: it lists what is wrong and changes nothing.

Behind the page, [each book is processed by a separate run of the same engine](../how-it-works/#the-web-server), so a failure in one book never stops the others.
