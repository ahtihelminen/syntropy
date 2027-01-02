import asyncio
import json
from datetime import UTC, datetime

import pytest
from test_chat import ScriptedAgent
from test_client import RecordingRunner

from syntropy.app import SyntropyApp
from syntropy.belt_screen import BeltScreen
from syntropy.client import Client

TRIPPED = "BREAKER TRIPPED until 13:34 UTC [/x]"
STATUS = {
    "breaker": TRIPPED,
    "belt": [
        {
            "project": "syntropy",
            "lanes": [
                {"lane": 1, "subject": "CON-150", "stage": "review", "phase": "running"},
                {"lane": 2, "subject": None, "stage": None, "phase": None},
                {"lane": 3, "subject": None, "stage": None, "phase": None},
            ],
            "waiting": [{"subject": "CON-160", "phase": "parked"}],
        },
        {
            "project": "other",
            "lanes": [{"lane": 1, "subject": "OTH-7", "stage": "build", "phase": "queued"}],
        },
    ],
}


def app_reading(runner):
    return SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))


async def open_belt(pilot):
    await pilot.press(*"/belt", "enter")
    await pilot.pause()


def screen_lines(app):
    texts = (str(widget.render()) for widget in app.screen.query("Static"))
    return [text for text in texts if text]


async def test_belt_shows_the_breaker_and_each_projects_lanes_and_waiting_jobs():
    runner = RecordingRunner(stdout=json.dumps(STATUS))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert runner.calls == [["conveyor", "status", "--json"]]
        assert screen_lines(app) == [
            TRIPPED,
            "syntropy",
            "CON-150  review  running",
            "2 free",
            "CON-160  parked  waits for you",
            "other",
            "OTH-7  build  queued",
            "0 free",
            "↑/↓ move · enter job · u reload · esc back",
        ]


def status_with_belts(*belts):
    first, second = STATUS["belt"]
    entries = [{"name": name, "paused": paused, "lanes": []} for name, paused in belts]
    return dict(STATUS, belt=[dict(first, belts=entries), second])


async def shown_lines(status):
    app = app_reading(RecordingRunner(stdout=json.dumps(status)))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        return screen_lines(app)


NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


async def lines_at(now, status):
    app = app_reading(RecordingRunner(stdout=json.dumps(status)))
    async with app.run_test() as pilot:
        app.push_screen(BeltScreen(app.client, clock=lambda: now))
        await pilot.pause()
        return screen_lines(app)


async def test_a_stale_status_says_at_the_top_when_the_daemon_last_polled():
    status = dict(STATUS, last_poll="2027-01-02T13:56:00+02:00")

    lines = await lines_at(NOW, status)

    assert lines[:2] == ["the daemon last polled 2027-01-02 11:56 UTC", TRIPPED]


@pytest.mark.parametrize("extra", [{"last_poll": "2027-01-02T11:57:00Z"}, {}])
async def test_a_fresh_or_missing_last_poll_says_nothing_about_the_daemon(extra):
    lines = await lines_at(NOW, dict(STATUS, **extra))

    assert lines[0] == TRIPPED
    assert [text for text in lines if "daemon" in text] == []


async def test_belt_says_under_the_project_which_belt_is_paused():
    lines = await shown_lines(status_with_belts(("main", False), ("docs [/x]", True)))

    assert lines[1:4] == ["syntropy", "docs [/x] paused", "CON-150  review  running"]
    assert [text for text in lines if "paused" in text] == ["docs [/x] paused"]


async def test_belt_without_a_paused_belt_shows_what_it_showed_before():
    before = await shown_lines(STATUS)

    assert await shown_lines(status_with_belts()) == before
    assert await shown_lines(status_with_belts(("main", False))) == before


