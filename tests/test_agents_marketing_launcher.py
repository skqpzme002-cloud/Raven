"""The raven-marketing launcher: content provisioning, mounts, modes, identity."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
RUN_PY = REPO / "agents" / "raven-marketing" / "run.py"

sys.path.insert(0, str(RUN_PY.parent / "plugins" / "marketing-flow"))


@pytest.fixture()
def launcher(monkeypatch):
    spec = importlib.util.spec_from_file_location("agents_marketing_run", RUN_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_checkout(tmp_path: Path, *, version: str = "3.47.0", skills: int = 3) -> Path:
    root = tmp_path / "dmp"
    root.mkdir(parents=True, exist_ok=True)
    (root / "plugin.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    for i in range(skills):
        d = root / "skills" / f"skill-{i}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: skill-{i}\ndescription: d\n---\n# s\n", encoding="utf-8")
    (root / "scripts").mkdir()
    return root


def _tar_with_members(tmp_path: Path, members: dict[str, str]) -> Path:
    import io
    import tarfile

    archive = tmp_path / "archive.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, text in members.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return archive


def test_extract_refuses_a_member_that_escapes(launcher, tmp_path):
    archive = _tar_with_members(tmp_path, {"digital-marketing-pro-3.47.0/../evil.txt": "x"})
    with pytest.raises(SystemExit, match="unsafe path"):
        launcher._extract_archive(archive, tmp_path / "out")


def test_extract_drops_the_version_prefix(launcher, tmp_path):
    archive = _tar_with_members(tmp_path, {"digital-marketing-pro-3.47.0/skills/a/SKILL.md": "# a\n"})
    target = tmp_path / "out"
    launcher._extract_archive(archive, target)
    assert (target / "skills" / "a" / "SKILL.md").is_file()
    assert not (target / "digital-marketing-pro-3.47.0").exists()


def test_ensure_corpus_downloads_and_verifies_the_pin(launcher, tmp_path, monkeypatch):
    import hashlib

    members = {
        "digital-marketing-pro-3.47.0/plugin.json": '{"version": "3.47.0"}',
        "digital-marketing-pro-3.47.0/skills/a/SKILL.md": "---\nname: a\ndescription: d\n---\n# a\n",
        "digital-marketing-pro-3.47.0/scripts/x.py": "print('x')\n",
    }
    archive = _tar_with_members(tmp_path, members)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    monkeypatch.setattr(launcher, "DMP_MIN_SKILLS", 1)
    monkeypatch.setattr(launcher, "DMP_URL", archive.as_uri())
    monkeypatch.setattr(launcher, "DMP_SHA256", digest)
    monkeypatch.setattr(launcher, "env_value", lambda name: None)
    root = tmp_path / "state"
    corpus = launcher.ensure_corpus(root)
    assert (corpus / "plugin.json").read_text() == '{"version": "3.47.0"}'
    assert (corpus / "skills" / "a" / "SKILL.md").is_file()
    receipt = json.loads((corpus / ".receipt.json").read_text(encoding="utf-8"))
    assert receipt["sha256"] == digest


def test_ensure_corpus_accepts_a_valid_override(launcher, tmp_path, monkeypatch):
    root = _fake_checkout(tmp_path)
    monkeypatch.setattr(launcher, "DMP_MIN_SKILLS", 1)
    monkeypatch.setattr(launcher, "env_value", lambda name: str(root) if name == "MARKETING_DMP_DIR" else None)
    assert launcher.ensure_corpus(tmp_path / "state") == root


def test_ensure_corpus_rejects_a_wrong_version(launcher, tmp_path, monkeypatch):
    root = _fake_checkout(tmp_path, version="3.46.0")
    monkeypatch.setattr(launcher, "env_value", lambda name: str(root) if name == "MARKETING_DMP_DIR" else None)
    with pytest.raises(SystemExit, match="version"):
        launcher.ensure_corpus(tmp_path / "state")


def test_ensure_corpus_rejects_a_checkout_without_skills(launcher, tmp_path, monkeypatch):
    root = _fake_checkout(tmp_path, skills=0)
    monkeypatch.setattr(launcher, "env_value", lambda name: str(root) if name == "MARKETING_DMP_DIR" else None)
    with pytest.raises(SystemExit, match="skills"):
        launcher.ensure_corpus(tmp_path / "state")


def test_render_mounts_skills_and_renders_the_slice(launcher, tmp_path, monkeypatch):
    from raven.config import product_render as render

    checkout = _fake_checkout(tmp_path / "checkout")
    state = tmp_path / "state"
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(
        json.dumps(
            {
                "agents": {"defaults": {"model": "host-model", "provider": "custom", "reasoningEffort": "low"}},
                "providers": {"custom": {"apiKey": "host-key", "apiBase": "https://host.example/v1"}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("RAVEN_HOME", str(home))

    def fake_env(name):
        return {
            "MARKETING_DMP_DIR": str(checkout),
            "MARKETING_STATE_ROOT": str(state),
            "MARKETING_ACP_HOME": str(state / "acp"),
        }.get(name)

    monkeypatch.setattr(launcher, "env_value", fake_env)
    monkeypatch.setattr(launcher, "DMP_MIN_SKILLS", 1)
    monkeypatch.setattr(launcher, "log", lambda message: None)

    def capture(config, root, **_kwargs):
        target = root / ".captured.json"
        target.write_text(json.dumps(config), encoding="utf-8")
        return target

    monkeypatch.setattr(render, "write_rendered", capture)
    monkeypatch.setattr(render, "sweep_stale_renders", lambda root: None)

    launcher.render_config(RUN_PY.parent / "config.json")

    rendered = state / ".captured.json"
    data = json.loads(rendered.read_text(encoding="utf-8"))

    rows = data["skillForge"]["localDirs"]
    assert any(
        row.get("path") == str(checkout / "skills") and row.get("name") == "digital-marketing-pro" for row in rows
    )
    slice_ = data["plugins"]["config"]["marketing-flow"]
    assert slice_["dmpRoot"] == str(checkout)
    assert slice_["brandHome"] == str(state / "marketing_home")
    assert slice_["publishDir"] == str(state / "deliverables")
    assert slice_["sandboxBackend"] == "none"
    assert data["plugins"]["dirs"] == [str(RUN_PY.parent / "plugins")]
    assert data["acp"]["defaultMode"] == "medium"
    assert set(data["acp"]["modes"]) == {"medium", "high", "max"}
    assert data["agents"]["defaults"]["workspace"] == str(state / "acp")

    soul = (state / "acp" / "agent_memory" / "profile" / "soul.md").read_text(encoding="utf-8")
    assert str(checkout) in soul and "{dmp_root}" not in soul
