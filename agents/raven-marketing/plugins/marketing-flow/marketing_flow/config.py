"""The marketing-flow config slice, owned by this plugin.

The launcher renders real paths into ``plugins.config["marketing-flow"]``; the
host schema does not interpret the slice, so a typo here is this plugin's own
to refuse or degrade on.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ToolsConfig(BaseModel):
    enabled: bool = True
    restrict_to_workspace: bool = False
    exec: dict[str, Any] = Field(default_factory=dict)


class ApprovalsConfig(BaseModel):
    mode: str = "ask"
    timeout_seconds: float = 300.0


class MarketingFlowConfig(BaseModel):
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
