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
the console. Its `CLAUDE.md` tells the next agent how to work on it. Replace as much of it as you like;
keep the three promises.

## An app you already have

1. Put the repository on the box: `opsbox-mirror <name>` on the box, then from where the code is,
   `git push ssh://<you>@<box>/srv/git/<name>.git main`. (Or have the agent clone it from your git host.)
2. Ask the agent to make it keep the contract: a Dockerfile if there is none, `$PORT`, the stamp. For a
   static site that is a three-line Dockerfile on `nginx` or `caddy` and a stamp in `index.html`.
3. `cd "$(chatwork <name>)" && opsbox-app-deploy`.
4. Data: copy it into `/var/lib/dokku/data/storage/<name>/` (the app sees `/app/data`), or restore a
   database dump into the linked service. Settings and secrets: `sudo dokku config:set <name> KEY=value`.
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
  every Postgres service. Back up before any change to real data.

## Signing in to your own apps

`opsbox-sso <app>` lets you arrive at an app already signed in as the operator: the console hands your
browser a pass signed with a key only it and that app hold, good for two minutes, once. Apps from the
template have the receiving view (`app/views.py`: `sso`, and `operator_required` for pages only you may
see). An app with other users has its own sign-in; this is only for you.

## Looking at what shipped

`opsbox-shot https://notes.<domain>/` takes a screenshot in a real browser at phone size (`--desktop`,
`--full`) and prints the file's path; the agent opens it and looks. A page under the box's domain is
asked of nginx on the box, so this works before the tunnel does.
