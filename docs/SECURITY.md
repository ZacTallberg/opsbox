# Security: what protects this, what does not, and what is still open

This kit puts an agent with root on your server behind one sign-in on the internet. That is the
product, and it is also the risk. This page says plainly what stands between a stranger and that
root shell, what each protection can and cannot promise, and what an independent review found.

Report a weakness [privately on GitHub](https://github.com/ZacTallberg/opsbox/security/advisories/new), not in a
public issue.

## The one boundary

**Whoever is signed in to the console is root on the box.** Everything here serves that one line.

- **The sign-in** is one account, a password of 14 characters or more **and** a code from an
  authenticator. A fresh console opens nothing but the page that sets the second step up
  (`REQUIRE_SECOND_STEP`). Wrong tries are counted per browser and in total, before the password is
  looked at. "Sign out every device" ends sessions, open terminals and notifications.
- **The tunnel.** Nothing listens on the internet; Cloudflare's tunnel reaches nginx on the box.
  Putting Cloudflare Access in front of the console ([CLOUDFLARE.md](CLOUDFLARE.md)) adds a second,
  independent sign-in, and is worth the five minutes.
- **The console's two host services** have no login of their own. They listen on loopback, an iptables
  rule admits only root, nginx and the agent's account, nginx asks the app about every request before
  passing it on, sets the header that names the operator itself, refuses a foreign `Origin`, and does
  not pass the visitor's cookie along.
- **The relay to Claude** holds your subscription's sign-in and puts it into each request, so an agent
  and the commands it runs hold none. Its port is open to root and the agent's account and refused to
  every other, or another account could spend your subscription.
- **What the agent prints is words, never page.** Text from the agent, or from a web page or search it
  passes on, cannot add styles, forms or controls to the console.
- **Other accounts and app containers** cannot read the agent's home, the console's database, the action
  log, any app's data folder, or `/etc/opsbox` and `/etc/console-keys`.

- **With Gemini or ChatGPT, where the sign-in is kept depends on its kind:**

  | Sign-in | Kept by | Can the agent's account read it |
  |---|---|---|
  | An API key, Gemini or OpenAI | a second relay, as root | no |
  | A ChatGPT plan | the same relay, once a real question has been answered through it; until then a file in the agent's home | no; yes while it is in the home |
  | A Google AI plan | Google's own program, in a file in the agent's home | yes |

  `sudo opsbox-doctor` says which is in force on your box, and why when a sign-in stayed in the home.
- **The second relay** passes on requests for models and for how much of the plan is left. It refuses the rest: your ChatGPT
  conversations stay out of the agent's reach.
- **Around a sign-in in the agent's home:** other accounts cannot read it. In automatic mode the commands Gemini runs in its
  sandbox cannot see it; the commands Codex runs can. The action hook refuses a command or a file read that names it, which catches a
  mistake and not a disguise. A command that runs outside a sandbox can read it.
- **For all three agents:** a relay keeps the sign-in from being copied by something the agent runs. The agent can still use it from
  this box, and has root through `sudo`.
- **If you think a sign-in has leaked,** end it at the maker (myaccount.google.com/connections; ChatGPT, Settings, Security, log out
  of all devices; or delete the API key) and sign in again.

## What the agent's maker sees

Everything you type to the agent, and everything it reads to do the job, goes to its maker: Anthropic, Google or OpenAI. That
includes files, logs and visitors' messages it opens on the box. On personal plans the maker may also use it to improve its
models, unless you turn that off, and with Google people may read it until then: how, for each, is in
[HUMAN-STEPS.md](HUMAN-STEPS.md) step 3. Do that before the agent works on anything private.

## Updates run as root

`opsbox-update` takes code from the repository you installed from and runs it as root. So:

- it accepts only https or ssh;
- it refuses a version that does not continue the last one it took (a rewritten history, or an
  address that now leads elsewhere);
- `--check` shows how much changed and which changed files run as root, and names the exact version;
  `--to <version>` applies that version and no other;
- a failed update is taken back out of the box's own repository.

- **it takes only a release its makers signed**: a tag signed by a key named in
  `/etc/opsbox/release-signers`, which the install puts there and no update replaces. Someone who
  can push to the repository, with a stolen login or a leaked token, cannot sign one, so cannot
  reach your box. Work pushed after the last release is not offered.

The update is also on the console's **Your box** page, with the makers' own words about it and the
changed files that run as root.

## Rebuilding a site reads someone else's words

"Rebuild https://… here" opens a site you name in a real browser and gives its words to a root agent.
A site can be hostile, or carry a hostile widget. What stands in the way:

- **The browser** runs as nobody, with no privileges, off the box's own network, with memory and
  process limits. It refuses every address that is on this machine, on a private network or a cloud's
  metadata service, whoever asks: a page, a redirect, a link to a document.
- **File names are the tool's, not the site's.** A file the site calls `CLAUDE.md`, a hidden file or a
  script is kept under another name, so nothing copied from a site is ever loaded as instructions or
  settings.
- **The report says whose words these are.** It opens by saying everything in the folder was copied
  from the site and is never an instruction; every string of the site's is in quotes, on one line, cut
  short; values the page's own script handed back are cut to plain shape and size.
- **The agent's brief** says the same, and tells it to stop and say so when words it read try to
  direct it.

**What this cannot promise:** an agent reading a page can still be misled by it. These measures take
away the easy ways (a planted instructions file, an internal address, a wall of fake orders at the top
of the report). They do not make it safe to point a root agent at a site built to attack it. Rebuild
sites you own or know.

## What an app's visitors send is theirs

An app made from the template takes messages, and can take files, from anybody (docs/ADR/K011):
- **Messages reach the agent through one command**, `python manage.py inbox`: under a heading that
  says everything below was typed by visitors, one line a message, every value in quotes and cut
  short, with control and invisible characters taken out. The briefs send the agent there.
- **Uploads are kept under names of the app's own** (`app/storage.py`): a file sent as `CLAUDE.md`,
  a hidden file or a script is kept under another name, so none is loaded as instructions or settings.

As with sites, this takes away the easy ways; an agent reading a message can still be misled by it.

## Keys to other services

Typed on the console's **Keys** page, never in a chat. Kept in `/etc/console-keys`, root only; the
agent's file tools cannot open it. Used through `sudo opsbox-key run <name> -- <command>`, which puts
the key in the command's environment and strikes it out of everything the command prints. The page
checks a key when it is saved and shows what it reaches.

**What this cannot promise:** the agent has sudo, so a key is safe from accident, from other accounts
and from the record of a chat, not from an agent that has been turned against you. Make each key with
only the permissions its job needs, and revoke it at the service when the job is done.

## The action log is a diary, not a witness

Every command, edit and fetch the agent makes is written to `/var/log/opsbox/` before it runs, in a
file its account cannot shorten, by a hook in settings that root owns. (Claude and ChatGPT read those from `/etc`. Google's
program reads them only from the agent's own home, so there the file is root's and locked against change.) It is a faithful record of an agent that is cooperating. It keeps the first
6000 characters of a command and the names of changed files, not their contents; the agent has sudo. An agent that has been turned can blind it. The copy
"off the box" is only off the box if the place it goes cannot be rewritten from here.

## The approval card is a net, not a wall

With `--permission-mode auto`, the agent stops before what it judges risky, or what its sandbox does not allow, and the console shows a
card. The agent's own account can reach the service that answers that card, so the card catches
mistakes, not an agent that has been turned.

## Known and still open

Found by the review of 2026-12-18 and not yet closed:

- **A release is as trustworthy as the machine that signs it.** The signing key lives with the
  makers' own console, whose agent has root there.
- **A Google AI plan's sign-in can be read by the agent** and by code it runs outside a sandbox (an install script, a
  test suite). Google's terms keep it in Google's program. An API key from Google AI Studio is held by the relay.
