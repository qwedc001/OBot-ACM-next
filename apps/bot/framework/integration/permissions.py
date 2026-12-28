"""Three roles composed from NoneBot and registered platform permissions."""

from collections.abc import Awaitable, Callable

from nonebot.adapters import Bot, Event
from nonebot.permission import MESSAGE, Permission
from nonebot.permission import SUPERUSER as CONFIGURED_SUPERUSER

from ..catalog import CommandSpec
from ..contracts import Role
from ..runtime import get_services
from .platforms import get_platform, make_context


async def canonical_superuser(bot: Bot, event: Event) -> bool:
    services = get_services()
    context = await make_context(services, bot, event)
    return await services.identities.is_superuser(context.actor)


EVERYONE = MESSAGE
SUPERUSER = CONFIGURED_SUPERUSER | Permission(canonical_superuser)


async def platform_group_admin(bot: Bot, event: Event) -> bool:
    return await get_platform(bot).group_admin(bot, event)


GROUP_ADMIN = SUPERUSER | Permission(platform_group_admin)
PERMISSIONS = {Role.EVERYONE: EVERYONE, Role.GROUP_ADMIN: GROUP_ADMIN, Role.SUPERUSER: SUPERUSER}


def configured_grant(bot: Bot, event: Event) -> str | None:
    """Capture only a matching native superuser entry for later revocation checks."""
    try:
        user_id = event.get_user_id()
    except Exception:
        return None
    provider = bot.adapter.get_name().split(maxsplit=1)[0].lower()
    return next((key for key in (f"{provider}:{user_id}", user_id) if key in bot.config.superusers), None)


def permission_for(role: Role) -> Permission:
    return PERMISSIONS[role]


def command_check(bot: Bot, event: Event) -> Callable[[CommandSpec], Awaitable[bool]]:
    async def check(spec: CommandSpec) -> bool:
        scene = get_platform(bot).normalize(bot, event).scene
        if not await permission_for(spec.required_role(scene.kind))(bot, event):
            return False
        return scene.kind in spec.scopes or await SUPERUSER(bot, event)

    return check
