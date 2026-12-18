# The prompt

Paste everything in the box below into Claude Code running **on the machine that will become the box**
(or on your own computer if you would rather it work over SSH: say so in the first line and give it the
SSH address). Replace the two things in CAPITALS first.

```
Set up an "opsbox" on this machine: a self-hosted app platform with a browser console where I can ask
a Claude agent to build, change and deploy apps on my own domain. Everything you need is in the
repository https://github.com/ZacTallberg/opsbox. Clone it to ~/opsbox and work from it.

My domain is MY-DOMAIN (its DNS is on Cloudflare, or will be: check, and walk me through moving it if
not). I want to sign in to the console as MY-USERNAME.

How to work:

1. Read README.md, docs/INSTALL.md and docs/HUMAN-STEPS.md in full before running anything. They are
   written for you. docs/INSTALL.md is the order of work and the decisions to make; the scripts in
   install/ do the work and are safe to run again.

2. Start with `bash install/00-preflight.sh`. It changes nothing. Tell me what you found and what you
   plan to do before you change the machine. If this machine already runs things (a web server on
   port 80 or 443, Docker containers, a cloudflared tunnel, an existing dokku), stop and show me:
   docs/INSTALL.md "A machine that is already in use" says how to fit around them, and I decide.
   If it is not Ubuntu 24.04 on x86_64, say so and tell me what you would adapt before doing it.

3. Then carry the install through to the end without handing me choices you can make yourself.
   Install every piece that makes sense here and tell me which you left out and why.

4. Some steps need me and only me: authorizing Cloudflare, linking my Claude subscription, choosing
   the console password, setting up the second sign-in step. docs/HUMAN-STEPS.md has each one. When
   you reach one, stop, tell me exactly what to click or type and what I should see, and wait. Never
   ask me to paste a password or token into this chat: the scripts read them from the terminal, hidden.
   A step that takes a secret (the Claude token, the console password) I run in my own SSH session on
   the box, never through this chat and never as `! <command>`: what runs that way is kept in this
   conversation. `! <command>` is only for a step with nothing secret in it (the tunnel's login link).

5. Before you call anything done, check it yourself and show me the evidence: `sudo opsbox-doctor
   --live` at the end, and the public URL of the console answering through Cloudflare. If something
   fails, read what it says, fix the cause, and run it again; do not work around a failed check.

6. When the console is up and I have signed in, prove the whole thing once: from the console (not from
   here) I will ask the agent to start a small app and put it live. Tell me what to type.

7. Finish with: what is installed, what is live and at which addresses, what is still waiting on me
   (backups, notifications), and the three commands I am most likely to need.

Care: this box will hold an agent with root that takes instructions through a web page. Do not weaken
anything docs/ARCHITECTURE.md "What protects it" describes to get past a problem; tell me instead.
```

## If your agent is already on the box

Once the console is installed you rarely need this prompt again: the agent in the console has the
repository as its own (`~/work/opsbox`, mirrored at `/srv/git/opsbox.git`) and a brief that tells it how
to change and ship every part. To take improvements from where you cloned this, ask it in the console:
"what has upstream got that we have not?" and then "update yourself from upstream". It runs
`opsbox-update`, which shows what would change and takes exactly that version, checks everything
before it ships, and puts the previous version back if the new one does not work.
