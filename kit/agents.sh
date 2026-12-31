# shellcheck shell=bash disable=SC2034
# Which agent this box runs, and what is different about each (docs/ADR/K017). Source it; it only defines
# functions. The install steps, the bring-up and the opsbox-* commands all read these facts from here, so
# a maker's program, model or folder is written in one place.
#   agent_facts claude|gemini|chatgpt     sets AI_* below; anything else is refused
#   agent_model NAME VALUE                VALUE when it is a model of this agent's maker, else says why not
#   agent_env                             this agent's program, as every part of the kit starts it
OPSBOX_AGENTS="claude gemini chatgpt"

agent_facts() {
  AI="${1:-claude}"
  case "$AI" in
    claude)
      AI_LABEL=Claude AI_MAKER=Anthropic AI_PROG="Claude Code" AI_CMD=claude AI_PIN=claude-code
      AI_BIN=/usr/bin/claude AI_BRIDGE="" AI_BRIEF=CLAUDE.md AI_DIR=.claude AI_HOOKS=/etc/claude-code/managed-settings.json
      AI_MODEL=claude-fable-5-2 AI_SPARE=claude-opus-5-6 AI_LIKE="claude-opus-5-6"
      AI_REVOKE="claude.ai, Settings, Claude Code" ;;
    gemini)
      AI_LABEL=Gemini AI_MAKER=Google AI_PROG="Antigravity CLI" AI_CMD=agy AI_PIN="agy-$(agent_arch)"
      AI_BIN=/usr/local/bin/agy AI_BRIDGE=/usr/local/lib/opsbox/agent-gemini AI_BRIEF=AGENTS.md AI_DIR=.gemini AI_HOOKS=.gemini/config/hooks.json
      AI_MODEL=gemini-4-neon-high AI_SPARE=gemini-4-hydrogen-high AI_LIKE="gemini-4-hydrogen-high"
      AI_REVOKE="myaccount.google.com/connections" ;;
    chatgpt)
      AI_LABEL=ChatGPT AI_MAKER=OpenAI AI_PROG="Codex CLI" AI_CMD=codex AI_PIN="codex-$(agent_arch)"
      AI_BIN=/usr/local/bin/codex AI_BRIDGE=/usr/local/lib/opsbox/agent-chatgpt AI_BRIEF=AGENTS.md AI_DIR=.codex AI_HOOKS=/etc/codex/hooks.json
      AI_MODEL=gpt-6.3-astra AI_SPARE=gpt-6.2-sol AI_LIKE="gpt-6.2-sol"
      AI_REVOKE="chatgpt.com, Settings, Security, Log out of all devices" ;;
    *) echo "FATAL: OPSBOX_AGENT is '$AI'; it is one of: $OPSBOX_AGENTS" >&2; return 1 ;;
  esac
}

agent_arch() { dpkg --print-architecture 2>/dev/null || case "$(uname -m)" in x86_64) echo amd64 ;; aarch64|arm64) echo arm64 ;; *) uname -m ;; esac; }

agent_model() {
  case "$AI:$2" in
    *:) return 0 ;;
    *:*[!a-z0-9.-]*) ;;
    claude:claude-*|gemini:gemini-*|chatgpt:gpt-*) echo "$2"; return 0 ;;
  esac
  echo "FATAL: $1=$2 is not one of $AI_LABEL's models by its full name (like $AI_LIKE)" >&2
  return 1
}

# The two makers' own settings that hold for every start of their program on a server: the sign-in in a
# file of the agent's own (there is no keyring), and the version the kit pinned.
agent_env() {
  case "$AI" in gemini) echo "AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1 AGY_CLI_DISABLE_AUTO_UPDATE=1" ;; esac
}
