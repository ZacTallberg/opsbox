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
