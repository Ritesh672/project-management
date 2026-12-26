# UI review checklist

Used by the frontend agent before handing over, and by the reviewer and tester on the screenshots
in `.factory/screenshots/<sha>/`. Each item is a yes/no question.

## First glance
- [ ] Does the screen lead with what needs attention (overdue, blocked, due soon, at risk)?
- [ ] Is the attention strip (or the screen's one loud element) the only place that shouts?
- [ ] Can you tell what every colour means without a legend? Is any colour used just to decorate?

## System
- [ ] Only tokens: no new hex, px font sizes or ad-hoc shadows in the diff (`git diff | grep -E "#[0-9a-f]{3,6}|[0-9]+px"` outside tokens.css is reviewed line by line).
- [ ] Status colours used only for their meaning; priority shown as an icon.
- [ ] Type follows the scale; numbers in tables and charts are tabular; sentence case, no all-caps labels.
- [ ] Sections are shaped by content, not a grid of identical cards; panels have hairlines, not shadows.

## States
- [ ] Loading shows skeletons in the final layout (no jump when data arrives).
- [ ] Empty state says what to do first; error says what happened and offers a retry.
- [ ] Long titles wrap; big numbers fit; one item and many items both look right.
- [ ] Employee view hides admin actions and shows "your" numbers where scoped.

## Charts
- [ ] Right form for the job; one y-axis; fixed status order; counts labelled; legend if two or more series.
- [ ] Hover tooltip; clicking a mark opens its tasks; "Show as table" works.

## Access and phones
- [ ] Contrast check passes; focus visible on every control; keyboard reaches everything.
- [ ] At 390 px: nothing scrolls sideways, key columns visible, touch targets at least 40 px, dialogs scroll.
- [ ] Reduced motion: no movement that isn't a response to an action.

## Words
- [ ] Buttons say what happens; the same action keeps its name; no jargon or milestone names.
