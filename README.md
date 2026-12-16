# agent-relay

A CLI tool for migrating conversation history between AI coding tools.

Install it from PyPI as **`session-relay`**; the command you run is **`agent-relay`**.

## Supported Coding Agents

- **Claude Code** (Anthropic)
- **Codex** (OpenAI)
- **Gemini CLI** (Google)
- **Cursor**
- **OpenCode**

All pairs are supported bidirectionally. Works on macOS, Linux and Windows.

> Originally forked from [agent-migrator by builderpepc](https://github.com/builderpepc/agent-migrator). See [Credits](#credits).

---

## Setup

Requires [uv](https://docs.astral.sh/uv/).

**Install globally** (recommended):

```bash
uv tool install session-relay
```

The package is published on PyPI as `session-relay`. It installs the command **`agent-relay`**, which is what you run afterwards.

**Or install straight from GitHub:**

```bash
uv tool install git+https://github.com/sergiocortessat/agent-relay
```

**Or run without installing:**

```bash
uvx session-relay
```

---

## Usage

### Interactive

Run from inside a project directory:

```bash
agent-relay
```

The CLI walks you through:

1. **Tool selection** — choose source and destination.
2. **Conversation selection** — pick conversations to migrate, sorted most-recent-first.
3. **Migration progress** — each conversation is processed in sequence; `Ctrl+C` cancels and rolls back.
4. **Summary** — a results table shows successes and errors.

> **Cursor:** the project path must be a directory that has been opened as a workspace in Cursor at least once.

> **OpenCode subagents:** sessions launched by a subagent are hidden from the list. Use `agent-relay --include-subagents` to show them (marked with `↳`).

### Non-interactive

Two subcommands expose the same engine for scripting and agentic use. Both accept `--dir <path>` (defaults to cwd) and print JSON to stdout; errors go to stderr as `{"error": "..."}` with exit 1.

**List conversations:**

```bash
agent-relay list --from claude-code --dir /path/to/project
```

```json
[{"id": "63ec7bb1-...", "name": "pwa-capabilities-demo", "updated_at": "2026-05-21T23:23:00", ...}]
```

**Migrate a conversation:**

```bash
agent-relay move --from claude-code --to codex --id 63ec7bb1-... --dir /path/to/project
```

```json
[{"source_id": "63ec7bb1-...", "destination_id": "019e51f7-...", "name": "pwa-capabilities-demo"}]
```

Omit `--id` to migrate all conversations for the project. `--id` also accepts the ID of an OpenCode subagent session; to list subagents add `--include-subagents` to `list`. Run `agent-relay list --help` or `agent-relay move --help` for full options.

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

Conversations are read into a tool-agnostic normalized format (`TextMessage` and `ToolCallMessage` turns) and written out in the destination format. Each tool is implemented as a `AgentAdapter` subclass in `agent_relay/agents/`. This decouples all source/destination pairs — adding a new tool requires only a new adapter; all existing migration paths continue to work unchanged.

### Cursor notes

- **Quit Cursor completely before migrating to it** (`Cmd+Q`, not just closing the window). Cursor keeps its state in memory and rewrites it on its own schedule, so a conversation written while it is open can be overwritten and never appear in the sidebar. agent-relay now refuses to write to, or delete from, Cursor while it is running.
- Open the project folder in Cursor at least once first, so Cursor has a workspace for it.

### OpenCode notes

- **Worktrees:** sessions created in OpenCode worktrees are listed under the main repository, because they share its project.
- **Project ids:** OpenCode can assign more than one project id to the same repo (the id changed between versions); all of them are listed together.
- **Subagents:** each subagent runs as its own session with a parent. They are hidden by default (see `--include-subagents`).
- **Writing** to OpenCode needs the `opencode` binary on your `PATH`, because sessions are imported with `opencode session import`.

### Codex notes

- **Sessions written to Codex may not show up in its session list.** Newer Codex versions (the desktop app, and the CLI bundled with it) list conversations from their own database (`~/.codex/state_5.sqlite`), not by scanning `~/.codex/sessions/`. agent-relay writes only the rollout file, so the session is not registered there.
- **You can still open it by id:** `codex resume <session-id>`. It will not appear in `codex resume --all`.
- Tested once, with Codex `0.178.0-alpha.5` (the CLI bundled in the ChatGPT app) on macOS: absent from the `--all` list, opened correctly by id. Other versions, and the Codex desktop interface itself, have not been checked.
- Reading *from* Codex is not affected.

### Extensibility

To add support for a new coding agent, implement the `AgentAdapter` interface in `agent_relay/agents/` and register it in `cli.py`:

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
git clone https://github.com/sergiocortessat/agent-relay
cd agent-relay
uv run agent-relay
```

To add a new agent, see [docs/adding-new-agents.md](docs/adding-new-agents.md). To run the test scripts, see [docs/testing.md](docs/testing.md).

---

## Credits

agent-relay is based on [agent-migrator](https://github.com/builderpepc/agent-migrator), created by [Troy Gunawardene](https://github.com/builderpepc). It is maintained by [Sergio Cortessat](https://github.com/sergiocortessat) and adds the OpenCode adapter, macOS support (Cursor Agents Window and native Claude Code paths) and other fixes.

Thanks also to [craynic](https://github.com/craynic), who contributed to the original project the fix that lets Cursor find workspaces opened through WSL.

## License

[CC BY-SA 4.0](LICENSE). Derivative works must credit the original author and keep the same license.
