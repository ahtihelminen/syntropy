import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from test_chat import ScriptedAgent
from textual.widgets import Static

from syntropy.app import SyntropyApp
from syntropy.watch import (
    DEFAULT_COMMAND,
    DOWN_NOTICE,
    ENV_VAR,
    START,
    UP_NOTICE,
    Result,
    State,
    Watch,
    belt_text,
    next_state,
)

FAILED = Result("belt ?", "failed")
FRESH = Result("belt free", "ok")
NO_FIELD = Result("belt free", "unfielded")
UNREADABLE = Result("belt ?", "unreadable")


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


def test_the_waiting_jobs_of_all_projects_are_counted():
    waiting = status(("syntropy", [lane(1)]), ("other", [lane(1)]))
    waiting["belt"][0]["waiting"] = [{}, {}]
    waiting["belt"][1]["waiting"] = [{}]
    assert belt_text(waiting) == belt_text(waiting, short=True) == "belt free · 3 for you"


def test_no_waiting_jobs_add_no_text():
    empty = status(("syntropy", [lane(1)]))
    empty["belt"][0]["waiting"] = []
    assert belt_text(empty) == "belt free"


def with_belts(source, *paused):
    belts = [{"name": f"b{n}", "paused": value, "lanes": []} for n, value in enumerate(paused)]
    first, *rest = source["belt"]
    return dict(source, belt=[*rest, dict(first, belts=belts)])


def test_any_paused_belt_ends_every_form_of_the_text_with_paused():
    busy = with_belts(dict(TWO, breaker="BREAKER TRIPPED"), False, True)
    assert belt_text(busy) == "belt OTH-7 build, CON-150 review · 3 free · breaker · paused"
    assert belt_text(busy, short=True) == "belt 2 busy · 3 free · breaker · paused"
    assert belt_text(busy, short=True, free_count=False) == "belt 2 busy · breaker · paused"
    assert belt_text(with_belts(FREE, True)) == "belt free · paused"
    assert belt_text(with_belts(FREE, True), short=True) == "belt free · paused"


def test_belts_with_none_paused_change_nothing():
    for source in (BUSY, FREE, TWO):
        unpaused = with_belts(source, False, False)
        for short in (False, True):
            assert belt_text(unpaused, short) == belt_text(with_belts(source), short)
    assert belt_text(with_belts(BUSY, False)) == belt_text(BUSY) == "belt CON-150 review · 1 free"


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


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def clock():
    return NOW


def test_two_failed_polls_in_a_row_are_needed_to_go_down():
    state = START
    state, transition = next_state(state, FAILED)
    assert (state.name, transition) == ("unknown", None)
    state, transition = next_state(state, FAILED)
    assert (state.name, transition) == ("down", "down")
    state, transition = next_state(state, FAILED)
    assert (state.name, transition) == ("down", None)


def test_one_failure_then_a_success_gives_no_notice():
    state, transition = next_state(State("up", 0), FAILED)
    assert (state.name, transition) == ("up", None)
    state, transition = next_state(state, FRESH)
    assert (state.name, transition) == ("up", None)
    state, transition = next_state(state, FAILED)
    assert transition is None


def test_down_to_up_gives_one_notice():
    state, transition = next_state(State("down", 2), FRESH)
    assert (state.name, transition) == ("up", "up")
    state, transition = next_state(state, FRESH)
    assert transition is None


def test_unknown_without_last_poll_never_gives_a_down_notice_by_itself():
    state = START
    for _ in range(5):
        state, transition = next_state(state, NO_FIELD)
        assert (state.name, transition) == ("unknown", None)


def test_a_success_without_last_poll_ends_a_down_state():
    state, transition = next_state(State("down", 2), NO_FIELD)
    assert transition == "up"
    assert state.name == "unknown"


def test_unreadable_output_changes_nothing():
    state, transition = next_state(State("up", 1), UNREADABLE)
    assert (state, transition) == (State("up", 0), None)


async def test_a_last_poll_older_than_three_minutes_counts_as_down():
    def poll(age):
        stamp = (NOW - age).isoformat()
        return Watch(Runner(dict(BUSY, last_poll=stamp)), environ={}, clock=clock).poll()

    old = await poll(timedelta(minutes=3, seconds=1))
    assert old.kind == "stale"
    assert next_state(START, old) == (State("down", 0), "down")
    assert (await poll(timedelta(minutes=2))).kind == "ok"
    zulu = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    runner = Runner(dict(BUSY, last_poll=zulu))
    assert (await Watch(runner, environ={}, clock=clock).poll()).kind == "ok"


