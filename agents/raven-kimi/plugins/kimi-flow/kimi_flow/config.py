"""The kimi-flow config slice, owned by this plugin.

The slice reaches the plugin as a plain dict with camelCase keys exactly as the
launcher writes them in ``config.json`` (``plugins.config["kimi-flow"]``), so
every model accepts both camelCase and snake_case and ignores unknown keys. The
host schema does not interpret it; a typo here is this plugin's own to refuse
or degrade on.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Base(BaseModel):
    """Accepts both camelCase and snake_case keys; unknown keys are ignored."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
    )


class KimiFlowConfig(_Base):
    enabled: bool = True
    state_root: str = ""

    @classmethod
    def from_slice(cls, raw: dict[str, Any]) -> "KimiFlowConfig":
        return cls.model_validate(raw if isinstance(raw, dict) else {})


__all__ = ["KimiFlowConfig"]
