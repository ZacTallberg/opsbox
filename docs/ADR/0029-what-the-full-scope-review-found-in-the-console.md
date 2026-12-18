# ADR 0029: What a full-scope security review found in the console, and what was done

**Context.** Four independent reviewers read this kit as published: the web app, the host services,
the installer and update path, and the agent itself as a way in. This record covers the console's
own files; the kit's own are in [K004](K004-what-the-full-scope-review-found-in-the-kit.md).

**Decision.**
- **What the agent prints is words, never page.** Its text, and what it passes on from a web page, a
  search or a helper, could carry `<style>`, `style=`, `id=` and controls through the sanitizer: one
  printed line could restyle the console or put an invisible button over "Allow". Raw markup is now
  shown as the characters it is; styles, ids, names, data attributes and controls are refused.
- **The visitor's cookie does not go to the host services.** A local account that took one of their
  ports during a restart would have been handed the operator's session.
- **A second step is required** (`REQUIRE_SECOND_STEP`, on in this kit): a sign-in with none set up
  reaches only the page that sets one up.
- **An outbox download is bytes**, under a sandbox policy. **The sign-on return address** refuses a
  backslash.

**Left open, and why:** see [SECURITY.md](../SECURITY.md), "Known and still open".
