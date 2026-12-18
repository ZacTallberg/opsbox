# ADR K001: An existing site is rebuilt here, and proven page by page

(K: a decision of this kit's own. The numbered ones are the upstream console's.)

**Context.** The box this kit came from holds two sites that began somewhere else and were rebuilt
by its agent so their owners could maintain them by asking. Each was done by hand: pages measured
from pictures, files fetched one by one, and "is it all there" answered by looking. A person
pointing the kit at their own site had nothing but the agent's word that it was all there.

**Decision.**
- `opsbox-site-capture <address>` takes the old site down as a visitor's browser sees it: every page
  reachable from the front page and the sitemap, at desktop and phone size, with its words, pictures,
  forms, embeds, a picture of the page, and every file. It writes what it found in words, including
  what needs a decision (forms, other people's services, typefaces).
- The agent rebuilds the site as an app whose pages it wrote, with anything the owner may change
  written once, at the same addresses, serving its own files ([SITES.md](../SITES.md)). Never the old
  host's markup pasted in: that can be served but not maintained.
- `opsbox-site-compare` opens every captured page on the new site and fails while words, pictures,
  links, forms or addresses are missing, or anything is still fetched from the old site. A rebuild is
  done when it exits 0. What was dropped on purpose is a file in the repository, shown in the report.
- The report is one page with old and new side by side at both sizes, left in the outbox.
- The app template can keep search engines out (`NOINDEX=1`) while the real site lives elsewhere.
- The domain moves only when the owner says so.

**Cost.** The comparison reads what is on a page, not how it looks: a rebuild with every word in the
wrong place passes. Looking is still the agent's and the owner's job, which is why the report puts
the pictures side by side. Pages behind a sign-in, a shop's catalogue and a booking calendar are
not captured as content: they are named as services to keep, replace or drop.

**Turned down.** Saving the old pages as they are (fast, and nobody can change the phone number in
it afterwards). Judging likeness by comparing pictures pixel for pixel (two honest rebuilds differ
more than a broken one does).

**Not built yet.** Serving the rebuilt site from the owner's own Cloudflare account, so it stays up
when the box is off, as the first of those two sites does.
