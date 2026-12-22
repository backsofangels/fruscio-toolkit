---
name: Fruscio Toolkit
description: Local web page that fixes EPUBs and shrinks CBZs, reporting each book as a bookbinder's repair card.
colors:
  desk: "#e2d7bb"
  card: "#efe6d2"
  card-raised: "#f6efdf"
  ink: "#1f3a5f"
  ink-pressed: "#16294a"
  ink-soft: "#3f4c60"
  ink-disabled: "#6c7a8f"
  graphite: "#4a463d"
  pencil: "#6b665a"
  stamp: "#a3322a"
  rule: "rgba(31, 58, 95, 0.22)"
  edge: "rgba(31, 58, 95, 0.62)"
typography:
  brand:
    fontFamily: "Zilla Slab, Georgia, serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "0.01em"
  headline:
    fontFamily: "Zilla Slab, Georgia, serif"
    fontSize: "1.5rem"
    fontWeight: 700
    lineHeight: 1.25
  stamp:
    fontFamily: "Zilla Slab, Georgia, serif"
    fontSize: "1.0625rem"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.14em"
  body:
    fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 600
    lineHeight: 1.5
  help:
    fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.4
  column-head:
    fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 700
    letterSpacing: "0.06em"
  typed:
    fontFamily: "ui-monospace, Cascadia Mono, Consolas, Courier New, monospace"
    fontSize: "0.9375rem"
    fontWeight: 400
rounded:
  sm: "3px"
  md: "4px"
  full: "50%"
spacing:
  xs: "0.25rem"
  sm: "0.5rem"
  md: "0.75rem"
  lg: "1rem"
  xl: "1.25rem"
  2xl: "1.5rem"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.card}"
    rounded: "{rounded.sm}"
    padding: "0.625rem 1.125rem"
    typography: "{typography.label}"
  button-primary-hover:
    backgroundColor: "{colors.ink-pressed}"
  button-primary-disabled:
    backgroundColor: "{colors.ink-disabled}"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0.625rem 1.125rem"
  button-quiet-hover:
    backgroundColor: "{colors.card-raised}"
  field-select:
    backgroundColor: "{colors.card-raised}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0.5rem 0.625rem"
  repair-card:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.md}"
    padding: "1.25rem"
  intake-panel:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.md}"
    padding: "1.25rem"
  job-selected:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.card}"
    rounded: "{rounded.md}"
    padding: "0.625rem 0.75rem"
  stamp:
    textColor: "{colors.stamp}"
    rounded: "{rounded.sm}"
    padding: "0.4rem 0.7rem"
    typography: "{typography.stamp}"
---

# Design System: Fruscio Toolkit

## Overview

**Creative North Star: "The Repair Card"**

The page is a bookbinder's workbench. A desk-coloured ground holds a left shelf of jobs, an intake card for books and options, and a column of repair cards, one per book, filed the way a binder logs a job: condition before, condition after, the steps taken, and a stamp that closes it. The system borrows from paper forms (manila stock, blue ink, typed figures, hairline rules, a red rubber stamp) and applies them to an Operate-mode utility where the result must be legible and true.

It is quiet and dense in the way a ledger is. Surfaces are flat paper separated by hairlines; one ink blue does all the structural and live-state work; stamp red is held back for the stamp itself and for values that changed for the worse or need a warning. Controls stay standard web components, only re-inked.

**Key Characteristics:**
- Manila card on a darker desk; no gradients, no shadows, no raster assets.
- One accent (ink blue) owns selected, running, focus and primary action.
- Slab serif for the brand, section headings and the stamp only; system sans for interface; monospace for file names, times and figures.
- Tabular figures everywhere; before/after read as a typed table.
- During a run, every step but the current one dims to pencil grey.

## Colors

A warm paper palette with one blue ink and one red stamp. Everything is tinted toward the paper; there is no pure white or black.

