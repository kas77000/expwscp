"""Tests of the command-line script."""
import argparse

import pytest

import algotool
import fetch_configs
from mock_tool import MISSING


def args(*instances, everything=False):
    return argparse.Namespace(instances=list(instances), all=everything)


def test_instance_name():
    assert fetch_configs.instance_name("1") == "APIA"
    assert fetch_configs.instance_name("12") == "IFDEVA"
    assert fetch_configs.instance_name("M") == "APIM"
    assert fetch_configs.instance_name("IFDEVA") == "IFDEVA"
    assert fetch_configs.instance_name("99") == "99"


def test_pick_instances_from_the_command_line():
    assert fetch_configs.pick_instances(args(everything=True)) == algotool.INSTANCES
    assert fetch_configs.pick_instances(args("apia", "c", "APIA", "3")) == ["APIA", "APIC"]
    assert fetch_configs.pick_instances(args("APIA", "all")) == algotool.INSTANCES


def test_pick_instances_asks_when_none_given(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _prompt: "2, ifdeva;M")
    assert fetch_configs.pick_instances(args()) == ["APIB", "IFDEVA", "APIM"]
    assert " 1. APIA" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    assert fetch_configs.pick_instances(args()) == algotool.INSTANCES


def test_tool_url_is_asked_once_then_saved(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt: " http://tool/main.jsp ")
    assert fetch_configs.tool_url(argparse.Namespace(url=None)) == "http://tool/main.jsp"
    monkeypatch.setattr("builtins.input", lambda _prompt: pytest.fail("must not ask again"))
    assert fetch_configs.tool_url(argparse.Namespace(url=None)) == "http://tool/main.jsp"
    assert fetch_configs.tool_url(argparse.Namespace(url="http://other")) == "http://other"


def test_no_url_given_stops(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    with pytest.raises(SystemExit, match="No address given"):
        fetch_configs.tool_url(argparse.Namespace(url=None))


def test_main_fetches_and_reports_failures(one_tool, out, tmp_path, channel, timeout, capsys):
    options = ["--url", one_tool.url, "--out", str(out), "--profile", str(tmp_path / "profile"), "--headless",
               "--timeout", str(timeout), "--channel", channel]
    with pytest.raises(SystemExit) as stop:
        fetch_configs.main(options + ["IFDEVA", "B"])
    assert stop.value.code == 0
    assert (out / "IFDEVA" / "ai.fixmsg.properties").is_file() and (out / "APIB" / "venuefixtags.xml").is_file()
    assert not (out / "APIB" / MISSING).exists()
    assert "Done: 2 ok (IFDEVA APIB), 0 failed" in capsys.readouterr().out

    with pytest.raises(SystemExit) as stop:
        fetch_configs.main(options + ["APIZ", "APIA"])
    assert stop.value.code == 1
    printed = capsys.readouterr().out
    assert "Done: 1 ok (APIA), 1 failed" in printed and "FAILED  APIZ: APIZ is not in the table" in printed
    assert one_tool.submits == []