async def test_a_missing_or_unparseable_last_poll_is_unknown_not_down():
    for extra in ({}, {"last_poll": None}, {"last_poll": "soon"}):
        runner = Runner(dict(BUSY, **extra))
        result = await Watch(runner, environ={}, clock=clock).poll()
        assert result.kind == "unfielded"
        assert result.text == "belt CON-150 review · 1 free"


async def test_poll_tells_a_failed_command_from_junk():
    assert (await Watch(Runner(BUSY, exit_code=1), environ={}).poll()).kind == "failed"
    assert (await Watch(Runner(error=OSError("x")), environ={}).poll()).kind == "failed"
    assert (await Watch(Runner("not json"), environ={}).poll()).kind == "unreadable"
    assert (await Watch(Runner("[]"), environ={}).poll()).text == "belt ?"


async def test_an_override_that_cannot_be_split_is_a_failed_poll():
    watch = Watch(Runner(BUSY), environ={ENV_VAR: "conveyor 'job"})

    assert await watch.poll() == Result("belt ?", "failed")


async def test_an_override_of_only_whitespace_is_a_failed_poll():
    watch = Watch(environ={ENV_VAR: " "})

    assert await watch.poll() == Result("belt ?", "failed")


async def test_an_empty_override_uses_the_default_command():
    runner = Runner(BUSY)

    await Watch(runner, environ={ENV_VAR: ""}).poll()

    assert runner.calls == [DEFAULT_COMMAND]


class HangingRunner:
    def __init__(self):
        self.cancelled = False

    async def __call__(self, args):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


async def test_a_runner_that_never_returns_is_a_failed_poll():
    watch = Watch(HangingRunner(), environ={}, timeout=0)

    assert await watch.poll() == Result("belt ?", "failed")


async def test_a_poll_that_takes_too_long_cancels_the_runner_call():
    runner = HangingRunner()

    await Watch(runner, environ={}, timeout=0).poll()

    assert runner.cancelled


async def test_a_runner_that_answers_in_time_is_read_as_usual():
    async def runner(args):
        await asyncio.sleep(0)
        return 0, json.dumps(BUSY), ""

    result = await Watch(runner, environ={}, timeout=60).poll()

    assert (result.text, result.kind) == ("belt CON-150 review · 1 free", "unfielded")


def notices(app):
    return [str(w.render()) for w in app.query(".line") if "belt" in str(w.render())]


async def test_the_down_notice_appears_once_and_the_back_notice_once():
    runner = Runner(BUSY, exit_code=1)
    app = SyntropyApp(ScriptedAgent(), belt=Watch(runner, environ={}), belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(runner.calls) == 1  # the poll at mount: one failure is not yet down
        assert notices(app) == []
        assert segment(app) == "belt ?"
        for _ in range(4):
            await app.tick_belt()
        await pilot.pause()
        assert notices(app) == [DOWN_NOTICE]
        assert segment(app) == "belt DOWN"
        assert app.query_one("#belt").has_class("down")
        runner.exit_code = 0
        for _ in range(3):
            await app.tick_belt()
        await pilot.pause()
        assert notices(app) == [DOWN_NOTICE, UP_NOTICE]
        assert segment(app) == "belt CON-150 review · 1 free"
        assert not app.query_one("#belt").has_class("down")


async def test_a_stale_last_poll_shows_down_at_once_in_the_app():
    stale = dict(BUSY, last_poll=(NOW - timedelta(minutes=4)).isoformat())
    watch = Watch(Runner(stale), environ={}, clock=clock)
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.tick_belt()
        await pilot.pause()
        assert notices(app) == [DOWN_NOTICE]
        assert segment(app) == "belt DOWN"


async def test_notices_are_shown_literally_and_colours_live_in_the_stylesheet():
    runner = Runner(BUSY, exit_code=1)
    app = SyntropyApp(ScriptedAgent(), belt=Watch(runner, environ={}), belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
        for _ in range(2):
            await app.tick_belt()
        await pilot.pause()
        widgets = [w for w in app.query(".line") if str(w.render()) == DOWN_NOTICE]
        assert len(widgets) == 1 and widgets[0].has_class("error")
    sheet = (Path(__file__).parent.parent / "src/syntropy/app.tcss").read_text()
    assert "#belt.down" in sheet
    source = (Path(__file__).parent.parent / "src/syntropy/app.py").read_text()
    assert "[red" not in source and "style=" not in source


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
        assert len(runner.calls) == 1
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


async def test_a_poll_that_ends_after_the_app_closed_is_harmless():
    app = SyntropyApp(ScriptedAgent(), belt=Watch(Runner(BUSY), environ={}), belt_interval=3600)
    async with app.run_test() as pilot:
        await pilot.pause()
    await app.tick_belt()


async def test_without_a_watch_nothing_polls_and_no_segment_is_shown():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.belt is None
        assert not app.query("#belt")
