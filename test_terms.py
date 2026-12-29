import ast
import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from textual.widgets import DataTable, Static

from forgehand import reviewd, tui
from forgehand.config import WATCH_DEFAULTS
from forgehand.github_api import mr_label, mr_term
from test_tabs import _Api, _App, _settle

LAB, HUB = "g/app", "gh:o/app"
HOSTS = [(LAB, "MR", "Merge Request", "!7"), (HUB, "PR", "Pull Request", "#7")]
WORDS = re.compile(r"\b(MRs?|PRs?|Merge Requests?|Pull Requests?)\b")


def _mr(iid, path):
    return {"iid": iid, "id": iid, "project_path": path, "title": f"t{iid}", "state": "opened", "draft": False,
            "source_branch": "b", "target_branch": "main", "author": "me", "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z", "merged_at": None, "head_pipeline_status": None, "web_url": "https://h/7"}


def _terms(text):
    return {w.rstrip("s") for w in WORDS.findall(text)}


def _chrome(screen):
    return " ".join(str(x) for x in (screen._info_pairs(), screen._keys(), screen._breadcrumb(), screen._status_text()))


def _rows(table):
    return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]


def test_terms_follow_the_project_and_default_to_pr():
    assert (mr_term(LAB), mr_term(HUB), mr_term(), mr_term("")) == ("MR", "PR", "PR", "PR")
    assert (mr_term(LAB, long=True), mr_term(long=True)) == ("Merge Request", "Pull Request")
    assert (mr_label(LAB, 7), mr_label(HUB, 7)) == ("MR !7", "PR #7")


@pytest.mark.parametrize("path,term,long,num", HOSTS)
def test_repo_screens_use_the_word_of_their_host(path, term, long, num):
    api = _Api()
    api.project_name = path
    m = _mr(7, path)
    detail = tui.MergeRequestDetailScreen(api, path, 7)
    detail.mr = m
    hub = tui.ProjectHubScreen(api, path)
    hub._loaded = True
    screens = [tui.ProjectMergeRequestsScreen(api, path), detail, hub, tui.MRPipelineListScreen(api, path, m),
               tui.MRCommitListScreen(api, path, m), tui.PipelineListScreen(api), tui.TagListScreen(api, path)]
    for screen in screens:
        text = _chrome(screen)
        assert _terms(text) and _terms(text) <= {term, long}, type(screen).__name__
    assert num in _chrome(detail) and detail._tab_entry()["label"].startswith(num)


def test_cross_project_screens_say_pr():
    api = _Api()
    api.config.reviews_enabled = False
    api.config.reviews_dir = "/r"
    for screen in (tui.MyMergeRequestsScreen(api), tui.MRDashboardScreen(api), tui.MyWorkScreen(api)):
        assert _terms(_chrome(screen)) <= {"PR", "Pull Request"}, type(screen).__name__
    reviews = tui.MyReviewsScreen(api)
    assert _terms(f"{reviews._info_pairs()} {reviews._keys()} {reviews._status_text()}") == {"PR"}
    assert _terms(str(tui.ModuleModal.MODULES)) == {"PR"}
    assert _terms(" ".join(s[1].title() for s in tui.MR_DASHBOARD_LISTS)) == {"Pull Request"}


def test_my_work_rows_follow_their_own_repo():
    mrs = [_mr(1, LAB), _mr(2, LAB), _mr(3, HUB), _mr(4, HUB)]
    config = SimpleNamespace(favorites=SimpleNamespace(list=lambda: []), watch={**WATCH_DEFAULTS, "dir": None})
    api = SimpleNamespace(config=config, get_my_merge_requests=lambda *a: mrs, host_label=lambda key=None: ("Hosts", "h"))

    async def go():
        app = _App()
        async with app.run_test(size=(200, 50)) as pilot:
            screen = tui.MyWorkScreen(api)
            app.push_screen(screen)
            for _ in range(60):
                await pilot.pause(0.05)
                if screen._loaded:
                    break
            table = screen.query_one("#work-mrs", DataTable)
            columns = [str(c.label) for c in table.columns.values()]
            return columns, [r[0].strip() for r in _rows(table)], str(screen.query_one("#work-mrs-title", Static).render())

    columns, first, title = asyncio.run(go())
    assert columns[0] == "Project / PR" and title == "My Open PRs"
    assert first == [f"▸ {LAB}  (2 MRs)", "!1", "!2", f"▸ {HUB}  (2 PRs)", "#3", "#4"]


@pytest.mark.parametrize("path,term,long,num", HOSTS)
def test_detail_prompts_use_the_word_of_the_host(path, term, long, num):
    class Api(_Api):
        def get_merge_request(self, project_path, iid):
            return {**super().get_merge_request(project_path, iid), "state": "opened"}

    async def go():
        api = Api()
        api.config.recent_projects = SimpleNamespace(remember=lambda *a: None, list=lambda: [])
        app = _App()
        seen = []
        async with app.run_test(size=(160, 50)) as pilot:
            await app.push_screen(tui.MergeRequestDetailScreen(api, path, 7))
            await _settle(app, pilot)
            for key in ("x", "g", "c"):
                await pilot.press(key)
                await pilot.pause(0.1)
                assert app.screen.is_modal
                seen.append(" ".join(str(w.render()) for w in app.screen.query(Static)))
                await pilot.press("escape")
                await pilot.pause(0.1)
        return seen

    close, goto, comment = asyncio.run(go())
    assert f"Close {term} {num}?" in close
    assert f"Open {term} by ID" in goto and f"{term} ID" in goto
    assert f"Comment on {term} {num}" in comment


def test_tui_has_no_hardcoded_mr_text():
    # a literal "MR" is wrong on every generic screen and on every GitHub repo; use mr_term / mr_num / mr_label
    found = []
    for name in ("tui.py", "constants.py", "formatting.py"):
        tree = ast.parse((Path(tui.__file__).parent / name).read_text())
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr)}
        found += [f"{name}:{n.lineno} {n.value!r}" for n in ast.walk(tree)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
                  and re.search(r"\bMRs?\b|[Mm]erge [Rr]equest|(^|\s)!$", n.value)]
    assert found == []


@pytest.mark.parametrize("path,ref", [(LAB, "g/app!7"), (HUB, "gh:o/app#7")])
def test_review_now_passes_a_ref_the_poller_can_parse(monkeypatch, path, ref):
    sent, said = [], []
    monkeypatch.setattr(tui, "_spawn_reviewd", lambda *a: sent.append(a))
    assert tui._start_review(SimpleNamespace(notify=lambda msg, **kw: said.append(msg)), path, 7)
    assert sent == [("--mr", ref)] and reviewd.parse_mr_ref(ref) == (path, 7)
    assert said[0].startswith(f"Review started for {ref[len(path):]} ")
