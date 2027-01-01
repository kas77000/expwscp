"""Tests of algotool: settings, fetch and deploy, against the fake tool."""
import json
from pathlib import Path

import pytest

import algotool
from mock_tool import FILES, MISSING

FIX, VEN = "ai.fixmsg.properties", "ai.venue.properties"


def yes(*_args):
    """A confirm callback that always deploys."""
    return True


def edit(out, instance, filename, old, new, crlf=False):
    """Change the local copy of a file, as the user would in an editor."""
    path = out / instance / filename
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(old, new)
    path.write_bytes(data.replace(b"\n", b"\r\n") if crlf else data)


# ---- settings -----------------------------------------------------------------

def test_is_missing():
    assert algotool.is_missing("ai.osu.properties does not exist at APII. Please select another file.")
    assert algotool.is_missing("  ai.osu.properties does not exist at APII.  Please select another file\n")
    assert not algotool.is_missing("CHECK_EOF:TRUE\nx does not exist at y. Please select another file.")
    assert not algotool.is_missing("")


def test_settings_are_saved_and_read_back(settings):
    assert algotool.load_settings() == {}
    assert algotool.saved_url() == ""
    assert algotool.config_folder() == Path.home() / "Documents" / "AlgoConfigs"
    assert algotool.save_url("  http://tool/main.jsp ") is True
    assert algotool.save_setting("config_folder", "D:/cfg") is True
    assert json.loads((settings / "settings.json").read_text()) == {"url": "http://tool/main.jsp",
                                                                   "config_folder": "D:/cfg"}
    assert algotool.saved_url() == "http://tool/main.jsp"
    assert algotool.config_folder() == Path("D:/cfg")


def test_old_url_file_is_a_fallback_and_is_not_written(settings):
    (settings / "tool_url.txt").write_text("http://shared/tool.jsp\n")
    assert algotool.saved_url() == "http://shared/tool.jsp"
    algotool.save_url("http://mine/tool.jsp")
    assert algotool.saved_url() == "http://mine/tool.jsp"
    assert (settings / "tool_url.txt").read_text() == "http://shared/tool.jsp\n"


def test_unreadable_or_unwritable_settings(settings, monkeypatch):
    (settings / "settings.json").write_text("not json")
    assert algotool.load_settings() == {}
    monkeypatch.setattr(algotool, "SETTINGS_FILE", settings / "no-such-folder" / "settings.json")
    assert algotool.save_setting("url", "http://x") is False


def test_local_files(out):
    assert algotool.local_files(out, "APIA") == []
    (out / "APIA" / "sub").mkdir(parents=True)
    for name in ("b.properties", "a.xml", "_manifest.json"):
        (out / "APIA" / name).write_text("x")
    assert algotool.local_files(out, "APIA") == ["a.xml", "b.properties"]


# ---- fetch --------------------------------------------------------------------

def test_fetch_saves_existing_files_only(session, tool, out):
    (out / "APIA").mkdir(parents=True)
    placeholder = out / "APIA" / MISSING  # left by an earlier version
    placeholder.write_text(tool.content("APIA", MISSING), encoding="utf-8")

    assert session.fetch("APIA") == []

    assert algotool.local_files(out, "APIA") == sorted(name for name in FILES if name != MISSING)
    assert not placeholder.exists()
    for name in FILES:
        if name != MISSING:
            assert (out / "APIA" / name).read_bytes().decode("utf-8") == tool.content("APIA", name)
    manifest = json.loads((out / "APIA" / "_manifest.json").read_text())
    assert manifest["instance"] == "APIA" and manifest["server"] == "host-a"
    assert manifest["not_on_server"] == [MISSING] and len(manifest["files"]) == len(FILES) - 1
    assert any("does not exist on APIA, skipped" in line for line in session.lines)
    assert len(session.ctx.pages) == 1, "the config tab must be closed after the fetch"
    assert tool.submits == []


def test_fetch_two_instances_in_a_row(session, tool, out):
    session.fetch("APIB")
    session.fetch("IFDEVA")
    assert "for APIB" in (out / "APIB" / FIX).read_text(encoding="utf-8")
    assert "for IFDEVA" in (out / "IFDEVA" / FIX).read_text(encoding="utf-8")


def test_fetch_warns_about_empty_and_identical_files(session, tool):
    tool.live[("APIA", FIX)] = ""
    tool.live[("APIA", VEN)] = tool.content("APIA", "ai.brokerweight.properties")
    warnings = session.fetch("APIA")
    assert f"APIA/{FIX}: content is empty" in warnings
    assert f"APIA/{VEN}: identical to ai.brokerweight.properties" in warnings


def test_unknown_instance_is_refused(session, out):
    with pytest.raises(RuntimeError, match="APIZ is not in the table"):
        session.fetch("APIZ")
    folder = session.dump_debug("APIZ")
    assert folder == out / "_debug" and list(folder.glob("APIZ_*.html"))


