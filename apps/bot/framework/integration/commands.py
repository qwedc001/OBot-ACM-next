"""Register help metadata and return a native NoneBot matcher."""

import re
from dataclasses import replace

from nonebot import on_command, on_fullmatch
from nonebot.adapters import Bot, Event
from nonebot.matcher import Matcher
from nonebot.rule import Rule, to_me

from ..catalog import CommandSpec, MatchMode, catalog
from ..responses import command_failure
from .command_context import _SPEC
from .platforms import supports_bot


async def supported_message(bot: Bot, event: Event) -> bool:
    return event.get_type() == "message" and supports_bot(bot)


def command(spec: CommandSpec, **kwargs) -> type[Matcher]:
    """Register help once and return a native matcher with unchanged options."""
    spec = replace(spec, priority=kwargs.get("priority", 1), block=kwargs.get("block", False))
    catalog.register(spec)
    kwargs["rule"] = Rule(supported_message) & to_me() & kwargs.get("rule")
    kwargs["state"] = {**(kwargs.get("state") or {}), _SPEC: spec}
    if spec.mode == MatchMode.KEYWORD:
        matcher = on_fullmatch(spec.invocation_names(catalog.separator), _depth=1, **kwargs)
    else:
        kwargs.setdefault("force_whitespace", spec.mode != MatchMode.PREFIX)
        matcher = on_command(spec.path, aliases=set(spec.aliases), _depth=1, **kwargs)

    return matcher


def template_command(spec: CommandSpec, *patterns, compact_aliases=(), alias_arguments=None, **kwargs):
    """Use Alconna's declarative grammar, assignments and native injection."""
    from nonebot import require

    require("nonebot_plugin_alconna")
    from arclet.alconna import Alconna, CommandMeta, Namespace, config
    from nonebot_plugin_alconna import CommandResult, on_alconna

    from .command_context import Reply
    from .command_templates import TextCommandSource, suggest_subcommand

    spec = replace(
        spec,
        compact_aliases=tuple(compact_aliases),
        alias_arguments=tuple((alias, tuple(args)) for alias, args in (alias_arguments or {}).items()),
        priority=kwargs.get("priority", 1),
        block=kwargs.get("block", False),
    )
    if not all(_NAME.fullmatch(part) for part in spec.path):
        raise ValueError("Template command names require lowercase path segments")
    paths = _action_paths(patterns)
    if any(args not in paths for _, args in spec.alias_arguments):
        raise ValueError("Shortcut must target a declared action")
    if spec.mode != MatchMode.COMMAND:
        raise ValueError("Template commands require ordinary command mode")
    if not set(compact_aliases) <= set(spec.aliases):
        raise ValueError("Compact aliases must be declared in the command spec")
    alias_arguments = alias_arguments or {}
    if not set(alias_arguments) <= set(spec.aliases):
        raise ValueError("Shortcuts must be declared in the command spec")
    catalog.register(spec)
    namespace = Namespace(f"OBot_{spec.id}", disable_builtin_options={"help", "shortcut", "completion"})
    config.namespaces[namespace.name] = namespace
    matcher = on_alconna(
        Alconna(
            spec.qualified_name(catalog.separator),
            *patterns,
            meta=CommandMeta(description=spec.summary, compact=False),
            namespace=namespace,
        ),
        extensions=[TextCommandSource],
        use_cmd_start=True,
        use_cmd_sep=False,
        skip_for_unmatch=False,
        auto_send_output=False,
        rule=Rule(supported_message) & to_me() & kwargs.pop("rule", None),
        default_state={**(kwargs.pop("state", None) or {}), _SPEC: spec},
        _depth=1,
        **kwargs,
    )
    # Only opted-in shortcuts accept attached arguments; canonical commands and
    # English aliases retain word boundaries. Register longer aliases first.
    for alias in sorted(spec.aliases, key=len, reverse=True):
        matcher.shortcut(
            alias, prefix=True, compact=alias in compact_aliases, arguments=alias_arguments.get(alias)
        )

    @matcher.handle()
    async def invalid_arguments(event: Event, result: CommandResult, reply: Reply):
        if not result.result.matched:
            text = event.get_plaintext()
            suggestion = suggest_subcommand(matcher.command(), result.result, text, spec, catalog.separator)
            prefix = catalog.match_prefix(text)
            # An attached argument is part of the first token. Only echo the
            # registered name, even when the first argument has no whitespace.
            for alias in sorted(spec.compact_aliases, key=len, reverse=True):
                if text.lstrip().startswith(prefix + alias):
                    text, suggestion = prefix + alias, None
                    break
            await reply.finish(
                command_failure(
                    text,
                    usage=spec.display_usage(catalog.separator, preferred=True, prefix=prefix),
                    suggestions=(suggestion,) if suggestion else (),
                    help_command=f"{prefix}help {spec.preferred_name(catalog.separator)}",
                )
            )

    return matcher


_NAME = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")


def _action_paths(patterns, parent=()) -> set[tuple[str, ...]]:
    """Validate each sibling group before Alconna builds its alias index."""
    from arclet.alconna import Subcommand

    names, paths = set(), set()
    for child in patterns:
        if not isinstance(child, Subcommand):
            continue
        if not _NAME.fullmatch(child.name):
            raise ValueError("Action names require lowercase path segments")
        aliases = {name.casefold() for name in child.aliases}
        if aliases & names:
            raise ValueError(f"Conflicting action alias under {parent}: {aliases & names}")
        names.update(aliases)
        path = (*parent, child.name)
        paths.add(path)
        paths.update(_action_paths(child.options, path))
    return paths
