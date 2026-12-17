# ADR 0016: One kit and one page for every console

**Context.** The box this came from ran three consoles grown from the same files, each edited in place,
with the fixes in one.

**Decision.** The control service, bridge, launcher, backbone script and console page are the same files
for every console. What differs is settings in a console's own units and a page that extends the shared
one (`console_site.html`: its name, its suggestions, its menu rows). A console may also load a module of
its own (`CONSOLE_SITE_MODULE`) and run a step before its agent starts (`CC_LAUNCH_HOOK`).

**Cost.** The shared page carries controls only some consoles show; they stay out of sight unless the
service lists them in `features`.

**For this kit.** `console/studio/templates/studio/console_site.html` is yours to change; `console.html`
is made upstream (ADR 0022).
