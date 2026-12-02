"""The work folder of a conversation and whether what its reads return is sent (workspace-tools
B2).

- The folder lives in the conversation's memory only: it is never written to the database (a
  path is the person's content, design D7). By default it is the folder `chat` was started
  in, when `check_root` accepts it, for every session of that run until `/workspace off`
  (design B2-10, which revises B2-1); `/workspace <path>` sets another for one session.
- While it is set, `with_workspace` adds the internal server `workspace` (`server.TOOLS`) to
  the policy view every `/plan` and `/agent` reads; without it the tools do not exist.
- Sending (B2-12, owner decision of 2026-11-28, which replaces the consent of D14 and B2-3):
  like OpenCode, a folder that passes `check_root` is read and what `/agent` reads of it goes
  back to the provider without asking. `/workspace send off` stops that for one folder and
  one provider for the rest of the run (in memory, keyed by `server.folder_hmac`); `/workspace
  send on` undoes it. Both are audited (`workspace.send`), never with the path. What is never
  read (D3) is never sent, and an MCP tool's results still ask the loop's own box (A3-14).
  The table `workspace_consents` (migration 011) stays in the schema but is neither read nor
  written any more: a row of an earlier version grants or stops nothing.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
from collections.abc import Mapping
from pathlib import Path

from harness.mcp.config import LoadedConfig
from harness.mcp.plan_run import PlanReport
from harness.storage import repositories as repo
from harness.storage.database import transaction
from harness.workspace.audit import SERVER
from harness.workspace.paths import Root
from harness.workspace.root import check_root
from harness.workspace.server import Folder, WorkspaceServer, folder_hmac

# B2-12: why `/agent` stops before a turn that would carry text of the folder.
SEND_OFF = "not sent: sending is off for this folder"
SEND_PATH_DOMAIN = b"ai-harness/workspace-send-path/v1\n"


def choose(raw: str, *, data_dir: Path, environ: Mapping[str, str],
           vault: Path | None = None) -> Root:
    """`check_root` with the conversation's own vault protected too, when it has one."""
    if vault is not None and not (environ.get("HARNESS_VAULT_ROOT") or "").strip():
        environ = {**environ, "HARNESS_VAULT_ROOT": str(vault)}
    return check_root(raw, data_dir=data_dir, environ=environ)


def with_workspace(config: LoadedConfig, folder: Folder | None, key: bytes, *,
                   writes: bool = True, runs: bool = False) -> LoadedConfig:
    """The policy view of a question: the local list, plus the work folder when one is set.
    `writes=False` (`/agent`): the folder's reads only, so that a plan of the loop naming a
    write is refused as an unknown tool (workspace-write D6)."""
    if folder is None:
        return config
    server = WorkspaceServer(folder, key, writes=writes, runs=runs and writes)
    return dataclasses.replace(config, internal={SERVER: server})


def workspace_steps(report: PlanReport | None) -> list[int]:
    """The positions of the steps of the work folder, whatever their status: with sending
    off, none of them leaves. A refusal says something of the folder too (that a file exists,
    how many lines it has, that it is binary): review of #54, finding 1."""
    if report is None:
        return []
    return [r.position for r in report.steps if r.server == SERVER]


def send_keys(key: bytes, root: Root, provider: str) -> tuple[str, str]:
    """What `/workspace send off` is remembered by, for the run, never the path: the folder's
    keyed hash of its path and identity, and a keyed hash of its path alone, so that off holds
    for the same folder and for another one put at the same path (review of #54, finding 3)."""
    path = str(root.path).encode("utf-8", errors="surrogatepass")
    by_path = hmac.new(key, SEND_PATH_DOMAIN + path, hashlib.sha256).hexdigest()
    return f"{folder_hmac(key, root)}:{provider[:64]}", f"path:{by_path}:{provider[:64]}"


def record_send(conn, key: bytes, root: Root, provider: str, *, state: str,
                session_id) -> None:
    """The audit of `/workspace send on|off` (B2-12): the state and the folder's short keyed
    hash. Nothing else is stored: the state itself lives in the conversation, for the run."""
    assert state in ("on", "off"), state
    with transaction(conn):
        repo.insert_audit(conn, event_type="workspace.send", outcome=state, actor="cli",
                          session_id=session_id,
                          detail=f"folder={folder_hmac(key, root)[:16]};provider={provider[:64]}")
