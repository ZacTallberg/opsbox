# ADR 0017: The screen is read by its shape, not by counting lines from the foot

Date: 2026-12-17. Status: accepted. From the homelab this kit was extracted from (its ADR 0017; the numbers
between 0010 and 0017 there are about that box and were not brought over).

## Context
On the homelab a chat that was at work with seven helper agents showed on the page as stopped. The owner
pressed Continue, the keeper then typed "Continue from where you stopped." into the working chat by itself,
and messages sent to it were typed straight into the turn instead of being held.

What that box showed:
- The screen had everything the console looks for: the spinner at the left edge and "esc to interrupt" in
  the mode line under the input box. Under the mode line Claude Code 2.1.322 draws a list of the helpers at
  work: "● main", a row for each of the first five, "↓ 2 more".
- The reader looked for the input box's rule, and for the spinner, in the last 8 lines of the screen. The
  mode line, "● main", five rows and "↓ 2 more" are 8 lines; the rule was the ninth. With five helpers or
  fewer the list is a line shorter and the reader worked, which is why it had not been seen.
- What the chat was doing was read as "main", from the list. A message left in the input box would not have
  been sent again, because the box was more than 4 lines from the foot.

## Decision
- **The input box is found by its shape** (`_box`): the last two rules at the left edge with the prompt
  between them. Nothing the agent prints starts at the left edge. The status is the block straight under
  the box. The spinner is looked for in the four lines above it. Whatever is drawn after the next blank
  line, of any height, is not read as status.
- **The helpers' list is not the foot of the screen** (`_foot`): its rows are taken off before a reader that
  still works from the foot (a dialog, which has no input box) looks.
- **The keeper has a second witness.** A chat whose helper agents wrote to their own records in the last 45
  seconds is at work, whatever its screen was read as, and is not told to continue.
- **A screen with helpers listed is a fixture**, and `tools/check-console.sh` fails without one from the
  Claude Code version this kit pins.

## Consequences
- The reader still depends on how Claude Code draws its input box and mode line. Moving the pinned version
  means capturing both fixtures again (docs/RUNBOOK.md); the checks fail until that is done.
- A dialog with the helpers' list under it has not been seen on a real screen; its check is built from the
  real dialog and the real list.

## Rejected
- Looking at more lines from the foot: the next thing drawn there would be taller.
- Calling a chat "working" whenever its record was written lately: the page would say working for a while
  after every answer.
