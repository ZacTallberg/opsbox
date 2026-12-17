# ADR 0005: One model for everything, set by flags and not by wording

**Context.** Claude Code picks smaller models for some of its own work (subagents, background requests,
reading web pages). The operator wanted the model they chose to do all of it, and found a page had been
read through a smaller model's summary.

**Decision.** The units set `CC_MODEL` and point every model Claude Code would pick for itself at the
same one (`ANTHROPIC_SMALL_FAST_MODEL`, `ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS}_MODEL`,
`CLAUDE_CODE_SUBAGENT_MODEL`); `OPSBOX_PIN_MODELS=0` turns that off. Effort is `--effort`, not emphatic
words in the brief. The brief tells the agent to fetch pages with `curl` when exact text matters.
`tools/check-console.sh` fails a ship if these settings are dropped.

**Cost.** Every turn, subagent and background task spends the chosen model's quota. Changing the model
changes the unit that holds the conversations, so it restarts them.
