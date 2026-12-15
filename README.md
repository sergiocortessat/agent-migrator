# agent-migrator

A CLI tool for migrating conversation history between AI coding tools.

## Supported Coding Agents

- **Claude Code** (Anthropic)
- **Codex** (OpenAI)
- **Gemini CLI** (Google)
- **Cursor**
- **OpenCode**

All pairs are supported bidirectionally. Works on macOS, Linux and Windows.

> Originally forked from [builderpepc/agent-migrator](https://github.com/builderpepc/agent-migrator). See [Credits](#credits).

---

## Setup

Requires [uv](https://docs.astral.sh/uv/).

**Install globally** (recommended):

```bash
uv tool install agent-migrator
```

**Or install straight from GitHub:**

```bash
uv tool install git+https://github.com/sergiocortessat/agent-migrator
```

**Or run without installing:**

```bash
uvx agent-migrator
```

---

## Usage

### Interactive

Run from inside a project directory:

```bash
agent-migrator
```

The CLI walks you through:

1. **Tool selection** — choose source and destination.
2. **Conversation selection** — pick conversations to migrate, sorted most-recent-first.
3. **Migration progress** — each conversation is processed in sequence; `Ctrl+C` cancels and rolls back.
4. **Summary** — a results table shows successes and errors.

> **Cursor:** the project path must be a directory that has been opened as a workspace in Cursor at least once.

> **OpenCode subagents:** sessions launched by a subagent are hidden from the list. Use `agent-migrator --include-subagents` to show them (marked with `↳`).

### Non-interactive

Two subcommands expose the same engine for scripting and agentic use. Both accept `--dir <path>` (defaults to cwd) and print JSON to stdout; errors go to stderr as `{"error": "..."}` with exit 1.

**List conversations:**

```bash
agent-migrator list --from claude-code --dir /path/to/project
```

```json
[{"id": "63ec7bb1-...", "name": "pwa-capabilities-demo", "updated_at": "2026-05-21T23:23:00", ...}]
```

**Migrate a conversation:**

```bash
agent-migrator move --from claude-code --to codex --id 63ec7bb1-... --dir /path/to/project
```

```json
[{"source_id": "63ec7bb1-...", "destination_id": "019e51f7-...", "name": "pwa-capabilities-demo"}]
```

Omit `--id` to migrate all conversations for the project. `--id` also accepts the ID of an OpenCode subagent session; to list subagents add `--include-subagents` to `list`. Run `agent-migrator list --help` or `agent-migrator move --help` for full options.

---

## What gets migrated

All pairs support:

| Feature | Status |
|---|---|
| Text messages (user and assistant) | ✓ |
| Tool calls (Read, Write, Edit, Bash, Glob, and equivalents) | ✓ |
| Plan (presented natively in the destination tool's plan UI) | ✓ |

**(Any) → Cursor** and **(Any) → OpenCode** are the exceptions: plans are migrated as context (a document in Cursor, plain assistant text in OpenCode) but are not surfaced in the destination's native plan UI.

**(Any) → Cursor** also requires a server upload to Cursor's `ConvertOALToNAL` endpoint to make all models available. If that fails (e.g. not logged in), the CLI offers a local fallback that provides full context but restricts model selection to Anthropic models.

---

## How it works

Conversations are read into a tool-agnostic normalized format (`TextMessage` and `ToolCallMessage` turns) and written out in the destination format. Each tool is implemented as a `AgentAdapter` subclass in `agent_migrator/agents/`. This decouples all source/destination pairs — adding a new tool requires only a new adapter; all existing migration paths continue to work unchanged.

### OpenCode notes

- **Worktrees:** sessions created in OpenCode worktrees are listed under the main repository, because they share its project.
- **Project ids:** OpenCode can assign more than one project id to the same repo (the id changed between versions); all of them are listed together.
- **Subagents:** each subagent runs as its own session with a parent. They are hidden by default (see `--include-subagents`).
- **Writing** to OpenCode needs the `opencode` binary on your `PATH`, because sessions are imported with `opencode session import`.

### Extensibility

To add support for a new coding agent, implement the `AgentAdapter` interface in `agent_migrator/agents/` and register it in `cli.py`:

```python
class MyAgentAdapter(AgentAdapter):
    name = "My Agent"
    agent_id = "myagent"

    def is_available(self) -> bool: ...
    def list_conversations(self, project_path: Path) -> list[ConversationInfo]: ...
    def read_conversation(self, conv_id: str, project_path: Path) -> Conversation: ...
    def write_conversation(self, conv: Conversation, project_path: Path, *, use_local_backend: bool = False) -> str: ...
    def delete_conversation(self, conv_id: str, project_path: Path) -> None: ...
```

### Storage locations

| Tool | Location |
|---|---|
| **Claude Code** | `~/.claude/projects/<encoded-path>/<session>.jsonl` |
| **Codex** | `~/.codex/sessions/YYYY/MM/DD/rollout-<timestamp>-<id>.jsonl` |
| **Gemini CLI** | `~/.gemini/tmp/<project-slug>/chats/session-<timestamp>-<id>.jsonl` |
| **Cursor** | `state.vscdb` (SQLite) under `~/Library/Application Support/Cursor/User/globalStorage/` (macOS), `~/.config/Cursor/User/globalStorage/` (Linux) or `%APPDATA%/Cursor/User/globalStorage/` (Windows) |
| **OpenCode** | `~/.local/share/opencode/opencode.db` (SQLite; honors `OPENCODE_DB` and `XDG_DATA_HOME`) |

---

## Claude Code failover plugin

[`cc-failover-plugin/`](cc-failover-plugin/README.md) is a Claude Code plugin that migrates your session to another agent automatically when Claude hits a rate limit, billing error or outage.

---

## Development

Clone the repo and run the CLI from source:

```bash
git clone https://github.com/sergiocortessat/agent-migrator
cd agent-migrator
uv run agent-migrator
```

The scripts in [`scripts/`](scripts/) exercise individual adapters (for example `scripts/test_synthetic_migration.py`). To add a new agent, see [docs/adding-new-agents.md](docs/adding-new-agents.md).

---

## Credits

agent-migrator was created by [Troy Gunawardene](https://github.com/builderpepc) ([builderpepc/agent-migrator](https://github.com/builderpepc/agent-migrator)). This fork is maintained by [Sergio Cortessat](https://github.com/sergiocortessat) and adds the OpenCode adapter, macOS support (Cursor Agents Window and native Claude Code paths) and other fixes.

## License

[CC BY-SA 4.0](LICENSE). Derivative works must credit the original author and keep the same license.
