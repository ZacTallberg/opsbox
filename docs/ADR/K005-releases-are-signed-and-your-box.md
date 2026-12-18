# ADR K005: Releases are signed; Your box, the template's look and form, and taking the kit out

**Context.** What the review left open on this kit's side, and what a buyer could not do without a
terminal.

**Decision.**
- **Signed releases.** `opsbox-update` offers only the newest tag on upstream's main signed by a key in
  `/etc/opsbox/release-signers` (installed once from `install/release-signers`, never replaced by an
  update), says when newer unsigned work exists, and refuses an upstream with no such release
  ([0038](0038-a-release-of-the-kit-is-signed.md) upstream).
- **Your box** (`opsbox-box`, [0034](0034-your-box-a-name-and-a-first-screen-that-is-the-consoles-own.md)):
  here it also reads `opsbox-doctor` for what is wrong and waiting, and `opsbox-update --check` for
  the update, which it takes by its exact version.
- **The app template** has one stylesheet with the look set once at the top, a header and footer in
  its base page, and a message form (`app/parts/message_form.html`) that keeps what is sent, lists it
  at `/inbox/` for the owner, limits sends, catches robots, and tells the owner's phone with
  `tell_owner()` ([K003](K003-an-app-is-made-from-a-sentence-and-used-before-it-is-called-done.md)).
- **`opsbox-app-secret`** sets an app's secret without it reaching the system log; the installer,
  `opsbox-app-deploy` and `opsbox-sso` use it. **The canary** keeps its alert token off its command line.
  **The tunnel's token form** keeps the token in a root-only file. **Settings** the shell would act on
  are refused. **The action log's hook** is in root's managed settings for Claude Code.
- **`opsbox-uninstall`** says what it would remove and what only the owner can revoke, and removes it
  on `--remove` after the machine's name is typed.

**Checks:** `tools/test_update.sh` (signed, forged, unsigned, newer unsigned work),
`tools/test_box_state.sh`, `tools/test_template.sh` (the form, its limit, the robot field, the inbox,
word to the owner), and the greps in `tools/check-console.sh`.
