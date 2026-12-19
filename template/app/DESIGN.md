# How __APP__ should look and feel

The bar is the best app in its category on a phone's app store, made for one family or one business.
Its person should open it and say "oh, that's lovely" before they have done anything, then find that it
already does the thing they were about to ask for. Working is where this starts. A tidy form above a
tidy list is a failure here, however well it works.

## 1. Find the signature screen first (before any code)
Ask: **what is the one thing this person opens the app to know or feel?** Make the first screen that
thing, big, drawn in the subject's own shape. Write it down in a sentence before building.

| The app | Not this | This |
|---|---|---|
| Birthdays | a form, then a list of dates | "Lily turns 9 in **4** days", her avatar huge, a ring of the year with everyone's day on it, the next three as cards you swipe, confetti on the day |
| Habits | a list with checkboxes | today's ring closing as you tick, a heat-map of the year, the longest streak as a trophy, a celebration when the day is done |
| Expenses | a table of rows | "£412 left this month" with a bar that drains, this month against last as bars, the biggest spend as a card |
| Recipes | a list of titles | photos first, big; cooking mode with huge type and one step at a time; "what can I make with…" |
| Plants / chores | a list of names | "3 need you today" with their faces, everything else calm and green; a timeline of the week |
| A sign-up sheet | a form | who is coming as a wall of avatars, what is still missing, a countdown to the day |

The form to add something is **never the first thing on the screen**. Put it in a sheet behind one
clear button (`data-open`), or below the answer.

## 2. Give it an identity
- **Palette** (`{% block palette %}` in `base.html`): `ember`, `sea`, `forest`, `plum`, `sun`, `ink`, or your own.
  Override `--accent`, `--accent-2`, `--hero-1`, `--hero-2` in `{% block head %}<style>` when the
  subject has colours of its own: autumn for birthdays in October, a kitchen's tomato red. Set
  `APP_COLOR` in settings to the accent.
- **Type** (`{% block type %}`): `warm` (Fraunces: personal, homely), `bold` (Bricolage: playful,
  energetic), `clean` (Inter: tools and numbers).
- **An emblem:** one emoji or a small inline SVG that is the app's face, used in the hero (`.emblem`),
  the empty state and the icon. Use one consistent set of emoji or drawings, never a mixture.
- **A voice:** copy written for this person about this subject ("Nobody's birthday for 3 weeks.
  Enjoy the quiet."), not system words ("No records found").
- **Title** (`APP_TITLE`): their words, "Our Birthdays", not "birthday-tracker".

## 3. Show the data, don't list it
Template parts (`app/static/app/app.css`; `{% load look %}` gives `|hue` and `|initials`):

| Part | Markup |
|---|---|
| Hero | `<header class="hero art-dots"><span class="emblem">🎂</span><div class="kicker">…</div><h1>… <em>…</em></h1><p>…</p></header>` |
| The one number | `<div class="countdown"><b>4</b><span>days until<br>Lily turns 9</span></div>` |
| A ring that fills | `<div class="ring-wrap"><svg class="ring" viewBox="0 0 120 120" style="--v:67"><circle class="track" cx="60" cy="60" r="52"/><circle class="fill" cx="60" cy="60" r="52" pathLength="100"/></svg><b>67%</b></div>` |
| People | `<span class="avatar lg" style="--h:{{ p.name\|hue }}">{{ p.name\|initials }}</span>`; `.avatars` overlaps them; `<img>` inside for a photo |
| Numbers | `<div class="stats"><div class="stat"><b data-count>12</b><span>this week</span></div></div>` |
| Days of a year | `<div class="heat"><i data-l="0-4" class="today"></i>…</div>` (7 rows, a column a week) |
| Amounts over time | `<div class="bars"><i style="--v:40%;--i:0" data-label="Jan"></i>…</div>` |
| Things in time | `<ol class="timeline"><li class="now"><time>Today</time>…</li></ol>` |
| Cards to swipe | `<div class="rail"><div class="card feature">…</div>…</div>` |
| A picture card | `<div class="card photo" style="background-image:url(…)">…</div>` |
| A list | `<ul class="list" data-stagger><li class="item" id="item-{{ x.id }}">…</li></ul>`; `.tick` marks done in one tap |
| Several sections | `<nav class="tabbar">` with 3 or 4 `<a>`, an emoji and a word each |
| Empty | the call to begin, then the same screen faded with example content: `<div class="preview" data-label="Example">…</div>` |
| Also there | `.chips`, `.badge`, `.bar`, `.card.tint`, `.dock`, `dialog.sheet`, toasts from `messages`, `data-filter` search, `time[data-ago]`, `data-share`, `data-copy` |

Use 2 or 3 of these on the first screen, chosen for the subject. Don't use them all. A picture the
person adds (a face, a dish, a plant) does more than any decoration: when the subject has faces or
things, let them add a photo (`ImageField`, saved under `/app/data/media`, shrunk with Pillow).

## 4. Delight: one moment, tied to the subject
Confetti when it is someone's birthday or the last habit of the day is ticked (`appConfetti()`, or
`data-confetti` on the page that should burst). A ring that closes, a number that counts up, a card
that flips to the next person. Choose one or two moments; never more motion than meaning. Reduced
motion is respected for you.

