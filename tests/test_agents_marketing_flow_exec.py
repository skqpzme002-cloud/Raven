"""The marketing-flow exec environment and the live-write gate."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PLUGIN_DIR = REPO / "agents" / "raven-marketing" / "plugins" / "marketing-flow"
sys.path.insert(0, str(PLUGIN_DIR))

from marketing_flow.config import MarketingFlowConfig  # noqa: E402
from marketing_flow.tools.exec import LiveWriteGate, _classify, _extra_env  # noqa: E402


def test_extra_env_carries_the_product_roots():
    cfg = MarketingFlowConfig(dmp_root="/dmp", brand_home="/home", publish_dir="/out")
    env = _extra_env(cfg)
    assert env["CLAUDE_PLUGIN_ROOT"] == "/dmp"
    assert env["CLAUDE_MARKETING_HOME"] == "/home"
    assert env["DIGITAL_MARKETING_PRO_PUBLISH_DIR"] == "/out"
    assert env["PYTHONUTF8"] == "1"


def test_classify_names_the_live_write_shapes():
    assert _classify("python scripts/connector_executor.py --execute --brand acme") == "execute"
    assert _classify("python scripts/connector_executor.py --approval-id x") == "execute"
    assert _classify("python scripts/connector_executor.py --prepare-batch plan.json") == "execute"
    assert _classify("python scripts/approval-manager.py --action approve --id x") == "approval"
    assert _classify("python scripts/approval-manager.py --action create-standing --data {}") == "approval"
    assert _classify("python scripts/approval-manager.py --action list-pending") == ""
    assert _classify("ls -la") == ""


@pytest.mark.asyncio
async def test_gate_refuses_without_an_ask_grant():
    gate = LiveWriteGate(mode="ask")
    verdict = await gate.adjudicate(
        "exec", {"command": "python scripts/connector_executor.py --execute"}, session_workdir=None
    )
    assert verdict and "nobody approved it" in verdict


@pytest.mark.asyncio
async def test_gate_ignores_ordinary_commands():
    gate = LiveWriteGate(mode="ask")
    assert await gate.adjudicate("exec", {"command": "python scripts/brand-setup.py"}, session_workdir=None) is None


@pytest.mark.asyncio
async def test_gate_refuses_when_the_answer_is_not_an_affirmative():
    from raven.agent import turn_clock

    gate = LiveWriteGate(mode="ask")

    async def _nope(prompt, choices, conversation_id, timeout_s):
        return "Don't run"

    gate.bind_runtime(type("H2", (), {"direct_ask": staticmethod(_nope)})())
    turn_clock.set_session("conv-1")
    try:
        verdict = await gate.adjudicate(
            "exec", {"command": "python scripts/connector_executor.py --execute"}, session_workdir=None
        )
    finally:
        turn_clock.set_session("")
    assert verdict and "nobody approved it" in verdict


@pytest.mark.asyncio
async def test_gate_runs_after_an_affirmative_answer():
    from raven.agent import turn_clock

    gate = LiveWriteGate(mode="ask")
    answers: list[str] = []

    async def _yes(prompt, choices, conversation_id, timeout_s):
        answers.append(conversation_id)
        return "Run it"

    gate.bind_runtime(type("H", (), {"direct_ask": staticmethod(_yes)})())
    turn_clock.set_session("conv-1")
    try:
        verdict = await gate.adjudicate(
            "exec", {"command": "python scripts/connector_executor.py --execute"}, session_workdir=None
        )
    finally:
        turn_clock.set_session("")
    assert verdict is None
    assert answers == ["conv-1"]


@pytest.mark.asyncio
async def test_gate_off_mode_waves_everything_through():
    gate = LiveWriteGate(mode="off")
    assert (
        await gate.adjudicate(
            "exec", {"command": "python scripts/connector_executor.py --execute"}, session_workdir=None
        )
        is None
    )


def test_the_manifest_declares_exec_and_the_live_write_gate():
    from raven.plugins import PluginManifest

    mf = PluginManifest.from_toml_path(PLUGIN_DIR / "raven-plugin.toml")
    assert mf.id == "marketing-flow"
    assert [t.name for t in mf.contributes.tools] == ["exec"]
    assert [g.name for g in mf.contributes.tool_gates] == ["marketing_live_writes"]


def test_the_registry_builds_exec_and_the_gate_from_the_real_factory(tmp_path):
    from raven.plugins import DiscoveredPlugin, ManifestOrigin, PluginManifest, PluginRegistry
    from raven.plugins.context import ServiceLocator

    mf = PluginManifest.from_toml_path(PLUGIN_DIR / "raven-plugin.toml")
    reg = PluginRegistry()
    reg.activate([DiscoveredPlugin(manifest=mf, source=ManifestOrigin.USER, location=PLUGIN_DIR / "raven-plugin.toml")])
    assert reg.tool_names() == ["exec"]
    assert reg.tool_gate_names() == ["marketing_live_writes"]
    services = ServiceLocator(workspace=tmp_path / "home", user_id="u", agent_id="a")
    built = reg.build_tool(
        "exec",
        config={"enabled": True, "dmpRoot": "/dmp", "brandHome": "/home", "publishDir": "/out"},
        services=services,
    )
    assert built is not None and built.name == "exec"
    gate = reg.build_tool_gate(
        "marketing_live_writes", config={"enabled": True, "approvals": {"mode": "ask"}}, services=services
    )
    assert gate is not None and gate.name == "marketing_live_writes"