async def test_a_failed_command_shows_one_line_and_escape_returns_to_the_chat():
    app = app_reading(RecordingRunner(exit_code=1, stderr="the daemon\nsaid [/no]"))
    async with app.run_test() as pilot:
        chat = app.screen
        await open_belt(pilot)
        message, keys = screen_lines(app)
        assert message == "`conveyor status --json` exited with 1: the daemon said [/no]"
        assert keys == "↑/↓ move · enter job · u reload · esc back"
        await pilot.press("escape")
        assert app.screen is chat


@pytest.mark.parametrize(
    "printed",
    ["[]", "null", '{"breaker": 5, "belt": []}', '{"belt": [{"project": 5, "lanes": []}]}'],
)
async def test_a_status_that_cannot_be_read_shows_one_line_and_escape_returns(printed):
    app = app_reading(RecordingRunner(stdout=printed))
    async with app.run_test() as pilot:
        chat = app.screen
        await open_belt(pilot)
        message, keys = screen_lines(app)
        assert message.startswith(
            "`conveyor status --json` printed a status that could not be read"
        )
        assert "\n" not in message
        assert keys == "↑/↓ move · enter job · u reload · esc back"
        await pilot.press("escape")
        assert app.screen is chat


def highlighted(app):
    return [str(widget.render()) for widget in app.screen.query(".highlighted")]


async def test_up_and_down_move_a_highlight_over_the_busy_lanes_and_waiting_jobs():
    app = app_reading(RecordingRunner(stdout=json.dumps(status_with_belts(("docs", True)))))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert highlighted(app) == ["CON-150  review  running"]
        await pilot.press("up")
        assert highlighted(app) == ["CON-150  review  running"]
        await pilot.press("down")
        assert highlighted(app) == ["CON-160  parked  waits for you"]
        await pilot.press("down")
        assert highlighted(app) == ["OTH-7  build  queued"]
        await pilot.press("down")
        assert highlighted(app) == ["OTH-7  build  queued"]
        await pilot.press("up")
        assert highlighted(app) == ["CON-160  parked  waits for you"]


def long_belt():
    waiting = [{"subject": f"CON-{number}", "phase": "parked"} for number in range(60)]
    status = {"belt": [{"project": "syntropy", "lanes": [], "waiting": waiting}]}
    return app_reading(RecordingRunner(stdout=json.dumps(status)))


@pytest.mark.parametrize("focus", ["click", "tab"])
async def test_up_and_down_move_the_highlight_when_the_list_has_focus(focus):
    app = long_belt()
    async with app.run_test() as pilot:
        await open_belt(pilot)
        if focus == "click":
            await pilot.click(".highlighted")
        else:
            await pilot.press("tab")
        assert app.focused is app.screen.query_one("#belt-status")
        await pilot.press(*["down"] * 30)
        await pilot.pause()
        assert highlighted(app) == ["CON-30  parked  waits for you"]
        row = app.screen.query_one(".highlighted")
        assert app.screen.query_one("#belt-status").region.contains_region(row.region)
        await pilot.press("up")
        assert highlighted(app) == ["CON-29  parked  waits for you"]


async def test_the_highlight_stays_in_view_on_a_long_belt():
    app = long_belt()
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await pilot.press(*["down"] * 59)
        await pilot.pause()
        row = app.screen.query_one(".highlighted")
        assert app.screen.query_one("#belt-status").region.contains_region(row.region)


async def test_up_and_down_do_nothing_on_a_belt_without_jobs():
    app = app_reading(RecordingRunner(stdout=json.dumps({"belt": []})))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await pilot.press("down", "up")
        assert highlighted(app) == []


JOB_VIEW = {
    "job": {"stage": "review", "phase": "running", "last_error": None, "history": []},
    "runs": [],
}
JOBS = [{"id": 231, "subject": "CON-150"}, {"id": 232, "subject": "CON-160"}]


class BeltRunner:
    """Answers conveyor's status, job list and job commands; jobs may be a failure instead."""

    def __init__(self, jobs=JOBS, exit_code=0):
        self.calls = []
        self.jobs = (exit_code, json.dumps(jobs), "the daemon\nsaid [/no]")

    async def __call__(self, args):
        self.calls.append(args)
        if args[1] == "jobs":
            return self.jobs
        printed = STATUS if args[1] == "status" else JOB_VIEW
        return 0, json.dumps(printed), ""


