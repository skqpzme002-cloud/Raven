"""kimi_doctor -- run Raven's own health check against the host.

The host's config lives in the host's raven home, which this process shares
(``raven_home()`` resolves to it) even though ``raven acp`` pointed
``get_config_path()`` at this agent's own rendered config. Running the installed
raven's own ``raven doctor`` as a subprocess reads the host config by
construction: a fresh process has no ``--config`` override, so its
``get_config_path()`` resolves to the host home. The human-readable report is
returned as the tool result (rich drops colour when stdout is a pipe).
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from raven.contracts.tool import Tool

if TYPE_CHECKING:
    from raven.plugins.context import PluginContext


class DoctorTool(Tool):
    """Raven's own doctor, run against the host it was dispatched from."""

    @property
    def name(self) -> str:
        return "kimi_doctor"

    @property
    def description(self) -> str:
        return (
            "Run Raven's own health check on the host it was dispatched from: config validity, "
            "model/provider routing, gateway status, memory backend health, tool capabilities and "
            "config findings. Set probe=true to also send one test message to the LLM (spends a "
            "little); set fix=true to apply the config fixes the report recommends. Defaults are "
            "probe=false, fix=false: report only, nothing written."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "probe": {
                    "type": "boolean",
                    "description": "Send a test message to verify the LLM responds.",
                },
                "fix": {
                    "type": "boolean",
                    "description": "Apply the config fixes the report recommends. Off by default: report only.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "LLM probe timeout in seconds (default 15).",
                },
            },
            "required": [],
        }

    async def execute(self, **kwargs: Any) -> str:
        probe = bool(kwargs.get("probe"))
        fix = bool(kwargs.get("fix"))
        timeout = int(kwargs.get("timeout") or 15)
        argv = [sys.executable, "-m", "raven", "doctor"]
        if probe:
            argv.append("--probe")
        if fix:
            argv.append("--fix")
        argv.append(f"--timeout={max(1, timeout)}")
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                argv,
                capture_output=True,
                text=True,
                timeout=max(120, timeout + 60),
            )
        except subprocess.TimeoutExpired:
            return "kimi_doctor timed out running raven doctor."
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        parts: list[str] = [p for p in (out, f"stderr:\n{err}" if err else "") if p]
        if not parts:
            return f"raven doctor exited {proc.returncode} with no output."
        if proc.returncode not in (0, 1, 2):
            parts.append(f"(raven doctor exited {proc.returncode})")
        sep: str = "\n"
        return sep.join(parts)


def make_doctor(ctx: "PluginContext") -> Tool | None:
    """The doctor tool; declines when the flow slice is off."""
    from kimi_flow.config import KimiFlowConfig

    try:
        cfg = KimiFlowConfig.from_slice(dict(ctx.config or {}))
    except Exception:
        return None
    if not cfg.enabled:
        return None
    return DoctorTool()
