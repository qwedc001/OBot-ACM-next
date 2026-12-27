import asyncio
import json
import os
import struct
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

from framework.clients.peeper import SOURCE, generator_config
from framework.integration.https_tunnel import pinned_https_proxy
from framework.integration.peeper_cli import (
    PeeperCLIError,
    cli_environment,
    cli_workspace,
    prepare_workspace,
    run_cli,
)


@pytest.mark.parametrize("verdict", ["AC", "WA"])
async def test_official_today_cli_logs_in_fetches_and_renders(tmp_path, verdict):
    calls = []

    class Hydro(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            values = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            calls.append((self.path, values))
            self.send_response(200)
            self.send_header("Set-Cookie", "sid=fixture; Path=/")
            self.send_header("Set-Cookie", "sid.sig=fixture; Path=/")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self):
            calls.append((self.path, self.headers.get("Cookie")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"rdocs": [], "udict": {}, "pdict": {}}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hydro)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        config = generator_config(
            {
                "name": "CLI 测试",
                "host": f"http://127.0.0.1:{server.server_port}/",
                "credentials": {"uname": "fixture-admin", "password": "test-secret"},
                # Windows cannot convert upstream's naive 1970-01-01 in a
                # positive UTC offset. Use a normal test cutoff, no clock patch.
                "exclude_before": "2000-01-01",
            }
        )
        snapshots = [
            {
                "day": (now.date() - timedelta(days=1)).isoformat(),
                "captured_at": now.timestamp(),
                "payload": {"submissions": [], "rankings": []},
            }
        ]
        prepare_workspace(SOURCE, tmp_path, config, snapshots)
        output = tmp_path / "board.png"
        await run_cli(
            tmp_path,
            ["--now", "--verdict", verdict, "--id", "board", "--separate_cols", "--output", str(output)],
            timezone="Asia/Shanghai",
        )
        assert struct.unpack(">II", output.read_bytes()[16:24])[0] > 1000
        assert calls == [
            ("/login", {"uname": ["fixture-admin"], "password": ["test-secret"]}),
            ("/record?all=1&page=1", "sid=fixture;sid.sig=fixture;"),
        ]
        cached = json.loads(
            (tmp_path / "data" / f"board-{now.date().isoformat()}.json").read_text(encoding="utf-8")
        )
        assert cached == {"submissions": [], "rankings": []}
        assert (tmp_path / "main.py").read_bytes() == (SOURCE / "main.py").read_bytes()
    finally:
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    "flag,query,duplicate",
    [("--query_uid", "123", False), ("--query_name", "TestUser", False), ("--query_name", "TestUser", True)],
)
async def test_official_query_user_cli_renders_user_card(tmp_path, flag, query, duplicate):
    calls = []

    class Hydro(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            values = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            calls.append((self.path, values))
            self.send_response(200)
            self.send_header("Set-Cookie", "sid=fixture; Path=/")
            self.send_header("Set-Cookie", "sid.sig=fixture; Path=/")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self):
            calls.append((self.path, self.headers.get("Cookie")))
            self.send_response(200)
            self.end_headers()
            if "record" in self.path:
                self.wfile.write(b'{"rdocs": [], "pdict": {}, "udict": {}}')
            else:
                self.wfile.write(
                    b'<html><body><div class="media__left"><img src="/avatar.png"></div>'
                    b'<div class="media__body profile-header__main"><h1>TestUser</h1>'
                    b"<p>UID: 123, \xe6\xb3\xa8\xe5\x86\x8c\xe4\xba\x8e 2020-01-01</p>"
                    b"<p>\xe8\xbf\x9b\xe5\xba\xa6\xef\xbc\x9a\xe8\xa7\xa3\xe5\x86\xb3\xe4\xba\x86 10 \xe9\x81\x93\xe9\xa2\x98\xe7\x9b\xae RP: 100 No. 1</p></div>"
                    b'<div class="section__body richmedia"><p>Hello Bio</p></div></body></html>'
                )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hydro)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        config = generator_config(
            {
                "name": "CLI 用户卡测试",
                "host": f"http://127.0.0.1:{server.server_port}/",
                "credentials": {"uname": "fixture-admin", "password": "test-secret"},
                "exclude_before": "2000-01-01",
            }
        )
        rankings = [
            {
                "user": {"name": "TestUser", "uid": uid, "register_at": 0},
                "rank": "1",
                "accepted": "10",
                "unrated": False,
            }
            for uid in (["123", "456"] if duplicate else ["123"])
        ]
        snapshots = [
            {
                "day": (now.date() - timedelta(days=1)).isoformat(),
                "captured_at": now.timestamp(),
                "payload": {"submissions": [], "rankings": rankings},
            }
        ]
        prepare_workspace(SOURCE, tmp_path, config, snapshots)
        output = tmp_path / "card.png"
        command = ["--id", "board", f"{flag}={query}", "--output", str(output)]
        if duplicate:
            with pytest.raises(PeeperCLIError, match="cli_exit"):
                await run_cli(tmp_path, command, timezone="Asia/Shanghai")
            assert not output.exists()
            assert not any(path.startswith("/user/") for path, _ in calls)
            return
        await run_cli(tmp_path, command, timezone="Asia/Shanghai")
        assert {"/user/123", "/avatar.png", "/favicon-96x96.png"} <= {path for path, _ in calls}
        assert output.is_file()
        assert struct.unpack(">II", output.read_bytes()[16:24])[0] > 500
        # Refresh records using yesterday's seed; never trigger an admin export.
        assert any(path.startswith("/record?") for path, _ in calls)
        assert {path for path, values in calls if isinstance(values, dict)} == {"/login"}
    finally:
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    "script,reason",
    [
        ("raise SystemExit(2)", "cli_exit"),
        ("pass", "missing_status"),
        (
            "from pathlib import Path; Path('last_traceback.log').write_text('sensitive upstream error')",
            "cli_failed",
        ),
    ],
)
async def test_cli_does_not_accept_zero_exit_or_stale_success_or_expose_logs(tmp_path, script, reason):
    (tmp_path / "main.py").write_text(script)
    (tmp_path / "last_traceback.log").write_text("ok")
    with pytest.raises(PeeperCLIError) as error:
        await run_cli(tmp_path, [], timezone="UTC")
    assert str(error.value) == reason


