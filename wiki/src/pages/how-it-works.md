---
layout: ../layouts/Doc.astro
title: How it works in depth
description: The package model, the repair rules, the text guard, the reflow heuristics, the contents builder and the local server, with the numbers the code uses.
---

This page describes what the code does. The steps are summarised in [Fix an EPUB](../fix-epub/); here they come with their rules and thresholds.

## One engine, one process per book

`main.py` is the engine. It takes one book and runs the steps in order. The web page never imports the steps: for each book it starts `main.py` as a subprocess, with its own arguments and a working folder, and reads what it prints. A crash, a timeout or a bad file in one book therefore ends one subprocess and nothing else. The one exception is **Check books**, which calls the audit in the server process because it only reads.

## The package model

Every step that works on the package loads the EPUB into a `Book`: a dictionary of file name to bytes, plus the parsed OPF (the package file) as a soup. The rules read and change that dictionary and `Book.write` zips it back, with the `mimetype` entry first and stored. Nothing is extracted to disk, and a step ends by writing a new file next to the old one, so the input of a step is never modified.

Documents are parsed with `lxml-xml` for `.xhtml` and `lxml` for `.html`, and written back with `str(soup)`. Pretty-printing is never used, because it adds whitespace inside inline text.

## Step R: fifteen rules

Step R runs a fixed list of rules. Each rule returns problems, and a problem can carry a repair. The rules, in order:

| Rule | Looks at |
|------|----------|
| mimetype | The `mimetype` entry, its content and its place in the zip |
| encoding | Documents that are not UTF-8, which are re-encoded |
| manifest files | Manifest items whose file does not exist |
| manifest unlisted | System junk files in the zip, which are removed |
| media type | Media types that do not match the file |
| manifest ids | Duplicate item ids |
| spine | An empty spine, and `itemref`s that point to an id the manifest does not have |
| epub3 | The upgrade: `dcterms:modified`, refining `meta` instead of `opf:` attributes, one `dc:date`, an HTML5 doctype, charset and title |
| metadata | Title, language and identifier; fills `dc:language` from the language option when it is empty or `UND` |
| well-formedness | XHTML that does not parse. It is repaired by escaping named entities and re-serialising |
| duplicate ids | Repeated `id` values inside a document |
| links | Internal links to files or anchors that do not exist |
| resources | Images and stylesheets that documents reference and the package does not contain |
| guide | The EPUB 2 `guide`: a reference to a missing file is dropped, one to a missing fragment loses the fragment |
| toc | Dead links in the NCX and `nav.xhtml`. Only reported, because step 4 rebuilds them |

If the package file itself cannot be parsed, no rule runs and the book is reported as not repairable.

### Every repair is checked

A repair on a document is applied, and the toolkit then compares the visible text of the document before and after, with markup, comments, scripts and styles removed and whitespace dropped. If the text differs, the document goes back to the bytes it had before, the problem is marked as reverted, and its message ends with "not repaired: it would change the text". So even the lossless step does not trust itself.

## The text guard

Between steps the guard works on the whole book. Its fingerprint is a SHA-1 and a length over the letters and digits of the spine documents, concatenated in reading order. Only characters for which `str.isalnum()` is true count, so whitespace, punctuation, markup and case of tags cannot change it.

After a step finishes, `TextGuard.accept` fingerprints the output. If it equals the previous fingerprint the output becomes the new input. Otherwise it is discarded, the previous file stays in the chain, and a warning records the old and new length ("Phase 4 discarded: it changed the book text (120331 -> 120298 letters and digits)").

Two steps are allowed to move the baseline, and they do it with `rebase=True`: step L, because it removes page numbers on purpose, and step 1, because it removes boilerplate. Step L still verifies itself, as the next section shows.

## Step L: reflow

Books converted from PDF often have one `<p>` per printed line. Step L decides per document whether that is the case, then rebuilds paragraphs. It acts only when all of these hold:

- the body has at least 40 paragraphs that are not headings
- at least 25% of the lines do not end a sentence, where a sentence end is `. ! ? … : ; » " ” ’ ' ) ]`
- of those unfinished lines, at least 60% are followed by a line that starts in lowercase. Printed lines break in the middle of sentences. Verse does not: the measured share was 0.86 for prose and under 0.3 for verse
- the 90th percentile of line length is at least 55 characters

