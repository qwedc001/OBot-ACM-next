"""Bounded, cancellable private jobs for transforming local images and encoding speech."""

import json
import tempfile
from pathlib import Path

from ..integration.processes import finish_io, process_environment, run_process
from ..paths import BOT_ROOT
from .base import Client

MAX_BYTES = 16 * 1024 * 1024
MAX_VOICE = 1024 * 1024


class MediaClient(Client):
    dependencies = ("clients.jobs",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.jobs)

    def __init__(self, jobs):
        self.jobs = jobs

    async def mirror(self, source, direction):
        return await self._submit("mirror", {"direction": direction}, source)

    async def speech(self, root, text):
        return await self._submit("speech", {"root": str(root.absolute()), "text": text})

    async def _submit(self, kind, options, source=None):
        async def execute():
            directory = tempfile.TemporaryDirectory(prefix="obot-media-")
            work = Path(directory.name)

            def prepare():
                (work / "options.json").write_text(json.dumps(options), encoding="utf-8")
                if kind == "mirror":
                    if isinstance(source, Path):
                        with source.open("rb") as handle:
                            data = handle.read(MAX_BYTES + 1)
                    else:
                        data = source
                    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
                        raise ValueError("Unsupported image source")
                    (work / "source").write_bytes(data)

            def result():
                limit = MAX_VOICE if kind == "speech" else MAX_BYTES
                with (work / "result").open("rb") as handle:
                    data = handle.read(limit + 1)
                if not 0 < len(data) <= limit:
                    raise ValueError("Invalid media size")
                return data

            try:
                await finish_io(prepare)
                code = await run_process(
                    ["-m", "framework.integration.media_worker", kind],
                    cwd=work,
                    environment={**process_environment(), "PYTHONPATH": str(BOT_ROOT)},
                    timeout=min(self.jobs.timeout, 15),
                )
                if code == 2:
                    raise ImportError("Optional media dependency unavailable")
                if code:
                    raise ValueError("Cannot process media")
                return await finish_io(result)
            finally:
                await finish_io(directory.cleanup)

        future = await self.jobs.submit(kind, execute)
        return await future
