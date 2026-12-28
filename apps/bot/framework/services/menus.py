"""Derive two-level QQ discovery menus from the shared command catalogue."""

import asyncio
import json
import math
from collections import defaultdict
from pathlib import Path

from nonebot.adapters import Bot

from ..catalog import CommandCatalog, CommandSpec, MatchMode
from ..clients.qq_menu import QQMenuClient
from ..contracts import Role, SceneKind
from .base import Service


def _short(text: str, limit: int) -> str:
    result, used = "", 0
    for character in text:
        cost = 1 if character.isascii() else 2
        if used + cost > limit:
            break
        result += character
        used += cost
    return result


def _unique(text: str, used: set[str], limit: int) -> str:
    candidate = _short(text, limit)
    number = 2
    while candidate in used:
        suffix = str(number)
        candidate = _short(text, limit - len(suffix)) + suffix
        number += 1
    used.add(candidate)
    return candidate


def _without_icons(value):
    # The live QQ API adds default icons that are absent from the documented payload.
    if isinstance(value, dict):
        return {key: _without_icons(item) for key, item in value.items() if key != "icon"}
    if isinstance(value, list):
        return [_without_icons(item) for item in value]
    return value


class MenuService(Service):
    _commands_per_menu = 4
    dependencies = ("clients.qq_menu",)

    @classmethod
    def build(cls, container):
        return cls(container.catalog, container.clients.qq_menu)

    def __init__(self, catalog: CommandCatalog, client: QQMenuClient):
        self.catalog, self.client = catalog, client

    def modules(self, *, include_admin: bool = False) -> dict[str, list[CommandSpec]]:
        """Selectable menu groups including the unqualified root (/)."""
        groups: dict[str, list[CommandSpec]] = defaultdict(list)
        for spec in self.catalog.commands:
            if spec.hidden or SceneKind.C2C not in spec.scopes:
                continue
            if include_admin or spec.required_role(SceneKind.C2C) == Role.EVERYONE:
                groups[self.catalog.separator.join(spec.path[:-1]) or "/"].append(spec)
        return dict(sorted(groups.items()))

    def module_sizes(self, *, include_admin: bool = False) -> dict[str, int]:
        return {
            name: math.ceil(len(entries) / self._commands_per_menu)
            for name, entries in self.modules(include_admin=include_admin).items()
        }

    def preview(
        self, *, include_admin: bool = False, command_start: str = "/", modules: list[str] | None = None
    ) -> dict:
        groups = self.modules(include_admin=include_admin)
        if modules is not None:
            if not modules or set(modules).difference(groups):
                raise ValueError(f"Select visible modules with --module from: {', '.join(groups)}")
            groups = {name: entries for name, entries in groups.items() if name in modules}
        if not groups:
            raise ValueError("No visible menu entries")
        descriptions = {
            item["name"]: item["summary"] for item in self.catalog.directory_index(self.catalog.commands)
        }
        roots, used_roots = [], set()
        for module, entries in groups.items():
            title = descriptions.get(module, "通用功能")
            # Reserve one of five child slots for the complete permission-filtered help.
            for offset in range(0, len(entries), self._commands_per_menu):
                used_labels, children = set(), []
                for spec in entries[offset : offset + self._commands_per_menu]:
                    role = spec.required_role(SceneKind.C2C)
                    marker = (
                        "·超管" if role == Role.SUPERUSER else ("·群管" if role == Role.GROUP_ADMIN else "")
                    )
                    marker_length = sum(1 if char.isascii() else 2 for char in marker)
                    label = _short(spec.menu_label or spec.name, 14 - marker_length) + marker
                    name = spec.example_alias or spec.qualified_name(self.catalog.separator)
                    invocation = name if spec.mode == MatchMode.KEYWORD else command_start + name
                    if role != Role.EVERYONE:
                        # One click sends a message immediately, even for an operator.
                        invocation = f"{command_start}help text {name}"
                    children.append(
                        {
                            "type": "send_message",
                            "name": _unique(label, used_labels, 14),
                            "send_message": invocation,
                        }
                    )
                query = "" if module == "/" else module
                children.append(
                    {
                        "type": "send_message",
                        "name": _unique("指令说明", used_labels, 14),
                        "send_message": command_start + "help text" + (" " + query if query else ""),
                    }
                )
                roots.append(
                    {"type": "menu", "name": _unique(title, used_roots, 10), "sub_menu_items": children}
                )
        if len(roots) > 10:
            raise ValueError(
                f"QQ global menus allow at most ten root items, got {len(roots)}. "
                "Use --list-modules and repeat --module to select fewer groups."
            )
        return {"items": roots}

    async def sync(
        self,
        bot: Bot,
        *,
        backup: Path,
        include_admin: bool = False,
        command_start: str = "/",
        modules: list[str] | None = None,
    ) -> dict:
        desired = self.preview(include_admin=include_admin, command_start=command_start, modules=modules)
        current = await self.client.get(bot)
        existing = current.get("menu") or {}
        if _without_icons(existing) == desired:
            return {"changed": False, "verified": True, "version": current.get("version")}

        def save():
            backup.parent.mkdir(parents=True, exist_ok=True)
            # Never overwrite a previous snapshot during a retry.
            with backup.open("x", encoding="utf-8") as file:
                json.dump(current, file, ensure_ascii=False, indent=2)
            backup.chmod(0o600)

        await asyncio.to_thread(save)
        updated = await self.client.put(bot, desired)
        readback = await self.client.get(bot)
        if _without_icons(readback.get("menu")) != desired:
            raise RuntimeError("QQ menu update accepted but readback differs; inspect the saved snapshot")
        return {"changed": True, "verified": True, "version": updated["version"]}