@pytest.mark.parametrize("cancel", [False, True])
async def test_cli_timeout_or_cancellation_reaps_process(tmp_path, cancel):
    marker = tmp_path / "late.txt"
    (tmp_path / "main.py").write_text(
        "import time; from pathlib import Path; time.sleep(1); Path('late.txt').write_text('alive')"
    )
    task = asyncio.create_task(run_cli(tmp_path, [], timezone="UTC", timeout=0.1 if not cancel else 10))
    if cancel:
        await asyncio.sleep(0.15)
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
        await task
    await asyncio.sleep(1.1)
    assert not marker.exists()


def test_cli_does_not_inherit_bot_credentials_or_proxy_bypass(monkeypatch):
    monkeypatch.setenv("QQ_BOTS", "private")
    monkeypatch.setenv("HTTP_PROXY", "http://private.invalid")
    monkeypatch.setenv("NO_PROXY", "*")
    environment = cli_environment("Asia/Shanghai")
    assert not {"QQ_BOTS", "HTTP_PROXY", "NO_PROXY"} & environment.keys()


async def test_workspace_copies_new_upstream_assets_and_cleans_private_files(tmp_path):
    source = tmp_path / "source"
    (source / "new-assets").mkdir(parents=True)
    (source / "new-assets" / "font.txt").write_text("new resource")
    (source / "main.py").write_text("pass")
    (source / "config.json").write_text("do not copy")
    (source / "info.log").write_text("do not copy")
    (source / "board.png").write_bytes(b"old result")
    data = source / "data"
    (data / ".boards").mkdir(parents=True)
    (data / ".boards" / "other.json").write_text("private")
    (data / "board-2026-10-17.json").write_text("private")
    (data / "logo.png").write_bytes(b"private")
    (data / "tips.json").write_text("public")
    config = generator_config({"name": "test"})
    async with cli_workspace(source, config) as work:
        assert (work / "new-assets" / "font.txt").read_text() == "new resource"
        assert not (work / "info.log").exists()
        assert not (work / "board.png").exists()
        assert [p.name for p in (work / "data").iterdir()] == ["tips.json"]
        if os.name != "nt":
            assert work.stat().st_mode & 0o077 == 0
        assert json.loads((work / "config.json").read_text()) == [config]
        (work / "info.log").write_text("temporary upstream output")
    assert not work.exists()
    assert (source / "config.json").read_text() == "do not copy"


