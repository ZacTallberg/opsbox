# Decisions

Why the console is the way it is. Each was made on the box this kit came from, after something went wrong
or was asked for; the names and dates of that box are left out, the reasoning and the costs are kept.
Add one for every decision you make on yours: what was asked, what the box showed, what was decided,
what it costs, what was turned down. Code comments cite these by number.

- [0001](0001-one-agent-with-the-whole-box.md) One agent with the whole box, for one person, that maintains itself
- [0002](0002-held-messages-and-shipping-from-inside.md) Messages wait their turn, and the console ships itself safely
- [0003](0003-the-outbox.md) Files the agent leaves for the operator
- [0004](0004-single-sign-on-for-the-operators-apps.md) The operator's own apps trust the console's sign-in
- [0005](0005-one-model-everywhere.md) One model for everything, set by flags and not by wording
- [0006](0006-one-window-per-chat.md) Every chat runs in its own window; state is read only where Claude Code draws it
- [0007](0007-how-a-chat-ended.md) The chat says how it ended, and coming back to the page is quiet
- [0008](0008-the-page-hears-at-once.md) The page hears of changes at once, and chats have names
- [0009](0009-chats-that-keep-going-and-one-way-to-ship.md) Chats that keep going, one way to ship, and word when something happens
- [0010](0010-a-second-step-a-record-and-closed-ports.md) A second step on the sign-in, a record the agent cannot rewrite, and ports closed to every other account
- [0011](0011-closed-to-the-rest-of-the-box.md) Closed to the rest of the box, and a sign-in that cannot be guessed around
- [0012](0012-ship-tells-the-canary.md) Ship tells the canary what is live, and landing refuses to undo another chat's work
- [0013](0013-a-long-press-deletes-a-chat.md) A long press on a chat deletes it, and a deleted chat is kept for 30 days
- [0014](0014-chats-that-come-back.md) Chats come back by themselves, and carry on with another model when one runs out
- [0015](0015-the-landing-guard-and-a-copy-that-is-read-back.md) The landing guard holds when chats overlap
- [0016](0016-one-kit-for-every-console.md) One kit and one page for every console
- [0017](0017-the-screen-is-read-by-its-shape-not-by-counting-lines.md) The screen is read by its shape, not by counting lines from the foot (a chat at work with helper agents read as stopped)
- [0018](0018-a-chat-at-work-always-says-so.md) A chat at work always says so, and "idle" needs a second opinion
- [0019](0019-a-page-opens-in-the-browser-as-paper.md) A page the agent leaves opens in the browser, as paper and not as a program
- [0021](0021-a-question-nobody-answers.md) A question nobody answers
- [0022](0022-made-from-the-console-it-came-out-of.md) This kit's console files are made from the console it came out of
- [0023](0023-a-chat-that-says-working-must-be-moving.md) A chat that says working must be moving: a frozen agent is named and started again
- [0024](0024-what-the-second-review-found.md) What a second independent review found: a new sign-in follows by itself, sign-out everywhere, counted tries
- [0025](0025-a-step-is-said-in-plain-words-and-opens-whole.md) A step is said in plain words, and a tap opens the whole of it

The numbers are the upstream console's, so a comment in a file made there finds its decision here.
0020 is about that box's own disk and is not carried.
Files made upstream also name decisions from 0030 on (up to 0095 today). Those are the upstream console's own
record and are not carried; what this kit takes from them is in the K decisions below.
- [0028](0028-keys-are-typed-on-their-own-page-and-used-without-being-seen.md) Keys to other services are typed on their own page, and used without being seen
- [0029](0029-what-the-full-scope-review-found-in-the-console.md) What a full-scope security review found in the console

Decisions of this kit's own carry a K:
- [K001](K001-an-existing-site-is-rebuilt-and-proven-page-by-page.md) An existing site is rebuilt here, and proven page by page
- [K002](K002-the-comparison-asks-this-box-by-name-links-included.md) The comparison asks this box for a rebuilt site by name, its links included (a whole rebuild failed on every page before the tunnel existed)
- [K003](K003-an-app-is-made-from-a-sentence-and-used-before-it-is-called-done.md) An app is made from a sentence, used before it is called done, and can reach its owner's phone (six real apps on a fresh machine, and what a second agent's review found in the first answer)
- [K004](K004-what-the-full-scope-review-found-in-the-kit.md) What a full-scope security review found in the kit's own files
- [K005](K005-releases-are-signed-and-your-box.md) Releases are signed; Your box, the template's look and form, and taking the kit out
- [K006](K006-an-app-is-born-beautiful.md) An app is born beautiful: a design foundation in the template, a guide, and a bar past working
- [K007](K007-an-app-goes-live-in-one-deploy-and-is-answered-in-two-rounds.md) An app goes live in one deploy, and is answered in two rounds
- [K008](K008-the-box-watches-itself-and-a-spare-sign-in.md) The box watches itself, refuses what cannot be undone, and keeps a spare sign-in
- [K009](K009-a-private-kit-is-read-with-each-box-s-own-key.md) A private kit is read with each box's own key
- [K010](K010-every-download-by-its-own-sha256.md) Every download by its own sha256, the browser by its digest, and an install for an image
- [K011](K011-the-kit-names-what-is-others-runs-claude-code-as-published-and-keeps-visitors-words-as-data.md) The kit names what is others', runs Claude Code as published, and keeps visitors' words as data
- [K012](K012-cookies-no-neighbour-can-set.md) Cookies no neighbour can set: `__Host-` names for the console and every new app
- [K013](K013-every-agent-reaches-claude-through-a-relay.md) Every agent reaches Claude through a relay; Fable first, Opus while it is spent
- [K014](K014-an-invitation-is-a-key-of-its-own.md) An invitation is a key of its own (superseded by K016)
- [K015](K015-the-box-goes-where-the-person-can-have-it.md) The box goes where the person can have it: a sealed machine in a laptop, or another machine
- [K016](K016-the-kit-is-public-and-says-what-it-does.md) The kit is public, and says what it does before it does it
- [K017](K017-claude-gemini-or-chatgpt.md) Claude, Gemini or ChatGPT: each maker's own program behind one console
- [K018](K018-a-signed-release-is-not-checked-again.md) A signed release is not checked again on the box that installs it
- [K019](K019-an-update-finishes-or-goes-back-whole.md) An update finishes by itself, or goes back whole
- [K020](K020-an-encrypted-backup-that-is-restored.md) An encrypted backup, restored as practice every week
- [K021](K021-gemini-and-chatgpt-sign-ins-behind-a-relay.md) An API key and a ChatGPT plan's sign-in are held by a relay; Google's own stays with Google's program
- [K022](K022-the-keys-that-sign-releases-can-change.md) The keys that sign releases can change: a signed release names who signs the next
- [K023](K023-proved-from-the-public-link.md) A release is proved the way a stranger meets it
