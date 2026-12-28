"""Optional EasyOCR, lazy-loaded in a worker; models live in LocalStore data."""

import asyncio
import io
import threading

from .base import Client


class OcrClient(Client):
    @classmethod
    def build(cls, container):
        return cls(
            (container.data_dir or container.settings.obot_data_dir) / "ocr",
            enabled=container.settings.obot_ocr_enabled,
            gpu=container.settings.obot_ocr_gpu,
        )

    def __init__(self, directory, *, enabled=False, gpu=False):
        self.directory, self.enabled, self.gpu = directory, enabled, gpu
        self._reader = None
        self._latin_reader = None
        self._lock = threading.Lock()

    def _read(self, data):
        import easyocr
        import numpy as np
        from PIL import Image

        from ..curation.pickone.hashing import make_thumbnail

        # Keep the lock inside the worker: cancellation cannot stop native inference.
        with self._lock:
            if self._reader is None:
                self.directory.mkdir(parents=True, exist_ok=True)
                self._reader = easyocr.Reader(
                    ["ch_sim", "en"],
                    gpu=self.gpu,
                    model_storage_directory=str(self.directory),
                    user_network_directory=str(self.directory / "user_network"),
                    verbose=False,
                )
            with Image.open(io.BytesIO(make_thumbnail(data, max_side=2048))) as image:
                image.seek(0)
                image.thumbnail((2048, 2048))
                pixels = np.array(image.convert("RGB"))
            return " ".join(self._reader.readtext(pixels, detail=0))[:512]

    async def read(self, data):
        if not self.enabled:
            return ""
        return await asyncio.to_thread(self._read, data)

    def _latin_line(self, line, allowlist):
        import easyocr
        import numpy as np

        if self._latin_reader is None:
            self.directory.mkdir(parents=True, exist_ok=True)
            self._latin_reader = easyocr.Reader(
                ["en"],
                detector=False,
                download_enabled=False,
                gpu=self.gpu,
                model_storage_directory=str(self.directory),
                user_network_directory=str(self.directory / "user_network"),
                verbose=False,
            )
        result = self._latin_reader.recognize(np.asarray(line), detail=1, allowlist=allowlist)
        return (str(result[0][1]), float(result[0][2])) if result else ("", 0.0)

    def _read_lines(self, work, stopped):
        def recognize(line, allowlist):
            # An in-flight native call must finish, but a cancelled sheet must
            # not continue through dozens of remaining cells.
            if stopped.is_set():
                raise asyncio.CancelledError
            return self._latin_line(line, allowlist)

        # A cancelled waiter must not keep a thread-pool slot for the rest
        # of another sheet's inference.
        while not self._lock.acquire(timeout=0.1):
            if stopped.is_set():
                raise asyncio.CancelledError
        try:
            if stopped.is_set():
                raise asyncio.CancelledError
            return work(recognize)
        finally:
            self._lock.release()

    async def read_latin_lines(self, work):
        """Run a fixed-layout document's line extraction and OCR in one worker."""
        if not self.enabled:
            raise RuntimeError("OCR disabled")
        stopped = threading.Event()
        try:
            return await asyncio.to_thread(self._read_lines, work, stopped)
        finally:
            stopped.set()