def test_button_with_another_onclick_is_not_clicked(session):
    session.open_instance("APIA")
    frame = session._find_frame(algotool.FILE_SELECT, 5)  # pylint: disable=protected-access
    with pytest.raises(RuntimeError, match="not clicking"):
        session._click_checked(frame, "Cancel", "updatedata")  # pylint: disable=protected-access


def test_page_that_is_not_the_tool(session, one_tool, monkeypatch):
    asked = []
    monkeypatch.setattr(session, "url", one_tool.url.replace("algoServerMainTool.jsp", "other.jsp"))
    monkeypatch.setattr(session, "timeout", 1)
    monkeypatch.setattr(session, "headless", False)  # the login prompt is only used with a visible browser
    monkeypatch.setattr(session, "ask", asked.append)
    with pytest.raises(RuntimeError, match='"Change Config File" button was not found'):
        session.open_instance("APIA")
    assert len(asked) == 1 and "Log in" in asked[0]


# ---- deploy -------------------------------------------------------------------

def test_deploy_sends_the_local_file_and_verifies_it(session, tool, out):
    session.fetch("APIA")
    before = tool.content("APIA", FIX)
    edit(out, "APIA", FIX, b"CITI.AT 800", b"CITI.AT 900", crlf=True)
    seen = []

    def confirm(name, filename, diff):
        seen.append((name, filename, diff))
        return True

    assert session.deploy("APIA", FIX, confirm) == "deployed"

    assert tool.content("APIA", FIX) == before.replace("CITI.AT 800", "CITI.AT 900")
    assert "\r" not in tool.content("APIA", FIX)
    assert tool.submits == [f"APIA/{FIX}"]
    assert seen[0][:2] == ("APIA", FIX) and "-CITI.AT 800" in seen[0][2] and "+CITI.AT 900" in seen[0][2]
    backups = list((out / "_backups" / "APIA").glob(f"{FIX}.*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes().decode("utf-8") == before
    assert tool.content("APIB", FIX) == before.replace("APIA", "APIB"), "other instances are untouched"
    assert len(session.ctx.pages) == 1


def test_deploy_identical_file_sends_nothing(session, tool):
    session.fetch("APIA")
    assert session.deploy("APIA", FIX, yes) == "identical"
    assert tool.submits == []


def test_deploy_cancelled_sends_nothing(session, tool, out):
    session.fetch("APIA")
    edit(out, "APIA", FIX, b"CITI.AT 800", b"CITI.AT 1")
    assert session.deploy("APIA", FIX, lambda *_args: False) == "cancelled"
    assert tool.submits == [] and "CITI.AT 800" in tool.content("APIA", FIX)


def test_deploy_file_missing_on_the_server_is_refused(session, tool, out):
    (out / "APIA").mkdir(parents=True)
    (out / "APIA" / MISSING).write_text("X=1\n")
    with pytest.raises(algotool.NotOnServer, match="does not exist on APIA"):
        session.deploy("APIA", MISSING, yes)
    (out / "APIA" / "unknown.properties").write_text("X=1\n")
    with pytest.raises(algotool.NotOnServer, match="not in the Config File list"):
        session.deploy("APIA", "unknown.properties", yes)
    assert tool.submits == []


@pytest.mark.parametrize("content, reason", [
    (b"  \n", "is empty"),
    (b"\xff\xfe\x00bad", "not valid UTF-8"),
    (b"ai.osu.properties does not exist at APIA. Please select another file.", "does not exist"),
])
def test_deploy_refuses_a_bad_local_file(session, one_tool, out, content, reason):
    (out / "APIA").mkdir(parents=True)
    (out / "APIA" / FIX).write_bytes(content)
    with pytest.raises(RuntimeError, match=reason):
        session.deploy("APIA", FIX, yes)
    assert one_tool.submits == []


def test_deploy_stops_if_the_server_keeps_something_else(session, tool, out, monkeypatch):
    session.fetch("APIA")
    edit(out, "APIA", FIX, b"CITI.AT 800", b"CITI.AT 2")
    real_post = tool.post

    def post_then_corrupt(path, form):
        answer = real_post(path, form)
        if tool.submits:
            tool.live[("APIA", FIX)] = "something else\n"
        return answer

    monkeypatch.setattr(tool, "post", post_then_corrupt)
    with pytest.raises(RuntimeError, match="reading it back gives different content"):
        session.deploy("APIA", FIX, yes)
    assert list((out / "_backups" / "APIA").glob("*.after"))


def test_deploy_stops_if_the_finished_message_never_comes(session, tool, out, monkeypatch):
    session.fetch("APIA")
    edit(out, "APIA", FIX, b"CITI.AT 800", b"CITI.AT 3")
    real_post = tool.post
    monkeypatch.setattr(tool, "post", lambda path, form: "<html></html>" if "QuickShutVenue" in path
                        else real_post(path, form))
    monkeypatch.setattr(session, "timeout", 3)
    with pytest.raises(RuntimeError, match="did not appear"):
        session.deploy("APIA", FIX, yes)
