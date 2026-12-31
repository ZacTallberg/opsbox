# K019: An update finishes by itself, or goes back whole

Date: 2026-12-31. Status: accepted.

## Context
`opsbox-update --to` ran in the window that asked for it: the app, then the kit. On a test box the connection
dropped between the two. The box's repository went back to the old version and said all of it had, while the new
app stayed live on the old kit. A chat that updates its own box is in the same place: a kit that changes the tmux
unit ends that chat, and the update with it.

## Decided
- **Taking a version is a systemd job of its own** (`opsbox-update-<time>`). The window follows its log and gives
  its exit code; closing the window changes nothing. Logs are kept 30 days in the agent's `~/work/.update/`.
- **If the kit half does not go in, the app goes back too** (`tools/ship-console.sh back`): to the image that was
  live before, and only while the live one is this update's.

## Consequences
- The update that brings this in still runs the old way, since the old command is what takes it.
- `OPSBOX_UPDATE_HERE=1` runs it in place (its own check does).
