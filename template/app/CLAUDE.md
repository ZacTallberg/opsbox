# __APP__: rules for working on this app

__ABOUT__

- **Live at** https://__APP__.__DOMAIN__ (dokku app `__APP__` on this box). The repository is
  `/srv/git/__APP__.git`; work in your own copy (`cd "$(chatwork __APP__)"`), commit, `chatwork --land __APP__`.
- **Ship with** `ship __APP__` from the copy that holds the commit. It builds from a clean export of the
  commit, and it is done only when the live front page serves `build-<that commit>`; otherwise it puts the
  previous image back. Done means live and checked: after shipping, look at the page yourself
  (`opsbox-shot https://__APP__.__DOMAIN__/`) before saying it works.
- **Data** is SQLite at `/app/data/db.sqlite3` inside the container, which is
  `/var/lib/dokku/data/storage/__APP__/` on the box and survives every ship. Schema changes are Django
  migrations; they run when the container starts. Back up before changing real data.
- **Settings** come from the environment: `sudo dokku config:set __APP__ KEY=value`. Secrets never go in
  the repository (the box's repositories refuse pushes that contain them).
- **The contract with `ship`:** the image listens on `$PORT` (5000), and the front page carries
  `<meta name="build" content="build-<sha>">` from `app/build_sha.txt`. Keep both when you change the
  base template or the Dockerfile.
- Keep pages short and plain on a phone first (390x844); check with `opsbox-shot`.
- `NOINDEX=1` in the app's settings keeps search engines out (every answer and `/robots.txt` say so).
