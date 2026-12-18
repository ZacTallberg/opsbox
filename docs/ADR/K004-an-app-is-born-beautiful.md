# K004: An app is born beautiful, and is held to more than working

Date: 2026-12-18. Status: accepted.

## Context
The owner, 2026-12-18: "I want us to be certain that these apps are being shipped as fast as possible,
as high quality as possible, and visually beautiful, dynamic, animated, stylish, amazing and fully
functional and feature rich as possible".

The six apps made from one sentence on a fresh machine (K003) all worked, and every one of them looked
the same: system fonts, white boxes, a green or brown button, nothing that moved. That was what the kit
asked for. The template's page was nineteen lines of CSS, and the brief said "keep pages short and plain".
An agent builds to the bar it is given and from the parts it is handed.

## Decision
- **The template carries a look** (`template/app/app/static/app/app.css`, `app.js`):
  - six palettes and three type pairings, chosen with one word each on `<html>`, with Fraunces, Bricolage
    Grotesque and Inter carried in the app under their OFL licences (49 to 98 KB each, Latin, nothing
    fetched from another site);
  - parts: a big first screen, number tiles that count up, lists, one-tap ticks, chips, progress, empty
    states, sheets, toasts from Django's messages, and a dock for the main action;
  - motion: page-to-page transitions, things arriving one after another, a button that spins while its
    form is sent and cannot be sent twice. Phones set to reduce motion get none.
  - a home-screen icon and manifest named by `APP_TITLE` and `APP_COLOR`.
  Every page works without the script.
- **`DESIGN.md` in every app** is the bar:
  - identity first (palette, type, a title in their words);
  - build past the sentence to what they would reach for within a week, and say what was added;
  - look at pictures on a phone, a computer and in dark mode against a short list before answering;
  - live in about ten minutes, polished in fifteen.
  The console's brief and the app's `CLAUDE.md` point at it.
- `opsbox-app-new` fills in `__APP_TITLE__` from the name ("family-recipes" becomes "Family Recipes").

## Proof
- `tools/test_template.sh` checks that a new app serves its stylesheet, a typeface the stylesheet
  names, the icon, the manifest and its title. The template's own tests check the manifest and icon.
- The same sentence that made the plain habit tracker was given to a real chat on the pilot box (ops
  ADR 0038), using the new template and brief, on Opus (every sign-in was out of Fable that hour):
  "Make me a habit tracker I can use on my phone. I want to tick off my habits each day and see my
  streaks. It is just for me." Live in 13 min 39 s, in 36 steps, with nothing asked back. Before: one
  list with ticks and a notes box, in system fonts, white and green. After: it chose `forest` and
  `bold` and its own title, "My Habits".
  - The first screen leads with today's answer ("2 of 3 done", a ring that fills up, a celebration
    when all are done), then number tiles, then each habit with an emoji and a week of dots.
  - Each habit has its own page with its current and best streak and a month calendar.
  - Unasked: weekly goals ("3 times a week"), fixing a missed day, pausing, reordering, renaming,
    and deleting with a question first.
  - It looked at itself on a phone, a computer, in dark mode and as a stranger, removed its test
    entries, and said what it added beyond the sentence.

## Costs
- The template is about 330 KB larger (fonts). A page loads only the faces its pairing uses, once, and
  caches them.
- A richer bar takes the agent longer than "works". The fifteen-minute aim says how much longer is welcome.
- Six palettes still look related. An app that wants to be its own thing overrides the variables.
