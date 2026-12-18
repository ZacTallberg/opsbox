# ADR K002: The comparison asks this box for a rebuilt site by name, its links included

**Context.** A rebuilt site is live at `https://<app>.<the box's domain>` long before that name leads
anywhere from outside: the tunnel is a step a person takes later, and until then the name resolves
nowhere, not even on the box. `opsbox-site-compare` knew this for the pages: it tells its browser to
find the name at nginx on this machine. But the links between pages, and the old addresses that sent
visitors on, are asked for without the browser, and that request looked the name up the ordinary
way. On a box with no tunnel yet every link was reported as leading nowhere (only the first, `/`,
is named on each page), so a whole rebuild failed on all its pages and could never exit 0. Found on
the first rebuild done on such a box, 2026-12-18: 20 of 20 pages failed with every word, picture and
form in place.

**Decision.** When the new address is under the box's own domain, the container the comparison runs
in is given that name as this machine (`--add-host <name>:127.0.0.1`). Everything in it, the browser
and the requests made without it, then asks nginx here, the same server the tunnel hands requests
to. The browser's own host rule stays. `tools/test_site_tools.sh` holds a whole rebuild against a
name under the box's domain and expects every address whole, links and old addresses included.

**Cost.** Once the tunnel exists the comparison of a site under the box's domain still asks this
machine and not the public address, as the pages already did. That the public address answers is
`ship`'s second proof and the canary's job, not this tool's. A site on a domain of its own (after the
move) is asked for the ordinary way.

**Turned down.** Writing the name into the box's `/etc/hosts`: `ship` would then take nginx on this
machine for the public address and call the tunnel proven when it is not. Asking for links from
inside the page with `fetch`: it depends on which page the browser happens to be on.
