"""Identify QQ media preparation failures before a message is submitted.

Adapter 1.7.3 dispatches post_{group,c2c}_files via the API descriptor, but
post_{group,c2c}_upload are regular methods that also prepare and send chunks.
Remove when upstream exposes the delivery phase. Keep SDK sequencing intact.
"""

from functools import wraps
from importlib.metadata import version

from nonebot.adapters.qq import Bot

from framework.clients.reply import DeliveryFailed


async def _upload(method, *args, **kwargs):
    try:
        return await method(*args, **kwargs)
    except Exception as error:
        if kwargs.get("srv_send_msg") is not False:
            raise
        raise DeliveryFailed.from_exception(error, definitely_unsent=True) from None


def _wrap_chunked(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        return await _upload(method, self, *args, **kwargs)

    return wrapped


def install_upload():
    if version("nonebot-adapter-qq") != "1.7.3":
        from nonebot.log import logger

        logger.warning("OBot QQ upload patch skipped, recheck adapter version")
        return
    call_api = Bot.call_api
    if getattr(call_api, "_obot_upload", False):
        return

    @wraps(call_api)
    async def dispatch(self, api, **data):
        if api in {"post_group_files", "post_c2c_files"}:
            return await _upload(call_api, self, api, **data)
        return await call_api(self, api, **data)

    dispatch._obot_upload = True
    Bot.call_api = dispatch
    Bot.post_group_upload = _wrap_chunked(Bot.post_group_upload)
    Bot.post_c2c_upload = _wrap_chunked(Bot.post_c2c_upload)
