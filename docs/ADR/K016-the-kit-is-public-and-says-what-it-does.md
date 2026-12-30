# K016: The kit is public, and says what it does before it does it

Date: 2026-12-30. Status: accepted. Supersedes K014 and ends the private repository of K009.

## Context
An invitation (K014) was one block to paste in a terminal, with a private key in the middle of it and lines
that changed `sudo`, installed packages and started a program. The upstream owner, shown it: "what open ssh key
is that? we need to be VERY CLEAR about what it's doing and how we're providing this information", and "I'd
rather open up GitHub for them to download". A person about to trust an agent with root was asked first to paste
something they could not read.

## Decided
- **The repository is public.** It downloads over https with no account and no key, and installed boxes read
  updates the same way. Only a signed release is taken, as before (K005).
- **The first step is two lines:** `git clone`, and `install/start.sh`. The script says what it is about to do,
  shows the command or the line it would write, and asks before each. Only a typed yes is a yes. `--look`
  changes nothing.
- **The README holds the whole of it:** how to get it, the full prompt, what happens on the computer and in which
  file, what the person is asked for and where each thing is kept, who can see what, and how to take it off.
  `PROMPT.md` is gone, so the prompt is in one place.
- The code that carried an invitation's key (`install/40-console.sh`, `install/on-box`) is taken out.

## Costs
- Anyone can read the kit, its history and these records. The history was searched for keys, addresses and
  private names first.
- Someone who answers no to `sudo` on a server is asked again by the install, which cannot go on without it.

## Turned down
- Keeping the key and explaining it better: a key nobody has to handle needs no explaining.
- One line of `curl … | bash`: it runs before it can be read.
