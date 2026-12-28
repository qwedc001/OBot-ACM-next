"""Offline checks for the same renderer/child/artifact path used by commands."""

import asyncio
import io
import os
import shutil
import subprocess
import sys
from base64 import b64decode
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace

import psutil
import pytest
import pytest_asyncio
from PIL import Image

from framework.clients.artifacts import ArtifactClient
from framework.clients.jobs import JobQueue, QueueFull
from framework.clients.renderer import RenderClient
from framework.contracts import AccessDenied
from framework.views import takumi
from framework.views.gradients import Gradient, gradients, luminance, pick_gradient
from framework.views.takumi import CardRenderer, view

from .conftest import ROOT, USER
from .render_backends import CardProbe
from .test_render_processes import until


@pytest_asyncio.fixture
async def renderer(database, tmp_path):
    jobs = JobQueue(workers=1, capacity=1, timeout=20)
    await jobs.start()
    client = RenderClient(jobs, ArtifactClient(tmp_path, database))
    client.register("card", CardProbe())
    try:
        yield client
    finally:
        await client.close()
        await jobs.close()


def test_descriptor_imports_no_native_library():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from framework.views.takumi import TakumiBackend; "
            "assert 'takumi_py' not in sys.modules and 'jinja2' not in sys.modules",
        ],
        check=True,
    )


def test_escapes_user_data_and_preserves_only_compiled_nested_markup():
    from jinja2 import UndefinedError

    text = '中文 <b> & " </style><img src="https://example.org"> {{ 7 * 7 }} {% include "x" %}'
    body = view("shared/text.html", rows=[text])
    assert "中文 &lt;b&gt; &amp; &#34;" in body and "<img" not in body
    assert "{{ 7 * 7 }}" in body and "49" not in body
    card = view(
        "shared/card.html",
        body=body,
        title="<title>",
        width=1024,
        tips="提示",
        dark=False,
        credits=["1"],
        colors=("#ffffff", "#000000"),
        veil="#ffffffb2",
        stylesheet="",
    )
    assert body in card and "&lt;title&gt;" in card and "<footer>" in card and "Na1coSans" in card
    with pytest.raises(UndefinedError):
        view("shared/text.html")


@pytest.mark.parametrize(
    "name",
    [
        "unknown.html",
        "../card.html",
        "/tmp/index.html",
        "shared/../../text.html",
        "shared/base.css",
        "shared\\text.html",
        "shared/x.html%00",
    ],
)
def test_views_reject_missing_or_unsafe_file_names(name):
    with pytest.raises(ValueError):
        view(name)