Otherwise it records why it skipped the file ("too few lines", "already real paragraphs", "looks like verse", "lines too short").

When it runs, it makes three passes over the lines:

1. **Page numbers.** A line is a page number when it is only 1 to 4 digits, follows an empty line, and the candidates are strictly increasing and number at least three. A book that restarts its numbering per part is left alone.
2. **Headings.** Lines such as `Capitolo 3`, `Chapter IV`, `Parte II`, `Prologo`, `Epilogo`, `Prefazione`, `Introduzione`, `Appendice` and the spaced `F I N E` become `<h2>` with an id of the form `rf<doc>-h<n>`.
3. **Joining.** Two lines are joined when the first does not end a sentence, or when the next starts in lowercase. If the next line opens a dialogue (a dash, a guillemet or a quote), they are not joined. A line that ends a sentence but fills at least 85% of the measured width is joined to the next as well, since a full line usually means the paragraph goes on.

The result is checked against the original: the multiset of letters and digits must match, minus the page numbers it removed. A document that fails is written back untouched.

### Splitting into chapter files

The reader names a page after the contents entry of its file. A file holding a prologue and five chapters would be shown as "Capitolo 5", the last entry. So step L cuts a document at each of its generated `h2` ids. The new files are named `<stem>_c01.xhtml`, `<stem>_c02.xhtml` and so on, each gets a `<title>` taken from its heading, and each is added to the manifest and to the spine right after the file it came from. A file that links elsewhere point into is not split.

## Step 4: the contents

Step 4 collects an entry for every heading of every spine document, in reading order. It never shrinks the contents: when the original NCX has more entries than the headings gave, it keeps the NCX entries and records a warning. It then tidies them: numbered titles are normalised, and a footnote number caught in a heading is removed after checking what the anchor points to. Entries become a tree, cut to the chosen depth (3 by default), and the tree is written twice: as an NCX with `playOrder` and as a `nav.xhtml` with an ordered list. The manifest and spine are updated so the `nav` item has the `nav` property. No `landmarks` list is emitted, because the reader would show every link in it as a contents entry.

## EPUB 2 output

The `--epub2` option runs `to_epub2` after the final repair pass, so the book is already EPUB 3 when it arrives, and before epubcheck. Its output goes through the text guard like a step. If the fingerprint differs the file is dropped and the run ends with an EPUB 3.

In the package it sets `version="2.0"`, drops `properties` and every `meta property`, writes `role` and `file-as` back as `opf:` attributes on the element they refined, adds `<meta name="cover">` for the item with `cover-image`, and sets `<spine toc>`. If the book has no NCX one is built from `nav.xhtml`. The nav item leaves the package unless the spine lists it, because dropping a spine page would change the text.

In the documents it replaces the doctype, turns `section`, `article`, `aside`, `nav`, `header`, `footer`, `figure` and similar into `div` (and `mark`, `time` into `span`) with the old name as a class, and rewrites the selectors in the stylesheets that name them. XHTML 1.1 allows only blocks directly inside `body` and `blockquote`, so bare text and links there go into a `div`; an empty body, quote or list gets a `div` or is dropped, because epubcheck rejects them. The debug report does not count `epub3.*` problems against an EPUB 2 output.

## The audit levels

The audit runs the conformance rules without applying any repair. Any error that is not an `epub3.*` rule gives level 0, since an EPUB 2 book that follows its own rules is valid. Without a usable contents it is level 1. With one it is level 2, or level 3 when the book does not look like a PDF dump that step L would rebuild.

## The online lookup

For a book with a title, the lookup asks the Open Library search for up to 10 results. It tries four queries in order: title with author, title alone, and the same two with the title cut before the first `.`, `:`, `(` or `[` (so a subtitle such as "Ediz. integrale" does not block a match). The first query with a result whose title matches wins, and a result with a cover is preferred.

What is applied is limited to gaps. A language is written only when the book has none or `UND`. A publisher only when there is none. An author only when there is none. A cover is downloaded only when the book has no cover item, and it is kept only if the bytes begin with the JPEG signature and are longer than 1 KB, which rules out an error page served as an image. When the book already has an author and the match's surname is not contained in it, the pair is listed as a suggestion. With the replace option it overwrites the first `dc:creator` instead. Network and parse errors become a warning, and the book is copied through unchanged.

