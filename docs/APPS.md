# Shipping apps

## The contract

`ship` puts any repository live that keeps three promises:

1. **A `Dockerfile` at the top** that builds from a clean export of a commit (no files that exist only
   in someone's working folder).
2. **It listens on `$PORT`** (5000 unless you provision with `--port`), plain HTTP, and believes
   `X-Forwarded-Proto: https`.
3. **Its front page says which build it is:** somewhere in the HTML of `/`, the text
   `build-<short commit id>`. `ship` writes the id to `app/build_sha.txt` in the export before building
   (or to the file you name with `--stamp-file`); the app reads that file and prints it. The template
   does this with `<meta name="build" content="build-…">`.

The third promise is what makes "done" mean something. A ship passes only when the live page serves the
commit that was just built: a build that failed to start, a deploy dokku swallowed, a stale container or
a cache in front all fail the same check, and the previous image is put back.

An app that cannot show a stamp (someone else's image, an API with no HTML) ships with `--no-stamp`: then
the page only has to answer. You lose the proof; say so when you report.

Everything else is the app's own business: language, framework, database.

## A new app

    opsbox-app-new notes "Shared notes for the house"     # ~/work/notes + /srv/git/notes.git, first commit pushed
    cd ~/work/notes && opsbox-app-deploy                  # creates the dokku app, then ships

`opsbox-app-deploy` provisions only what is missing: the dokku app, the host name `notes.<domain>`, the
port map, storage mounted at `/app/data`, a `SECRET_KEY`, `APP_HOST`. `--postgres` and `--redis` create
and link a database (`DATABASE_URL`, `REDIS_URL`). Then it runs `ship`. After the first time,
`ship notes` alone is the whole deploy.

The template (`template/app/`) is a small Django app: the build stamp, `/health/`, SQLite on the
persistent mount, migrations on start, static files served by the app, and an optional sign-in through
the console. It is born with a look of its own: six palettes and three type pairings (the typefaces
are in the app), the parts an app is made of (a big first screen, numbers, lists, one-tap ticks,
sheets, messages), motion and page transitions, and a home-screen icon. Its `DESIGN.md` is the bar an
app is held to (beautiful, alive, complete past the sentence, looked at before it is called done) and
its `CLAUDE.md` (`AGENTS.md` is the same file, for Gemini and ChatGPT) tells the next agent how to work on it. Replace as much of it as you like; keep the
three promises.

## An app you already have

1. Put the repository on the box: `opsbox-mirror <name>` on the box, then from where the code is,
   `git push ssh://<you>@<box>/srv/git/<name>.git main`. (Or have the agent clone it from your git host.)
2. Ask the agent to make it keep the contract: a Dockerfile if there is none, `$PORT`, the stamp. For a
   static site that is a three-line Dockerfile on `nginx` or `caddy` and a stamp in `index.html`.
3. `cd "$(chatwork <name>)" && opsbox-app-deploy`.
4. Data: copy it into `/var/lib/dokku/data/storage/<name>/` (the app sees `/app/data`), or restore a
   database dump into the linked service. Settings: `sudo dokku config:set <name> KEY=value`. A secret never goes that way (sudo writes the whole
   command into the system log): `sudo opsbox-app-secret <name> KEY` asks for it hidden, or `--random` makes one.
5. A custom domain: [CLOUDFLARE.md](CLOUDFLARE.md) "A second domain".

## What `ship` guarantees

- **One ship of an app at a time.** A second one waits its turn; they never interleave.
- **Built from the commit,** never from a folder another chat may be editing.
- **Proven twice:** against nginx on the box, and once the tunnel is proven, against the public address.
- **A way back:** the image that was live is kept and restored if the new one never serves its stamp.
- **A ledger:** `ship --log` lists every ship, good or bad, and which chat ran it.
- **A canary:** each stamped ship is recorded, and `opsbox-canary` re-checks it every 15 minutes
  (`opsbox-canary status`).
- **Housekeeping:** old images of the app are removed, the newest few kept.

## Working copies

Several chats can be at work at once. `cd "$(chatwork <repo>)"` gives a chat its own copy (a git
worktree on its own branch); `chatwork --land <repo>` rebases onto what others pushed and pushes to
main; if two chats changed the same lines it stops, says so and loses nothing; `chatwork --done <repo>`
removes the copy. A commit in the shared checkout that would take another chat's edits is refused.

## Data

- An app's persistent data is `/var/lib/dokku/data/storage/<app>/` on the box. Everything else in a
  container is thrown away at each ship.
- SQLite is fine for one small app on one box: keep the file under `/app/data`, turn on WAL (the
  template does). Reach for `--postgres` when an app needs concurrent writers or real queries.
- `sudo opsbox-backup` copies all of it, with consistent copies of every SQLite file and a dump of
  every Postgres service, and `sudo opsbox-backup restore <app>` puts one app back. Back up before any
  change to real data.

## Signing in to your own apps

`opsbox-sso <app>` lets you arrive at an app already signed in as the operator: the console hands your
browser a pass signed with a key only it and that app hold, good for two minutes, once. Apps from the
template have the receiving view (`app/views.py`: `sso`, and `operator_required` for pages only you may
see). `opsbox-app-deploy` runs it for a new app from the template, with `NOINDEX=1` (unless `--public`)
and room for phone photos, before the app first starts: a setting changed later restarts the app.
An app with other users has its own sign-in; this is only for you.

## Using what shipped

"It is live" is not "it works". Before an agent says an app works it uses the app the way its people
will, in a real browser, on the app's own address:

    opsbox-try trial.py

`trial.py` is a Playwright script (Python) with one import that does the box's part:

    from box import Box
    with Box() as box:
        me = box.phone(owner="notes")            # the operator's phone, arriving signed in at notes
        me.get_by_label("New note").fill("milk"); me.get_by_role("button", name="Add").tap()
        box.shot(me, "after-adding")             # a picture, to open and look at
        guest = box.phone()                      # somebody who is not signed in
        guest.goto("https://notes.example.com/")
        print(box.words(guest))                  # what that person's page says

- **The real address.** Every name under the box's domain is its own `https://` address, answered by
  nginx on the box exactly as the tunnel hands it over. It works before the tunnel does, and sign-in
  cookies, redirects and "secure only" rules behave as they will on a phone. (A scratch copy on
  `http://127.0.0.1:5099` proves less: a cookie marked secure is never even stored there.)
- **The operator, signed in.** `owner="notes"` arrives through the same one-time pass the console
  hands the operator (`opsbox-app-deploy` gave the app its key). Each `box.phone()`, `box.tablet()` and
  `box.desktop()` is a separate person with cookies of their own; `dark=True` and
  `timezone="Europe/London"` set their device.
- **What it reports.** A script error on a page, or an answer of 500 or more from the box, fails the
  trial. Failed requests, console errors and a phone page that scrolls sideways are listed to look at.
  Pictures land in `~/work/.shots/<script name>/`, numbered in the order taken.

`opsbox-shot https://notes.<domain>/` is the one-picture version with no script (`--desktop`, `--full`).

## On a schedule

An app that does something every hour or every night carries the schedule in its repository: a
command the app can run, and `app.json` at the top.

    {"cron": [{"command": "python manage.py check_price", "schedule": "0 * * * *"}]}

Dokku reads it at each ship and runs the command in a fresh container of the live image, with the
app's settings and its `/app/data`. `sudo dokku cron:list <app>` shows what is scheduled, under an ID
of dokku's own; `sudo dokku cron:run <app> <that ID>` runs it now. Nothing is installed on the box by
hand, so a rebuilt box gets the schedule back with the app.

## Telling the operator

An app can put a line on the operator's phone: a new sign-up, a price that moved, a nightly job that
failed. From a template app it is one call:

    from .owner import tell_owner
    tell_owner("New sign-up", "Maria is bringing lasagne")

The app does not reach the console; no container can (its ports are closed to all of them). It leaves
a small file in its own storage (`/app/data/tell-owner/<name>.json`: `title`, `message`, `urgent`),
and `opsbox-notify --sweep`, run by cron every minute, passes it on once, under the app's name, by
the notifications the console already uses for "a chat finished": Web Push to every phone or browser
with **Notify me** turned on in the console's menu, and ntfy when that is set up
([RUNBOOK.md](RUNBOOK.md), "Notifications"). An app in any language can write that file.

- A file there that is not a small JSON note (a link to somewhere else, a pipe, something huge) is
  never read as one.
- An app says at most six things an hour; more wait their turn. A note waits up to a day while no
  device would hear it, then is dropped as old news.
- `opsbox-notify --status` says how many devices would hear and which apps have notes waiting.
  `opsbox-notify "Backup finished" "12 apps" --from nightly` says something directly from the box.
