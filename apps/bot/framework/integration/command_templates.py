"""Native Alconna message source and grammar-based error suggestions."""

import difflib
import string

from arclet.alconna import Subcommand
from arclet.alconna.exceptions import ParamsUnmatched
from nonebot import get_driver, require
from tarina import split

require("nonebot_plugin_alconna")
from nonebot_plugin_alconna import Extension, UniMessage  # noqa: E402


async def bare_subcommand(event, bot, state, result) -> bool:
    """Additional assign check for a first-level action with no selected child."""
    return not any(child.subcommands for child in result.subcommands.values())


def suggest_subcommand(command, result, text, spec, separator):
    """Suggest a registered name at a failed grammar node; never parse/execute anew.

    Traversal stops at argument-bearing nodes so account names and other values
    cannot be mistaken for commands. Alconna's failed token must agree as well.
    """
    if not isinstance(result.error_info, ParamsUnmatched) or not result.error_data:
        return None
    tokens = split(text.strip(), " ")
    if not tokens:
        return None
    node, path, canonical = command, [], []
    for token in tokens[1:]:
        if node.args.argument:
            return None
        aliases = {
            alias: child for child in node.options if isinstance(child, Subcommand) for alias in child.aliases
        }
        if token in aliases:
            node = aliases[token]
            path.append(token)
            canonical.append(node.name)
            continue
        if token != result.error_data[0]:
            return None
        closest = difflib.get_close_matches(token, aliases, n=1, cutoff=0.6)
        if not closest:
            return None
        alias = closest[0]
        child = aliases[alias]
        canonical_path = " ".join([*canonical, child.name])
        declared = spec.display_usage(separator).partition(" ")[2]
        # Reuse the curated parameter labels when the declared usage describes
        # this path; otherwise let Alconna format its own argument metadata.
        if declared == canonical_path or declared.startswith(canonical_path + " "):
            tail = declared[len(canonical_path) :].strip()
        else:
            tail = command.formatter.parameters(child.args).strip()
            if any(isinstance(option, Subcommand) for option in child.options):
                tail = (tail + " <子指令>").strip()
        return " ".join([tokens[0][:80], *path, alias, tail]).rstrip()
    return None


class TextCommandSource(Extension):
    id = "obot.text_commands"
    priority = -100

    # Fold ASCII letters only. Unicode casefold can turn lookalikes into a
    # different command, for example the long s in a maintenance operation.
    _lower = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)

    def __init__(self, names, compact_aliases, *, quoted_action=None):
        self.names = {name.translate(self._lower): name for name in names}
        self.compact = tuple(compact_aliases)
        self.quoted_action = quoted_action
        self.starts = sorted(get_driver().config.command_start, key=len, reverse=True)

    async def message_provider(self, event, state, bot, use_origin=False):
        # Provide this matcher with its registered spelling. The original
        # event, shortcut arguments, quotes and user content stay untouched.
        text = event.get_plaintext().lstrip()
        prefix = next((start for start in self.starts if text.startswith(start)), None)
        if prefix is None:
            return UniMessage()
        body = text[len(prefix) :]
        if not body or body[0].isspace():
            return UniMessage()
        head = body.split(maxsplit=1)[0]
        name = self.names.get(head.translate(self._lower))
        if name:
            args = body[len(head) :]
            # Alconna removes quotes before checking for subcommands. A declared
            # positional query may itself be named "today" or "recent".
            if self.quoted_action and args.lstrip().startswith(('"', "'")):
                args = " " + self.quoted_action + args
            return UniMessage(prefix + name + args)
        return UniMessage(text) if head.startswith(self.compact) else UniMessage()
