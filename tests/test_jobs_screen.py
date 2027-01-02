import asyncio
import json

import pytest
from test_chat import ScriptedAgent
from test_client import RecordingRunner

from syntropy.app import SyntropyApp
from syntropy.client import Client


def job(number, key, stage, phase, **values):
    return {"id": number, "subject": key, "stage": stage, "phase": phase, **values}


MERGED = job(231, "CON-1", "merge", "done", outcome="merged", outcome_reason=None)
HANDED_BACK = job(232, "CON-2", "implement", "handed_back", outcome_reason="Failed [/x] twice.")
RUNNING = job(233, "CON-3", "review", "running")
JOBS = [HANDED_BACK, MERGED, RUNNING]


def app_reading(runner):
    return SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))


async def open_jobs(pilot):
    await pilot.press(*"/jobs", "enter")
    await pilot.pause()
    await pilot.pause()


def rows(app):
    jobs = app.screen.query_one("#jobs")
    return [str(jobs.get_option_at_index(i).prompt) for i in range(jobs.option_count)]


async def test_a_merged_a_handed_back_and_a_running_job_each_say_which_they_are_newest_first():
    runner = RecordingRunner(stdout=json.dumps(JOBS))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        assert runner.calls == [["conveyor", "jobs", "--all", "--json"]]
        assert rows(app) == [
            "CON-3  review  running",
            "CON-2  implement  handed_back  Failed [/x] twice.",
            "CON-1  merged",
        ]


JOB_VIEW = {
    "job": {"stage": "implement", "phase": "handed_back", "last_error": None, "history": []},
    "runs": [],
}


class JobsRunner:
    """Answers conveyor's job list and job commands."""

    def __init__(self):
        self.calls = []

    async def __call__(self, args):
        self.calls.append(args)
        printed = JOBS if args[1] == "jobs" else JOB_VIEW
        return 0, json.dumps(printed), ""


def highlighted(app):
    jobs = app.screen.query_one("#jobs")
    return str(jobs.get_option_at_index(jobs.highlighted).prompt).split()[0]


async def test_arrows_move_enter_opens_the_job_and_escape_goes_back():
    runner = JobsRunner()
    app = app_reading(runner)
    async with app.run_test() as pilot:
        chat = app.screen
        await open_jobs(pilot)
        listed = app.screen
        assert highlighted(app) == "CON-3"
        await pilot.press("down", "down")
        assert highlighted(app) == "CON-1"
        await pilot.press("up")
        assert highlighted(app) == "CON-2"

        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert runner.calls[1:] == [["conveyor", "job", "232", "--json"]]
        title = app.screen.query_one(".job-title")
        assert str(title.render()) == "Job 232 · CON-2"

        await pilot.press("escape")
        assert app.screen is listed
        assert highlighted(app) == "CON-2"
        await pilot.press("escape")
        assert app.screen is chat


class ReloadRunner:
    """Answers each job list command with the next answer; a string is a failure."""

    def __init__(self, *answers):
        self.calls = []
        self.answers = list(answers)

    async def __call__(self, args):
        self.calls.append(args)
        answer = self.answers.pop(0)
        if isinstance(answer, str):
            return 1, "", answer
        return 0, json.dumps(answer), ""


async def reload(pilot):
    await pilot.press("u")
    await pilot.pause()
    await pilot.pause()


async def test_u_reads_the_list_again_and_shows_a_job_that_appeared_since():
    runner = ReloadRunner([MERGED], [MERGED, RUNNING])
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        keys = str(app.screen.query_one(".key-hint").render())
        assert keys == "↑/↓ move · enter job · u reload · esc back"
        await reload(pilot)
        assert runner.calls == [["conveyor", "jobs", "--all", "--json"]] * 2
        assert rows(app) == ["CON-3  review  running", "CON-1  merged"]


async def test_a_reload_keeps_the_same_job_highlighted_below_a_newer_one():
    runner = ReloadRunner([MERGED, HANDED_BACK], JOBS)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        await pilot.press("down")
        assert highlighted(app) == "CON-1"
        await reload(pilot)
        assert highlighted(app) == "CON-1"


def notice(app):
    return str(app.screen.query_one(".jobs-notice").render())


async def test_a_failed_reload_keeps_the_rows_and_says_why_until_one_succeeds():
    app = app_reading(ReloadRunner([MERGED], "the daemon\nsaid [/no]", [RUNNING]))
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        await reload(pilot)
        assert rows(app) == ["CON-1  merged"]
        assert notice(app) == "`conveyor jobs --all --json` exited with 1: the daemon said [/no]"
        await reload(pilot)
        assert rows(app) == ["CON-3  review  running"]
        assert notice(app) == ""


async def test_a_reload_after_a_failed_first_read_replaces_the_error():
    app = app_reading(ReloadRunner("first", "second", [MERGED]))
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        await reload(pilot)
        assert rows(app) == ["`conveyor jobs --all --json` exited with 1: second"]
        await reload(pilot)
        assert rows(app) == ["CON-1  merged"]


class GatedRunner(ReloadRunner):
    """Holds each job list command until the gate is open."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.gate = asyncio.Event()
        self.gate.set()

    async def __call__(self, args):
        await self.gate.wait()
        return await super().__call__(args)


async def test_a_second_u_while_a_read_runs_starts_no_other():
    runner = GatedRunner([MERGED], [RUNNING], [HANDED_BACK])
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_jobs(pilot)
        runner.gate.clear()
        await pilot.press("u", "u")
        runner.gate.set()
        await pilot.pause()
        await pilot.pause()
        assert len(runner.calls) == 2
        assert rows(app) == ["CON-3  review  running"]


@pytest.mark.parametrize(
    ("runner", "message"),
    [
        (
            RecordingRunner(exit_code=1, stderr="the daemon\nsaid [/no]"),
            "`conveyor jobs --all --json` exited with 1: the daemon said [/no]",
        ),
        (RecordingRunner(stdout="[]"), "No jobs."),
    ],
)
async def test_a_failing_command_shows_its_error_and_no_jobs_says_so(runner, message):
    app = app_reading(runner)
    async with app.run_test() as pilot:
        chat = app.screen
        await open_jobs(pilot)
        listed = app.screen
        assert rows(app) == [message]
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is listed
        await pilot.press("escape")
        assert app.screen is chat
