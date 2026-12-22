---
layout: ../layouts/Doc.astro
title: Check books
description: See what is wrong with each EPUB and how far it is from ready, before you change anything.
---

Choose **Check books** and add your EPUBs. The page audits each book with the conformance rules and writes nothing. Each card lists the problems it found.

## Levels

Every book gets a level that tells you how far it is from ready:

| Level | Meaning |
|-------|---------|
| 0 | The book has errors |
| 1 | The book is valid |
| 2 | The book is navigable: it has a real table of contents |
| 3 | The book also has real paragraphs |

A book that cannot be processed has no level. Send the level 0 books to **Fix books** first.

## The report

When you fix books, each card links to a report. It holds:

- a summary of the run
- the problems before and after
- the epubcheck result, when you asked for it
- the table of contents
- the changed documents, with samples
- the decisions of step L
- the result of the online lookup

Read the report instead of opening the EPUB to see what changed.
