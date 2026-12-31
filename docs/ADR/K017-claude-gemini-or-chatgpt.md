# K017: Claude, Gemini or ChatGPT: each maker's own program behind one console

Date: 2026-12-31. Status: accepted. Narrows K013 to Claude. Where the two sign-ins are kept: K021.

## Context
The kit was made for Claude Code from the install prompt down to how the page tells that a chat is at work. The next
person to be sent it uses Gemini. The upstream owner: "get it working agnostic for gemini Claude or chatgpt". A box
whose install Gemini can run but whose console then asks for a Claude subscription is not that.

The console starts `claude` in a terminal, reads its status line, and reads the record it writes of each conversation. Some
three hundred checks hold that reading in place.

## Decided
- **One console, unchanged. A bridge stands where `claude` does.** `kit/agent-bridge.py` takes Claude Code's arguments, draws the
  lines the console reads, writes the same record, and drives the maker's own program: Google's Antigravity CLI over `agy
  acp`, OpenAI's Codex CLI over its app server. Both are interfaces those makers document for other programs, and Google's
  terms allow them by name. Every request is made by the maker's own program.
- **What differs is one list**, `kit/agents.sh`: program, pinned version, models, the name of its instruction file, where its hooks live.
- **The agent is a setting, and changes in one command**, `sudo opsbox-setup agent use <agent>`. The new one must answer a real question
  before the console moves. Chats carry over: the first time an agent opens a chat it did not hold, it is given the end of the record.
- **The same promises for all three.** Every command is in the action log before it runs, and the few that cannot be undone
  are refused, by each maker's own hooks. Those hooks let a command through if they cannot start, so the doctor runs them.
- **Permission modes mean the same thing.** Without prompts, no sandbox and no questions. In automatic mode, the maker's sandbox and
  its judgement, with a card on the page for what a person must allow.
- **The programs are pinned and checked by hash** like everything else the kit downloads, and do not update themselves.

## Costs
- A Google AI plan's sign-in is a file in the agent's home, which the agent can read. The others are behind a relay (K013, K021).
  [SECURITY](../SECURITY.md) says so plainly.
- A second account that takes over when the first is spent is Claude's only. Google's terms forbid pooling accounts. The other
  two fall back to a second model of the same account.
- They are left out of backups, so a restored box signs in again.
- Two more programs whose updates must be proven: `tools/check-agents.sh` runs both against stand-in servers.

## Turned down
- **Gemini or GPT models inside Claude Code**, through a translating proxy: neither subscription may be used that way.
- **Each maker's API with an agent of our own:** the person would pay by the token on top of the plan they have, and the kit would
  own an agent.
- **A second and third screen reader** for their terminal programs: what they draw changes weekly and is documented nowhere.
- **One chat shared by three agents at once:** which one is answering would have to be shown on every message. The box has one agent at a time.
