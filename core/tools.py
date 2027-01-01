"""Tool registry: permission check → execute → audit. Every LLM tool call goes through here."""
from __future__ import annotations

import json
import logging
from typing import Any

from core.store import Store
from core.types import Skill, Tool
from core.i18n import L

log = logging.getLogger(__name__)


class PermissionDenied(Exception):
    pass


class ToolRegistry:
    def __init__(self, store: Store):
        self.store = store
        self._tools: dict[str, tuple[Skill, Tool]] = {}

    def register(self, skill: Skill, tool: Tool) -> None:
        missing = tool.perms - skill.permissions
        if missing:
            raise PermissionDenied(L(f"skill {skill.name} has not declared {missing}, cannot register tool {tool.name}", f"skill {skill.name} 未声明权限 {missing}，不能注册工具 {tool.name}"))
        if tool.name in self._tools:
            raise ValueError(L(f"duplicate tool name: {tool.name}", f"工具名重复: {tool.name}"))
        self._tools[tool.name] = (skill, tool)

    def refresh(self, skill: Skill) -> None:
        """Rebuild a skill's tools, e.g. after the language changed."""
        for tool in skill.tools():
            if tool.name in self._tools:
                self._tools[tool.name] = (skill, tool)

    def schemas(self) -> list[dict]:
        return [t.schema() for _, t in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    async def call(self, name: str, args: dict[str, Any]) -> str:
        """Execute a tool and return a JSON string for the LLM. Never raises."""
        if name not in self._tools:
            return self._audit("", name, args, False, {"error": L(f"unknown tool {name}", f"未知工具 {name}")})
        skill, tool = self._tools[name]
        try:
            result = await tool.handler(**args)
            return self._audit(skill.name, name, args, True, result)
        except TypeError as e:
            return self._audit(skill.name, name, args, False, {"error": L(f"invalid arguments: {e}", f"参数错误: {e}")})
        except Exception as e:  # noqa: BLE001 — tool errors are reported back to the LLM
            log.exception("tool %s failed", name)
            return self._audit(skill.name, name, args, False, {"error": str(e)})

    def _audit(self, skill: str, tool: str, args: dict, ok: bool, result: Any) -> str:
        out = json.dumps(result, ensure_ascii=False, default=str)
        self.store.execute("INSERT INTO audit(skill,tool,args,ok,result) VALUES(?,?,?,?,?)",
                           (skill, tool, json.dumps(args, ensure_ascii=False)[:500], int(ok), out[:500]))
        return out
