"""The kimi-flow tools: the doctor subprocess and the host-config editor."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FLOW_PKG = REPO / "agents" / "raven-kimi" / "plugins" / "kimi-flow"


@pytest.fixture(scope="module", autouse=True)
def _flow_on_path():
    sys.path.insert(0, str(FLOW_PKG))
    yield
    sys.path.remove(str(FLOW_PKG))


@pytest.fixture()
def doctor_tool():
    from kimi_flow.tools.doctor import DoctorTool

    return DoctorTool()


@pytest.fixture()
def config_tool():
    from kimi_flow.tools.config_tool import ConfigTool

    return ConfigTool()


@pytest.fixture()
def host_home(tmp_path, monkeypatch):
    monkeypatch.setenv("RAVEN_HOME", str(tmp_path / "home"))
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(
        json.dumps(
            {
                "agents": {"defaults": {"model": "test-model", "provider": "custom", "temperature": 0.7}},
                "providers": {
                    "custom": {"apiBase": "https://example.com/v1", "apiKey": "sk-test", "models": ["test-model"]}
                },
            }
        ),
        encoding="utf-8",
    )
    return home / "config.json"


# --- kimi_doctor --------------------------------------------------------------


def test_doctor_passes_flags_and_returns_stdout(doctor_tool, monkeypatch):
    captured = {}

    def fake_run(argv, capture_output, text, timeout):
        captured["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="doctor report\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    out = asyncio.run(doctor_tool.execute(probe=True, fix=True, timeout=20))
    assert out == "doctor report"
    assert captured["argv"] == [sys.executable, "-m", "raven", "doctor", "--probe", "--fix", "--timeout=20"]


def test_doctor_reports_a_timeout(doctor_tool, monkeypatch):
    def fake_run(argv, capture_output, text, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert "timed out" in asyncio.run(doctor_tool.execute())


# --- kimi_config --------------------------------------------------------------


def test_config_get_reads_a_nested_value(config_tool, host_home):
    out = asyncio.run(config_tool.execute(action="get", path="agents.defaults.model"))
    assert out == '"test-model"'


def test_config_get_refuses_a_secret_path(config_tool, host_home):
    out = asyncio.run(config_tool.execute(action="get", path="providers.custom.apiKey"))
    assert out.startswith("error:")
    assert "secret" in out


def test_config_set_writes_and_validates(config_tool, host_home):
    out = asyncio.run(config_tool.execute(action="set", path="agents.defaults.temperature", value="0.2"))
    assert "set agents.defaults.temperature = 0.2" in out
    data = json.loads(host_home.read_text(encoding="utf-8"))
    assert data["agents"]["defaults"]["temperature"] == 0.2


def test_config_set_an_invalid_value_is_refused(config_tool, host_home):
    before = host_home.read_text(encoding="utf-8")
    out = asyncio.run(config_tool.execute(action="set", path="agents.defaults.temperature", value='{"a": 1}'))
    assert out.startswith("error:")
    assert host_home.read_text(encoding="utf-8") == before


def test_config_unset_removes_a_key(config_tool, host_home):
    out = asyncio.run(config_tool.execute(action="unset", path="agents.defaults.temperature"))
    assert "removed agents.defaults.temperature" in out
    data = json.loads(host_home.read_text(encoding="utf-8"))
    assert "temperature" not in data["agents"]["defaults"]


def test_config_get_a_missing_key_is_reported(config_tool, host_home):
    out = asyncio.run(config_tool.execute(action="get", path="agents.defaults.nope"))
    assert out.startswith("error: no key")
