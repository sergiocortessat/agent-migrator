from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent_relay.agents.base import AgentAdapter
from agent_relay.models import (
    Conversation,
    ConversationInfo,
    StandardToolName,
    TextMessage,
    ToolCallMessage,
)

# OpenCode native tool names → standard interchange names.
_OC_TO_STANDARD: dict[str, str] = {
    "shell":    StandardToolName.BASH,
    "read":     StandardToolName.READ,
    "write":    StandardToolName.WRITE,
    "edit":     StandardToolName.EDIT,
    "glob":     StandardToolName.GLOB,
    "grep":     StandardToolName.GREP,
    "fetch":    StandardToolName.WEB_FETCH,
    "webFetch": StandardToolName.WEB_FETCH,
    "todoWrite": StandardToolName.TODO_WRITE,
    "todoRead":  StandardToolName.TODO_READ,
}

# Standard interchange names → OpenCode native tool names.
_STANDARD_TO_OC: dict[str, str] = {v: k for k, v in _OC_TO_STANDARD.items()}

# session_part types that carry no portable meaning and are dropped on read.
_SKIP_PART_TYPES: frozenset[str] = frozenset({"reasoning"})


def _content_item_to_turn(item: dict, ts) -> "TextMessage | ToolCallMessage | None":
    """Convert one assistant content item (a text or tool entry) to a normalized turn.

    The same shape appears in two places: as a `session_part` row, and inline in
    `session_message.data["content"]`. Returns None for items that carry no
    portable meaning (e.g. reasoning) or are empty.
    """
    itype = item.get("type")
    if itype in _SKIP_PART_TYPES:
        return None
    if itype == "text":
        text = (item.get("text") or "").strip()
        return TextMessage(role="assistant", text=text, timestamp=ts) if text else None
    if itype == "tool":
        tool_name = item.get("name", "")
        state = item.get("state") or {}
        tool_input = state.get("input") or {}
        result_str = ""
        for c in state.get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text":
                result_str = c.get("text", "")
                break
        return ToolCallMessage(
            name=_OC_TO_STANDARD.get(tool_name, tool_name),
            input=tool_input if isinstance(tool_input, dict) else {},
            result=result_str,
            timestamp=ts,
        )
    return None


def _oc_db_path() -> Path:
    """Return the path to opencode.db, respecting OPENCODE_DB and XDG_DATA_HOME."""
    custom = os.environ.get("OPENCODE_DB")
    if custom:
        return Path(custom)
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "opencode" / "opencode.db"
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or ""
        return Path(base) / "opencode" / "opencode.db"
    # Linux and macOS both default to ~/.local/share/opencode/
    return Path.home() / ".local" / "share" / "opencode" / "opencode.db"


def _oc_binary() -> str | None:
    return shutil.which("opencode")


def _ms_to_dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def _dt_to_ms(dt: datetime | None) -> int:
    if dt is None:
        return int(time.time() * 1000)
    return int(dt.timestamp() * 1000)


def _now_ms() -> int:
    return int(time.time() * 1000)