def test_views_resolve_package_and_template_links_but_reject_links_outside(tmp_path):
    # Import a fresh module through an alias, as in macOS /var -> /private/var.
    package = tmp_path / "package"
    package.mkdir()
    shutil.copyfile(takumi.__file__, package / "takumi.py")
    alias = tmp_path / "alias"
    templates = tmp_path / "resources"
    templates.mkdir()
    (templates / "text.html").write_text("{{ text }}")
    (tmp_path / "outside.html").write_text("outside")
    try:
        alias.symlink_to(package, target_is_directory=True)
        (package / "templates").symlink_to(templates, target_is_directory=True)
        (templates / "escape.html").symlink_to(tmp_path / "outside.html")
    except OSError:
        if os.name == "nt":
            pytest.skip("Windows requires permission to create symlinks")
        raise
    spec = spec_from_file_location("framework.views.alias_probe", alias / "takumi.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.view("text.html", text="<test>") == "&lt;test&gt;"
    with pytest.raises(ValueError, match="Unknown view"):
        module.view("escape.html")


def test_stylesheets_must_be_known_package_css():
    with pytest.raises(ValueError):
        CardRenderer().prepare("", stylesheet="../main.css")


def test_preserves_full_palette_and_help_brightness():
    assert len(gradients()) == 396
    assert gradients()[0] == Gradient("#1 Omolon", ("#091E3A", "#2F80ED", "#2D9EE0"))
    assert {len(choice.colors) for choice in gradients()} == {2, 3}
    assert all(luminance(pick_gradient(dark=True).colors[-1]) <= 0.75 for _ in range(30))
    with pytest.raises(ValueError):
        Gradient("bad", ("#000000", 'url("https://example.org")'))


def test_bounded_raster_preserves_alpha_and_rejects_markup():
    stream = io.BytesIO()
    Image.new("RGBA", (40, 24), (15, 40, 200, 128)).save(stream, "PNG")
    uri = CardRenderer.image(stream.getvalue(), max_side=20)
    with Image.open(io.BytesIO(b64decode(uri.split(",")[1]))) as png:
        assert png.size == (20, 12)
        assert png.getpixel((10, 6))[3] == 128
    with pytest.raises(OSError):
        CardRenderer.image(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    with pytest.raises(ValueError):
        CardRenderer.image(bytes(8 * 1024 * 1024 + 1))


async def test_real_chinese_card_and_artifact_scope(renderer):
    logo = io.BytesIO()
    Image.new("RGBA", (40, 24), (254, 1, 5, 255)).save(logo, "PNG")
    artifact = await renderer.render(USER, "card", {"rows": ["示例 <标签> / 中文"], "logo": logo.getvalue()})
    data = await renderer.artifacts.read(USER, artifact.id)
    with Image.open(io.BytesIO(data)) as png:
        assert png.format == "PNG"
        assert png.size == (artifact.width, artifact.height) == (1172, png.height)
        assert 850 <= png.height <= 1300
        assert png.convert("RGB").getpixel((166, 440)) == (254, 1, 5)
    with pytest.raises(AccessDenied):
        await renderer.artifacts.read(ROOT, artifact.id)


async def test_measured_pages_keep_whole_rows_and_same_gradient(renderer):
    pages = await renderer.render_pages(
        USER, "card", {"rows": [("中文\n" * 68) + value for value in "甲乙丙"]}
    )
    assert len(pages) == 2
    assert 2750 < pages[0].height - pages[1].height < 3050
    colors = []
    for page in pages:
        data = await renderer.artifacts.read(USER, page.id)
        with Image.open(io.BytesIO(data)) as png:
            colors.append(png.convert("RGB").getpixel((png.width - 72, png.height // 2)))
    assert all(abs(a - b) <= 1 for a, b in zip(*colors, strict=True))


@pytest.mark.parametrize(
    "options", [{"width": 8193}, {"rows": ["条目\n" * 200]}, {"width": 4096, "rows": ["条目\n" * 135]}]
)
async def test_oversized_cards_fail_before_drawing(renderer, options):
    with pytest.raises(ValueError, match="Isolated renderer unavailable"):
        await renderer.render_pages(USER, "card", {"rows": ["条目"], **options})


async def test_failing_backend_does_not_expose_model_or_poison_worker(renderer):
    with pytest.raises(OSError) as error:
        await renderer.render(USER, "card", {"fail": "private-credential"})
    assert "private-credential" not in str(error.value)
    assert (await renderer.render(USER, "card", {"rows": ["恢复"]})).width == 1172


async def test_busy_queue_cancellation_reaps_native_worker_then_resumes(renderer, tmp_path):
    started = tmp_path / "started"
    busy = asyncio.create_task(renderer.render(USER, "card", {"started": str(started)}))
    await until(lambda: started.exists() and started.stat().st_size)
    pid = int(started.read_text())
    assert pid != os.getpid()
    pending = asyncio.create_task(renderer.render(USER, "card", {"rows": ["继续"]}))
    await until(lambda: renderer.jobs.pending == 1)
    with pytest.raises(QueueFull):
        await renderer.render(USER, "card", {"rows": ["溢出"]})
    busy.cancel()
    with pytest.raises(asyncio.CancelledError):
        await busy
    assert (await pending).width == 1172
    assert not psutil.pid_exists(pid)


def test_block_measurement_uses_the_supplied_width():
    renderer = CardRenderer()
    blocks = [view("shared/text.html", rows=[text]) for text in ("短", "很长的标题" * 10)]
    narrow = renderer.measure_blocks(blocks, width=320)
    wide = renderer.measure_blocks(blocks, width=950)
    assert narrow[0] == wide[0] and narrow[1] > wide[1] > wide[0]
    assert renderer.fit_size(["123"], 200, 56, 40) == 56
    assert renderer.fit_size(["很长的指标" * 3], 200, 56, 40) == 40
    assert renderer.optional_image(b"not a raster") is None


def test_measurement_rejects_multiple_siblings_in_one_block():
    block = view("shared/text.html", rows=["A", "B"])
    with pytest.raises(ValueError, match="single root"):
        CardRenderer().measure_blocks([block], width=916)


def test_flow_checks_disjoint_column_ranges_before_splitting(monkeypatch):
    renderer = CardRenderer()
    monkeypatch.setattr(renderer, "draw", lambda page: page.rows)

    def prepare(rows):
        return SimpleNamespace(rows=rows, fits=len(rows) <= 4 or 6 <= len(rows) <= 8)

    def breaks(rows):
        return (size for size in (6, 13) if size <= len(rows))

    rows = list(range(23))
    assert list(renderer.flow(rows, prepare, layout_breaks=breaks)) == [rows[:8], rows[8:16], rows[16:]]
    assert list(renderer.flow(rows[:5], prepare, layout_breaks=breaks)) == [rows[:4], rows[4:5]]
    assert list(renderer.flow(rows[:6], prepare, layout_breaks=breaks)) == [rows[:6]]
