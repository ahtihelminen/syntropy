import json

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
