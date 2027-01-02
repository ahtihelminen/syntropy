from datetime import datetime

import pytest
from test_belt_screen import GatedRunner, ReloadRunner, app_reading, reload, screen_lines

from syntropy.job_screen import JobScreen

KEYS = "u reload · esc back"
STARTED = datetime(2027, 1, 2, 14, 5).timestamp()  # local time


def job_view(stage, *roles):
    job = {"stage": stage, "phase": "running", "last_error": None, "history": []}
    runs = [{"role": role, "status": "running", "cost_usd": None} for role in roles]
    return {"job": job, "runs": runs}


async def open_job(app, pilot):
    app.push_screen(JobScreen(app.client, 231, "CON-150"))
    await pilot.pause()
    await pilot.pause()


async def run_row(**times):
    """The row of a run that has these time fields."""
    view = job_view("implement", "implementer")
    view["runs"][0] |= times
    app = app_reading(ReloadRunner(view))
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        return screen_lines(app)[-2]


async def test_an_ended_run_shows_its_start_and_minutes():
    row = await run_row(started=STARTED, ended=STARTED + 12 * 60 + 59)
    assert row == "implementer · running · no cost · 14:05 · 12 min"


async def test_a_run_with_no_end_says_it_is_still_running():
    row = await run_row(started=STARTED, ended=None)
    assert row == "implementer · running · no cost · 14:05 · still running"


@pytest.mark.parametrize(
    "times",
    [{"started": True, "ended": None}, {"started": STARTED, "ended": True}],
)
async def test_a_boolean_run_time_shows_the_row_without_times(times):
    assert await run_row(**times) == "implementer · running · no cost"


UNUSABLE_NUMBERS = [float("nan"), float("inf"), 1e20]


@pytest.mark.parametrize("started", UNUSABLE_NUMBERS)
async def test_an_unusable_start_shows_the_row_without_times_and_keeps_the_view(started):
    view = job_view("implement", "implementer")
    view["runs"][0] |= {"started": started, "ended": None}
    app = app_reading(ReloadRunner(view))
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        assert screen_lines(app) == view_lines("implement", "implementer")


@pytest.mark.parametrize("ended", UNUSABLE_NUMBERS)
async def test_an_unusable_end_shows_the_row_without_times(ended):
    assert await run_row(started=STARTED, ended=ended) == "implementer · running · no cost"


@pytest.mark.parametrize(
    "times",
    [
        {},
        {"started": STARTED},
        {"ended": STARTED},
        {"started": None, "ended": None},
        {"started": "14:05", "ended": None},
        {"started": STARTED, "ended": "14:17"},
    ],
)
async def test_a_run_without_usable_times_shows_as_before(times):
    assert await run_row(**times) == "implementer · running · no cost"


async def test_u_shows_the_new_stage_and_runs_and_the_key_line_names_it():
    runner = ReloadRunner(
        job_view("implement", "implementer"), job_view("review", "implementer", "reviewer")
    )
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        assert screen_lines(app)[-1] == KEYS
        await reload(pilot)
        assert runner.calls == [["conveyor", "job", "231", "--json"]] * 2
        lines = screen_lines(app)
        assert "Stage: review" in lines
        assert "reviewer · running · no cost" in lines


def view_lines(stage, *roles):
    return [
        "Job 231 · CON-150",
        f"Stage: {stage}",
        "Phase: running",
        "Outcome: none",
        "Reason: none",
        "Change: none",
        "Last error: none",
        "History",
        "Runs",
        *(f"{role} · running · no cost" for role in roles),
        KEYS,
    ]


async def test_u_replaces_the_old_lines_also_after_a_second_quick_press():
    runner = GatedRunner(
        job_view("implement", "implementer"),
        job_view("review", "reviewer"),
        job_view("merge", "merger"),
    )
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        runner.gate.clear()
        await pilot.press("u", "u")
        runner.gate.set()
        await pilot.pause()
        await pilot.pause()
        assert len(runner.calls) == 2
        assert screen_lines(app) == view_lines("review", "reviewer")


async def test_a_failed_reload_keeps_the_lines_and_says_why_until_one_succeeds():
    view = job_view("implement", "implementer")
    app = app_reading(ReloadRunner(view, "the daemon\nsaid [/no]", view))
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        await reload(pilot)
        error = "`conveyor job 231 --json` exited with 1: the daemon said [/no]"
        lines = view_lines("implement", "implementer")
        assert screen_lines(app) == [*lines[:-1], error, KEYS]
        await reload(pilot)
        assert screen_lines(app) == lines