## CBZ

A CBZ is a zip of images. The toolkit reads it in natural filename order, so `page2` comes before `page10`. For each image it applies EXIF orientation, then compares the size with the screen profile (the default is 800 by 1280): a portrait page uses the profile and a landscape page the same box turned sideways. The same `fit_scale` function serves the estimate, which reads only the image headers through `ZipFile.open` and returns the count of oversize pages for all six profiles at once. If the scale is 1 or more, the page is kept as it is. Otherwise it is resized with Lanczos and saved as JPEG at quality 85 with optimisation, or as WebP at quality 80. When the output is JPEG, palette or CMYK images are converted to RGB first, because many readers cannot show them. The result replaces the original page only if it is smaller. Pages are stored without extra compression, since they are already compressed, and a page that fails to decode is kept as it was and listed in the result. Other files in the archive are copied unchanged.

The Convert job turns an EPUB comic into a CBZ (`--epub-to-cbz`). The EPUB is detected by its `META-INF/container.xml`. The pictures are taken from the spine pages in reading order (first appearance only, from `img` and SVG `image` tags), or from the manifest when no page names one, and are renamed `00001.jpg`, `00002.jpg` and so on so the natural order is the reading order. An EPUB with no pictures is refused.

A CBR is detected by its bytes, not its name: a ZIP is used as it is, and a RAR (`Rar!` followed by `1A 07 00` or `1A 07 01 00`) is unpacked with `7z`, `7zz`, `unrar` or bsdtar, whichever is found first. The `tar` of Git Bash is GNU tar and cannot read RAR, so the Windows `tar.exe` is called by its full path after `--version` says it is bsdtar. Files are unpacked into a temporary folder next to the output, every unpacked path is checked to stay inside it, and the pages are zipped without compression before the normal pass.

## The web server

The server is Python's `ThreadingHTTPServer`, with no framework and no third-party package. It binds `127.0.0.1` on port 8737, or on any free port when that one is taken. The port stays the same between runs so the browser keeps the saved options, which live in `localStorage`, one store per address and port. Each start picks a random token, and every route lives under `/<token>/`. A request to any other path gets a 404, and a `Host` header that is not `127.0.0.1` or `localhost` is refused, which blocks DNS rebinding.

An upload is a streamed `PUT` whose body is the raw file and whose name comes in an `X-Name` header, so large comics are never held in memory and no multipart parser is needed. The name is cleaned and the extension checked against the job (`.epub` for Fix and Check, `.cbz` or `.cbr` for Shrink). The limit is 50 files per run. A body that stops short of its `Content-Length` is deleted and never registered. The page sends files one at a time as they are added, so several large uploads do not use up the browser's connections to the server. `api/remove` deletes one upload unless a run still reads it, and `api/clear` deletes a finished run, its results and the uploads it read, and refuses while the run is going.

A run is a thread. For each book it builds the arguments, starts the subprocess and reads its output line by line, turning lines such as "Running Phase 4" into steps with start and end times. When the process ends, the `--debug` report it wrote is parsed for the before and after counts and the warnings. The page polls the run state every 700 ms and replaces only the cards that changed. **Stop** terminates the running subprocess and marks the waiting books as stopped.

The before and after view is fetched on demand, not carried in the polled state. It reads the NCX, or the nav document when there is no usable NCX, and the cover declared by `cover-image` or `<meta name="cover">`. A cover is served only when its first bytes are JPEG, PNG, GIF or WebP, with `nosniff`, so an SVG or HTML file named as a cover is never run on the server's address.

Everything lives in a temporary folder. Uploads go in one subfolder, results in another, and the folder is removed when the server exits. Downloads are served from there, and **Download all** builds a zip on the fly.

## Testing

The suite uses `unittest`, with no test runner to install. Network code takes its `fetch` function as an argument, and the tests pass a fake, so no test touches the network. Three real books (`girodelmondo`, `ilducaedio`, `lovecraft`) are run through the pipeline and must come out with no epubcheck messages. The web tests start a real server on a free port and run real books through it.