async def press_enter(pilot):
    await pilot.press("enter")
    await pilot.pause()
    await pilot.pause()


async def test_enter_opens_the_job_of_the_highlighted_subject_and_escape_comes_back():
    runner = BeltRunner()
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        belt = app.screen
        await pilot.press("down")
        await press_enter(pilot)
        assert runner.calls[1:] == [
            ["conveyor", "jobs", "--json"],
            ["conveyor", "job", "232", "--json"],
        ]
        assert "Job 232 · CON-160" in screen_lines(app)
        await pilot.press("escape")
        assert app.screen is belt
        assert highlighted(app) == ["CON-160  parked  waits for you"]


@pytest.mark.parametrize(
    ("runner", "message"),
    [
        (
            BeltRunner(exit_code=1),
            "`conveyor jobs --json` exited with 1: the daemon said [/no]",
        ),
        (BeltRunner(jobs=[]), "The belt lists no job for CON-150."),
    ],
)
async def test_a_job_that_cannot_be_opened_says_so_in_one_line_and_stays(runner, message):
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        belt = app.screen
        before = screen_lines(app)
        await press_enter(pilot)
        assert app.screen is belt
        notice = belt.query_one(".belt-notice")
        assert str(notice.render()) == message
        assert notice.region.height == 1
        assert [text for text in screen_lines(app) if text != message] == before
        await pilot.press("down")
        assert str(notice.render()) == ""


async def test_enter_does_nothing_on_a_belt_without_jobs():
    runner = RecordingRunner(stdout=json.dumps({"belt": []}))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        belt = app.screen
        await press_enter(pilot)
        assert app.screen is belt
        assert len(runner.calls) == 1


async def test_the_key_line_names_the_keys():
    app = app_reading(RecordingRunner(stdout=json.dumps(STATUS)))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        hint = str(app.screen.query_one(".key-hint").render())
        assert hint == "↑/↓ move · enter job · u reload · esc back"


class ReloadRunner:
    """Answers each status command with the next of the given answers."""

    def __init__(self, *answers):
        self.calls = []
        self.answers = list(answers)

    async def __call__(self, args):
        self.calls.append(args)
        answer = self.answers.pop(0)
        if isinstance(answer, str):
            return 1, "", answer
        return 0, json.dumps(answer), ""


def waiting_status(*subjects):
    waiting = [{"subject": subject, "phase": "parked"} for subject in subjects]
    return {"belt": [{"project": "syntropy", "lanes": [], "waiting": waiting}]}


async def reload(pilot):
    await pilot.press("u")
    await pilot.pause()
    await pilot.pause()


async def test_u_reads_the_status_again_and_shows_what_it_says_now():
    runner = ReloadRunner(STATUS, waiting_status("CON-170"))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await reload(pilot)
        assert runner.calls == [["conveyor", "status", "--json"]] * 2
        assert screen_lines(app) == [
            "syntropy",
            "0 free",
            "CON-170  parked  waits for you",
            "↑/↓ move · enter job · u reload · esc back",
        ]


async def test_a_reload_keeps_the_highlight_on_the_same_item():
    runner = ReloadRunner(
        waiting_status("CON-1", "CON-2", "CON-3"), waiting_status("CON-9", "CON-1", "CON-2")
    )
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await pilot.press("down")
        await reload(pilot)
        assert highlighted(app) == ["CON-2  parked  waits for you"]
        await pilot.press("up")
        assert highlighted(app) == ["CON-1  parked  waits for you"]


def notice(app):
    return str(app.screen.query_one(".belt-notice").render())


