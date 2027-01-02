"""The fair test itself: are the hidden tests fair, and does the runner keep away from the real Claude folder? No model
is called."""

import os
import shutil
from pathlib import Path

import pytest

from eval import drive
from eval.drive_jobs import JOBS


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(drive, "HOME", tmp_path / "drive")


@pytest.mark.parametrize("name", JOBS)
def test_hidden_tests_fail_before_and_pass_on_the_right_answer(name, tmp_path):
    if any(f.endswith(".js") for f in JOBS[name]["files"]) and not shutil.which("node"):
        pytest.skip("no node here")
    for folder, answer in ((tmp_path / "before", {}), (tmp_path / "after", JOBS[name]["fix"])):
        drive.put(folder, JOBS[name]["files"] | answer)
        assert drive.grade(name, folder) == bool(answer)


def test_there_are_twenty_and_the_agent_is_not_shown_the_answer(tmp_path):
    assert len(JOBS) == 20 and set(drive.TRY) <= set(JOBS)
    (tmp_path / "x").mkdir()
    drive.prepare("discount", tmp_path / "x")
    assert not any("hidden" in p.name for p in (tmp_path / "x").rglob("*"))


def test_the_agent_gets_no_keys_and_not_the_real_folders(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "x")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))
    env = drive.environment()
    assert (
        "GITHUB_TOKEN" not in env
        and "ANTHROPIC_BASE_URL" not in env
        and env["CLAUDE_CONFIG_DIR"] == str(drive.HOME / "claude")
    )
    assert env["USERPROFILE"] == env["HOME"] != os.path.expanduser("~")


def test_untested_stop_is_seen_in_the_record():
    def use(name, **args):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": args}]}}

    edit, test = use("Edit", file_path="a.py"), use("Bash", command="python -m unittest")
    assert drive.what_it_did([edit, test])["stopped_untested"] is False
    assert drive.what_it_did([edit, test, edit, use("Write", file_path="a.md")]) == {
        "edits": 2,
        "tests": 1,
        "stopped_untested": True,
    }


def test_report_keeps_the_two_apart_and_counts_what_broke():
    row = {
        "finished": True,
        "right": True,
        "stopped_untested": False,
        "told": [],
        "usd": 0.5,
        "input": 1,
        "output": 1,
        "cache_read": 1,
        "cache_write": 1,
        "calls": 2,
        "seconds": 3,
    }
    out = drive.report(
        [
            {**row, "arm": "without"},
            {**row, "arm": "with", "right": False, "usd": 0.1, "told": ["stuck"]},
            {**row, "arm": "with", "finished": False},
        ]
    )
    assert (
        out["without"]["right"],
        out["with"]["right"],
        out["with"]["usd"],
        out["with"]["told_stuck"],
        out["not_finished"],
    ) == (1, 0, 0.1, 1, 1)
