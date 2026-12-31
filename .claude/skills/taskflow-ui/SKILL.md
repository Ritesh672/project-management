---
name: taskflow-ui
description: How to build or change any TaskFlow screen so it matches the design system — tokens, status colours, components, dashboards, accessibility and the screenshot review. Use for every task that touches frontend/.
---

# Build a TaskFlow screen

`docs/DESIGN.md` is the source of truth (direction, tokens, screens, components, charts). This skill
is the procedure. Read `DESIGN.md` once per task, then follow these steps in order.

## 1. Know the job of the screen
- Who uses it (admin or employee) and what they must see first. Every home screen leads with the
  attention strip: overdue, blocked, due this week.
- If the layout is new (not a restyle), sketch it first: an ASCII wireframe in your plan, or a
  screenshot of a rough build. Stop for the owner's sign-off before polishing.

## 2. Build with the system, not around it
- Colours, spacing, radius, type and shadows come only from `frontend/src/styles/tokens.css`.
  No raw hex, rgb or px font sizes in components or page CSS. A missing token is added to
  `tokens.css` and `DESIGN.md` together.
- Status colour means exactly one thing (DESIGN.md › Colour). Never use a status colour for
  decoration, a category or a person. Priority is an icon, not a colour.
- Reuse `frontend/src/components/ui/` (StatusPill, HealthBadge, PriorityIcon, PaceBar, StatTile,
  DataTable, Board, Avatar, Dialog, Tabs, EmptyState, Skeleton, charts). Add a component there
  only when a second screen will use it.
- Plain CSS in the component's stylesheet; selectors one class deep; no `!important`.
- Copy: sentence case, plain verbs, buttons say what happens, no internal jargon.

## 3. Cover every state
For each list, chart and form: loading (Skeleton matching the final layout), empty (what to do
first), error (what happened, how to retry), one item, many items (paging), very long text,
zero/negative numbers, and a person with no permission (employee view).

## 4. Charts
Follow DESIGN.md › Charts. Hand-built SVG in `components/ui/charts/`. Fixed status order (Done,
Review, In progress, Todo), counts labelled, legend for two or more series, tooltip on hover, every mark
links to its filtered tasks, "Show as table" toggle. Never two y-axes; never colour alone.

## 5. Check it yourself
(`scripts/check_contrast.py` and `e2e/shots.mjs` are built by task T09. If they don't exist yet,
you are on T09: build them first, then use them.)

1. `python scripts/check_contrast.py` (also part of `verify.py`): every token pairing in its list
   passes WCAG AA. A new text-on-colour pairing is added to that list.
2. Keyboard: Tab through the screen; focus always visible; dialogs keep focus inside; Escape closes.
3. Screenshots: `node e2e/shots.mjs` captures the main screens as admin and employee at
   1280 × 800 and 390 × 800 into `.factory/screenshots/<sha>/`. Open every changed screen and go
   through `review-checklist.md` in this folder. Fix, re-shoot, repeat.
4. A browser check in `e2e/specs/` for each new user-facing flow.
5. `python scripts/verify.py`.

## 6. Hand over
Report what changed, the screenshots to look at (paths), the checklist items you checked, and
anything you'd like the owner to decide (copy, layout choices).
