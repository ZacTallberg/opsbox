# K007: An app goes live in one deploy, and is answered in two rounds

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

## Measured again, 2026-12-19, and a third step
Zac: "we don't need to put a number expectation for people on how long it will take, but we do
need to strive for the fastest deployments possible on new apps". Four examples, each one
sentence: photo frame 13 min, trip 15, recipe book 16, trivia 20. Each was live at 7 to 8 minutes;
the rest was rounds after it, three or four ships each, mostly the trial script fixing itself and
running whole again. Of the model's output (60,000 to 88,000 tokens an app) about half is code and
half thinking, at effort high. So:
- `opsbox-try` waits 10 s for a tap or a look (Playwright's own is 30 s), so a wrong selector costs a
  third; `BOX_WAIT_MS` changes it. Page loads and pictures keep 30 s. (5 s was turned down: a
  just-shipped app's first answer on a 2 GB box can take that long, and a healthy app would fail.)
- `ship` notes, from a new app's third ship within its first hour (read from the ledger), that its
  person is waiting and the answer should go now with what is left.
- `DESIGN.md` 7: write the trial with the app, and a wrong line of the trial is fixed with every
  line like it and only the failed part run again.
Not done: lowering the effort for app-making chats, which would cut the thinking half. It is a
change to every chat's quality and wants a measured run first.
No time is promised to people any more: the family landing page says no minutes.

## Amended 2026-12-19: quality is never the price of speed
Zac, the same day: "to be clear we don't want to sacrifice quality for faster deployment of apps,
EVER". Three rules above traded quality for minutes, and are withdrawn:
- "Two rounds ... what a third round would fix is said in the answer" (and its cost, "a detail a
  third would have caught; it is said, not hidden"). `DESIGN.md` 6 now goes again until every line
  scores 8 or more.
- "Live within six minutes, answered within twelve" (`DESIGN.md` 7): no budget is given.
- `ship`'s note from a new app's third ship said "answer now and say in the answer what is left".
  It now says to gather a round's fixes into one ship, to run only the failed part where the trial
  itself was wrong, and the whole look again after a fix to the app: it names waste, and never asks
  for an answer before the app is right.
What stands is what costs no quality: one deploy to go live, entries from `demo`, the trial written
with the app, a trial's own mistakes fixed all at once and only the failed part run again, a 10 s
wait for a tap. Lowering the effort stays turned down, now for good: it would cut thinking from
every app.
