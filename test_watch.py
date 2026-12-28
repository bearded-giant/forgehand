import asyncio
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from textual.widgets import DataTable

from gitlab_monitor import tui, watch
from gitlab_monitor.config import WATCH_DEFAULTS
from test_tabs import _App


def _ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _mr(iid, days=0, path="gh:o/app", **more):
    return {"iid": iid, "project_path": path, "title": f"t{iid}", "source_branch": f"b{iid}", "state": "opened",
            "created_at": _ago(days), "web_url": f"https://h/{iid}", **more}


def test_hold_reasons_for_both_hosts():
    hub = _mr(1, draft=True, has_conflicts=True, head_pipeline_status="failed", threads_resolvable=3,
              threads_resolved=1, approvals_left=1)
    assert watch.hold_reasons(hub) == ["draft", "conflicts", "red checks", "2 threads", "needs approval"]
    asked = _mr(2, threads_resolvable=1, threads_resolved=0, approvals_left=1, review_states={"a": "CHANGES_REQUESTED"})
    assert watch.hold_reasons(asked) == ["1 thread", "changes requested"]
    lab = _mr(3, path="g/app", blocking_discussions_resolved=False, detailed_merge_status="not_approved")
    assert watch.hold_reasons(lab) == ["open threads", "needs approval"]
    assert watch.hold_reasons(_mr(4, path="g/app", detailed_merge_status="ci_must_pass")) == ["red checks"]
    assert watch.hold_reasons(_mr(5, detailed_merge_status="mergeable")) == []


def test_stale_starts_at_the_day_limit():
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    assert watch.is_stale({"created_at": "2026-01-07T00:00:00Z"}, 3, now)
    assert not watch.is_stale({"created_at": "2026-01-07T00:00:01Z"}, 3, now)
    assert not watch.is_stale({}, 3, now)


@pytest.fixture
def watcher(tmp_path):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "--wait"])
    yield proc
    proc.kill()
    proc.wait()


def test_live_watches_need_a_running_watcher(tmp_path, watcher):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    for name, pid, ref in (("a", watcher.pid, "app#1, app!2"), ("b", other.pid, "app#3"), ("c", gone.pid, "app#4")):
        (tmp_path / f"watch-{name}.json").write_text(json.dumps({"pid": pid, "ref": ref}))
    (tmp_path / "watch-d.json").write_text("{")
    try:
        assert set(watch.live_watches(tmp_path)) == {"app#1", "app!2"}
    finally:
        other.kill()
        other.wait()
    assert watch.live_watches(None) == {} and watch.live_watches(tmp_path / "none") == {}


def test_start_passes_the_branch_as_one_plain_argument(monkeypatch):
    ran = []
    monkeypatch.setattr(watch.subprocess, "run", lambda argv, **kw: ran.append(argv) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(watch.shutil, "which", lambda name: f"/bin/{name}")
    m = _mr(7, source_branch="x; {url} $(id)")
    settings = {**WATCH_DEFAULTS, "command": ["agent", "take {branch} at {url} as {ref}"], "cwd": "/w"}
    monkeypatch.delenv("TMUX", raising=False)
    with pytest.raises(RuntimeError, match="tmux"):
        watch.start(settings, m)
    monkeypatch.setenv("TMUX", "s")
    with pytest.raises(RuntimeError, match="watch.command"):
        watch.start(WATCH_DEFAULTS, m)
    watch.start(settings, m)
    assert ran == [["tmux", "new-window", "-d", "-n", "app#7", "-c", "/w", "--", "/bin/agent",
                    "take x; {url} $(id) at https://h/7 as app#7"]]


def test_my_work_marks_stale_and_watched_and_w_starts_one(tmp_path, watcher, monkeypatch):
    (tmp_path / "watch-a.json").write_text(json.dumps({"pid": watcher.pid, "ref": "app#1"}))
    started = []
    monkeypatch.setattr(tui, "start_watch", lambda settings, m: started.append(m["iid"]))
    mrs = [_mr(1, 0, threads_resolvable=1), _mr(2, 5, has_conflicts=True), _mr(3, 9)]
    config = SimpleNamespace(favorites=SimpleNamespace(list=lambda: []), watch={**WATCH_DEFAULTS, "dir": str(tmp_path)})
    api = SimpleNamespace(config=config, get_my_merge_requests=lambda *a: mrs, host_label=lambda key=None: ("Host", "h"))

    async def go():
        app = _App()
        async with app.run_test(size=(200, 50)) as pilot:
            screen = tui.MyWorkScreen(api)
            app.push_screen(screen)
            for _ in range(60):
                await pilot.pause(0.05)
                if screen._loaded and screen._watches:
                    break
            table = screen.query_one("#work-mrs", DataTable)
            rows = [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]
            table.focus()
            for row in (0, 1, 2):
                table.move_cursor(row=row)
                await pilot.press("w")
                await pilot.pause(0.2)
            return rows, screen._info_pairs()

    rows, info = asyncio.run(go())
    assert [r[3:5] for r in rows[1:]] == [["1 thread", "● live"], ["conflicts", ""], ["nothing", ""]]
    assert ("Open MRs", "3 · 1 repos · 2 stale") in info
    assert started == [2]


def test_open_prs_of_archived_repos_are_left_out(monkeypatch):
    from gitlab_monitor.github_api import GitHubAPI
    asked = []
    api = GitHubAPI.__new__(GitHubAPI)
    monkeypatch.setattr(api, "_search", lambda q, *a: asked.append(q) or [])
    api.get_my_merge_requests("opened")
    api.get_my_merge_requests("merged")
    assert "archived:false" in asked[0] and "archived" not in asked[1]
