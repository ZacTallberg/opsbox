# K011: The kit names what is others', runs Claude Code as published, and keeps visitors' words as data

Date: 2026-12-23. Status: accepted.

## Context
Three gaps between the kit and what a product made of it has to carry (build tasks L-23, L-30 and
SEC-14 of the console's product plan):
- **Licences.** The kit carries other people's files (fonts, scripts, styles) and its installers fetch
  other people's software, but it carried neither their licence texts nor a list of them. MIT, BSD,
  Apache-2.0 and the Open Font License each ask that their notice travel with every copy.
- **Anthropic's terms.** The Commercial Terms (D.3): "Customer acknowledges, and must notify its
  Users, that factual assertions in Outputs should not be relied upon without independently checking
  their accuracy, as they may be false, incomplete, misleading or not reflective of recent events or
  information". The Usage Policy: "All consumer-facing chatbots or AI agents that communicate directly
  with external users must disclose to users that they are interacting with AI rather than a human."
  Claude Code's terms: "The Claude Code binary must not be modified. Claude Code must be installed and
  run as published by Anthropic". Nothing showed the first two, and nothing checked the third.
- **Visitors' words and files.** An app's message form takes anybody's words, and an app that keeps
  uploads keeps the names anybody gives their files. Read raw by an agent with root, a message can
  carry a heading and orders that look like the owner's, and an upload named `CLAUDE.md` or
  `.claude/settings.json` can be taken for instructions or settings.

## Decided
- **`licenses/`** holds the full licence texts, each the text published with the work (fetched from
  it, never written from memory). **`THIRD-PARTY.md`** names every file the kit carries that is
  someone else's, with its licence, version and checksum, and every version its installers and images
  pin.
- **`tools/check_third_party.py`** fails when `THIRD-PARTY.md` and the kit differ: a vendored file it
  does not name, a named file that changed, a pin it does not name, a version it names that the kit no
  longer pins, a licence text missing or not named. It reads the pins as K010 writes them: each line of
  `install/pins.lock`, named as its name and version (`node-amd64 22.24.0`); the `requirements.lock`
  files, a Python package compared by its normalized name (`Django==6.0.3` is the lock's
  `django==6.0.3`); images by name and tag, the digest being K010's to hold; and `herokuish-` on an apt
  line as apt's way of leaving a package out, not an install. `tools/check-console.sh` runs it,
  `tools/test_third_party.sh` holds it to five cases (one is a release with an unlisted vendored file,
  which fails; one moves a version in `install/pins.lock`), and the console's release script refuses a
  kit it fails (the console's ADR 0064).
- **The notices in the console**: a Notices row in the menu opens `THIRD-PARTY.md` and the licence
  texts, which `check-console.sh` copies into the console's image (`console/app/notices.py`,
  checked by `tools/check_notices.py`).
- **`opsbox-claude-verify`** says whether the claude CLI on the box is the binary Anthropic published:
  its sha256 against the one Anthropic's release manifest gives for its version and platform. With
  `--release <kit>` it checks the files `install/pins.lock` pins for the CLI on linux-x64 and
  linux-arm64 (K010): each is the file pinned, by its sha256, and holds the binary Anthropic published. `opsbox-doctor --live` runs it on the box;
  `tools/test_claude_verify.sh` holds it to two cases (the listed binary passes, one byte more fails).
- **"You are talking to an AI."** `app/parts/ai_label.html` in the template, for beside any chat or
  reply a model writes for people to read. The template's `CLAUDE.md` says to use it, and `BornWith`
  fails an app whose code calls a model when no page carries it.
- **The console's own line**, under the message box ("Claude can be wrong or out of date: check what
  matters."), is made in the console's source and comes with the next export (its ADR 0064).
- **What visitors sent** reaches an agent through one command, `python manage.py inbox`: under a
  heading that says whose words they are, one line a message, each value quoted, on one line and cut
  to 300 characters, with control, format and private-use characters taken out. The template's
  `CLAUDE.md` and the operator's brief send the agent there. The form's limits and the owner's own
  page of messages (K005) are as they were.
- **Uploads** are kept under plain names by the template's default storage (`app/storage.py`):
  `CLAUDE.md` as `_CLAUDE.md`, `.claude/settings.json` as `claude/_settings.json`, and the same for
  hidden files, scripts and other programs' instruction or settings files. `BornWith` checks it.

## Zac decides
- The words of the console's line and of the template's label: these are drafts.
- The console carries Playfair Display cut to Latin letters. Its licence reserves the name "Playfair
  Display" (first line of `licenses/OFL-playfair-display.txt`); whether a cut file may keep that name
  is his to settle before the kit is sold.
- A link from the Notices page to the product's own terms, once there are terms.

## Not done here
- `install/30-agent.sh` does not yet run `opsbox-claude-verify` after it installs Claude Code (other
  work is changing that file's download pins). It is one call after the `npm install`, failing the
  install when the check says the binary is not Anthropic's. Until then `opsbox-doctor --live` shows it.
- Uploads to the console itself are named in the console's source: a file he attaches is already kept
  as `<time>-<its name>`, but a zip's members keep their names when the agent unpacks one.
- The plan's check for L-30 is "each visible on a test box": checked in the template's image and in the
  console's page check, not yet on a fresh machine.
- The console's own page check (`tools/check_console_page.sh`, made in the console's source) still
  makes its browser from Playwright 1.49.0's image by its tag, not from K010's pinned browser image.
  `THIRD-PARTY.md` names it as it is.

## Costs
- `THIRD-PARTY.md` changes with every vendored file and every pin, or `check-console.sh` fails.
- A release downloads both Linux packages of the pinned Claude Code (a binary of about 340 MB in each),
  and nothing is released while npm or Anthropic's downloads cannot be reached.
- Anthropic's own install script checks the binary's sha256 against the manifest and no signature;
  this does the same, so it trusts the manifest as downloads.claude.ai serves it over HTTPS.

## Proof
2026-12-23, on the makers' box: `check_third_party.py` passes (12 carried files, 28 pins, 25 texts) and
its four cases hold; `check_notices.py` 4 ok, and the Notices page looked at on a phone, light and
dark; `opsbox-claude-verify` finds claude 2.1.322 on that box to be Anthropic's (linux-x64), and
`--release` finds both Linux packages of the pin to match; `tools/test_template.sh` passes with the
template's three new tests.

2026-12-23, with K010's pins merged in: `check_third_party.py` passes (12 carried files, 58 pins, 35
texts) and its five cases hold. The ten new texts are Docker's projects' and tini's, at the versions
Docker's repository gave a new box that day; Node.js's text is the one in the pinned tarball, Python's
the one in the source the pinned image was built from (its sha256 as the image gives it), Playwright's
the ones in the locked wheel, all unchanged. `--release` finds the pinned files for linux-x64 and
linux-arm64 to be the ones pinned and to hold Anthropic's binaries.
