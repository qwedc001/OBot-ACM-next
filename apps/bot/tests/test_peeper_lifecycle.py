import asyncio
import socket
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


@pytest.mark.parametrize("shutdown", [False, True])
async def test_proxy_flushes_slow_readers_but_bounds_shutdown(monkeypatch, shutdown):
    payload = bytes(range(256)) * 4096
    original_connect = asyncio.open_connection
    original_server = asyncio.start_server
    draining = asyncio.Event()
    buffered = []

    async def respond(reader, writer):
        writer.write(payload)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    remote = await original_server(respond, "127.0.0.1", 0)

    async def connect(host, port):
        assert port == 443
        return await original_connect("127.0.0.1", remote.sockets[0].getsockname()[1])

    async def listen(callback, *args, **kwargs):
        def accept(reader, writer):
            # Keep bytes in the real TCP transport between upstream EOF and client reads.
            writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
            writer.transport.set_write_buffer_limits(high=2 * len(payload))
            close = writer.close

            def observe_close():
                buffered.append(writer.transport.get_write_buffer_size())
                close()
                draining.set()

            writer.close = observe_close
            return callback(reader, writer)

        return await original_server(accept, *args, **kwargs)

    monkeypatch.setattr(asyncio, "open_connection", connect)
    monkeypatch.setattr(asyncio, "start_server", listen)
    client = guard = None
    try:
        async with pinned_https_proxy("oj.example.com", ["8.8.8.8"]) as proxy:
            url = urlsplit(proxy["HTTPS_PROXY"])
            reader, client = await original_connect(url.hostname, url.port, limit=1024)
            client.write(b"CONNECT oj.example.com:443 HTTP/1.1\r\n\r\n")
            await client.drain()
            assert b"200" in await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            await asyncio.wait_for(draining.wait(), 3)
            assert buffered[0] > 0
            if not shutdown:
                await asyncio.sleep(1.2)
                result = await asyncio.wait_for(reader.read(), 5)
                assert len(result) == len(payload)
                assert result == payload
            loop = asyncio.get_running_loop()
            started = loop.time()
            # Release the socket even if a regression leaves shutdown unbounded.
            guard = loop.call_later(3, client.close)
        assert loop.time() - started < 2.5
    finally:
        if guard:
            guard.cancel()
        if client:
            client.close()
            await client.wait_closed()
        remote.close()
        await remote.wait_closed()
