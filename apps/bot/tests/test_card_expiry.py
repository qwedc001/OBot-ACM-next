"""A lost page must never release stale or partially authorized images."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.clients.artifacts import ArtifactUnavailable
from framework.clients.cpcfinder import CPCSchoolCandidate, CPCStudentDetail
from framework.contracts import AccessDenied, RequestContext, Role, SceneKind, SceneRef
from framework.services.contests import ContestSnapshot, ContestsService
from framework.services.cpcfinder import CPCFinderService
from framework.services.help import HelpService
from framework.services.profiles import ProfilesService

from .conftest import USER, access
from .test_contests import NOW
from .test_contests import SAMPLE as CONTEST
from .test_help import help_catalog
from .test_profiles import SAMPLE as PROFILE


@pytest.fixture
def renderer():
    pages = [SimpleNamespace(id="first"), SimpleNamespace(id="second")]
    client = Mock()
    client.render = AsyncMock(return_value=pages[0])
    client.render_pages = AsyncMock(return_value=pages)
    client.artifacts.read = AsyncMock(side_effect=ArtifactUnavailable("private path"))
    return client


def context(check=None):
    return RequestContext(USER, SceneRef("qq", "bot", SceneKind.GROUP, "g"), "event", command_allowed=check)


@pytest.mark.parametrize("failure", [ArtifactUnavailable, FileNotFoundError, None])
async def test_help_rechecks_permissions_after_reading_pages(renderer, failure):
    current = Role.SUPERUSER

    async def check(spec):
        return await access(current)(spec)

    async def read(actor, key):
        nonlocal current
        if key == "second":
            current = Role.EVERYONE
            if failure:
                raise failure("private path")
        return b"admin page"

    renderer.artifacts.read.side_effect = read
    result = await HelpService(help_catalog(), renderer).reply(context(check))
    assert isinstance(result, str) and "/help" in result and "运行状态" not in result
    assert "private path" not in result and renderer.artifacts.read.await_count == 2
    assert ("图片暂不可用" if failure else "权限发生变化") in result


async def test_help_does_not_swallow_access_denied(renderer):
    renderer.artifacts.read.side_effect = AccessDenied
    with pytest.raises(AccessDenied):
        await HelpService(help_catalog(), renderer).reply(context(access()))


async def test_expired_profile_reuses_original_query(renderer):
    client = AsyncMock()
    client.profile.return_value = PROFILE
    service = ProfilesService({"codeforces": client}, renderer, AsyncMock())
    result = await service.reply(context(), "codeforces", "example")
    assert PROFILE.text() in result and "图片暂不可用" in result and "private path" not in result
    client.profile.assert_awaited_once()


@pytest.mark.parametrize("detail", [False, True])
async def test_expired_contest_page_discards_the_entire_image_reply(renderer, detail):
    service = ContestsService(None, {}, renderer)
    service.collect = AsyncMock(return_value=ContestSnapshot((CONTEST,), (), NOW))
    renderer.artifacts.read.side_effect = (b"first page", ArtifactUnavailable("private path"))
    try:
        pages = await service.detail(context(), CONTEST.key) if detail else await service.listing(context())
        result = "".join(pages)
        assert CONTEST.name in result and "图片暂不可用" in result and "private path" not in result
        service.collect.assert_awaited_once()
    finally:
        await service.close()


async def test_expired_xcpc_cards_preserve_student_and_school_details(renderer):
    service = CPCFinderService(Mock(), renderer)
    stats = dict(champion=1, second=0, third=0, gold=2, silver=0, bronze=1, rating=1900)
    student = CPCStudentDetail("s1", "示例选手", "示例高校", rank=2, **stats)
    school = CPCSchoolCandidate("s2", "示例高校", max_rank=3, **stats)
    student_text = await service._render_student_profile(context(), student, [], True)
    school_text = await service._render_school_profile(context(), school, [], True)
    assert "示例选手 / 示例高校" in student_text and "已返回文字资料" in student_text
    assert "示例高校" in school_text and "已返回文字资料" in school_text
