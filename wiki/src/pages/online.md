---
layout: ../layouts/Doc.astro
title: Fill in details online
description: Add a missing cover, language, publisher or author from Open Library. It is off by default.
---

Tick **Fill in missing cover and details online** under the Fix books options. The toolkit asks Open Library for the book and fills in what the file lacks: the cover, the language when it is missing or `UND`, the publisher and the author.

## What it sends

It sends the title and the author to openlibrary.org. That is the only thing the toolkit sends anywhere, and it only happens with this option.

## Matches can be wrong

A lookup by title and author can find a different book. So the toolkit never replaces a value the book already has. When Open Library disagrees about the author, the difference is listed as a suggestion in the report.

If the network fails, you get a warning and the run goes on. It never fails a book. [How the search and the matching work](../how-it-works/#the-online-lookup) is on the in-depth page.

## Replace the author

**Also replace the author when it differs** replaces an author that is different from Open Library's. A wrong match then overwrites a correct author, so use it only on books you can check. It is available only when the lookup is on.
