"""Official QQ event identities, native roles and message delivery."""

import re
from urllib.parse import urlsplit

from nonebot.adapters import Bot, Event
from nonebot.adapters.qq.event import (
    C2CMessageCreateEvent,
    DirectMessageCreateEvent,
    GroupAtMessageCreateEvent,
    GroupMessageCreateEvent,
    GuildMessageEvent,
)
from nonebot.adapters.qq.models import GroupMentionUser
from nonebot.adapters.qq.permission import GROUP_ADMIN, GROUP_OWNER, GUILD_ADMIN, GUILD_OWNER
from nonebot.log import logger

from ...contracts import ExternalIdentity, MentionedUser, SceneKind, SceneRef
from ...messages import Image, Keyboard, Markdown, Message, SendTarget, Text
from .base import Incoming, Platform
from .qq_messages import build_qq_reply, send_qq_to
from .qq_transport import QQAdapter


class QQPlatform(Platform):
    adapter_type = QQAdapter
    supported_segments = frozenset({Text, Image, Markdown, Keyboard})
    private_identity_kinds = frozenset({"c2c_user"})

    def image_attachments(self, event: Event) -> tuple[str, ...]:
        urls = []
        attachments = getattr(event, "attachments", None) or ()
        for index, item in enumerate(attachments, 1):
            # Never log the full URL, userinfo, path, query or raw MIME. Unknown
            # CDN hosts need diagnosis, so expose only a bounded DNS hostname.
            if not (item.content_type or "").startswith("image/"):
                logger.info("QQ upload attachment: index={} result=non_image", index)
                continue
            url = "https:" + item.url if item.url.startswith("//") else item.url
            try:
                parts = urlsplit(url)
                port = parts.port
            except ValueError:
                logger.info("QQ upload attachment: index={} result=invalid_url_or_port", index)
                continue
            host = parts.hostname or ""
            domain = next(
                (domain for domain in ("qpic.cn", "qq.com") if host == domain or host.endswith("." + domain)),
                "other" if host else "missing",
            )
            # QQ's native group image payload also uses this CDN in qq.com.cn.
            # Trust the observed host exactly, not all qq.com.cn subdomains.
            if host == "multimedia.nt.qq.com.cn":
                domain = host
            reasons = [
                reason
                for rejected, reason in (
                    (parts.scheme != "https", "scheme"),
                    (bool(parts.username or parts.password), "userinfo"),
                    (port not in {None, 443}, "port"),
                    (domain in {"other", "missing"}, "host"),
                )
                if rejected
            ]
            logger.info(
                "QQ upload attachment: index={} type=image scheme={} domain={} host={} port={} result={}",
                index,
                parts.scheme if parts.scheme in {"http", "https"} else "other",
                domain,
                host if re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", host) else "invalid_or_missing",
                "default" if port is None else "443" if port == 443 else "other",
                ",".join(reasons) or "accepted",
            )
            if not reasons:
                urls.append(url)
        logger.info("QQ upload attachments: total={} accepted={}", len(attachments), len(urls))
        return tuple(urls)

    def private_target(self, bot: Bot, identity: ExternalIdentity) -> SendTarget:
        if identity.provider != "qq" or identity.app_id != bot.self_id or identity.kind != "c2c_user":
            raise ValueError("QQ private target requires a verified C2C identity for this bot")
        return SendTarget(bot.adapter.get_name(), "c2c", identity.external_id, bot_id=bot.self_id)

    def normalize(self, bot: Bot, event: Event) -> Incoming:
        app_id = bot.self_id
        if isinstance(event, DirectMessageCreateEvent):
            identity = ExternalIdentity("qq", app_id, "guild_user", event.author.id)
            scene = SceneRef("qq", app_id, SceneKind.DIRECT, event.guild_id, event.guild_id)
        elif isinstance(event, GuildMessageEvent):
            identity = ExternalIdentity("qq", app_id, "guild_user", event.author.id)
            scene = SceneRef("qq", app_id, SceneKind.CHANNEL, event.channel_id, event.guild_id)
        elif isinstance(event, GroupMessageCreateEvent):
            identity = ExternalIdentity("qq", app_id, "group_member", event.author.member_openid)
            scene = SceneRef("qq", app_id, SceneKind.GROUP, event.group_openid)
        elif isinstance(event, C2CMessageCreateEvent):
            identity = ExternalIdentity("qq", app_id, "c2c_user", event.author.user_openid)
            scene = SceneRef("qq", app_id, SceneKind.C2C, event.author.user_openid)
        else:
            raise ValueError("Unsupported QQ message event")
        return Incoming(identity, scene, event.id)

    def sent_by_bot(self, bot: Bot, event: Event) -> bool:
        author = event.author
        if getattr(author, "bot", False):
            return True
        ids = {bot.self_id}
        try:
            ids.add(bot.self_info.id)
        except RuntimeError:
            pass
        return author.id in ids or event.get_user_id() in ids

    def has_attachment(self, event: Event) -> bool:
        """Detect non-text payloads, even when an attachment cannot be downloaded."""
        return bool(getattr(event, "attachments", None)) or super().has_attachment(event)

    def public_group_message(self, event: Event) -> bool:
        return (
            isinstance(event, GroupMessageCreateEvent)
            and not isinstance(event, GroupAtMessageCreateEvent)
            and not event.is_tome()
        )

    async def group_admin(self, bot: Bot, event: Event) -> bool:
        return bool(await (GROUP_ADMIN | GROUP_OWNER | GUILD_ADMIN | GUILD_OWNER)(bot, event))

    def mentioned_users(self, bot: Bot, event: Event) -> tuple[MentionedUser, ...]:
        own_ids = {bot.self_id}
        try:
            own_ids.add(bot.self_info.id)
        except RuntimeError:
            pass
        if isinstance(event, GroupMessageCreateEvent):
            kind = "group_member"
            if event.mentions:
                return tuple(
                    MentionedUser(ExternalIdentity("qq", bot.self_id, kind, user.member_openid), True)
                    for user in event.mentions
                    if isinstance(user, GroupMentionUser)
                    and not user.bot
                    and not user.is_you
                    and user.member_openid.strip()
                )
        elif isinstance(event, GuildMessageEvent) and not isinstance(event, DirectMessageCreateEvent):
            kind = "guild_user"
            if event.mentions:
                return tuple(
                    MentionedUser(ExternalIdentity("qq", bot.self_id, kind, user.id), True)
                    for user in event.mentions
                    if user.id not in own_ids and user.id.strip() and not getattr(user, "bot", False)
                )
        else:
            return ()
        # Older payloads expose only a display ID in the mention segment. It can
        # look up an observed identity, but must not invent a new member_openid.
        return tuple(
            MentionedUser(ExternalIdentity("qq", bot.self_id, kind, segment.data["user_id"]))
            for segment in event.get_message()
            if segment.type == "mention_user"
            and segment.data.get("user_id")
            and segment.data["user_id"] not in own_ids
            and not segment.data.get("is_bot", False)
        )

    async def build_message(self, recipient: Event | SendTarget, message: Message, at_sender: bool | None):
        return await build_qq_reply(recipient, message, at_sender)

    def reply_author(self, bot: Bot, event: Event) -> MentionedUser | None:
        if isinstance(event, DirectMessageCreateEvent):
            return None
        if not isinstance(event, (GroupMessageCreateEvent, GuildMessageEvent)):
            return None
        # The native adapter resolves the reference index before dispatch. Do not
        # guess an author from arbitrary msg_elements or a display-name match.
        reply = event.reply
        author = reply.author if reply else None
        if not author or getattr(author, "bot", False):
            return None
        group = isinstance(event, GroupMessageCreateEvent)
        user_id = author.member_openid if group else author.id
        if not user_id or not user_id.strip() or user_id == bot.self_id:
            return None
        try:
            if user_id == bot.self_info.id:
                return None
        except RuntimeError:
            pass
        return MentionedUser(
            ExternalIdentity("qq", bot.self_id, "group_member" if group else "guild_user", user_id), True
        )

    async def send_to(self, bot: Bot, target: SendTarget, message):
        return await send_qq_to(bot, target, message)

    def send_target(self, bot: Bot, scene: SceneRef) -> SendTarget:
        return SendTarget(
            bot.adapter.get_name(),
            "dms" if scene.kind == SceneKind.DIRECT else scene.kind.value,
            scene.external_id,
            bot_id=bot.self_id,
        )
