# K021: An API key and a ChatGPT plan's sign-in are held by a relay; Google's own stays with Google's program

Date: 2026-12-31. Status: accepted. Narrows K017 and does for the other two agents what K013 did for Claude.

## Context
Claude's token has been out of the agent's reach since K013. A Gemini or ChatGPT sign-in was a file in the agent's home, open to
every command the agent ran outside a sandbox: an install script or a test suite could have copied it and used it from anywhere.

What each maker's program supports, read in its documents and source and tried with the pinned versions:

- **Gemini by API key:** the program takes the address of its API from a setting, and sends the key it is given.
- **ChatGPT by API key or plan:** the program takes the address of the models and of ChatGPT from settings, documented for gateways. A
  plan's sign-in is two short-lived tokens and one that renews them. The program renews it itself at OpenAI's sign-in server.
- **Gemini by Google AI plan:** Google's terms keep that sign-in inside Google's program, and the program takes no other holder for it.

## Decided
- **A second relay, `kit/agent-relay.py`**, runs as root on 127.0.0.1:7789 (`opsbox-agent-relay`), open to root and the agent's
  account only. It holds the sign-in in `/etc/opsbox/agent-signin/` (root, 700) and puts it into each request. The agent's
  home holds a placeholder. It passes on requests for models and what the program asks about its account, and refuses
  the rest: a ChatGPT sign-in would also open the person's own conversations.
- **Codex itself renews a plan's sign-in**, run by root on a copy beside root's own, before it ends and when OpenAI refuses it. The kit
  never speaks to OpenAI's sign-in server.
  The new one takes the old one's place in one step, also after a power cut or a full disk. Giving a sign-in back, and a bring-up
  that restarts the relay, wait for a renewal to end.
- **It answers the agent's programs, not a web page.** A page open in a browser on the box could send requests to the relay too.
  A request that a browser made, or that comes without the placeholder, gets nothing.
- **It proves itself on each box, or goes back.** Taking a sign-in over ends with one real question through the
  relay. When that is not answered, for any reason, the sign-in returns to the agent's home, chats go on as before, and
  `opsbox-doctor` says which way is in force and why. So a real account decides on the box it is used on.
- **It is the last step** of a sign-in and of a kit install, after the install has said it is complete. A sign-in that works is never moved by an install that then fails.
- **A Google plan sign-in is left where it is.** What stands around it: the file is closed to other accounts, automatic mode's
  sandbox hides the home folder from commands, and the action hook refuses a command or a file read that names a sign-in file.

## Consequences
- The agent can still *use* the sign-in through the relay, and has root through `sudo`. What ends is a sign-in lying in
  its home for anything it runs to pick up. This is what K013 gives Claude's.
- One more process those chats depend on. systemd starts it again when it stops.
- `sudo opsbox-setup agent release` puts the sign-in back in the home and keeps it there. It comes before going back by hand to a
  kit older than this one, which looks only there.
- A ChatGPT workspace that OpenAI serves from servers of its own stays with Codex.

## Proven, and not
`tools/test_agent_relay.py` and `tools/test_agent_bridge.py` run the pinned programs against stand-in servers: an API key
for each, and a plan with its renewal, a refusal in the middle of a question, a cut in the middle of the move and the way back. On whole
Ubuntu machines with API keys: a new install, an update from r2026.12.31.7, a restart, a change of agent, the backup and the uninstall. No real
ChatGPT plan has been through it. Three things there only a real one can show, and the question at the end of the move meets
the first two: whether OpenAI's front door takes requests from the relay, whether answers come over HTTPS as they do over a
socket, and whether a renewal by root's copy ends a program that is still running with the earlier sign-in.

## Turned down
- **Google's plan sign-in in the relay:** against Google's terms, and no setting for it.
- **Codex's own rule that denies reading a file** (`requirements.toml`): it stops the program from starting without prompts.
- **An account of its own for the makers' programs:** every command of the agent would run as that account too.
