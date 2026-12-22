# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Plain HTML/CSS/JS served by a Python standard-library server (`fruscio-toolkit --serve`, opens the browser on localhost). No framework, no build step, no new dependency. Chosen by the user.

## Users

People who read EPUBs and CBZ comics (many on the Fruscio reader, Android) and have badly made EPUBs or heavy comics to fix on their own computer. The page is the only interface; there is no terminal workflow. They arrive with a file or a folder, want one clear result, and leave. Not a public service: it runs locally.

## Product Purpose

Brings EPUBs to the EPUB 3 standard (repairs structure, rebuilds the table of contents, rebuilds paragraphs of PDF-converted books), optionally fills missing cover and metadata from Open Library, optimizes CBZ for a device, and audits a folder. Success: the book opens on the reader with a real table of contents and nothing lost from the text.

## Positioning

A companion made for one reader, not a general ebook manager: it checks that the text of the book is unchanged after every step and tells the user what it did, instead of promising a perfect result.

## Operating Context

Runs on the user's PC next to the CLI (same code, same flags). The web page uploads a copy of each file to the local server and offers the result as a download, so the original is never touched (decided by the user). The UI language is English.

## Capabilities and Constraints

- Three jobs, each on one or many files: fix books, shrink comics, check books.
- Options mirrored from the CLI: TOC depth, language (Italian, English, French, Spanish: also the typography), EPUB 2 output (opt-in), online lookup (opt-in; sends title and author to openlibrary.org; results can be wrong; a second option replaces a different author), debug report, epubcheck validation, WebP for CBZ, screen resolution profile (six generic resolutions).
- Long runs (a CBZ of 900 MB takes about a minute; online lookup is one request a second): progress and cancel are needed.
- Output must report what changed, what was skipped and why, and any warning.
- Decided: files travel by upload and download; the server listens on 127.0.0.1 only. Several files can be uploaded in one run (no folder jobs, no zip upload); results are individual downloads plus a zip of all.

## Brand Commitments

Name: Fruscio Toolkit. The reader it was made for is called Fruscio. No logo or brand assets exist yet.

## Evidence on Hand

Three real test books in `to-clean/` (not shipped), a Nexus 7 tablet for checking output. No user research, testimonials or usage data; none may be invented.

## Product Principles

- Never touch the original silently; say where the result went.
- Tell the truth about doubt: online data and reflow can be wrong, and the UI says so where the choice is made.
- One obvious path per job; advanced options stay out of the way.
- The UI is the CLI with a face: same flags, same results, same reports.

## Accessibility & Inclusion

Keyboard operable, readable contrast, no information carried by color alone. Users are not assumed to know what EPUB or TOC means.
