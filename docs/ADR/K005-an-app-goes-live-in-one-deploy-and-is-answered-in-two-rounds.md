# K005: An app goes live in one deploy, and is answered in two rounds

Date: 2026-12-18. Status: accepted.

## Context
The owner, 2026-12-18, after the family pilot's first app: "it took 22 minutes for the basic birthday
app? we need to be shipping these WAY faster".

The two apps the pilot made (birthdays, 22 minutes; habits, 30) were timed step by step from their
transcripts:
- Each was live at about 11 minutes. Of that, about 100 seconds came after it was live: the sign-in
  from the console, `NOINDEX` and the photo size were set one by one, and each restarted the app (and
  the sign-in restarted the console too).
- Every dokku deploy waited 10 seconds for its "uptime" check, as no app had a health check.
- The rest was the look loop: six rounds for habits, three for birthdays, each one a ship and a full
  trial. The habits trial made its history by posting about 300 ticks one at a time: one step of it
  took 377 seconds.
- Shipping the build that was already live failed and said "needs a look now": dokku refuses an image
  it already runs, and so refused the way back as well. The app was fine.

## Decided
- `opsbox-app-deploy` sets, before the app first runs, everything that would otherwise restart it: the
  console's sign-in (`opsbox-sso --no-restart`; the console restarts in the background, under the unit
  `opsbox-console-restart`, so nobody waits for it), `NOINDEX=1` (`--public` leaves it out) and room for
  phone photos (30 MB). The sign-in is set whenever the app has no key yet, so a deploy run again after
  a failure still sets it; the other two only at birth, so a choice made since is kept.
- The template's `app.json` has a health check of `/health/`: a deploy waits until the app answers
  (about 2 seconds) instead of 10. A schedule goes beside it in the same file.
- Entries for the pictures come from a `demo` management command run in the live container
  (`dokku enter <app> web python manage.py demo`, a second), and `demo --clear` takes them away.
- One trial script, two rounds: look, fix everything at once, ship once, look again, answer. What a
  third round would fix is said in the answer.
- The budget the agent is given: live within six minutes, answered within twelve (`DESIGN.md` 7, the
  brief).
- `ship` of the build that is live already says so and succeeds.

## Costs
- A console restart in the background drops the open console page's terminals for a few seconds, as
  `opsbox-sso` always did, now without the agent waiting on it.
- Two rounds of looking can leave a detail a third would have caught; it is said, not hidden.
- `NOINDEX` is on by default; a public page has to ask for `--public`.

## Turned down
- A preview server that runs the working copy without shipping: a ship is now about 40 seconds, and
  the trial on the real address is what proves the sign-in, the cookies and the tunnel. A second way
  to run the app would be a second thing to keep true.
- Reading the console's sign-in keys from a file to spare its restart: it changes the console's
  sign-in for a restart nobody now waits for.

## Measured, and a second step (same day)
A chore chart asked the same way, with the above in place: answered in 18 minutes (birthdays 22),
live at 9. Going live took one 39-second deploy where it had taken about three minutes. What was
left was the agent writing: 8 minutes of code before the first deploy, for an app with four tabs,
rotas, swaps, stars and a Sunday note; and five trial runs in a row, each fixing one wrong
assertion of the trial script's own. So: three companion features at most in the first version,
the next ones offered in a line each in the answer; and a trial that checks little, pictures
much, and fixes every wrong assertion of a kind at once.
