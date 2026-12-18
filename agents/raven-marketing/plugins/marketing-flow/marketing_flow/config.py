"""The marketing-flow config slice, owned by this plugin.

The slice reaches the plugin as a plain dict with camelCase keys exactly as the
launcher writes them in ``config.json`` (``plugins.config["marketing-flow"]``),
so every model accepts both camelCase and snake_case and ignores unknown keys.
The launcher renders real paths into the slice; the host schema does not
interpret it, so a typo here is this plugin's own to refuse or degrade on.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class _Base(BaseModel):
    """Accepts both camelCase and snake_case keys; unknown keys are ignored."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
    )


class ToolsConfig(_Base):
    enabled: bool = True
    restrict_to_workspace: bool = False
    exec: dict[str, Any] = Field(default_factory=dict)


class ApprovalsConfig(_Base):
    mode: str = "ask"
    timeout_seconds: float = 300.0


class MarketingFlowConfig(_Base):
    enabled: bool = True
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    approvals: ApprovalsConfig = Field(default_factory=ApprovalsConfig)
    dmp_root: str = ""
    brand_home: str = ""
    publish_dir: str = ""
    sandbox_backend: str = "none"

    @classmethod
    def from_slice(cls, raw: dict[str, Any]) -> "MarketingFlowConfig":
        return cls.model_validate(raw if isinstance(raw, dict) else {})


__all__ = ["ApprovalsConfig", "MarketingFlowConfig", "ToolsConfig"]
