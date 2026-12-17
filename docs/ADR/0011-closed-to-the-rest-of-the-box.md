# ADR 0011: Closed to the rest of the box, and a sign-in that cannot be guessed around

**Context.** Every app's data folder was open to any account on the box, the console's own database
with its sign-in sessions included. Wrong sign-in tries were counted per address, and an address is
whatever a request says it is. Pages carried no content policy, and the edge in front of the site adds a
script of its own to any page without one. A second reviewer, given the code and told to find faults,
found 21.

**Decision.**
- App data folders are closed to other accounts (`storage-gate.sh`, at bring-up and daily: a new app's
  folder is born open). The action log is the agent's and root's alone, one file a month.
- Wrong tries are also counted all together: past 40 in an hour, sign-in is refused to any browser the
  operator has never signed in from. A browser they have used keeps its own five tries.
- The sign-in page allows its one script and nothing else; every page sends HSTS, a content policy and
  `no-transform`. Signing out ends this device or every device.
- The console's services do not start without the rule that closes their ports, and bring-up fails if
  the control service answers anything but 403 to a request with no sign-in.

**Cost.** Someone who keeps guessing can keep a new browser out for as long as they guess; a browser
the operator has used is never shut out. A script the edge adds is refused, so its analytics see nothing.

**Turned down.** Counting by address alone. A captcha. Leaving data folders to each app's installer.
