# ADR K003: An app is made from a sentence, used before it is called done, and can reach its owner's phone

**Context.** The kit had been proven as an installer, a console and a way to rebuild a site. Its one
proof of making an app was "Start a small app called hello from the template and put it live". The
question a buyer asks is different: I say what I want in one sentence, from my phone; do I get an app
I can use? So on 2026-12-18 a fresh Ubuntu 24.04 machine was given the published kit, and three real
chats, at the same time, were each given one sentence in a buyer's words and nothing else:

| Said | Live after | What came back |
|---|---|---|
| "Make me a habit tracker I can use on my phone. I want to tick off my habits each day and see my streaks. It is just for me." | 11 min 33 s | Private (a stranger sees one line), installable on a home screen, 24 tests |
| "Make a sign-up sheet for our street potluck on Saturday 9 January. Neighbours put their name and the dish they are bringing, no account needed. Only I should be able to remove an entry." | 6 min 7 s | Open to post, remove only for the owner, limits on floods, kept out of search engines |
| "Make an app that checks the price of bitcoin every hour and shows me a chart of the last week." | 9 min 44 s | An hourly job in dokku's scheduler, a chart readable on a phone, a week of history |

No chat asked a question. Then each was asked for a change, with real entries already in the app:
a second person with their own habits (14 min 22 s, with a way to invite them and sign-in of their
own), a time, place and head-count on the sheet (2 min 18 s), a second coin and an alert on the
owner's phone (9 min 14 s). Every entry made before the change was there after it, and each chat had
kept a copy of the data first without being told to.

Then the apps were used from outside the chats, in a phone-sized browser on their own https
addresses: as a stranger, and as the owner signing in to the console and tapping through to each
app. Everything the chats had claimed held.

What the same run showed was missing, because each chat built it again from nothing:

1. **A way to use the app as its owner on its real address.** `opsbox-shot` takes one picture of one
   address. To click, type and sign in, every chat wrote its own browser harness against a scratch
   copy on `http://127.0.0.1:<port>`, and read the console's source to forge the pass that signs the
   operator in. Each then said the same thing: "your own tap on the sign-in link is the one step
   not exercised".
2. **A way for an app to reach its owner's phone.** The chat asked for an alert read the console's
   internals for five steps, then wrote a relay of its own and installed it on the box as a root
   cron job outside the app's repository, where `ship` and a rebuilt box would never find it.
3. **Writers in turn.** The template's database refused a second writer at once. The first app with
   two people in it met "database is locked" as soon as both tapped at the same moment; that chat
   found it under load and fixed it for itself.
4. **Nothing said what a finished app is here.** The brief had two lines about a new app. The chats
   chose well (private by default, tests, a copy before a change), but each from its own judgement.

**Decision.**

- **`opsbox-try <script.py>`** runs a Playwright script in the browser image against the app's own
  https address: inside the container, names under the box's domain are answered by a TLS pipe to
  nginx on the box, which is all the tunnel is. Cookies marked secure, redirects to `https://` and
  the tunnel-less box all behave as on the owner's phone. `box.phone(owner="app")` arrives with a
  pass made exactly as the console makes one, from the key only the console and that app hold; the
  format is written out in the tool, and the template's test has the template's own sign-in view
  accept such a pass and refuse one signed with another key. A script error on a page or an answer
  of 500 or more fails the trial.
- **`opsbox-notify`, and `tell_owner()` in the template.** An app leaves a small file in its own
  storage; a sweep run by cron every minute passes it on by the console's own notifications, once,
  under the app's name. No container is given a way to the console. The sweep runs as root over
  folders an app controls, so it reads only plain small files without following links, says at most
  six things an hour for one app, holds a note while nobody would hear it, and drops it after a day.
- **The template** opens SQLite transactions `IMMEDIATE` so a second writer waits, is born with
  tests that run in its image, and its `CLAUDE.md` says who may open an app, how to schedule, how to
  try it and how to tell the owner. `tools/test_template.sh` runs those tests and the trial.
- **The brief** has a section for "make me an app": start, who may open it, finished means used,
  a change to an app that holds entries, what to hand over.

**What the second run showed.** The test machine took the change with `opsbox-update`, and three
new chats were given three new sentences: a private reading list (15 min 18 s), a page where
customers ask for a quote and the owner's phone is told (14 min 20 s), a 7am rain check with a
record (10 min 9 s). Not faster than the first three. What changed is what "tried" meant: each chat
used its live app, at its own address, as the owner signed in and as a stranger (one ran 25 steps
that way and fixed three things it saw); the quote page told the owner with `tell_owner()` and put
nothing on the box outside its repository; and each said plainly that no phone had "Notify me" on.
Two more faults came out of it and are fixed with this decision: the 15-minute watcher ran in the
middle of a ship and recorded a good app as wrong (`opsbox-canary` now leaves an app alone while
its ship holds the lock, `tools/test_canary.sh`), and every chat lost a step finding out why an
app's own name does not answer from the box before the tunnel exists (the brief now says how to ask).

Last, all six apps were used once more from outside their chats with `opsbox-try` itself, and a
made-up customer asked for a quote: the owner's list had it at once, a stranger was sent to the
console's sign-in, and the note left by `tell_owner()` was on a stand-in phone channel within a minute
as "quotes: New quote request". One check of the console's page, made upstream, failed once
in four runs on that machine and passed when run again; it is timing in the check, reported
upstream, and an update that meets it has merged but not shipped: `tools/ship-console.sh app`, then
`kit`, finishes it.

**What a second agent found in the first answer.** The sweep as first written went by path after
one look at the folder. An agent given only the code reproduced three faults in it: a folder
swapped for a link while a note was being sent had root delete a `.json` file anywhere on the box;
a note that vanished mid-sweep ended the sweep for every later app and left the hourly count
unwritten, so the limit did not hold; and two sweeps could overlap and say a note twice. The sweep
now opens each folder once and does everything through that handle, looks at a name before opening
it, counts a note before sending it and removes it only once a road has taken it, keeps one app's
trouble from the next, and steps aside while another sweep is at work. Its reproductions come out
right and `tools/test_notify.sh` keeps the cases. In `opsbox-try` the same review had every bad
certificate excused, where now only the front's own is.

**Known and not fixed here.** On a phone a note from an app replaces the one before it in the tray
(each still sounds): the console's notifications use one tag for everything that is not a chat.
That is in the console's own files, which are made upstream.

**Cost.** The sweep is one more thing running as root every minute, reading folders that apps
write. `opsbox-try` hands an app's sign-in key to a container for the length of a trial (the agent
that runs it already holds root). The pass format is a second copy of Django's signing, kept honest
only by the test. An app's note is a line on a phone with the app's name in front of it: an app that
lies in its title is still believed by whoever reads it, which is why the limit is small.

**Turned down.** Letting app containers reach the console's notify address with a token: every app
would hold a way to the one service that drives a root agent. Minting the pass by running a command
inside the app's container: it works only for apps that have Django, and the trial would depend on
the build under test. A list of the owner's apps on the console page with a tap to open each signed
in: wanted, and it belongs to the console's page, which is made upstream ([0022](0022-made-from-the-console-it-came-out-of.md)).
