"""Shared fixtures: the fake tool, settings kept in a temp folder, and the browser to drive."""
import os

import pytest
from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

import algotool
from mock_tool import MODES, MockTool

# Browser for the tests: "msedge" (default, the installed Edge), "chrome", or "chromium" for the
# browser downloaded by "playwright install chromium" (for build machines without Edge).
CHANNEL = os.environ.get("ALGOTOOL_TEST_CHANNEL", "msedge")
# Seconds allowed for each page or file load. The fake tool answers at once; raise it on a slow build machine.
TIMEOUT = float(os.environ.get("ALGOTOOL_TEST_TIMEOUT", "20"))


@pytest.fixture(scope="session")
def channel():
    """The browser channel, or skip the browser tests if that browser cannot start."""
    try:
        with sync_playwright() as playwright:
            playwright.chromium.launch(channel=None if CHANNEL == "chromium" else CHANNEL, headless=True).close()
    except PWError as error:
        pytest.skip(f"browser not available ({str(error).splitlines()[0]}); set ALGOTOOL_TEST_CHANNEL")
    return CHANNEL


@pytest.fixture(scope="session")
def timeout():
    """Seconds allowed for each page or file load."""
    return TIMEOUT


@pytest.fixture(params=MODES)
def tool(request):
    """The fake tool, once per page behaviour."""
    mock = MockTool(request.param)
    yield mock
    mock.stop()
    assert not mock.danger, "a forbidden button was clicked, or a Submit was sent without a load"


@pytest.fixture
def one_tool():
    """The fake tool in its default behaviour only, for tests that do not depend on it."""
    mock = MockTool()
    yield mock
    mock.stop()
    assert not mock.danger


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    """Keep settings.json and tool_url.txt in a temp folder, never next to the code."""
    folder = tmp_path / "code"
    folder.mkdir()
    monkeypatch.setattr(algotool, "SETTINGS_FILE", folder / "settings.json")
    monkeypatch.setattr(algotool, "URL_FILE", folder / "tool_url.txt")
    monkeypatch.setattr(algotool.Session, "POLL", 0.1)  # the fake tool answers at once
    return folder


@pytest.fixture
def out(tmp_path):
    """The config folder of the test."""
    return tmp_path / "configs"


@pytest.fixture
def session(tool, out, tmp_path, channel, timeout):
    """An open algotool.Session on the fake tool."""
    log = []
    with algotool.Session(tool.url, out, timeout=timeout, channel=channel, headless=True,
                          profile=tmp_path / "profile", log=log.append) as opened:
        opened.lines = log
        yield opened
