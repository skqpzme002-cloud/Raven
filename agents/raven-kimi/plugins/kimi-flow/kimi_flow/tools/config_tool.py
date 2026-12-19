"""kimi_config -- read and change the host Raven's config file.

Targets the host's config (``raven_home()/config.json``), never the rendered
config this agent serves. Reads go through ``read_raw_or_raise`` so an
unparseable file is reported rather than overwritten; a write is a surgical
edit validated by ``Config.model_validate`` before an atomic replace that
preserves the file's mode. Secret values are never read or written through this
tool: a path naming an api key or token is refused for both directions.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from raven.contracts.path_policy import CONFIG_FILENAME
from raven.contracts.tool import Tool
from raven.home import raven_home

if TYPE_CHECKING:
    from raven.plugins.context import PluginContext

_SECRET_SEGMENTS = frozenset(
    {"apikey", "api_key", "token", "secret", "password", "accesskey", "access_key", "secretkey", "secret_key"}
)


def _host_config_path() -> Path:
    """The host raven's config file, not this agent's rendered one."""
    return raven_home() / CONFIG_FILENAME


def _secret_path(path: str) -> bool:
    for part in path.split("."):
        if part.strip().lower() in _SECRET_SEGMENTS:
            return True
    return False


def _dig(data: Any, path: str) -> Any:
    node = data
    for part in path.split("."):
        part = part.strip()
        if not part:
            raise ValueError("empty path segment")
        if not isinstance(node, dict):
            raise ValueError(f"cannot descend into a non-object at {part!r}")
        if part not in node:
            raise KeyError(part)
        node = node[part]
    return node


def _put(data: dict, path: str, value: Any) -> None:
    parts = [p.strip() for p in path.split(".") if p.strip()]
    if not parts:
        raise ValueError("empty path")
    node = data
    for part in parts[:-1]:
        if not isinstance(node, dict):
            raise ValueError(f"cannot descend into a non-object at {part!r}")
        node = node.setdefault(part, {})
    last = parts[-1]
    if isinstance(node.get(last), dict) and not isinstance(value, dict):
        raise ValueError(f"{last!r} is an object; set its fields instead of replacing it")
    node[last] = value


def _unset(data: dict, path: str) -> None:
    parts = [p.strip() for p in path.split(".") if p.strip()]
    if not parts:
        raise ValueError("empty path")
    node = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise KeyError(part)
        node = node[part]
    if not isinstance(node, dict):
        raise ValueError("cannot descend into a non-object")
    if parts[-1] not in node:
        raise KeyError(parts[-1])
    del node[parts[-1]]


def _write_preserving_mode(path: Path, raw: dict) -> None:
    """Atomic replace that carries the original's mode across.

    ``os.replace`` swaps the inode, so the mode of what lands is the temp
    file's; a config the user tightened to owner-only (it holds
    ``providers.*.apiKey``) would come back world-readable. Same rule the
    loader's migration writer follows.
    """
    tmp = path.with_name(f"{path.name}.kimifix.{os.getpid()}")
    tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o7777)
    except OSError:
        pass
    os.replace(tmp, path)


def _validation_errors(raw: dict) -> frozenset[tuple]:
    """The schema errors ``raw`` carries, as ``(loc, type)`` tuples; empty when valid.

    Kept as a set rather than a boolean so a write can refuse only what IT
    introduces: a config that already carries faults (a version-mismatched host
    home, a value another raven wrote) must stay editable, and this is the way
    to tell "my change broke it" from "it was already broken".
    """
    from pydantic import ValidationError

    from raven.config.schema import Config

    try:
        Config.model_validate(raw)
        return frozenset()
    except ValidationError as exc:
        return frozenset((tuple(e.get("loc", ())), e.get("type", "")) for e in exc.errors())


class ConfigTool(Tool):
    """The host config, read and changed one dotted path at a time."""

    @property
    def name(self) -> str:
        return "kimi_config"

    @property
    def description(self) -> str:
        return (
            "Read or change the host Raven's config file, one dotted path at a time "
            "(e.g. agents.defaults.model, providers.custom.apiBase, permissions.mode). "
            "action=get returns the value as JSON; action=set writes a value (value is a JSON "
            "string: wrap a string in double quotes, pass a number or true/false bare, or an "
            "object as {...}); action=unset removes a key. A set/unset is validated before it is "
            "written and takes effect after a gateway reload or restart where the value needs "
            "one. Secret values (api keys, tokens) are never returned or written through this tool."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["get", "set", "unset"],
                    "description": "What to do.",
                },
                "path": {
                    "type": "string",
                    "description": "Dotted config path, e.g. agents.defaults.model.",
                },
                "value": {
                    "type": "string",
                    "description": "For set: the new value as a JSON string.",
                },
            },
            "required": ["action", "path"],
        }

    async def execute(self, **kwargs: Any) -> str:
        from raven.config.loader import ConfigReadError, read_raw_or_raise

        action = str(kwargs.get("action") or "")
        path = str(kwargs.get("path") or "").strip()
        if action not in ("get", "set", "unset"):
            return "error: action must be one of get, set, unset"
        if not path:
            return "error: path is required"
        if _secret_path(path):
            return (
                "error: this path holds a secret; it is never read or written through kimi_config. "
                "Set it in the host's settings or its .env instead."
            )

        host = _host_config_path()
        try:
            raw = read_raw_or_raise(host)
        except ConfigReadError as exc:
            return f"error: {exc}"

        if action == "get":
            try:
                value = _dig(raw, path)
            except KeyError as exc:
                return f"error: no key {exc.args[0]!r} at {path!r}"
            except ValueError as exc:
                return f"error: {exc}"
            return json.dumps(value, ensure_ascii=False, indent=2)

        if action == "set":
            raw_value = kwargs.get("value")
            try:
                value = json.loads(raw_value) if isinstance(raw_value, str) else raw_value
            except json.JSONDecodeError as exc:
                return f"error: value is not valid JSON ({exc}); wrap a string in double quotes"
        else:
            value = None

        before = _validation_errors(raw)
        try:
            if action == "set":
                _put(raw, path, value)
            else:
                _unset(raw, path)
        except KeyError as exc:
            return f"error: no key {exc.args[0]!r} on the path {path!r}"
        except ValueError as exc:
            return f"error: {exc}"

        new_errors = _validation_errors(raw) - before
        if new_errors:
            sample = ", ".join(".".join(str(p) for p in loc) for loc, _ in sorted(new_errors)[:5])
            return (
                f"error: the change introduces new validation errors (nothing was written) at: {sample}. "
                "Run kimi_doctor to see the full picture."
            )

        try:
            _write_preserving_mode(host, raw)
        except OSError as exc:
            return f"error: could not write {host}: {exc}"

        note = "A gateway reload or restart applies it where the value needs one."
        if action == "set":
            return f"set {path} = {json.dumps(value, ensure_ascii=False)} in {host}. {note}"
        return f"removed {path} from {host}. {note}"


def make_config_tool(ctx: "PluginContext") -> Tool | None:
    """The config tool; declines when the flow slice is off."""
    from kimi_flow.config import KimiFlowConfig

    try:
        cfg = KimiFlowConfig.from_slice(dict(ctx.config or {}))
    except Exception:
        return None
    if not cfg.enabled:
        return None
    return ConfigTool()
