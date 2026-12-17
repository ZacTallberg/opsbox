# ADR 0004: The operator's own apps trust the console's sign-in

**Context.** A second app asked the operator to sign in again, with a second credential to lose.

**Decision.** `/studio/console/sso/<app>`, operator only, redirects to that app's fixed `/sso/` address
with a pass: `{user, nonce, app}` signed with a key only the two apps hold (`SSO_KEY_<APP>` here,
`SSO_KEY` there). Targets are a fixed list (`SSO_TARGETS`); `next` must be a local path. The app accepts
a pass for 120 seconds, once (the nonce is recorded), for its configured operator name only.
`opsbox-sso <app>` sets both sides up.

**Cost.** This is for the operator alone. It is not a way to give other people accounts.
