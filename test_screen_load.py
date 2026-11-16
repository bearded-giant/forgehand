import asyncio
import threading

from gitlab_monitor import tui
from test_tabs import _Api, _App


class _BlockingApi(_Api):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def get_pipeline_jobs(self, pid):
        self.entered.set()
        self.release.wait(3)
        return [{"id": 1, "name": "build", "status": "success", "stage": "build", "duration": 1,
                 "started_at": None, "finished_at": None, "web_url": "u"}]


def test_keys_act_during_slow_job_load_and_leaving_drops_the_load():
    api = _BlockingApi()
    applied = []

    async def go():
        app = _App()
        async with app.run_test(size=(200, 50)) as pilot:
            base = app.screen
            screen = tui.JobListScreen(api, {"id": 7, "status": "success", "ref": "main"})
            screen._apply_filter = lambda: applied.append(screen.is_attached)
            app.push_screen(screen)
            for _ in range(40):
                if api.entered.is_set():
                    break
                await pilot.pause(0.05)
            focused = type(app.focused).__name__
            await pilot.press("q")
            await pilot.pause(0.1)
            popped = app.screen is base
            filter_text = screen.query_one("#job-filter").value if not popped else ""
            api.release.set()
            await pilot.pause(0.3)
            return focused, popped, filter_text

    focused, popped, filter_text = asyncio.run(go())
    assert focused == "DataTable"
    assert popped and filter_text == ""
    assert applied == []
