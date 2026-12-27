"""Keep the official CLI, its default config and its caches in a private directory."""

import json
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from .processes import finish_io, run_process
from .processes import process_environment as cli_environment


class PeeperCLIError(Exception):
    """Safe diagnostic code, without upstream logs or configuration values."""


def _stage(source: Path, work: Path):
    """Reuse static fonts only. Requests never share writable CLI state."""
    fonts = source / "peeper/fonts"
    omit = shutil.ignore_patterns(".*", "__pycache__", "*.log", "config.json")

    def ignore(directory, names):
        path = Path(directory)
        skipped = set(omit(directory, names))
        skipped.update(name for name in names if (path / name).is_symlink())
        if path == source:
            # Ignore stale CLI output and development files in the checkout.
            skipped.update({"docs", "test", "tests", "board.png", "output.png", "version.txt"})
        elif path == source / "data":
            # The only shipped file here is tips.json. Caches, locks, local logos
            # and previous outputs must not influence another board.
            skipped.update(set(names) - {"tips.json"})
        elif path == fonts / "na1co-sans":
            skipped.update({"source", "webfonts", "variable"})
        return skipped

    def copy(src, dst):
        path = Path(src)
        if path.is_relative_to(fonts) and path.suffix.lower() in {".ttf", ".otf"}:
            # The CLI only reads these immutable assets. Different volumes and
            # filesystems without hard links fall back to a normal copy.
            try:
                os.link(src, dst)
                return dst
            except OSError:
                pass
        return shutil.copy2(src, dst)

    shutil.copytree(source, work, dirs_exist_ok=True, ignore=ignore, copy_function=copy)


def prepare_workspace(source: Path, work: Path, config: dict, snapshots=()):
    """The default config path selects data/<id>-<day>.json in the pinned CLI."""
    _stage(source, work)
    # copytree copies directory permissions too. Restore privacy before writing secrets.
    work.chmod(0o700)
    (work / "data").mkdir(exist_ok=True)
    (work / "config.json").write_text(json.dumps([config], ensure_ascii=False), encoding="utf-8")
    for snapshot in snapshots:
        day = date.fromisoformat(snapshot["day"]).isoformat()
        path = work / "data" / f"{config['id']}-{day}.json"
        path.write_text(json.dumps(snapshot["payload"], ensure_ascii=False), encoding="utf-8")
        os.utime(path, (snapshot["captured_at"], snapshot["captured_at"]))


@asynccontextmanager
async def cli_workspace(source, config, snapshots=()):
    directory = tempfile.TemporaryDirectory(prefix="obot-peeper-")
    work = Path(directory.name)
    try:
        await finish_io(prepare_workspace, source, work, config, snapshots)
        yield work
    finally:
        await finish_io(directory.cleanup)


async def run_cli(work: Path, arguments: list[str], *, timezone: str, timeout: float = 55, proxy=None):
    """Require a successful exit and a fresh 'ok' marker. Never expose upstream logs."""
    marker = work / "last_traceback.log"
    marker.unlink(missing_ok=True)
    code = await run_process(
        [str(work / "main.py"), "--config", str(work / "config.json"), *arguments],
        cwd=work,
        environment={
            **cli_environment(timezone),
            **(proxy or {}),
            "HOME": str(work),
            "USERPROFILE": str(work),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        timeout=timeout,
    )
    if code:
        raise PeeperCLIError("cli_exit")
    try:
        success = await finish_io(marker.read_bytes)
    except OSError:
        raise PeeperCLIError("missing_status") from None
    if success.strip() != b"ok":
        raise PeeperCLIError("cli_failed")