async def test_tunnel_rejects_private_addresses_and_other_hosts():
    with pytest.raises(ValueError):
        async with pinned_https_proxy("oj.example.com", ["127.0.0.1"]):
            pytest.fail("private connection permitted")
    async with pinned_https_proxy("oj.example.com", ["8.8.8.8"]) as proxy:
        address = urlsplit(proxy["HTTPS_PROXY"])
        reader, writer = await asyncio.open_connection(address.hostname, address.port)
        writer.write(b"CONNECT internal.example:443 HTTP/1.1\r\n\r\n")
        await writer.drain()
        assert (await reader.read()).startswith(b"HTTP/1.1 403")
        writer.close()
        await writer.wait_closed()


async def test_tunnel_connects_to_validated_ip_and_transfers_bytes(monkeypatch):
    original = asyncio.open_connection
    connections = []

    async def echo(reader, writer):
        writer.write(await reader.read(4))
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def connect(host, target_port):
        if target_port == 443:
            connections.append((host, target_port))
            return await original("127.0.0.1", port)
        return await original(host, target_port)

    monkeypatch.setattr(asyncio, "open_connection", connect)
    try:
        async with pinned_https_proxy("oj.example.com", ["8.8.8.8"]) as proxy:
            address = urlsplit(proxy["HTTPS_PROXY"])
            reader, writer = await original(address.hostname, address.port)
            writer.write(b"CONNECT oj.example.com:443 HTTP/1.1\r\n\r\n")
            await writer.drain()
            assert b"200" in await reader.readuntil(b"\r\n\r\n")
            writer.write(b"test")
            await writer.drain()
            assert await reader.readexactly(4) == b"test"
            writer.close()
            await writer.wait_closed()
        assert connections == [("8.8.8.8", 443)]
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize("cross_device", [False, True])
async def test_only_immutable_fonts_can_share_storage(tmp_path, monkeypatch, cross_device):
    source = tmp_path / "source"
    fonts = source / "peeper/fonts/na1co-sans"
    (fonts / "ttf").mkdir(parents=True)
    (fonts / "webfonts").mkdir()
    original = fonts / "ttf/test.ttf"
    original.write_bytes(b"synthetic font")
    (source / "main.py").write_text("pass")
    if cross_device:

        def failed_link(*args):
            raise OSError("different volume")

        monkeypatch.setattr(os, "link", failed_link)
    async with cli_workspace(source, generator_config({"name": "fixture"})) as work:
        assert not (work / "peeper/fonts/na1co-sans/webfonts").exists()
        staged = work / original.relative_to(source)
        assert staged.read_bytes() == original.read_bytes()
        assert not (work / "main.py").samefile(source / "main.py")
        if cross_device:
            assert not staged.samefile(original)
    assert original.read_bytes() == b"synthetic font"


async def test_repeated_cancellation_waits_for_workspace_staging(monkeypatch):
    from framework.integration import peeper_cli

    started, release = threading.Event(), threading.Event()
    paths = []

    def stage(source, work, *args):
        paths.append(work)
        started.set()
        assert release.wait(5)
        (work / "private").write_text("synthetic")

    async def request():
        async with cli_workspace(None, {}):
            pytest.fail("cancelled preparation must not yield a workspace")

    monkeypatch.setattr(peeper_cli, "prepare_workspace", stage)
    task = asyncio.create_task(request())
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done() and paths[0].exists()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not paths[0].exists()


async def test_cli_proxy_blocks_plain_http_images_in_requests_and_libcurl(tmp_path, monkeypatch):
    hits = []

    async def private_target(reader, writer):
        hits.append(True)
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(private_target, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setenv("NO_PROXY", "*")
    (tmp_path / "main.py").write_text(
        f"""
from pathlib import Path
import pycurl
import requests
url = "http://127.0.0.1:{port}/avatar.png"
assert requests.get(url, timeout=3).status_code == 403
curl = pycurl.Curl()
curl.setopt(pycurl.URL, url)
curl.setopt(pycurl.TIMEOUT, 3)
curl.perform()
assert curl.getinfo(pycurl.RESPONSE_CODE) == 403
curl.close()
Path("last_traceback.log").write_text("ok")
"""
    )
    async with server, pinned_https_proxy("oj.example.com", ["8.8.8.8"]) as proxy:
        await run_cli(tmp_path, [], timezone="UTC", proxy=proxy)
    assert hits == []
