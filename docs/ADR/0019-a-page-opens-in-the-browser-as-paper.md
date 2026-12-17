# ADR 0019: A page the agent leaves opens in the browser, as paper and not as a program

**Context.** The outbox served every file as a download. A report written as one HTML page is awkward
to open from a phone's downloads. A page served from the console's own site with its ordinary policy
would run scripts with the operator's session, and that session reaches an agent with root.

**Decision.** `/studio/console/files/<name>?open=1` shows HTML, PDF, text and pictures in the browser.
An HTML page carries `Content-Security-Policy: sandbox; default-src 'none'; img-src data:; ...`: no
scripts, no forms, no requests, and an origin that is not this site's. Anything else, SVG included, is a
download whatever is asked. Without `?open=1` every file downloads, as before.

**Cost.** A page that needs a script shows without it: draw the picture on the box and put it in the file.

**Turned down.** The site's ordinary policy. A separate host name for such pages (right for pages that
need scripts; nothing has yet).
