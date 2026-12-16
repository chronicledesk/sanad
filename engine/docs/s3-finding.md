# Why slide 3 (s3) is refused, and what is NOT the cause

The Arabic brief refuses at assemble with two blockers on slide 3:
- TEXT_OVERFLOW: 1.47in of text in a 1.22in box
- TEXT_COLLISION: the long sentence runs into its [2] citation marker

## Ruled out by experiment, not by reading
Each of these was changed, the deck re-assembled, and the gate answered with the same two
numbers (1.47in in a 1.22in box), so none of them owns that 1.22in frame:
1. `numlist` (render_engine). It does run for s3: five label-only rows, picks 21pt, computes a
   one-line row of 0.365in, so its boxes come out 0.87in. Auto-fitting it changed nothing.
2. The measurement font. Renderer and gate both measure with NotoSansArabic-Regular.ttf, so
   Arabic is not being measured with a Latin metric.
3. `stack` (deck_v2). Rows were equal slices of the span; sizing them from measured text changed
   nothing either.

## What that leaves
The 1.22in frame belongs to an element none of the three above draws. The next step is not another
guess: instrument the gate itself. In preflight, print the shape name, its top/height/width and the
shape index for each blocker, then run assemble once. That names the frame in one call.

## Rules for the fix
Do not clip the sentence, do not lower a check, do not use --force. The gate is right: the text
does not fit the frame it was given.

## Follow-up, 2026-12-14 14:28 (grid_body fixed, marker clearance still open)
`grid_body` now measures its label at the frame's inner width, and the deck builds. What is still
wrong, visible on the rendered page: in the 2x2 grid the cell's citation marker (the item's `note`,
drawn as its own small text box below the label) is overlapped by the label's last line. Reserving
an extra line of height for the label did not move the marker, so the marker's y does not follow
the label's measured height the way it looks like it should. Next step: print the label's
`lh` and the note box's y for that slide, then place the note from the label's measured bottom.
