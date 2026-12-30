# K013: Every agent reaches Claude through a relay; Fable first, Opus while it is spent

Date: 2026-12-30. Status: accepted. Brings the upstream console's decisions 0071, 0076, 0078 and 0092 to
this kit.

## Context
A running Claude Code holds the sign-in and the model it started with. So a new sign-in, or a move to a
stand-in model, used to mean starting every chat again, which stops a chat mid-step and its helpers with
it. And the token sat in the environment of every command an agent ran.

## Decided
- `kit/claude-relay.py` runs as root (`opsbox-claude-relay`, 127.0.0.1:7790, `OPSBOX_RELAY_PORT`). The
  launcher points every agent at it with a placeholder in place of the token. At each request it puts in
  the sign-in from `/etc/opsbox/claude.env` and the model in force: `claude-control/console-model`, or the
  one named in `live/model-override` while a stand-in is in. A change of either reaches every chat and
  helper at its next request.
- Its port is closed to every account but root and the agent, by a chain of its own that the
  relay's own unit puts in before it starts, so it never answers without it, also when an earlier kit is
  put back. Bring-up proves that as it does for the console's two ports.
- `OPSBOX_MODEL` and `OPSBOX_FALLBACK_MODEL` reach the relay as full names. The CLI's short ones (`opus`)
  are turned into them by bring-up, and anything else is refused there: Claude's API would refuse it in
  every chat.
- Only the backbone's unit still holds the sign-in, for a chat that starts while the relay is down. The
  bridge and the control service hold none.
- A new box runs `claude-fable-5-2`, with `claude-opus-5-6` as `OPSBOX_FALLBACK_MODEL`. A box that is
  installed already keeps what its `opsbox.env` says. `30-agent.sh verify` tries the stand-in when the
  first model is refused and names the setting to change, since a plan may not include Fable.
- The console draws how much of the week is left (`OPSBOX_FEATURES=usage`).

## Costs
- One more process every chat depends on. It is always started again; when it is down, a chat that
  starts uses the token directly and moves to the relay later.
- An update that changes the relay restarts it, which cuts the answers on their way through it. Claude
  Code asks again.
- The first install of this on a box that has the console leaves its open chats as they are: each moves
  to the relay once, when it is free.
