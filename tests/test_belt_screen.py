import json

import pytest
from test_chat import ScriptedAgent
from test_client import RecordingRunner

from syntropy.app import SyntropyApp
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
    return [str(widget.render()) for widget in app.screen.query("Static")]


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
            "esc back",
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
        assert keys == "esc back"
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
        assert keys == "esc back"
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


async def test_the_highlight_stays_in_view_on_a_long_belt():
    waiting = [{"subject": f"CON-{number}", "phase": "parked"} for number in range(60)]
    status = {"belt": [{"project": "syntropy", "lanes": [], "waiting": waiting}]}
    app = app_reading(RecordingRunner(stdout=json.dumps(status)))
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


async def test_belt_runs_the_status_command_the_footer_is_told_to_run():
    runner = RecordingRunner(stdout=json.dumps({"breaker": None, "belt": []}))
    client = Client(runner=runner, environ={"SYNTROPY_STATUS_COMMAND": "fake status"})
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_belt(pilot)
        assert runner.calls == [["fake", "status"]]
        assert screen_lines(app) == ["esc back"]
