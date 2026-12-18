# Rebuilding an existing site

Someone has a site somewhere else (Wix, Squarespace, WordPress, a site a nephew made in 2014) and
wants it here: the same pages at the same addresses, as an app on their own box that they change by
asking for the change. This is how the agent does that, and how it proves nothing was lost.

It is for a site you own, or one whose owner asked you to rebuild it.

What the owner says in the console is one sentence: **"Rebuild https://example.com here so I can
maintain it."** What follows is the agent's work.

## 1. Take the old site down on paper

    opsbox-site-capture https://example.com          # ~/work/.captures/example.com/

A real browser opens every page it can find from the front page and the sitemap, at desktop and
phone size, and writes down what a visitor sees: each page's words, headings, pictures, links and
forms, a picture of the page at both sizes, and every file the pages use. Nothing on the old site is
changed. Read `REPORT.md` first, then look at the pictures of each page (`pages/<name>/desktop.png`,
`phone.png`): they are what you are rebuilding.

`REPORT.md` also names what needs a decision:

- **Forms.** Each one needs somewhere to send what people type.
- **Other people's services** the old site leans on: a booking calendar, a shop, a map, a mailing
  list. The rebuild keeps each one (the same embed or link), replaces it, or drops it, on purpose.
  A shop or a booking system is not rebuilt by copying its pages: keep the service and link to it,
  or build the real thing as its own piece of work with the owner.
- **Typefaces.** One the old host licensed is not the owner's to carry over. Use it only if its
  licence allows; otherwise choose an open one that looks alike and say so.

Build with sensible answers (below) rather than stopping to ask, and say what you chose.

## 2. Build it as a site someone can maintain

    opsbox-app-new <slug> "The site of ..."

The rule that makes it maintainable: **anything the owner might ask to change is written once.**

- **Real pages, not a saved copy.** One base template holds the header, the menu and the footer;
  each page is its own template; one stylesheet (`app/static/app/site.css`, already there) holds the
  site's colours and type as variables at the top: set them to the old site's, and link it from
  `base.html` in place of `app.css`, `app.js` and the fonts, which are the look of a new app, not theirs. Never paste the old host's markup from `page.html`: a site builder's output is thousands
  of generated boxes nobody can edit. Read it for what is on the page; write the page yourself.
- **Facts in one place.** The name, phone, address, opening hours and social links live in one file
  the templates read, so "we close at five on Saturdays now" is one edit.
- **The same addresses.** Every old path answers at the same path, spelled the same way (if the old
  site served `/about`, do not send visitors on to `/about/`: the comparison's report notes each one
  that does), and an old address that sent visitors on still does. Links and bookmarks to the old
  site keep working after the move.
- **Its own files.** Every picture, font and document is served by the app, copied from the
  capture's `assets/`. Nothing may be fetched from the old site: it will be switched off.
- **Forms work, and reach the owner.** The template has this ready: `{% include
  "app/parts/message_form.html" %}` keeps what is sent, lists it for the owner at `/inbox/`, catches
  robots with a hidden field, limits sends, and tells the owner's phone through the console. A form
  with other fields follows the same pattern (`app/views.py`, `message`; `app/owner.py`,
  `tell_owner`). Email is not set up unless you set it up: say so.
- **Phones first.** Many old sites are poor on a phone. Match the old site where it was good; where
  the old phone page was broken, make it right and say what you changed.
- **Titles and descriptions** of each page are carried over: they are what search results show.
- **Not found by search engines yet.** `sudo dokku config:set <slug> NOINDEX=1` until the domain
  moves, so the copy does not compete with the real site.
- Keep the template's contract with `ship`: the build stamp on the front page and `/health/`.

## 3. Prove nothing was lost

    ship <slug>                      # from inside your own copy of the app (chatwork <slug>)
    opsbox-site-compare ~/work/.captures/example.com https://<slug>.<your domain>

Every captured page is opened at the same path on the new site and held against the old one. A page
fails while words that were on the old page are missing, a picture or file does not load, anything
is still fetched from the old site, a link leads nowhere, a form is gone, or the address does not
answer. **The rebuild is not done until this exits 0.** Fix and run it again.

What was dropped on purpose goes in `site/left-out.txt` in the app's repository, one thing a line
with the reason as a `#` comment above it (the words of a line of text, `form /path`, or
`page /path`), and is passed with `--left-out`. A cookie banner or the old host's own "made with"
line belong there. Something the owner would miss does not.

The tool checks what is on the pages, not how they look. Open `compare/report.html`, or the two
pictures of each page, and look: old on the left, new on the right, at both sizes.

## 4. Hand it over

Copy `compare/report.html` to the outbox (it opens in the owner's browser as a page) and tell them
in the chat, in plain words: what was rebuilt and where it is live, what was left out and why, what
you chose for each form and service, and what only they can do (below). Suggest one small change
for them to ask for, so they see how maintaining it works: that is the point of the rebuild.

From then on every change is a sentence in the console. Make it, ship it, look at the live page,
and run the comparison again when a change could have cost a page. If a change turns out wrong, the
owner can put the site back themselves: the console's menu, **Your box**, the app's **Versions**.

## 5. Moving the domain

The old site keeps serving visitors until the owner says to switch. Switching changes DNS, which is
theirs to decide, each time.

- **Before:** the comparison passes, the owner has looked at the new site on a phone, and forms
  reach them.
- **The switch,** for a domain on the same Cloudflare account: [CLOUDFLARE.md](CLOUDFLARE.md) "A
  second domain" sends the name down the tunnel, then `sudo dokku domains:add <slug> www.example.com`,
  set `APP_HOST`, and take `NOINDEX` off. Mail records are not touched.
- **After:** run the comparison against the real address. Keep the old host's plan for a few weeks;
  going back is pointing the name at it again.

## Where the site is served from

From this box, through the tunnel: nothing to pay, and the site is up while the box is. The site
this kit grew out of goes one step further and serves visitors from the owner's own Cloudflare
account (a static copy uploaded after every change, forms kept in Cloudflare's database), so the
site stays up when the box is off. That is not in the kit yet.