## 5. Complete: their next wish is already there
- Change and remove everything; ask before deleting anything they typed.
- Search, sort and filters once a list can grow past a screen. Counts that answer questions
  ("3 this month").
- Time in their words ("tomorrow", "in 3 weeks", "turns 70"), in the box's `TIME_ZONE`.
- The obvious companion features, such as: for birthdays, ages, gift ideas per person, a reminder the
  week before (`tell_owner`), and "add to my calendar" (an `.ics`); for habits, weekly goals, a missed
  day fixed, and the year as a heat-map.
- The phone: big targets, the main action under the thumb, the right keyboard, and an app they can
  add to the home screen (manifest and icon are there).
Three companion features at most in the first version, the ones they would miss first; a fourth
tab or a second settings page is a second version. Say in your answer what you added beyond the
sentence, and offer the next two or three in a line each: they are one message away.

## 6. Look, score, and go again
Put realistic entries in with a command, not by tapping: `app/management/commands/demo.py`, where
`demo` adds eight entries a real person would have (names, dates, a history of ticks, photos drawn
in CSS) and `demo --clear` takes away exactly those. Run it in the live app, it takes a second:
`sudo dokku enter __APP__ web python manage.py demo`. A trial that posts a form a hundred times
takes minutes and shows nothing more.

Then **one** `opsbox-try` script, which checks little and pictures much: that each page answers
and a tap changes what it should. A picture shows more than an assertion, and an assertion about a
label or a selector is the trial testing itself: when one is wrong, fix every one like it at once,
not one run at a time. The script does it all in one run: the first screen empty (before
`demo`), with entries (after), one add, change and delete by tapping, a stranger, and pictures with
`box.phone()`, `box.desktop()` and `box.phone(dark=True)`. Open every picture and score it out of
10 on each line. Write the scores in your notes, not your answer.
1. **First impression:** would they screenshot it to show someone?
2. **The answer:** is the thing they came for the biggest thing on the first screen?
3. **Identity:** could you tell what this app is with the words blurred?
4. **Craft:** alignment, spacing, nothing cramped or overlapping at 390 px, dark mode as good as light.
5. **Life:** does tapping feel answered, and is there one moment of delight?
Fix everything under 8 in one go, ship once, run the same script once more. Go again until every
line is 8 or more: the answer waits for the app to be right, never the other way round. Each
round fixes everything it found, so rounds are few because each is thorough, not because they stop.
Finish with `demo --clear`, unless they asked for examples.

## 7. Fast, by wasting nothing
The person is waiting, so waste none of their time, and never buy speed with quality: everything
above is done in full every time. Speed comes only from the waste below.
- **Choose, don't ask.** Signature screen in a sentence, then models, views, pages and the `demo`
  command in one pass. Read only what you need: this file, `CLAUDE.md`, `app/static/app/app.css`.
- **Deploy once to go live.** `opsbox-app-deploy` sets the sign-in from the console, `NOINDEX` and
  room for phone photos before the app first runs. Settings changed afterwards each restart the
  app (half a minute each), so decide them before it, and put `cron` in `app.json` before it too.
- **Test once** in the image before the first ship, and again only when the logic changed.
- **Write the trial with the app,** in the same pass, before the first ship: then the first ship
  is followed by the first trial at once.
- **The trial's own mistakes are not rounds.** Four apps (2026-12-19) were live at seven or eight
  minutes and answered at thirteen to sixteen; most of the second half was re-running the whole
  trial after fixing one of its own selectors. A wait in a trial gives up in 10 s. When a line of
  the trial is wrong, fix every line like it, and run only the part that failed. Gather every fix
  a round found into one ship rather than shipping each; `ship` says so from a new app's third ship.