async def test_a_failed_reload_keeps_the_rows_and_says_why_until_one_succeeds():
    status = waiting_status("CON-1")
    app = app_reading(ReloadRunner(status, "the daemon\nsaid [/no]", status))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        before = screen_lines(app)
        await reload(pilot)
        error = "`conveyor status --json` exited with 1: the daemon said [/no]"
        assert notice(app) == error
        assert [text for text in screen_lines(app) if text != error] == before
        await reload(pilot)
        assert screen_lines(app) == before


async def test_a_reload_after_a_failed_first_read_replaces_the_error():
    app = app_reading(ReloadRunner("first", "second", waiting_status()))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await reload(pilot)
        message = "`conveyor status --json` exited with 1: second"
        assert screen_lines(app) == [message, "↑/↓ move · enter job · u reload · esc back"]
        await reload(pilot)
        assert screen_lines(app)[:-1] == ["syntropy", "0 free"]


class GatedRunner(ReloadRunner):
    """Holds each status command until the gate is open."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.gate = asyncio.Event()
        self.gate.set()

    async def __call__(self, args):
        await self.gate.wait()
        return await super().__call__(args)


async def test_a_second_press_while_reading_does_not_list_the_rows_twice():
    runner = GatedRunner(STATUS, waiting_status("CON-1"), waiting_status("CON-2"))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        runner.gate.clear()
        await pilot.press("u", "u")
        runner.gate.set()
        await pilot.pause()
        await pilot.pause()
        assert len(runner.calls) == 2
        assert screen_lines(app)[:-1] == ["syntropy", "0 free", "CON-1  parked  waits for you"]


async def test_enter_while_reading_does_not_stop_the_reload():
    # The last answer is the job list, which names no job.
    runner = GatedRunner(STATUS, waiting_status("CON-1"), [])
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        runner.gate.clear()
        await pilot.press("u", "enter")
        runner.gate.set()
        await pilot.pause()
        await pilot.pause()
        assert "CON-1  parked  waits for you" in screen_lines(app)


class HangingRunner(ReloadRunner):
    """Like ReloadRunner, but a None answer never comes."""

    cancelled = False

    async def __call__(self, args):
        if self.answers[0] is not None:
            return await super().__call__(args)
        self.answers.pop(0)
        self.calls.append(args)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def app_giving_up_at_once(runner):
    client = Client(runner=runner, environ={}, status_timeout=0)
    return SyntropyApp(ScriptedAgent(), client=client)


NO_ANSWER = "`conveyor status --json` did not answer in time"


async def test_a_status_command_that_never_answers_says_so():
    app = app_giving_up_at_once(HangingRunner(None))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert screen_lines(app) == [NO_ANSWER, "↑/↓ move · enter job · u reload · esc back"]


async def test_a_status_command_that_never_answers_is_cancelled():
    runner = HangingRunner(None)
    app = app_giving_up_at_once(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert runner.cancelled


async def test_u_after_a_timeout_reads_again_and_shows_the_answer():
    runner = HangingRunner(None, waiting_status("CON-1"))
    app = app_giving_up_at_once(runner)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        await reload(pilot)
        assert len(runner.calls) == 2
        assert screen_lines(app)[:-1] == ["syntropy", "0 free", "CON-1  parked  waits for you"]


async def test_a_reload_that_times_out_keeps_the_rows_and_says_so():
    app = app_giving_up_at_once(HangingRunner(waiting_status("CON-1"), None))
    async with app.run_test() as pilot:
        await open_belt(pilot)
        before = screen_lines(app)
        await reload(pilot)
        assert notice(app) == NO_ANSWER
        assert [text for text in screen_lines(app) if text != NO_ANSWER] == before


async def test_belt_runs_the_status_command_the_footer_is_told_to_run():
    runner = RecordingRunner(stdout=json.dumps({"breaker": None, "belt": []}))
    client = Client(runner=runner, environ={"SYNTROPY_STATUS_COMMAND": "fake status"})
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert runner.calls == [["fake", "status"]]
        assert screen_lines(app) == ["↑/↓ move · enter job · u reload · esc back"]
