import asyncio
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

import pytest

from framework.clients.jobs import JobQueue
from framework.clients.peeper import PeeperClient
from framework.integration.https_tunnel import pinned_https_proxy


async def test_concurrent_version_reads_share_one_job_and_cache_only_success(monkeypatch):
    queue = JobQueue(workers=1, capacity=1)
    client = PeeperClient(queue, None)
    read = AsyncMock(side_effect=[OSError(), "v1.0"])
    monkeypatch.setattr(client, "_read_version", read)
    assert await client.version() == "Unknown"
    read.assert_not_awaited()
    await queue.start()
    try:
        assert await client.version() == "Unknown"
        assert await asyncio.gather(*(client.version() for _ in range(3))) == ["v1.0"] * 3
        assert await client.version() == "v1.0"
        assert read.await_count == 2
        assert (queue.completed, queue.failed) == (1, 1)
    finally:
        await queue.close()


async def test_version_respects_capacity_and_releases_cancelled_job(monkeypatch):
    queue = JobQueue(workers=1, capacity=1)
    client = PeeperClient(queue, None)
    started, stopped = asyncio.Event(), asyncio.Event()

    async def read():
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    monkeypatch.setattr(client, "_read_version", read)
    await queue.start()
    try:
        occupied = await queue.submit("reserved", asyncio.Event().wait)
        assert await client.version() == "Unknown"
        assert not started.is_set()
        occupied.cancel()
        query = asyncio.create_task(client.version())
        await asyncio.wait_for(started.wait(), 2)
        query.cancel()
        with pytest.raises(asyncio.CancelledError):
            await query
        await asyncio.wait_for(stopped.wait(), 2)
        monkeypatch.setattr(client, "_read_version", AsyncMock(return_value="v2.0"))
        assert await client.version() == "v2.0"
    finally:
        await queue.close()


async def test_proxy_reaps_pending_connect_even_if_cancelled_twice(monkeypatch):
    original = asyncio.open_connection
    started, cancelling, release, stopped = (asyncio.Event() for _ in range(4))

    async def remote(*args):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelling.set()
            await release.wait()
            stopped.set()

    async def run():
        async with pinned_https_proxy("oj.example.com", ["8.8.8.8"]) as proxy:
            url = urlsplit(proxy["HTTPS_PROXY"])
            _, writer = await original(url.hostname, url.port)
            writer.write(b"CONNECT oj.example.com:443 HTTP/1.1\r\n\r\n")
            await writer.drain()
            await started.wait()
            writer.close()
            await writer.wait_closed()
            await asyncio.Future()

    monkeypatch.setattr(asyncio, "open_connection", remote)
    task = asyncio.create_task(run())
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        await asyncio.wait_for(cancelling.wait(), 2)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert stopped.is_set()
    finally:
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
