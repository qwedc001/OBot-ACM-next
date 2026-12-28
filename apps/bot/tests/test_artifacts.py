import asyncio
import threading
import time
from contextlib import contextmanager
from uuid import UUID

import pytest

from framework.clients.artifacts import ArtifactClient, ArtifactUnavailable
from framework.contracts import AccessDenied
from framework.services.identities import IdentityService

from .conftest import ROOT, USER


async def test_image_is_private_to_requester_and_bot_administrator(database, tmp_path):
    identities = IdentityService(database)
    artifacts = ArtifactClient(tmp_path / "images", database)
    image = await artifacts.create(USER, b"image", "image/png")
    async with artifacts.lease(USER, image.id) as path:
        assert path.read_bytes() == b"image"
    is_root = await identities.is_superuser(ROOT)
    async with artifacts.lease(ROOT, image.id, is_admin=is_root):
        pass
    from framework.contracts import ExternalIdentity

    stranger = await identities.resolve(ExternalIdentity("qq", "bot", "group_member", "admin"))
    is_admin = await identities.is_superuser(stranger)
    with pytest.raises(AccessDenied):
        async with artifacts.lease(stranger, image.id, is_admin=is_admin):
            pytest.fail("A group administrator cannot retrieve another user's help image")


async def test_expired_artifact_cleanup_respects_active_lease(database, tmp_path):
    artifacts = ArtifactClient(tmp_path / "images", database, ttl=10)
    image = await artifacts.create(USER, b"image", "image/png")
    async with artifacts.lease(USER, image.id) as path:
        assert await artifacts.cleanup(time.time() + 100) == 0 and path.exists()
    assert await artifacts.cleanup(time.time() + 100) == 1 and not path.exists()
    with pytest.raises(ArtifactUnavailable):
        async with artifacts.lease(USER, image.id):
            pytest.fail("Expired image must be unavailable")


async def test_invalid_images_and_paths_rejected(database, tmp_path):
    artifacts = ArtifactClient(tmp_path / "images", database, max_bytes=2)
    with pytest.raises(ValueError):
        await artifacts.create(USER, b"too big", "image/png")
    with pytest.raises(ArtifactUnavailable):
        artifacts._path("../escape")


async def test_cancel_waits_for_writer_and_removes_unregistered_file(database, tmp_path, monkeypatch):
    artifacts = ArtifactClient(tmp_path / "images", database)
    loop = asyncio.get_running_loop()
    writing = asyncio.Event()
    release = threading.Event()

    @contextmanager
    def blocked(path, mode):
        with open(path, mode) as handle:
            loop.call_soon_threadsafe(writing.set)
            assert release.wait(5)
            yield handle

    monkeypatch.setattr("framework.clients.artifacts.open", blocked, raising=False)
    task = asyncio.create_task(artifacts.create(USER, b"image", "image/png"))
    try:
        await asyncio.wait_for(writing.wait(), 3)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not list(artifacts.root.iterdir())
    assert await artifacts.cleanup(time.time() + 86400) == 0


async def test_failed_write_removes_only_its_own_file(database, tmp_path, monkeypatch):
    artifacts = ArtifactClient(tmp_path / "images", database)
    key = UUID(int=7)
    monkeypatch.setattr("framework.clients.artifacts.uuid4", lambda: key)

    @contextmanager
    def failed(path, mode):
        with open(path, mode) as handle:
            yield handle
            raise OSError("disk full")

    monkeypatch.setattr("framework.clients.artifacts.open", failed, raising=False)
    with pytest.raises(OSError, match="disk full"):
        await artifacts.create(USER, b"image", "image/png")
    assert not list(artifacts.root.iterdir())

    original = artifacts.root / key.hex
    original.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        await artifacts.create(USER, b"image", "image/png")
    assert original.read_bytes() == b"existing"
