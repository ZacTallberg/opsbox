# K012: Cookies no neighbour can set

Date: 2026-12-23. Status: accepted.

## Context
Every cookie the console and its apps set is host-only, so no other host can read one. The fault
runs the other way. Until the boxes' parent domain is on the Public Suffix List, a page on any host
under it may set a cookie for the whole parent domain, and the browser sends that cookie to the
console beside the real one or in its place. Driven in Chromium on the console this kit is made from,
a neighbour's page set `sessionid` for the parent domain with a member's session key. The operator's
next visit was that member's.

## Decision
- **The console:** `COOKIE_PREFIX=__Host-` in its settings names its cookies `__Host-ops_session`,
  `__Host-ops_csrf`, `__Host-ops_known` and `__Host-studio_hint`. A browser takes a cookie of that name
  only when it is Secure, for path `/` and names no Domain, so only the console's own host can set one.
  Without the setting the console keeps the names it always had. With it, the operator's sign-in under
  the old names is carried over, once and only his (`CookieCarryMiddleware`). A member's session is not
  carried, since a member could plant theirs under an old name, so members sign in once.
- **Apps made from the template** are born with `__Host-sessionid` and `__Host-csrftoken` outside DEBUG
  (`COOKIE_PREFIX=` keeps Django's names). The app's `/sso/` answers carry `Referrer-Policy:
  no-referrer`, so the one-use pass in that address is told to no page after it. The template's
  `CLAUDE.md` tells its agent that a script that posts sends the page's token, since no cookie is named
  exactly `csrftoken` there.

## Consequences
- A box changes nothing until its console's settings carry `COOKIE_PREFIX=__Host-`. Enrolment is to
  set it.
- Apps made before keep their names.
- `tools/check-console.sh` runs the console with the prefix, and a second browser check,
  `tools/check_two_boxes.sh`. It puts the console and a neighbour under one parent domain: the neighbour
  can set the old names for the whole domain but no `__Host-` one, the operator stays himself, and a
  form the neighbour posts is refused. `tools/test_template.sh` checks in a real browser that an app's
  sign-in is a host-only `__Host-sessionid`.
- The Public Suffix List entry is still wanted: it also keeps a neighbour from flooding the parent
  domain with cookies until requests are refused for size.

## Rejected
- **Signing everyone out at the change.** The operator's sign-in is the one that must not be lost.
- **Carrying every session.** A member's planted session would be carried into a `__Host-` cookie.
- **The prefix by default on every box.** Boxes stay as they are until enrolment, and the change is one
  line.
