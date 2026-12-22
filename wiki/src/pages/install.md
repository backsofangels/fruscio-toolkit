---
layout: ../layouts/Doc.astro
title: Install
description: What you need and how to start Fruscio Toolkit on Windows, macOS or Linux.
---

You need Python 3.10 or newer. The test suite has only been run on Windows with Python 3.14, so expect small differences elsewhere.

## With pip

```powershell
pip install "fruscio-toolkit[all] @ git+https://github.com/backsofangels/fruscio-toolkit"
fruscio-toolkit --serve
```

`uv tool install` works the same way. The second line starts the server and opens [the web page](../web-page/) in your browser.

## From a clone

```powershell
git clone https://github.com/backsofangels/fruscio-toolkit.git
cd fruscio-toolkit
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[all]"
python main.py --serve
```

On Linux or macOS, activate with `source .venv/bin/activate`.

## Extras

The base install has no third-party packages besides the ones the EPUB steps need. Add the rest as you need it:

| Extra | Adds | You need it for |
|-------|------|-----------------|
| `cbz` | Pillow | [Shrinking comics](../comics/) |
| `validate` | epubcheck | The epubcheck option. It needs Java 8 or newer |
| `all` | both | Everything |

The Standard Ebooks tools (`pipx install standardebooks`) are optional. Where they are missing, the toolkit uses its own code for the same steps.

## Stop it

Press Ctrl+C in the window that started it, or close that window. The files you added are deleted at that moment.