### Primary
- **Ink Blue** (#1f3a5f): body text, rules under heads, selected job, primary button, focus ring, running step, improved values, links. The only interactive colour.
- **Pressed Ink** (#16294a): primary button hover.

### Secondary
- **Stamp Red** (#a3322a): the stamp, field errors, warning help text, run notes, failures, and values that got worse. Never decoration, never a button.

### Neutral
- **Desk** (#e2d7bb): page ground and scrollbar track.
- **Manila Card** (#efe6d2): shelf, intake panel, repair cards.
- **Card Raised** (#f6efdf): select and number fields, drag-over state, quiet button hover.
- **Graphite** (#4a463d): secondary text, hints, help, counts, column heads.
- **Pencil** (#6b665a): inactive and completed steps, the ghost placeholder card.
- **Soft Ink** (#3f4c60): scrollbar thumb.
- **Disabled Slate** (#6c7a8f): disabled primary button.
- **Hairline** (rgba(31,58,95,0.22)) for dividing rules and **Edge** (rgba(31,58,95,0.62)) for field borders, card outlines and the dashed empty slot.

### Named Rules
**The One Ink Rule.** Ink blue is the only accent for live state: selected, running, focused, primary. A second accent for state is a defect.

**The Stamp Reserve Rule.** Stamp red appears only on the stamp, errors, warnings, and values that changed for the worse. It is never used for emphasis or brand.

## Typography

**Display Font:** Zilla Slab 600/700 (with Georgia, serif), self-hosted woff2, latin and latin-ext subsets
**Body Font:** system-ui stack (system-ui, -apple-system, Segoe UI, Roboto, sans-serif)
**Label/Mono Font:** ui-monospace (Cascadia Mono, Consolas, Courier New)

**Character:** A slab serif that reads like letterpress on a file card, over a neutral system sans so the interface disappears, with a typewriter face for anything that is data.

### Hierarchy
- **Brand** (700, 1.75rem, 1.15): "Fruscio Toolkit" on the shelf.
- **Headline** (700, 1.5rem, 1.25): section headings "Books" and "Repair cards".
- **Stamp** (700, 1.0625rem, 1, 0.14em, uppercase): the result stamp only.
- **Body** (400, 1rem, 1.5): page default, tabular figures on.
- **Label** (600, 0.9375rem): buttons, field labels, job names, links.
- **Help** (400, 0.8125rem, 1.4): option help, counts, notes, legend.
- **Column head** (700, 0.75rem, 0.06em, uppercase): table headers inside the condition table.
- **Typed** (0.8125 to 0.9375rem monospace): file names, repair name, durations, sizes, condition values, number field.

### Named Rules
**The Typed Data Rule.** Names, times and measured values use the typed face; prose and controls use sans; only brand, headings and the stamp use the slab.

## Layout

Two-level grid. The page is a 14rem sticky job shelf plus a fluid work area. The work area is two columns: an intake column (minmax 19rem to 23rem) and a card column, 1.5rem gap, padding 1.5rem 2rem 3rem, aligned to start. Rhythm runs on a quarter-rem scale (0.25, 0.5, 0.75, 1, 1.25, 1.5rem). Fieldsets stack with 1rem gaps; cards stack with 1rem margins.

Responsive: at 62rem and below the shelf becomes a horizontal strip across the top (jobs flow in a row, the shelf note is hidden) and the work area collapses to one column with 1rem padding. At 34rem and below the jobs stack as full-width rows. On coarse pointers, tap targets grow (remove links 0.75rem padding, check rows min-height 2.75rem, check boxes 1.5rem, jobs 0.875rem vertical padding).

## Elevation & Depth

Flat. Depth is conveyed by paper tone (desk, card, raised card) and by hairline and edge borders, never by shadow. The one tilt in the system is the stamp, rotated -4 degrees as if struck by hand.

### Named Rules
**The Flat Paper Rule.** No box-shadow anywhere. Separation comes from tone steps and 1px rules; emphasis comes from a 2px ink rule (under the drop field and under each card head).

## Shapes

Small, practical corners: 4px on panels, cards and job rows; 3px on buttons, fields, the stamp and the empty slot; full circle for step marks. Borders carry the form: 1px hairline between sections, 1px edge on cards and fields, 2px ink under heads, a 2px dashed edge for the empty slot, a 3px double stamp-red border for the stamp.

## Components

### Buttons
- **Shape:** 3px radius, 1px ink border, 600 weight 0.9375rem.
- **Primary:** ink fill, card-coloured text, padding 0.625rem 1.125rem. Hover darkens to pressed ink. Disabled goes slate (#6c7a8f) with not-allowed cursor.
- **Quiet:** transparent with ink text and border; hover fills card raised. Used for Pick files, Stop, Download all.
- **Download link (primary result):** an anchor styled like a small primary button (0.875rem, 0.5rem 0.875rem padding); secondary links are underlined ink text.

### Job shelf
- **Style:** radio rows with a name and a monospace hint; transparent border at rest, hairline border on hover.
- **Selected:** full ink fill with card text. **Focus:** 3px ink outline, 2px offset, drawn on the row.

### Fields
- **Style:** card-raised fill, 1px edge border, 3px radius, ink text; select max 18rem, number field 6rem monospace.
- **File field:** a drop row with only a 2px ink bottom border; dragging over fills card raised. Files list as hairline-ruled rows with monospace name, size, upload progress, and an underlined Remove.
- **Checks:** ink accent-colour boxes with label and help in a two-column grid; sub-option indented 1.6rem; disabled at 45% opacity. Warning help renders in stamp red at weight 500.

### Repair card
- **Character:** the signature component. Manila card, 1px edge border, 4px radius, 1.25rem padding.
- **Head:** monospace file name left, duration right, 2px ink rule below.
- **Condition table:** Condition / Before / After, uppercase small column heads, typed values; After is bold ink when better and bold stamp red when worse.
- **Steps:** a list with a round mark, label and time. Finished steps are pencil grey with a filled mark; the running step is bold ink on a 10% ink wash with a pulsing filled mark; waiting steps are pencil with a hollow mark. Notes sit beneath in graphite.
- **Foot:** hairline above, links on the left, stamp on the right.
- **Ghost state:** the empty card keeps the same structure in pencil with ruled placeholder lines and a dashed "No book yet" slot.

### Stamp
A 3px double stamp-red border, slab uppercase text with wide tracking, rotated -4 degrees, 92% opacity. It lands with a 0.45s scale-down (1.7 to 1) on the expo-out curve cubic-bezier(0.16, 1, 0.3, 1). Words: Done, Done with warnings, Stopped, Failed. Disabled under reduced motion, as is the running-step pulse (1.2s, opacity to 0.3).

## Do's and Don'ts

### Do:
- **Do** keep ink blue (#1f3a5f) as the only live-state accent: selected, running, focus, primary action.
- **Do** put file names, durations and measured values in the typed face with tabular figures.
- **Do** separate surfaces with paper tone steps and 1px hairlines; use the 2px ink rule for the one thing that heads a block.
- **Do** keep the focus ring: 3px ink outline, 2px offset.
- **Do** honour reduced motion for the stamp and step pulse, and enlarge tap targets on coarse pointers.
- **Do** dim finished and waiting steps so the current step is the only strong one during a run.

### Don't:
- **Don't** use stamp red (#a3322a) for emphasis, buttons or brand; it marks the stamp, errors, warnings and worsened values only.
- **Don't** add shadows, gradients or blur; the surface is flat paper.
- **Don't** use the slab serif for body, controls or data.
- **Don't** introduce a second accent colour for state, or pure white and black.
- **Don't** replace standard web controls with custom widgets; re-ink them.
- **Don't** reproduce the converter-site default of a drop zone, spinner and lone download button.

<!-- Not canonized: the shipped graphite is #4a463d where the direction contract named #3d3a33 (build wins, recorded above). Step and ghost text use #6b665a, a build-only grey outside the contract. -->