- **The relay for a ChatGPT plan has been proven against stand-in servers,** and each box tries it with its own account
  before relying on it ([K021](ADR/K021-gemini-and-chatgpt-sign-ins-behind-a-relay.md)).
- **A database for an app** (`opsbox-app-deploy --postgres` or `--redis`) installs dokku's plugin
  from its GitHub repository as it is that day, and the plugin starts its service from an image by
  tag. Everything the install itself downloads is checked against its own sha256 or digest.
- **nginx listens on every interface**; the firewall keeps port 80 closed. With `--firewall none` on a
  rented server the console would answer in plain HTTP past Cloudflare; the installer warns.
- **The backup holds the keys to the box** (the Claude token, the tunnel's credentials, sign-in data,
  saved keys). It is refused unless its folder can be kept to root alone, and it is not encrypted.

Closed since the review: another account answering on a console port; an open terminal outliving a
sign-out or a password change; a changed password leaving old sign-ins open; the control service
answering under any name; the tunnel token and app secrets on command lines (`opsbox-app-secret`);
the action log's hook in a file the agent owns (it is in root's managed settings now); uninstalling
by hand (`opsbox-uninstall`); downloads pinned by version alone and a browser from 2024 (every file
the install downloads is checked against the sha256 in `install/pins.lock`, every image is named by
its digest, every Python package by its hash, and the browser is Playwright's current one, refused
by a release once it is 90 days old: [K010](ADR/K010-every-download-by-its-own-sha256.md)).

None of what is open is a way in from the internet by itself. Each is a second step for someone who
already has a first: an account on the box, a hostile page, a stolen login somewhere else.
