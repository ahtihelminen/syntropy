import asyncio
import json

from test_chat import ScriptedAgent
from textual.widgets import Static

from syntropy.app import SyntropyApp
from syntropy.watch import DEFAULT_COMMAND, ENV_VAR, Watch, belt_text


def lane(number, subject=None, stage=None, phase=None):
    return {"lane": number, "subject": subject, "stage": stage, "phase": phase}


def status(*projects, breaker=None):
    belt = [{"project": name, "lanes": lanes, "routines": []} for name, lanes in projects]
    return {"runs": [], "breaker": breaker, "belt": belt}


BUSY = status(("syntropy", [lane(1, "CON-150", "review", "running"), lane(2)]))
FREE = status(("syntropy", [lane(1), lane(2)]))
TRIPPED = status(
    ("syntropy", [lane(1), lane(2)]),
    breaker="BREAKER TRIPPED until 13:34 UTC (merge_change limit 3/h reached): held effects wait",
)
TWO = status(
    ("syntropy", [lane(1, "CON-150", "review", "running"), lane(2)]),
    ("other", [lane(1, "OTH-7", "build", "running"), lane(2), lane(3)]),
)


def test_a_busy_lane_shows_its_item_and_stage_and_the_free_lanes():
    assert belt_text(BUSY) == "belt CON-150 review · 1 free"


def test_a_belt_with_only_free_lanes_is_free():
    assert belt_text(FREE) == "belt free"


def test_a_belt_with_no_projects_is_free():
    assert belt_text(status()) == "belt free"


def test_a_tripped_breaker_is_added():
    assert belt_text(TRIPPED) == "belt free · breaker"
    busy = dict(BUSY, breaker="BREAKER TRIPPED until 13:34 UTC")
    assert belt_text(busy) == "belt CON-150 review · 1 free · breaker"


def test_two_projects_list_every_busy_lane_and_count_every_free_one():
    assert belt_text(TWO) == "belt CON-150 review, OTH-7 build · 3 free"


def test_the_command_is_the_environment_variable_else_the_default():
    assert Watch(environ={}).command() == DEFAULT_COMMAND == ["conveyor", "status", "--json"]
    assert Watch(environ={ENV_VAR: "fake status --x"}).command() == ["fake", "status", "--x"]
    assert ENV_VAR == "SYNTROPY_STATUS_COMMAND"


class Runner:
    def __init__(self, output=None, exit_code=0, error=None):
        self.output = json.dumps(output) if not isinstance(output, str) else output
        self.exit_code = exit_code
        self.error = error
        self.calls = []

    async def __call__(self, args):
        self.calls.append(args)
        if self.error:
            raise self.error
        return self.exit_code, self.output, ""


async def test_watch_text_reads_the_runner_output():
    runner = Runner(BUSY)
    assert await Watch(runner, environ={}).text() == "belt CON-150 review · 1 free"
    assert runner.calls == [["conveyor", "status", "--json"]]


async def test_watch_text_is_a_question_mark_when_the_runner_fails_or_prints_junk():
    for runner in (
        Runner(BUSY, exit_code=1),
        Runner(error=FileNotFoundError("conveyor")),
        Runner("not json"),
        Runner("[]"),
        Runner({"belt": [{"lanes": "x"}]}),
    ):
        assert await Watch(runner, environ={}).text() == "belt ?"


def segment(app):
    return str(app.query_one("#belt", Static).render())


async def test_the_segment_shows_the_text_after_a_tick_and_changes_with_the_output():
    runner = Runner(BUSY)
    app = SyntropyApp(ScriptedAgent(), belt=Watch(runner, environ={}), belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.tick_belt()
        assert segment(app) == "belt CON-150 review · 1 free"
        runner.output = json.dumps(FREE)
        await app.tick_belt()
        assert segment(app) == "belt free"


async def test_a_failing_runner_shows_belt_question_mark_and_the_chat_keeps_working():
    runner = Runner(error=OSError("gone"))
    app = SyntropyApp(ScriptedAgent(), belt=Watch(runner, environ={}), belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.tick_belt()
        assert segment(app) == "belt ?"
        runner.output, runner.error = "oops", None
        await app.tick_belt()
        assert segment(app) == "belt ?"
        await pilot.press("h", "i", "enter")
        await pilot.pause()
        assert app.agent.prompts == ["hi"]


async def test_the_poller_stops_when_the_app_exits():
    runner = Runner(BUSY)
    app = SyntropyApp(ScriptedAgent(), belt=Watch(runner, environ={}), belt_interval=0.01)
    async with app.run_test() as pilot:
        await asyncio.sleep(0.1)
        await pilot.pause()
        assert len(runner.calls) > 1
    seen = len(runner.calls)
    await asyncio.sleep(0.1)
    assert len(runner.calls) == seen


async def test_without_a_watch_nothing_polls_and_no_segment_is_shown():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.belt is None
        assert not app.query("#belt")
