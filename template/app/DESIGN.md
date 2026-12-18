# How __APP__ should look and feel

The bar is an app its person is delighted to open and proud to show someone: beautiful at first sight,
alive under the thumb, and complete enough that the obvious next wish is already there. Working is
where it starts, not where it ends.

## 1. Give it an identity (two minutes, before any page)
- **Palette:** `{% block palette %}` in `app/templates/app/base.html`: `ember` (warm coral), `sea`
  (blue), `forest` (green), `plum` (violet and pink), `sun` (amber), `ink` (black and white). Choose by
  the subject: a garden is `forest`, money is `sea` or `ink`, a party is `plum` or `ember`. Set
  `APP_COLOR` in `project_site/settings.py` to the palette's `--accent` (`app/static/app/app.css`), so
  the home-screen icon and the phone's top bar match. A palette of its own is welcome too: override
  the variables in a `{% block head %}<style>` block.
- **Type:** `{% block type %}`: `warm` (Fraunces headings, a serif with character: personal, homely,
  bookish), `bold` (Bricolage Grotesque: playful, energetic, sporty), `clean` (Inter: tools, numbers,
  business). The faces are in the app itself (`static/app/fonts/`), so nothing is fetched from elsewhere.
- **Title:** `APP_TITLE` in settings is what people read at the top of every page and under the icon.
  Use their words ("Our Birthdays", not "birthday-tracker").

## 2. Build from the parts (`app/static/app/app.css`)
| Part | Markup |
|---|---|
| Big first screen | `<header class="hero"><div class="kicker">…</div><h1>… <em>…</em></h1><p>…</p></header>` (`.big` for one huge number) |
| Numbers that matter | `<div class="stats"><div class="stat"><b data-count>12</b><span>this week</span></div></div>` |
| A list | `<ul class="list" data-stagger><li class="item" id="item-{{ x.id }}"><div class="grow"><div class="title">…</div><div class="meta">…</div></div></li></ul>`; `a.item` to open one, `.done` for crossed out |
| Mark done in one tap | `<form method="post">{% csrf_token %}<button class="tick" aria-pressed="{{ x.done|yesno:'true,false' }}"></button></form>` |
| Section heading | `<div class="section"><h2>Today</h2><a href="…">All</a></div>` |
| Filters | `<div class="chips"><a class="chip" aria-current="page">All</a>…</div>`; `.badge` for a count |
| Progress | `<div class="bar" style="--v:60%"><i></i></div>` |
| Card | `.card`, `.card.tint`, `a.card.tap` |
| Nothing yet | `<div class="empty"><span class="art">🌱</span><b>No plants yet</b>Add the first one above.</div>` |
| Buttons | `button` / `.btn`, with `.soft`, `.ghost`, `.danger`, `.small`, `.wide`, `.icon` |
| Add without leaving the page | `<button data-open="add">` and `<dialog class="sheet" id="add">` (a `data-close` button closes it) |
| Always-there main action | `<div class="dock"><button class="wide">…</button></div>` at the end of `main` |
| Search a list as you type | `<input data-filter="#list" placeholder="Search">`, plus `<p data-filter-none hidden>` beside the list |
| "5 minutes ago" | `<time datetime="{{ x.at.isoformat }}" data-ago>{{ x.at }}</time>` |
| Share or copy | `<button data-share>` (the phone's own share sheet), `<button data-copy="text">` |
| Layout | `.page.wide` (`{% block page_class %} wide{% endblock %}`), `.grid` (cards that wrap), `.row`, `.stack`, `.split` (two columns on a computer) |

After a POST, `messages.success(request, "Added Lily's birthday")` and redirect to the page with
`#item-<id>`: the message slides in and out by itself, and the new row glows.

## 3. Make it move (already on; keep it purposeful)
Pages cross-fade into each other (view transitions). `.rise` and `data-stagger` bring things in one
after another, and numbers with `data-count` count up. A button spins while its form is sent and cannot
be sent twice. A tick springs, and buttons press. People who ask their phone for less motion get
none. Add motion where it explains something (a row arriving, a total changing); never make anyone wait for one.

## 4. Make it complete: their next wish is already there
Build what was asked, then what they would reach for within a week of using it, without asking:
- **Change and remove** everything they can add. Undo, or ask before deleting, for anything they typed.
- **When the list grows:** search, sort, filters, and counts ("3 due this week").
- **The answer at a glance:** the top of the first page says the one thing they came to know
  ("Lily's birthday is in 4 days"), in a hero or stats, before any list.
- **Time in their words:** "tomorrow", "in 3 weeks", "last Tuesday", in the box's time zone (`TIME_ZONE`).
- **Empty states that teach:** the first screen of a new app shows what to do, not a blank list.
- **Their phone:** big tap targets, the main action under the thumb, the right keyboard
  (`inputmode`, `type=date`), and an app they can add to the home screen (the manifest and icon are
  there already).
- **Sample entries** only when asked; never leave made-up data in their app.
Say in the answer what you added beyond the sentence, so they know it is there.

## 5. Look before you answer
`opsbox-try` with `box.phone()`, `box.desktop()` and `box.phone(dark=True)` where the script offers it
(`opsbox-try -h`): take a picture of every page in its empty, one-entry and many-entry states, open the
pictures, and judge them against this list. Fix what fails, ship, and look again.
- Would someone screenshot this to show a friend? Does the first screen have one clear focal point?
- Nothing scrolls sideways, no text is cramped against an edge, and nothing overlaps at 390 px wide.
- Dark mode is legible, and every state has words (empty, saving, saved, error).
- Every button does something, and every form has been sent once with real-looking entries.

## 6. Fast
Choose and build; do not ask. Write the models, views and pages in one pass, run the tests in the
image once, ship, then do the look-and-fix loop above. Most apps should be live within ten minutes and
polished within fifteen.
