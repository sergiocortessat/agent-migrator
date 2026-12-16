# Running the test scripts

There is no automated test suite or CI. The scripts in [`scripts/`](../scripts/) are run by hand from the repo root with `uv run python <script>`:

| Script | What it does | Touches your real data? |
|---|---|---|
| `scripts/test_cursor_wsl.py` | Checks how Cursor workspaces are found for WSL paths, against a synthetic directory tree. | No |
| `scripts/test_synthetic_migration.py` | Writes one invented conversation (every turn type) to Claude Code, Codex, OpenCode and Cursor, reads it back and prints what survived. | **Yes**: it creates a test session in each installed agent. |
| `scripts/test_codex_adapter.py` | Calls the Codex adapter directly. | **Yes** (`~/.codex`). Its read tests also expect a Codex session that only exists on the original author's machine, so some will fail elsewhere. |

```bash
uv run python scripts/test_cursor_wsl.py
uv run python scripts/test_synthetic_migration.py             # write the test session
uv run python scripts/test_synthetic_migration.py --cleanup   # write it, then delete it
uv run python scripts/test_codex_adapter.py
```

## Configuration

The synthetic and Codex scripts use folders under `~/Documents` by default (`agent-relay-synthetic-test` and `codex-demo`). To change them, copy [`.env.example`](../.env.example) to `.env`, fill in `AGENT_RELAY_TEST_DIR` and `CODEX_DEMO_PROJECT`, and run the scripts with `uv run --env-file .env python scripts/<script>.py`.

## Notes

- Writing to Cursor needs the test folder to have been opened in Cursor at least once; otherwise that step is skipped.
- Writing to OpenCode needs the `opencode` binary on your `PATH`.
- Codex, OpenCode and Cursor are skipped when they are not installed.
