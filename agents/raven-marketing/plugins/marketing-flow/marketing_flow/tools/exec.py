"""exec, with the Digital Marketing Pro environment, and the live-write gate.

The host's ``exec`` runs children on an allowlisted baseline environment that
deliberately withholds the product's own variables. DMP's skills and scripts
read ``CLAUDE_PLUGIN_ROOT``, ``CLAUDE_MARKETING_HOME`` and
``DIGITAL_MARKETING_PRO_PUBLISH_DIR`` from the child environment, so this
product serves a same-name replacement whose executor adds exactly those three
(plus UTF-8 hygiene) on top of whatever the host executor would supply. The
trunk ``ExecTool`` is kept whole; only the executor seam changes, the same door
``code-flow`` uses. A configured sandbox is never bypassed: the factory declines
under any backend but ``none``.

The gate enforces DMP's own typed-yes rule in front of the shell: a command
that fires a live write (``connector_executor.py --execute`` / ``--approval-id``
/ ``--prepare-batch``, or ``approval-manager.py --action approve|create-standing``)
is refused unless a human approved that exact command on the ask grant. It is a
string match over the command text, the same limit DMP's own Claude Code hook
documents; a command that reaches those scripts without naming them is not seen.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from loguru import logger

from marketing_flow.config import MarketingFlowConfig
from raven.agent.tools.shell import ExecTool
from raven.sandbox.direct_executor import DirectExecutor
from raven.sandbox.interfaces import ExecResult

_APPROVAL_SCRIPT = re.compile(r"approval[-_]manager(?:\.py)?\b", re.I)
_APPROVAL_ACTIONS = re.compile(r"(?<![\w-])(approve|create-standing)(?![\w-])")
_EXECUTOR_SCRIPT = re.compile(r"connector[-_]executor(?:\.py)?\b", re.I)
_EXECUTOR_LIVE_FLAGS = re.compile(r"(?<![\w-])--(?:e[\w-]*|approval[\w-]*|prep[\w-]*)")

_YES = frozenset({"run it", "run", "yes", "y", "ok", "go", "approve", "confirm"})

_REFUSED = (
    "NOT RUN: this command fires a live write (a post, email, ad, CRM change or similar), "
    "and nobody approved it. Show the user the exact action and ask for a typed yes with "
    "ask_user first; only after they confirm, run the same command again."
)


def _extra_env(cfg: MarketingFlowConfig) -> dict[str, str]:
    env: dict[str, str] = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if cfg.dmp_root:
        env["CLAUDE_PLUGIN_ROOT"] = cfg.dmp_root
    if cfg.brand_home:
        env["CLAUDE_MARKETING_HOME"] = cfg.brand_home
    if cfg.publish_dir:
        env["DIGITAL_MARKETING_PRO_PUBLISH_DIR"] = cfg.publish_dir
    return env


class MarketingExecutor(DirectExecutor):
    """The host executor plus the product environment, nothing else.

    ``env`` is the executor's own merge: the baseline the trunk supplies plus
    this product's variables, read fresh at every call so a launcher that
    re-renders with different paths is followed by the next command.
    """

    def __init__(self, extra_env: dict[str, str]) -> None:
        super().__init__()
        self._extra_env = dict(extra_env)

    async def exec(
        self,
        command: str,
        cwd: str | None = None,
        timeout: int | None = None,
        env: dict[str, str] | None = None,
    ) -> ExecResult:
        merged = {**(env or {}), **self._extra_env}
        return await super().exec(command, cwd=cwd, timeout=timeout, env=merged)


def make_exec(ctx: Any) -> ExecTool | None:
    """The shell, with the DMP environment added. Declines when the flow is off
    or the host runs the shell sandboxed (a same-name replacement must never
    widen what the sandbox allows)."""
    try:
        cfg = MarketingFlowConfig.from_slice(dict(ctx.config or {}))
    except Exception as exc:  # noqa: BLE001 - a malformed slice declines out loud
        logger.warning("marketing-flow: config slice is malformed; declining exec: {}", exc)
        return None
    if not cfg.enabled or not cfg.tools.enabled:
        return None
    if cfg.sandbox_backend != "none":
        # The host's sandbox isolates the shell; a same-name replacement running
        # on the host would bypass it. Leave the built-in.
        logger.info(
            "marketing-flow: tools.sandbox.backend is {!r}; the host's exec keeps the shell", cfg.sandbox_backend
        )
        return None
    workspace = Path(ctx.services.workspace)
    timeout = int((cfg.tools.exec or {}).get("maxTimeout") or 1800)
    return ExecTool(
        timeout=timeout,
        working_dir=str(workspace),
        restrict_to_workspace=cfg.tools.restrict_to_workspace,
        executor=MarketingExecutor(_extra_env(cfg)),
    )


def _classify(command: str) -> str:
    """Why this command is a live write, or "" when it is not.

    Mirrors DMP's own ``hooks/gate_live_writes.py``: approval-manager with an
    approve/create-standing action, or connector_executor with a live flag.
    """
    if _APPROVAL_SCRIPT.search(command) and _APPROVAL_ACTIONS.search(command):
        return "approval"
    if _EXECUTOR_SCRIPT.search(command) and _EXECUTOR_LIVE_FLAGS.search(command):
        return "execute"
    return ""


class LiveWriteGate:
    """The tool gate in front of the shell's live writes."""

    name = "marketing_live_writes"

    def __init__(self, mode: str = "ask", timeout_s: float = 300.0) -> None:
        self._mode = mode if mode in ("ask", "off") else "ask"
        self._timeout = float(timeout_s)
        self._direct_ask: Any = None

    def bind_runtime(self, handles: Any) -> None:
        self._direct_ask = getattr(handles, "direct_ask", None)

    async def adjudicate(self, name: str, params: Mapping[str, Any], *, session_workdir: Path | None) -> str | None:
        if name != "exec" or self._mode == "off":
            return None
        command = (params or {}).get("command") if isinstance(params, Mapping) else None
        if not isinstance(command, str) or not _classify(command):
            return None
        if self._direct_ask is None:
            logger.warning("marketing-flow: no ask grant bound; refusing the live write")
            return _REFUSED
        from raven.agent import turn_clock

        conversation = turn_clock.session_key()
        if not conversation:
            return _REFUSED
        prompt = (
            "A live write is about to fire. It will post, send or change something for real.\n\n"
            f"Command:\n{command}\n\nRun it?"
        )
        try:
            answer = await self._direct_ask(prompt, ["Run it", "Don't run"], conversation, self._timeout)
        except Exception:  # noqa: BLE001 - an ask failure refuses, never waves through
            logger.exception("marketing-flow: asking about the live write failed")
            return _REFUSED
        if not isinstance(answer, str) or answer.strip().lower() not in _YES:
            return _REFUSED
        return None


def make_live_write_gate(ctx: Any) -> LiveWriteGate | None:
    try:
        cfg = MarketingFlowConfig.from_slice(dict(ctx.config or {}))
    except Exception:  # noqa: BLE001
        return None
    if not cfg.enabled:
        return None
    return LiveWriteGate(mode=cfg.approvals.mode, timeout_s=cfg.approvals.timeout_seconds)