class OpenCodeAdapter(AgentAdapter):
    name = "OpenCode"
    agent_id = "opencode"

    # Subagent sessions (parent_id set) are hidden unless this is turned on
    # (CLI: --include-subagents).
    include_subagents = False

    def is_available(self) -> bool:
        return _oc_db_path().exists()

    # ------------------------------------------------------------------
    # list_conversations — reads session_v2 directly (fast, metadata only)
    # ------------------------------------------------------------------

    def list_conversations(self, project_path: Path) -> list[ConversationInfo]:
        # Sessions are matched by project, not just directory: worktree sessions
        # store the worktree path as `directory`, and OpenCode can assign several
        # project ids to one repo (the id changed between 2.5.0 and 2.5.1).
        db = _oc_db_path()
        if not db.exists():
            return []
        directory = str(Path(project_path).expanduser().resolve())
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
                rows = con.execute(
                    """
                    SELECT s.id, s.title, s.time_created, s.time_updated,
                           COUNT(m.id) AS msg_count, s.parent_id
                    FROM session_v2 s
                    LEFT JOIN session_message m
                           ON m.session_id = s.id AND m.type = 'user'
                    WHERE (s.directory = ?
                           OR s.project_id IN (SELECT id FROM project WHERE worktree = ?))
                      AND s.time_archived IS NULL
                      AND (? OR s.parent_id IS NULL)
                    GROUP BY s.id
                    ORDER BY s.time_updated DESC
                    """,
                    (directory, directory, int(self.include_subagents)),
                ).fetchall()
        except Exception:
            return []

        infos: list[ConversationInfo] = []
        for sid, title, tc, tu, msg_count, parent_id in rows:
            name = title or sid[:12]
            if parent_id:
                name = f"↳ {name}"  # subagent session
            infos.append(ConversationInfo(
                id=sid,
                name=name,
                updated_at=_ms_to_dt(tu),
                created_at=_ms_to_dt(tc),
                message_count=msg_count or 0,
                size_bytes=0,
                source_agent="opencode",
            ))
        return infos

    # ------------------------------------------------------------------
    # read_conversation — reads session_message + session_part via SQLite
    # ------------------------------------------------------------------

    def read_conversation(self, conv_id: str, project_path: Path) -> Conversation:
        db = _oc_db_path()
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
            row = con.execute(
                "SELECT title, directory, time_created, time_updated, model "
                "FROM session_v2 WHERE id = ?",
                (conv_id,),
            ).fetchone()
            if not row:
                raise FileNotFoundError(f"OpenCode session not found: {conv_id}")
            title, _directory, tc, tu, model_json = row

            messages = con.execute(
                "SELECT id, type, time_created, data "
                "FROM session_message WHERE session_id = ? ORDER BY seq",
                (conv_id,),
            ).fetchall()

            parts_rows = con.execute(
                "SELECT message_id, ordinal, type, data "
                "FROM session_part WHERE session_id = ? ORDER BY message_id, ordinal",
                (conv_id,),
            ).fetchall()

        # Group parts by message_id.
        parts_by_msg: dict[str, list[tuple]] = {}
        for msg_id, ordinal, ptype, pdata_str in parts_rows:
            parts_by_msg.setdefault(msg_id, []).append((ordinal, ptype, pdata_str))

        turns: list = []
        for msg_id, msg_type, time_created, msg_data_str in messages:
            ts = _ms_to_dt(time_created)
            msg_data = json.loads(msg_data_str)

            if msg_type == "user":
                text = msg_data.get("text", "").strip()
                if text:
                    turns.append(TextMessage(role="user", text=text, timestamp=ts))

            elif msg_type == "assistant":
                parts = sorted(parts_by_msg.get(msg_id, []), key=lambda p: p[0])
                if parts:
                    items = [{**json.loads(pdata_str), "type": ptype}
                             for _ordinal, ptype, pdata_str in parts]
                else:
                    # Sessions written by `opencode session import` (including ours)
                    # have no session_part rows; the content lives inline in the message.
                    items = [i for i in (msg_data.get("content") or []) if isinstance(i, dict)]
                for item in items:
                    turn = _content_item_to_turn(item, ts)
                    if turn is not None:
                        turns.append(turn)

        model_str: str | None = None
        if model_json:
            try:
                model_str = json.loads(model_json).get("id")
            except Exception:
                pass

        info = ConversationInfo(
            id=conv_id,
            name=title or conv_id[:12],
            updated_at=_ms_to_dt(tu),
            created_at=_ms_to_dt(tc),
            message_count=sum(1 for t in turns if isinstance(t, TextMessage)),
            size_bytes=0,
            source_agent="opencode",
        )
        return Conversation(info=info, turns=turns, model=model_str)

    # ------------------------------------------------------------------
    # write_conversation — builds export JSON, delegates to `opencode session import`
    # ------------------------------------------------------------------

    def write_conversation(
        self,
        conv: Conversation,
        project_path: Path,
        *,
        use_local_backend: bool = False,
    ) -> str:
        binary = _oc_binary()
        if not binary:
            raise RuntimeError(
                "opencode binary not found in PATH. "
                "Install OpenCode (https://opencode.ai) to migrate conversations to it."
            )

        directory = str(Path(project_path).expanduser().resolve())
        title = conv.info.name or "Migrated conversation"
        now_ms = _now_ms()
        session_id = "ses_" + uuid.uuid4().hex[:22]
        model_ref = {"id": conv.model or "claude-sonnet-4-6", "providerID": "anthropic"}

        messages: list[dict] = []
        for turn in conv.turns:
            msg_id = f"msg_{uuid.uuid4().hex[:20]}"
            ts_ms = _dt_to_ms(turn.timestamp)

            if isinstance(turn, TextMessage):
                if turn.role == "user":
                    messages.append({
                        "id": msg_id,
                        "type": "user",
                        "time": {"created": ts_ms},
                        "text": turn.text,
                    })
                else:
                    messages.append({
                        "id": msg_id,
                        "type": "assistant",
                        "time": {"created": ts_ms, "completed": ts_ms},
                        "agent": "build",
                        "model": model_ref,
                        "content": [{"type": "text", "text": turn.text}],
                        "finish": "stop",
                    })

            elif isinstance(turn, ToolCallMessage):
                if turn.name == StandardToolName.EXIT_PLAN_MODE:
                    # Plans have no native equivalent in OpenCode; emit as assistant text.
                    plan_text = turn.input.get("plan", "")
                    if plan_text:
                        messages.append({
                            "id": msg_id,
                            "type": "assistant",
                            "time": {"created": ts_ms, "completed": ts_ms},
                            "agent": "build",
                            "model": model_ref,
                            "content": [{"type": "text", "text": plan_text}],
                            "finish": "stop",
                        })
                    continue

                oc_name = _STANDARD_TO_OC.get(turn.name, turn.name)
                # ToolStateCompleted.content requires NonEmptyArray — always include at least a placeholder.
                result_content = (
                    [{"type": "text", "text": turn.result}]
                    if turn.result
                    else [{"type": "text", "text": "(no output)"}]
                )
                messages.append({
                    "id": msg_id,
                    "type": "assistant",
                    "time": {"created": ts_ms, "completed": ts_ms},
                    "agent": "build",
                    "model": model_ref,
                    "content": [{
                        "type": "tool",
                        "id": f"call_{uuid.uuid4().hex[:24]}",
                        "name": oc_name,
                        "time": {"created": ts_ms, "completed": ts_ms},
                        "state": {
                            "status": "completed",
                            "input": turn.input or {},
                            "content": result_content,
                        },
                    }],
                    "finish": "tool-calls",
                })

        export_data = {
            "info": {
                "id": session_id,
                "projectID": "global",
                "cost": 0,
                "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                "title": title,
                "location": {"directory": directory},
                "model": model_ref,
                "time": {"created": now_ms, "updated": now_ms},
            },
            "messages": messages,
        }

        # Write to a temp file and hand off to the CLI.
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as fh:
            json.dump(export_data, fh, ensure_ascii=False)
            tmp_path = fh.name

        before_ms = _now_ms()
        try:
            proc = subprocess.run(
                [binary, "session", "import", tmp_path, "--directory", directory],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"opencode session import failed (exit {proc.returncode}): "
                    f"{proc.stderr.strip() or proc.stdout.strip()}"
                )
        finally:
            Path(tmp_path).unlink(missing_ok=True)

        # Retrieve the session ID assigned by OpenCode.
        db = _oc_db_path()
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
                row = con.execute(
                    "SELECT id FROM session_v2 "
                    "WHERE directory = ? AND time_created >= ? "
                    "ORDER BY time_created DESC LIMIT 1",
                    (directory, before_ms - 2000),
                ).fetchone()
        except Exception:
            row = None

        return row[0] if row else session_id

    # ------------------------------------------------------------------
    # delete_conversation — delegates to `opencode session delete`
    # ------------------------------------------------------------------

    def delete_conversation(self, conv_id: str, project_path: Path) -> None:
        binary = _oc_binary()
        if binary:
            try:
                subprocess.run(
                    [binary, "session", "delete", conv_id],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except Exception:
                pass
            return

        # Fallback when binary is absent: direct SQLite delete.
        # Foreign-key cascades remove session_message and session_part rows.
        db = _oc_db_path()
        if db.exists():
            try:
                with sqlite3.connect(str(db)) as con:
                    con.execute("PRAGMA foreign_keys = ON")
                    con.execute("DELETE FROM session_v2 WHERE id = ?", (conv_id,))
            except Exception:
                pass
