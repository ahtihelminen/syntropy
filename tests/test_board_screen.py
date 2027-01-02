import asyncio
import json
import re
from pathlib import Path

import pytest
from test_chat import ScriptedAgent, transcript
from textual.widgets import Input

import syntropy
from syntropy.app import SyntropyApp
from syntropy.board_screen import BoardScreen
from syntropy.client import Client, ClientError, FakeClient
from syntropy.job_screen import JobScreen
from syntropy.prompt_box import PromptBox

FIXTURE = (Path(__file__).parent / "fixtures" / "items.json").read_text()

SCRAMBLED = json.dumps(
    [
        {"key": "ZZ-1", "title": "One", "status": "Zeta", "group": "G", "blocked_by": []},
        {"key": "ZZ-2", "title": "Two", "status": "Alpha", "group": "G", "blocked_by": []},
        {"key": "ZZ-3", "title": "Three", "status": "Open", "group": "G", "blocked_by": []},
        {"key": "ZZ-4", "title": "Four", "status": "Done?", "group": "G", "blocked_by": []},
    ]
)


class FailingClient:
    async def items(self):
        raise ClientError("`conveyor` exited with 2: no tracker")


async def open_board(pilot):
    await pilot.press(*"/issues", "enter")
    await pilot.pause()
    await pilot.pause()


def board_texts(app, selector):
    return [str(widget.render()) for widget in app.screen.query(selector)]


async def test_issues_opens_the_board_with_the_fake_clients_items():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert isinstance(app.screen, BoardScreen)
        assert board_texts(app, ".board-heading") == ["Open", "Active", "Waiting"]
        rows_under = {}
        heading = None
        for widget in app.screen.query(".board-heading, .board-row"):
            if widget.has_class("board-heading"):
                heading = str(widget.render())
            else:
                rows_under.setdefault(heading, []).append(str(widget.render()))
        expected = {
            "Open": ["AB-1", "AB-2", "AB-6"],
            "Active": ["AB-3", "AB-4"],
            "Waiting": ["AB-5"],
        }
        for status, keys in expected.items():
            for key in keys:
                assert any(key in row for row in rows_under[status])
            assert len(rows_under[status]) == len(keys)


async def test_a_group_whose_parent_is_listed_is_headed_by_its_key_and_title():
    items = [
        {"key": "AB-9", "title": "Draw the map", "status": "Active", "group": ""},
        {"key": "AB-1", "title": "Draw the outline", "status": "Open", "group": "AB-9"},
    ]
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-group") == ["no group", "AB-9 Draw the map"]


async def test_a_group_whose_parent_is_not_listed_is_headed_by_its_key_alone():
    items = [
        {"key": "AB-1", "title": "Draw the outline", "status": "Open", "group": "AB-9"},
        {"key": "AB-2", "title": "Fill the outline", "status": "Open", "group": ""},
    ]
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-group") == ["AB-9", "no group"]


async def test_blocked_items_show_the_blocked_marker_and_blocker_keys():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        rows = {row.name: str(row.render()) for row in app.screen.query(".board-row")}
        assert rows["AB-2"].startswith("└ AB-2")  # the tree shows that AB-1 blocks it
        assert "blocked" not in rows["AB-2"]
        assert "blocked" not in rows["AB-4"] and "AB-0" not in rows["AB-4"]
        assert "blocked" not in rows["AB-1"]
        assert "blocked" not in rows["AB-5"]


async def test_a_blocked_item_is_indented_below_its_blocker_within_its_status_and_group():
    app = app_with_items(
        {"key": "AB-1", "blocked_by": ["AB-3"]},
        {"key": "AB-2"},
        {"key": "AB-3"},
        {"key": "AB-4", "blocked_by": ["AB-1"]},
        {"key": "AB-5", "blocked_by": ["AB-3"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert row_starts(app) == ["AB-2", "AB-3", "└ AB-1", "  └ AB-4", "└ AB-5"]


async def test_a_blocker_in_another_status_is_still_named_in_the_row():
    app = app_with_items(
        {"key": "AB-1", "status": "Active"},
        {"key": "AB-2"},
        {"key": "AB-3", "blocked_by": ["AB-1"]},
        {"key": "AB-4", "blocked_by": ["AB-1", "AB-2"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-row") == [
            "AB-1 t  blocks 2",
            "AB-2 t  blocks 1",
            "└ AB-4 t  ⊘ blocked by AB-1",
            "AB-3 t  ⊘ blocked by AB-1",
        ]


async def test_a_blocker_in_another_group_is_still_named_in_the_row():
    app = app_with_items(
        {"key": "AB-1", "group": "G"},
        {"key": "AB-2", "group": "H", "blocked_by": ["AB-1"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-row") == [
            "AB-1 t  blocks 1",
            "AB-2 t  ⊘ blocked by AB-1",
        ]


async def test_a_blocker_the_tree_does_not_show_is_still_named_in_the_row():
    app = app_with_items(
        {"key": "AB-1", "blocked_by": ["AB-2", "AB-3"]},  # sits under only one of the two
        {"key": "AB-2"},
        {"key": "AB-3"},
        {"key": "AB-4", "blocked_by": ["AB-5"]},  # a cycle: one of them has to come first
        {"key": "AB-5", "blocked_by": ["AB-4"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-row") == [
            "AB-2 t  blocks 1",
            "AB-3 t  blocks 1",
            "└ AB-1 t  ⊘ blocked by AB-2",
            "AB-4 t  ⊘ blocked by AB-5  blocks 1",
            "└ AB-5 t  blocks 1",
        ]


async def test_a_row_says_how_many_items_it_blocks():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = [
        {**entry, "key": "AB-1"},
        {**entry, "key": "AB-2", "blocked_by": ["AB-1"]},
        {**entry, "key": "AB-3", "blocked_by": ["AB-1"]},
    ]
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-row") == [
            "AB-1 t  blocks 2",
            "└ AB-2 t",
            "└ AB-3 t",
        ]


async def test_rows_say_whether_the_belt_holds_them_or_they_are_for_it():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = [
        {**entry, "key": "AB-1", "held": True},
        {**entry, "key": "AB-2", "held": True, "agent": True},
        {**entry, "key": "AB-3", "agent": True},
        {**entry, "key": "AB-4"},
    ]
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-row") == [
            "AB-1 t  on the belt",
            "AB-2 t  on the belt",
            "AB-3 t  for the belt",
            "AB-4 t",
        ]


async def test_an_epic_that_heads_a_group_is_marked_as_an_epic_in_its_own_row():
    entry = {"title": "t", "status": "Open"}
    items = [
        {**entry, "key": "AB-9", "group": "", "epic": True},
        {**entry, "key": "AB-1", "group": "AB-9"},
    ]
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-group") == ["no group", "AB-9 t"]
        assert board_texts(app, ".board-row") == ["AB-9 t  epic", "AB-1 t"]


async def test_each_status_heading_gets_a_status_class_by_position():
    for text, names in ((FIXTURE, ["Open", "Active", "Waiting"]), (SCRAMBLED, None)):
        app = SyntropyApp(ScriptedAgent(), client=FakeClient(text))
        async with app.run_test() as pilot:
            await open_board(pilot)
            headings = list(app.screen.query(".board-heading"))
            if names:
                assert [str(h.render()) for h in headings] == names
            for position, heading in enumerate(headings):
                assert heading.has_class(f"status-{position}")
            assert len(headings) == (3 if names else 4)
            for row in app.screen.query(".board-row"):
                assert any(row.has_class(f"status-{p}") for p in range(len(headings)))


async def test_an_empty_board_shows_one_plain_sentence():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient("[]"))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-message") == ["Nothing is open."]
        assert not app.screen.query(".board-heading")


async def test_a_client_error_shows_one_line_instead_of_a_crash():
    app = SyntropyApp(ScriptedAgent(), client=FailingClient())
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert app.is_running
        [message] = board_texts(app, ".board-message")
        assert "no tracker" in message
        assert "\n" not in message


async def missing_conveyor(args):
    raise FileNotFoundError(f"No such file or directory: {args[0]!r}")


async def failing_conveyor(args):
    return 1, "", "Traceback:\n  no tracker\n"


@pytest.mark.parametrize(
    ("runner", "reason"),
    [(missing_conveyor, "No such file"), (failing_conveyor, "no tracker")],
)
async def test_a_missing_or_failing_conveyor_shows_one_line_on_the_board(runner, reason):
    app = SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert app.is_running
        [message] = board_texts(app, ".board-message")
        assert "`conveyor issues --json`" in message
        assert reason in message
        assert "\n" not in message


async def test_escape_returns_to_the_chat_with_the_log_intact():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        before = transcript(app)
        assert before
        await open_board(pilot)
        assert isinstance(app.screen, BoardScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, BoardScreen)
        assert transcript(app) == before


def highlighted_key(app):
    marked = list(app.screen.query(".board-row.highlighted"))
    assert len(marked) == 1
    return marked[0].name


def row_keys(app):
    return [row.name for row in app.screen.query(".board-row")]


def row_starts(app):
    """Each row up to its title: the tree mark, when there is one, and the key."""
    return [text.split(" t")[0] for text in board_texts(app, ".board-row")]


async def test_the_highlight_starts_on_the_first_item():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert highlighted_key(app) == row_keys(app)[0]
        assert not app.screen.query(".board-heading.highlighted, .board-group.highlighted")


async def test_down_and_j_move_to_the_next_item_and_skip_headings():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        keys = row_keys(app)
        await pilot.press("down")
        assert highlighted_key(app) == keys[1]
        await pilot.press("j")
        assert highlighted_key(app) == keys[2]
        await pilot.press("j")
        assert highlighted_key(app) == keys[3]
        assert not app.screen.query(".board-heading.highlighted, .board-group.highlighted")


async def test_up_and_k_move_to_the_previous_item():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        keys = row_keys(app)
        await pilot.press("down", "down", "down")
        assert highlighted_key(app) == keys[3]
        await pilot.press("up")
        assert highlighted_key(app) == keys[2]
        await pilot.press("k")
        assert highlighted_key(app) == keys[1]


async def test_movement_stops_at_the_first_and_last_item():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test() as pilot:
        await open_board(pilot)
        keys = row_keys(app)
        await pilot.press("up", "k")
        assert highlighted_key(app) == keys[0]
        await pilot.press(*["j"] * (len(keys) + 3))
        assert highlighted_key(app) == keys[-1]
        await pilot.press("down")
        assert highlighted_key(app) == keys[-1]


def long_board():
    return app_with_items(*({"key": f"AB-{number}"} for number in range(1, 61)))


async def assert_highlight_in_view(pilot):
    await pilot.wait_for_scheduled_animations()
    row = pilot.app.screen.query_one(".board-row.highlighted")
    assert pilot.app.screen.query_one("#board").content_region.contains_region(row.region)


async def test_pagedown_and_pageup_move_the_highlight_by_a_screen_of_rows_and_keep_it_in_view():
    app = long_board()
    async with app.run_test(size=(80, 16)) as pilot:
        await open_board(pilot)
        keys = row_keys(app)
        screen_of_rows = app.screen.query_one("#board").content_region.height
        assert 1 < screen_of_rows < 16
        for key, page in (("pagedown", 1), ("pagedown", 2), ("pageup", 1), ("pageup", 0)):
            await pilot.press(key)
            assert highlighted_key(app) == keys[page * screen_of_rows]
            await assert_highlight_in_view(pilot)


async def test_pagedown_still_moves_the_highlight_after_a_click_on_the_board():
    app = long_board()
    async with app.run_test(size=(80, 16)) as pilot:
        await open_board(pilot)
        await pilot.click(".board-row")
        await pilot.press("pagedown")
        assert highlighted_key(app) != row_keys(app)[0]
        await assert_highlight_in_view(pilot)


@pytest.mark.parametrize("ready_only", [False, True], ids=["all", "ready"])
async def test_end_and_home_highlight_the_last_and_the_first_row(ready_only):
    held = [{"key": "AB-0", "held": True}, {"key": "AB-99", "held": True}]
    ready = [{"key": f"AB-{number}"} for number in range(1, 31)]
    app = app_with_items(held[0], *ready, held[1])
    async with app.run_test(size=(80, 16)) as pilot:
        await open_board(pilot)
        if ready_only:
            await pilot.press("r")
        first, last = ("AB-1", "AB-30") if ready_only else ("AB-0", "AB-99")
        await pilot.press("end")
        assert highlighted_key(app) == last
        await assert_highlight_in_view(pilot)
        await pilot.press("home")
        assert highlighted_key(app) == first
        await assert_highlight_in_view(pilot)


async def test_home_and_end_still_move_the_cursor_of_the_find_field():
    app = app_with_items({"key": "AB-1"}, {"key": "AB-2"}, {"key": "AB-3"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await find(pilot, "ab-")
        await pilot.press("home")
        assert find_field(app).cursor_position == 0
        assert highlighted_key(app) == "AB-2"
        await pilot.press("end")
        assert find_field(app).cursor_position == len("ab-")
        assert highlighted_key(app) == "AB-2"


async def test_the_board_names_the_move_start_ready_and_back_keys_also_at_the_last_row():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test(size=(80, 10)) as pilot:
        await open_board(pilot)

        def assert_keys_named():
            hint = app.screen.query_one(".key-hint")
            keys_named = (
                "↑/↓  enter start  v view  t say  h hand  / find  r ready  u reload  esc back"
            )
            assert str(hint.render()) == keys_named
            assert app.screen.region.contains_region(hint.region) and hint.region.area

        assert_keys_named()
        await pilot.press(*["down"] * len(row_keys(app)))
        await pilot.pause()
        assert highlighted_key(app) == row_keys(app)[-1]
        assert app.screen.query_one("#board").scroll_y > 0
        assert_keys_named()


async def test_the_board_key_line_fits_on_one_row_at_80_columns():
    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE))
    async with app.run_test(size=(80, 24)) as pilot:
        await open_board(pilot)
        assert app.screen.query_one(".key-hint").region.height == 1


def app_with_new_agents():
    """An app on the fixture board, and the scripted agents it makes for new tabs."""
    made = []

    def new_agent(item):
        made.append(ScriptedAgent())
        return made[-1]

    app = SyntropyApp(ScriptedAgent(), client=FakeClient(FIXTURE), new_agent=new_agent)
    return app, made


async def test_enter_opens_a_tab_for_the_highlighted_item_and_asks_its_agent_alone_to_carry_it():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        key = highlighted_key(app)
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, BoardScreen)
        assert [session.name for session in app.sessions] == ["operator", key]
        assert app.active.name == key
        [agent] = made
        assert app.active.agent is agent
        assert agent.prompts == [f"/conveyor:carry {key}"]
        assert app.operator.agent.prompts == []


async def test_enter_on_the_same_item_again_switches_to_its_tab_and_asks_nothing():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")
        await pilot.pause()
        tab = app.active
        await pilot.press("alt+1")
        await open_board(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, BoardScreen)
        assert app.active is tab
        assert len(app.sessions) == 2
        [agent] = made
        assert len(agent.prompts) == 1
        assert app.operator.agent.prompts == []


async def test_enter_on_a_held_item_opens_no_tab_and_says_the_belt_holds_it():
    entry = {"title": "t", "status": "Open", "group": ""}
    items = [{**entry, "key": "AB-1", "held": True}, {**entry, "key": "AB-2"}]
    made = []
    app = SyntropyApp(
        ScriptedAgent(), client=FakeClient(json.dumps(items)), new_agent=lambda: made.append(1)
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, BoardScreen)
        assert board_texts(app, ".board-notice") == ["The belt holds AB-1."]
        assert app.screen.query_one(".board-notice").region.area
        assert len(app.sessions) == 1 and not made
        assert app.operator.agent.prompts == []
        await pilot.press("down")
        assert board_texts(app, ".board-notice") == [""]


async def test_enter_on_an_epic_opens_no_tab_and_says_to_pick_one_of_its_items():
    entry = {"title": "t", "status": "Open"}
    items = [
        {**entry, "key": "AB-9", "group": "", "epic": True},
        {**entry, "key": "AB-1", "group": "AB-9"},
    ]
    made = []
    app = SyntropyApp(
        ScriptedAgent(), client=FakeClient(json.dumps(items)), new_agent=lambda: made.append(1)
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, BoardScreen)
        assert board_texts(app, ".board-notice") == ["AB-9 is an epic: pick one of its items."]
        assert len(app.sessions) == 1 and not made
        assert app.operator.agent.prompts == []


def app_with_items(*entries):
    items = [{"title": "t", "status": "Open", "group": "", **entry} for entry in entries]
    return SyntropyApp(ScriptedAgent(), client=FakeClient(json.dumps(items)))


async def test_r_hides_the_items_that_are_not_ready_and_r_again_brings_them_back():
    app = app_with_items(
        {"key": "AB-1"},
        {"key": "AB-2", "blocked_by": ["AB-1"]},
        {"key": "AB-3", "held": True},
        {"key": "AB-4", "agent": True},
        {"key": "AB-5", "epic": True},
        {"key": "AB-6", "blocked_by": ["AB-0"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        everything = board_texts(app, ".board-row")
        await pilot.press("r")
        assert row_keys(app) == ["AB-1", "AB-6"]
        await pilot.press("r")
        assert board_texts(app, ".board-row") == everything


async def test_the_ready_board_shows_no_heading_without_a_ready_item():
    app = app_with_items(
        {"key": "AB-1", "group": "G"},
        {"key": "AB-2", "group": "H", "held": True},
        {"key": "AB-3", "status": "Active", "agent": True},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("r")
        assert board_texts(app, ".board-heading") == ["Open"]
        assert board_texts(app, ".board-group") == ["G"]
        assert not app.screen.query(".board-message")


async def test_no_ready_item_gives_one_plain_line():
    app = app_with_items({"key": "AB-1", "held": True}, {"key": "AB-2", "agent": True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("r")
        assert board_texts(app, "#board > *") == ["Nothing is ready to start."]
        await pilot.press("down", "enter")
        assert isinstance(app.screen, BoardScreen)
        await pilot.press("r")
        assert row_keys(app) == ["AB-1", "AB-2"]
        assert not app.screen.query(".board-message")


async def test_the_highlight_stays_on_the_same_item_when_r_still_lists_it():
    app = app_with_items({"key": "AB-1", "held": True}, {"key": "AB-2"}, {"key": "AB-3"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down", "down")
        await pilot.press("r")
        assert highlighted_key(app) == "AB-3"
        await pilot.press("r")
        assert highlighted_key(app) == "AB-3"


async def test_the_highlight_goes_to_the_first_item_when_r_hides_its_own():
    app = app_with_items({"key": "AB-1"}, {"key": "AB-2"}, {"key": "AB-3", "held": True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down", "down", "r")
        assert highlighted_key(app) == "AB-1"


async def test_r_lists_ready_items_without_tree_marks_and_r_again_brings_the_tree_back():
    app = app_with_items(
        {"key": "AB-1", "blocked_by": ["AB-2"]},
        {"key": "AB-2"},
        {"key": "AB-3"},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert row_starts(app) == ["AB-2", "└ AB-1", "AB-3"]
        await pilot.press("r")
        assert row_starts(app) == ["AB-2", "AB-3"]
        await pilot.press("r")
        assert row_starts(app) == ["AB-2", "└ AB-1", "AB-3"]


async def test_the_highlight_stays_on_its_item_when_r_changes_the_order():
    app = app_with_items(
        {"key": "AB-1"},
        {"key": "AB-2"},
        {"key": "AB-3", "blocked_by": ["AB-1"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert row_keys(app) == ["AB-1", "AB-3", "AB-2"]
        await pilot.press("down", "down", "r")
        assert row_keys(app) == ["AB-1", "AB-2"]
        assert highlighted_key(app) == "AB-2"
        await pilot.press("r")
        assert highlighted_key(app) == "AB-2"


@pytest.mark.parametrize("client", [FakeClient("[]"), FailingClient()], ids=["empty", "failed"])
async def test_enter_on_an_empty_or_failed_board_does_nothing(client):
    made = []
    app = SyntropyApp(ScriptedAgent(), client=client, new_agent=lambda: made.append(1))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.is_running
        assert isinstance(app.screen, BoardScreen)
        assert len(app.sessions) == 1 and not made
        assert app.operator.agent.prompts == []


async def test_the_board_says_it_is_reading_until_the_items_arrive():
    arrived = asyncio.Event()

    async def slow(args):
        await arrived.wait()
        return 0, FIXTURE, ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=slow, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-message") == ["Reading the board…"]
        arrived.set()
        await pilot.pause()
        assert not app.screen.query(".board-message")
        assert app.screen.query(".board-row")


async def test_escape_leaves_while_the_items_are_still_being_read_and_they_arrive_harmlessly():
    arrived = asyncio.Event()
    gave_up = []

    async def slow(args):
        # Bounded, so that a board which blocks on the command fails instead of hanging.
        try:
            await asyncio.wait_for(arrived.wait(), 5)
        except TimeoutError:
            gave_up.append(args)
            raise
        return 0, FIXTURE, ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=slow, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, BoardScreen)
        assert not gave_up
        arrived.set()
        await pilot.pause()
        assert app.is_running
        assert not isinstance(app.screen, BoardScreen)


class ChangingClient:
    """Each read returns the next of the listings; an error in the list is raised."""

    def __init__(self, *listings):
        self.listings = list(listings)

    async def items(self):
        listing = self.listings.pop(0)
        if isinstance(listing, ClientError):
            raise listing
        return await FakeClient(json.dumps(listing)).items()


def entries(*keys, **fields):
    return [{"key": key, "title": "t", "status": "Open", "group": "", **fields} for key in keys]


async def reload(pilot):
    await pilot.press("u")
    await pilot.pause()
    await pilot.pause()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (entries("AB-1"), entries("AB-1", "AB-2")),
        (entries("AB-1", "AB-2"), entries("AB-2")),
        ([], entries("AB-1")),
        (ClientError("no tracker"), entries("AB-1")),
    ],
    ids=["added", "removed", "was empty", "had failed"],
)
async def test_u_reads_the_items_again_and_shows_the_new_rows(before, after):
    app = SyntropyApp(ScriptedAgent(), client=ChangingClient(before, after))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await reload(pilot)
        assert row_keys(app) == [entry["key"] for entry in after]
        assert not app.screen.query(".board-message")


async def test_u_says_nothing_is_open_when_the_last_item_is_gone():
    app = SyntropyApp(ScriptedAgent(), client=ChangingClient(entries("AB-1"), []))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await reload(pilot)
        assert board_texts(app, "#board > *") == ["Nothing is open."]


async def test_u_while_a_read_is_still_running_does_not_start_another():
    arrived = asyncio.Event()
    reads = []

    async def slow(args):
        reads.append(args)
        await arrived.wait()
        return 0, FIXTURE, ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=slow, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await reload(pilot)
        assert len(reads) == 1
        arrived.set()
        await pilot.pause()
        await reload(pilot)
        assert len(reads) == 2


async def test_u_keeps_the_highlight_on_its_item_when_the_rows_above_it_change():
    client = ChangingClient(entries("AB-2", "AB-3"), entries("AB-0", "AB-1", "AB-2", "AB-3"))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await reload(pilot)
        assert highlighted_key(app) == "AB-3"


@pytest.mark.parametrize("ready_only", [False, True], ids=["all", "ready"])
async def test_u_keeps_the_ready_filter_as_it_was(ready_only):
    listing = entries("AB-1") + entries("AB-2", held=True)
    app = SyntropyApp(ScriptedAgent(), client=ChangingClient(listing, listing))
    async with app.run_test() as pilot:
        await open_board(pilot)
        if ready_only:
            await pilot.press("r")
        await reload(pilot)
        assert row_keys(app) == (["AB-1"] if ready_only else ["AB-1", "AB-2"])


async def test_a_failed_reload_keeps_the_old_rows_and_says_why_until_one_succeeds():
    client = ChangingClient(
        entries("AB-1", "AB-2"), ClientError("exited with 2:\n  no tracker"), entries("AB-1")
    )
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await reload(pilot)
        assert row_keys(app) == ["AB-1", "AB-2"]
        assert highlighted_key(app) == "AB-2"
        assert not app.screen.query(".board-message")
        assert board_texts(app, ".board-notice") == ["exited with 2: no tracker"]
        assert app.screen.query_one(".board-notice").region.area
        await reload(pilot)
        assert row_keys(app) == ["AB-1"]
        assert board_texts(app, ".board-notice") == [""]


async def test_a_failed_reload_of_an_empty_board_says_why_on_the_notice_line():
    app = SyntropyApp(ScriptedAgent(), client=ChangingClient([], ClientError("no tracker")))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await reload(pilot)
        assert board_texts(app, ".board-message") == ["Nothing is open."]
        assert board_texts(app, ".board-notice") == ["no tracker"]


async def test_enter_in_the_view_starts_the_viewed_item_when_a_reload_has_dropped_it():
    arrived = asyncio.Event()
    listings = [entries("AB-1", "AB-2"), entries("AB-2")]

    async def second_read_waits(args):
        listing = listings.pop(0)
        if not listings:
            await arrived.wait()
        return 0, json.dumps(listing), ""

    client = Client(runner=second_read_waits, environ={})
    app = SyntropyApp(ScriptedAgent(), client=client, new_agent=lambda item: ScriptedAgent())
    async with app.run_test() as pilot:
        await open_board(pilot)
        await reload(pilot)
        await view_item(pilot)
        arrived.set()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert [session.name for session in app.sessions] == ["operator", "AB-1"]


async def view_item(pilot):
    await pilot.press("v")
    await pilot.pause()
    await pilot.pause()


async def test_v_shows_the_highlighted_items_details():
    title = "Draw the outline of every map " * 5 + "to the very end"
    app = app_with_items(
        {"key": "AB-9", "title": "Draw the map"},
        {
            "key": "AB-1",
            "title": title,
            "status": "Active",
            "group": "AB-9",
            "assignee": "Sam Example",
            "labels": ["agent", "[ui]"],
            "branch": "sam/ab-1",
        },
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await view_item(pilot)
        assert board_texts(app, ".item-title") == [f"AB-1 {title}"]
        assert board_texts(app, ".item-line") == [
            "Status: Active",
            "Parent: AB-9 Draw the map",
            "Assignee: Sam Example",
            "Labels: agent, [ui]",
            "Branch: sam/ab-1",
        ]
        shown = app.screen.query_one(".item-title").region
        assert shown.height > 1 and shown.right <= app.screen.region.right


async def test_v_says_none_for_what_an_item_lacks():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-line")[1:] == [
            "Parent: none",
            "Assignee: none",
            "Labels: none",
            "Branch: none",
        ]


async def test_v_names_a_parent_that_is_not_listed_by_its_key_alone():
    app = app_with_items({"key": "AB-1", "group": "AB-9"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert "Parent: AB-9" in board_texts(app, ".item-line")


async def test_v_lists_the_open_blockers_and_the_items_this_one_blocks_with_titles():
    app = app_with_items(
        {"key": "AB-1", "title": "Middle", "blocked_by": ["AB-2", "AB-0", "AB-3", "AB-2"]},
        {"key": "AB-2", "title": "First cause"},
        {"key": "AB-3", "title": "Second cause", "status": "Active"},
        {"key": "AB-4", "title": "First effect", "blocked_by": ["AB-1", "AB-1"]},
        {"key": "AB-5", "title": "Second effect", "blocked_by": ["AB-1"]},
        {"key": "AB-6", "title": "Unrelated", "blocked_by": ["AB-2"]},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")  # AB-1 is listed below AB-2, which blocks it
        await view_item(pilot)
        assert board_texts(app, ".item-heading, .item-row") == [
            "Blocked by",
            "AB-2 First cause",
            "AB-3 Second cause",
            "Blocks",
            "AB-4 First effect",
            "AB-5 Second effect",
        ]


async def test_v_says_none_when_nothing_blocks_the_item_and_it_blocks_nothing():
    app = app_with_items({"key": "AB-1", "blocked_by": ["AB-0"]})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-heading, .item-row") == [
            "Blocked by",
            "none",
            "Blocks",
            "none",
        ]


async def test_escape_returns_from_the_item_to_the_board_with_the_same_row_highlighted():
    app = app_with_items({"key": "AB-1"}, {"key": "AB-2"}, {"key": "AB-3"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        board = app.screen
        await view_item(pilot)
        assert app.screen is not board
        hint = str(app.screen.query_one(".key-hint").render())
        assert hint == "enter start · t say · h hand over · esc back"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is board
        assert highlighted_key(app) == "AB-2"


async def test_enter_in_the_item_view_starts_work_in_the_items_tab_as_on_its_row():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        key = highlighted_key(app)
        await view_item(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is app.screen_stack[0]
        assert [session.name for session in app.sessions] == ["operator", key]
        assert app.active.name == key
        [agent] = made
        assert app.active.agent is agent
        assert agent.prompts == [f"/conveyor:carry {key}"]
        assert app.operator.agent.prompts == []


@pytest.mark.parametrize(
    ("flag", "why"),
    [
        ("held", "The belt holds AB-1."),
        ("epic", "AB-1 is an epic: pick one of its items."),
    ],
)
async def test_enter_in_the_view_of_an_item_that_cannot_start_says_why_there(flag, why):
    entry = {"title": "t", "status": "Open", "group": ""}
    items = [{**entry, "key": "AB-1", flag: True}, {**entry, "key": "AB-2"}]
    made = []
    app = SyntropyApp(
        ScriptedAgent(), client=FakeClient(json.dumps(items)), new_agent=lambda: made.append(1)
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        board = app.screen
        await view_item(pilot)
        view = app.screen
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is view
        assert board_texts(app, ".item-notice") == [why]
        assert app.screen.query_one(".item-notice").region.area
        assert len(app.sessions) == 1 and not made
        assert app.operator.agent.prompts == []
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is board
        assert highlighted_key(app) == "AB-1"


async def test_v_shows_the_excerpt_below_the_fields_as_written_with_its_line_breaks():
    excerpt = "## Goal\n\n  [bold]Draw[/bold] the **map**.\n- [ ] every road"
    app = app_with_items({"key": "AB-1", "excerpt": excerpt})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-excerpt") == [excerpt]
        shown = app.screen.query_one(".item-excerpt").region
        assert shown.height == 4
        assert shown.y > app.screen.query(".item-line").last().region.bottom
        assert shown.bottom <= app.screen.query(".item-heading").first().region.y


async def test_v_shows_no_extra_block_for_an_item_without_an_excerpt():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert not app.screen.query(".item-excerpt")
        assert [widget.classes for widget in app.screen.query_one("#item").children] == [
            {"item-title"},
            *[{"item-line"}] * 5,
            {"item-heading"},
            {"item-row"},
            {"item-heading"},
            {"item-row"},
        ]


@pytest.mark.parametrize(("length", "end"), [(299, ""), (300, "…"), (301, "…")])
async def test_v_ends_an_excerpt_of_300_characters_or_more_in_an_ellipsis(length, end):
    excerpt = "x" * length
    app = app_with_items({"key": "AB-1", "excerpt": excerpt})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-excerpt") == [excerpt + end]


@pytest.mark.parametrize("client", [FakeClient("[]"), FailingClient()], ids=["empty", "failed"])
async def test_v_on_an_empty_or_failed_board_does_nothing(client):
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert app.is_running
        assert isinstance(app.screen, BoardScreen)


def find_field(app):
    return app.screen.query_one("#find", Input)


async def test_slash_opens_a_one_line_find_field_that_takes_the_typed_keys():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert not find_field(app).display
        await pilot.press("slash")
        await pilot.pause()
        assert find_field(app).has_focus
        assert find_field(app).region.height == 1
        await pilot.press(*"rvujk/")
        assert find_field(app).value == "rvujk/"
        assert isinstance(app.screen, BoardScreen)


async def find(pilot, text):
    await pilot.press("slash", *text)
    await pilot.pause()


FINDABLE = (
    {"key": "AB-1", "title": "Draw the Map"},
    {"key": "AB-2", "title": "Fill the outline", "held": True},
    {"key": "CD-3", "title": "Print the map", "status": "Active", "held": True},
)


@pytest.mark.parametrize(
    ("text", "keys"),
    [("map", ["AB-1", "CD-3"]), ("MAP", ["AB-1", "CD-3"]), ("ab-", ["AB-1", "AB-2"])],
    ids=["title", "title in capitals", "key"],
)
async def test_typing_lists_only_the_rows_whose_key_or_title_holds_the_text(text, keys):
    app = app_with_items(*FINDABLE)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, text)
        assert row_keys(app) == keys
        await pilot.press(*["backspace"] * len(text))
        await pilot.pause()
        assert row_keys(app) == ["AB-1", "AB-2", "CD-3"]


async def test_the_find_text_combines_with_the_ready_filter():
    app = app_with_items(*FINDABLE, {"key": "CD-4", "title": "Fold it"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("r")
        assert row_keys(app) == ["AB-1", "CD-4"]
        await find(pilot, "map")
        assert row_keys(app) == ["AB-1"]
        assert board_texts(app, ".board-heading") == ["Open"]


async def test_text_typed_while_the_items_are_still_being_read_filters_them_when_they_arrive():
    arrived = asyncio.Event()

    async def slow(args):
        await arrived.wait()
        return 0, json.dumps(entries("AB-1", "AB-2")), ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=slow, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "2")
        assert board_texts(app, ".board-message") == ["Reading the board…"]
        arrived.set()
        await pilot.pause()
        await pilot.pause()
        assert row_keys(app) == ["AB-2"]


async def test_enter_in_the_find_field_goes_back_to_the_rows_and_starts_nothing():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "ab-")
        keys = row_keys(app)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, BoardScreen)
        assert len(app.sessions) == 1 and not made
        assert app.operator.agent.prompts == []
        assert not find_field(app).has_focus
        assert find_field(app).display and find_field(app).value == "ab-"
        assert row_keys(app) == keys
        await pilot.press("j")
        assert highlighted_key(app) == keys[1]
        await pilot.press("enter")
        await pilot.pause()
        assert app.active.name == keys[1]


async def test_enter_in_an_empty_find_field_closes_it():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "")
        await pilot.press("enter")
        await pilot.pause()
        assert not find_field(app).display
        assert isinstance(app.screen, BoardScreen)
        assert len(app.sessions) == 1


@pytest.mark.parametrize("keys", [[], ["enter"]], ids=["in the field", "on the rows"])
async def test_escape_clears_the_find_text_and_a_second_escape_leaves_the_board(keys):
    app = app_with_items(*FINDABLE)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "print")
        await pilot.press(*keys)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, BoardScreen)
        assert not find_field(app).display and find_field(app).value == ""
        assert row_keys(app) == ["AB-1", "AB-2", "CD-3"]
        assert highlighted_key(app) == "CD-3"  # still on the item that was found
        await pilot.press("k")  # the keys are the rows' again
        assert highlighted_key(app) == "AB-2"
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, BoardScreen)


@pytest.mark.parametrize(
    ("keys", "message"),
    [([], "Nothing matches."), (["r"], "Nothing ready matches.")],
    ids=["all", "ready"],
)
async def test_text_that_matches_nothing_says_so_in_one_line(keys, message):
    app = app_with_items(*FINDABLE)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press(*keys)
        await find(pilot, "outline of nothing")
        assert board_texts(app, "#board > *") == [message]
        assert app.screen.query_one(".board-message").region.height == 1
        await pilot.press("escape")
        await pilot.pause()
        assert not app.screen.query(".board-message")


async def reopen_board(pilot):
    await pilot.press("escape")
    await pilot.pause()
    await open_board(pilot)


async def test_a_board_opened_again_highlights_the_same_item():
    client = ChangingClient(entries("AB-1", "AB-2", "AB-3"), entries("AB-3", "AB-1", "AB-2"))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await reopen_board(pilot)
        assert row_keys(app) == ["AB-3", "AB-1", "AB-2"]
        assert highlighted_key(app) == "AB-2"


@pytest.mark.parametrize("presses", [1, 2], ids=["on", "off again"])
async def test_a_board_opened_again_has_the_ready_filter_as_it_was_left(presses):
    listing = entries("AB-1") + entries("AB-2", held=True)
    app = SyntropyApp(ScriptedAgent(), client=ChangingClient(listing, listing))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press(*["r"] * presses)
        await reopen_board(pilot)
        assert row_keys(app) == (["AB-1"] if presses == 1 else ["AB-1", "AB-2"])


async def test_a_board_opened_again_without_the_item_highlights_the_first_row():
    client = ChangingClient(entries("AB-1", "AB-2", "AB-3"), entries("AB-1", "AB-3"))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        await reopen_board(pilot)
        assert highlighted_key(app) == "AB-1"


TWO_PROJECTS = (
    {"key": "AB-1", "project": "maps", "group": "G"},
    {"key": "CD-1", "project": "roads", "group": "G", "status": "Active"},
    {"key": "AB-2", "project": "maps", "status": "Active"},
    {"key": "CD-2", "project": "roads"},
)


def board_lines(app):
    """Each line of the board as (its kind, its text), in the order shown."""
    return [
        (next(name for name in widget.classes if name.startswith("board-")), str(widget.render()))
        for widget in app.screen.query("#board > *")
    ]


async def test_two_projects_are_each_listed_under_their_own_heading():
    app = app_with_items(*TWO_PROJECTS)
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_lines(app) == [
            ("board-project", "maps"),
            ("board-heading", "Open"),
            ("board-group", "G"),
            ("board-row", "AB-1 t"),
            ("board-heading", "Active"),
            ("board-group", "no group"),
            ("board-row", "AB-2 t"),
            ("board-project", "roads"),
            ("board-heading", "Active"),
            ("board-group", "G"),
            ("board-row", "CD-1 t"),
            ("board-heading", "Open"),
            ("board-group", "no group"),
            ("board-row", "CD-2 t"),
        ]
        headings = app.screen.query(".board-heading")
        colours = {(str(h.render()), c) for h in headings for c in h.classes if "status-" in c}
        assert colours == {("Open", "status-0"), ("Active", "status-1")}


async def test_items_without_a_project_among_several_are_headed_as_having_none():
    app = app_with_items(*TWO_PROJECTS, {"key": "EF-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_texts(app, ".board-project") == ["maps", "roads", "no project"]


async def test_a_filter_that_leaves_one_project_still_names_it():
    app = app_with_items(*TWO_PROJECTS)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "cd-")
        assert board_texts(app, ".board-project") == ["roads"]


@pytest.mark.parametrize(
    "projects",
    [("maps", "maps"), ("", ""), ("maps", "")],
    ids=["one", "none named", "one and unnamed"],
)
async def test_with_one_project_or_none_named_the_board_names_no_project(projects):
    first, second = projects
    app = app_with_items(
        {"key": "AB-1", "project": first},
        {"key": "AB-2", "project": second, "status": "Active"},
    )
    async with app.run_test() as pilot:
        await open_board(pilot)
        assert board_lines(app) == [
            ("board-heading", "Open"),
            ("board-group", "no group"),
            ("board-row", "AB-1 t"),
            ("board-heading", "Active"),
            ("board-group", "no group"),
            ("board-row", "AB-2 t"),
        ]


async def test_v_says_the_items_project_when_there_is_more_than_one():
    app = app_with_items(*TWO_PROJECTS)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-line")[:2] == ["Project: maps", "Status: Open"]


@pytest.mark.parametrize("project", ["maps", ""], ids=["one", "none named"])
async def test_v_says_no_project_with_one_or_none_named(project):
    app = app_with_items({"key": "AB-1", "project": project})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        assert board_texts(app, ".item-line")[0] == "Status: Open"
        assert len(board_texts(app, ".item-line")) == 5


JOB_LIST = [{"id": 230, "subject": "AB-2"}, {"id": 231, "subject": "AB-1"}]
JOB_VIEW = {
    "job": {"stage": "implement", "phase": "running", "last_error": None, "history": []},
    "runs": [],
}


LISTED = (0, json.dumps(JOB_LIST), "")


def app_with_a_belt(*entries, jobs=LISTED):
    """An app on these items; `jobs` is what the command that lists the jobs gives back."""
    items = [{"title": "t", "status": "Open", "group": "", **entry} for entry in entries]

    async def runner(args):
        if args[1] == "issues":
            return 0, json.dumps(items), ""
        if args[1] == "jobs":
            return jobs
        return 0, json.dumps(JOB_VIEW), ""

    return SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))


async def press_o(pilot):
    await pilot.press("o")
    await pilot.pause()
    await pilot.pause()


async def test_o_in_the_view_of_a_held_item_opens_the_job_of_its_key():
    app = app_with_a_belt({"key": "AB-1", "held": True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        view = app.screen
        hint = str(view.query_one(".key-hint").render())
        assert hint == "enter start · t say · h hand over · o job · esc back"
        await press_o(pilot)
        assert isinstance(app.screen, JobScreen)
        assert board_texts(app, ".job-title") == ["Job 231 · AB-1"]
        assert "Phase: running" in board_texts(app, ".job-line")
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is view


@pytest.mark.parametrize("flag", ["agent", "epic", "ready"])
async def test_the_view_of_an_item_the_belt_does_not_hold_offers_no_o(flag):
    app = app_with_a_belt({"key": "AB-1", flag: True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        view = app.screen
        hint = str(view.query_one(".key-hint").render())
        assert hint == "enter start · t say · h hand over · esc back"
        await press_o(pilot)
        assert app.screen is view


@pytest.mark.parametrize(
    ("jobs", "why"),
    [
        (
            (2, "", "no belt\n  here"),
            "`conveyor jobs --json` exited with 2: no belt here",
        ),
        ((0, "[]", ""), "The belt lists no job for AB-1."),
        ((0, '[{"id": 7, "subject": "AB-10"}]', ""), "The belt lists no job for AB-1."),
    ],
    ids=["failed read", "no jobs", "another item's job"],
)
async def test_o_says_in_one_line_why_there_is_no_job_and_stays_on_the_item(jobs, why):
    app = app_with_a_belt({"key": "AB-1", "held": True}, jobs=jobs)
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        view = app.screen
        await press_o(pilot)
        assert app.is_running
        assert app.screen is view
        assert board_texts(app, ".item-notice") == [why]
        assert view.query_one(".item-notice").region.height == 1


async def test_o_clears_the_line_of_an_earlier_failure_when_the_job_opens():
    listings = [(2, "", "no belt"), (0, json.dumps(JOB_LIST), "")]
    items = [{"key": "AB-1", "title": "t", "status": "Open", "group": "", "held": True}]

    async def runner(args):
        if args[1] == "issues":
            return 0, json.dumps(items), ""
        if args[1] == "jobs":
            return listings.pop(0)
        return 0, json.dumps(JOB_VIEW), ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        await press_o(pilot)
        await press_o(pilot)
        await pilot.press("escape")
        await pilot.pause()
        assert board_texts(app, ".item-notice") == [""]


async def test_o_pressed_again_while_the_jobs_are_read_opens_one_job_view():
    arrived = asyncio.Event()
    items = [{"key": "AB-1", "title": "t", "status": "Open", "group": "", "held": True}]

    async def runner(args):
        if args[1] == "issues":
            return 0, json.dumps(items), ""
        if args[1] == "jobs":
            await arrived.wait()
            return 0, json.dumps(JOB_LIST), ""
        return 0, json.dumps(JOB_VIEW), ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        view = app.screen
        await press_o(pilot)
        await press_o(pilot)
        arrived.set()
        await pilot.pause()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is view


async def test_o_on_a_held_item_opens_its_job_and_escape_returns_to_the_same_row():
    app = app_with_a_belt({"key": "AB-2"}, {"key": "AB-1", "held": True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("down")
        board = app.screen
        await press_o(pilot)
        assert isinstance(app.screen, JobScreen)
        assert board_texts(app, ".job-title") == ["Job 231 · AB-1"]
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is board
        assert highlighted_key(app) == "AB-1"


@pytest.mark.parametrize("flag", ["agent", "epic", "ready"])
async def test_o_on_an_item_the_belt_does_not_hold_opens_nothing_and_says_why(flag):
    app = app_with_a_belt({"key": "AB-1", flag: True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        board = app.screen
        await press_o(pilot)
        assert app.screen is board
        assert board_texts(app, ".board-notice") == ["The belt does not hold AB-1."]


@pytest.mark.parametrize(
    ("jobs", "why"),
    [
        (
            (2, "", "no belt\n  here"),
            "`conveyor jobs --json` exited with 2: no belt here",
        ),
        ((0, "[]", ""), "The belt lists no job for AB-1."),
    ],
    ids=["failed command", "no job"],
)
async def test_o_on_the_board_says_in_one_line_why_there_is_no_job(jobs, why):
    app = app_with_a_belt({"key": "AB-1", "held": True}, jobs=jobs)
    async with app.run_test() as pilot:
        await open_board(pilot)
        board = app.screen
        await press_o(pilot)
        assert app.screen is board
        assert board_texts(app, ".board-notice") == [why]
        assert board.query_one(".board-notice").region.height == 1


async def test_the_key_line_of_a_held_row_names_o_and_fits_one_row_at_80_columns():
    app = app_with_a_belt({"key": "AB-1"}, {"key": "AB-2", "held": True})
    async with app.run_test(size=(80, 24)) as pilot:
        await open_board(pilot)
        hint = app.screen.query_one(".key-hint")
        assert "h hand" in str(hint.render()) and "o job" not in str(hint.render())
        assert hint.region.height == 1
        await pilot.press("down")
        await pilot.pause()
        assert str(hint.render()) == (
            "↑/↓  enter start  v view  t say  o job  / find  r ready  u reload  esc back"
        )
        assert hint.region.height == 1


def box_text(app):
    return app.screen.query_one(PromptBox).text


def assert_drafted(app, text):
    """Back on the operator with `text` in the box, and nothing sent to it."""
    assert not isinstance(app.screen, BoardScreen)
    assert app.active is app.operator
    assert app.screen.query_one(PromptBox).has_focus
    assert box_text(app) == text
    assert app.operator.agent.prompts == []


async def press_t(pilot):
    await pilot.press("t")
    await pilot.pause()


async def test_t_on_a_row_drafts_its_key_for_the_operator_and_sends_nothing():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")  # the board is then opened from the item's tab
        await pilot.pause()
        await open_board(pilot)
        await pilot.press("down")
        key = highlighted_key(app)
        await press_t(pilot)
        assert_drafted(app, f"{key}: ")
        assert made[0].prompts == [f"/conveyor:carry {app.sessions[1].name}"]
        await pilot.press(*"why")
        assert box_text(app) == f"{key}: why"


async def test_t_keeps_the_text_already_typed_in_the_operators_box():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        # Opening the board with /issues empties the box, so the text is put there underneath it.
        app.screen_stack[0].query_one(PromptBox).text = "compare it with"
        await press_t(pilot)
        assert_drafted(app, "compare it with\nAB-1: ")


@pytest.mark.parametrize("flag", ["held", "epic"])
async def test_t_drafts_the_key_of_a_held_or_epic_row(flag):
    app = app_with_items({"key": "AB-1", flag: True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await press_t(pilot)
        assert_drafted(app, "AB-1: ")


async def test_t_typed_in_the_find_field_is_only_text():
    app = app_with_items({"key": "AB-1"})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await find(pilot, "t")
        assert isinstance(app.screen, BoardScreen)
        assert find_field(app).value == "t"
        assert app.screen_stack[0].query_one(PromptBox).text == ""


@pytest.mark.parametrize("flag", ["ready", "held", "epic"])
async def test_t_in_the_item_view_drafts_the_key_for_the_operator_and_sends_nothing(flag):
    app = app_with_items({"key": "AB-1", flag: True})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        app.screen_stack[0].query_one(PromptBox).text = "compare it with"
        await press_t(pilot)
        assert_drafted(app, "compare it with\nAB-1: ")
        assert len(app.screen_stack) == 1 and len(app.sessions) == 1


async def press_h(pilot):
    await pilot.press("h")
    await pilot.pause()
    await pilot.pause()


def assert_handed_over(app, key):
    """Back on the operator, which was sent the hand-over command and nothing else."""
    assert len(app.screen_stack) == 1
    assert app.active is app.operator
    assert app.operator.agent.prompts == [f"/conveyor:handover {key}"]


async def test_h_on_a_row_switches_to_the_operator_and_sends_it_the_handover_command():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")  # the board is then opened from the item's tab
        await pilot.pause()
        await open_board(pilot)
        await pilot.press("down")
        key = highlighted_key(app)
        await press_h(pilot)
        assert_handed_over(app, key)
        assert made[0].prompts == [f"/conveyor:carry {app.sessions[1].name}"]


@pytest.mark.parametrize("opened", [[], ["v"]], ids=["on a row", "in the view"])
async def test_h_runs_no_command_that_writes(opened):
    commands = []

    async def runner(args):
        commands.append(args)
        return 0, FIXTURE, ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))
    async with app.run_test() as pilot:
        await open_board(pilot)
        key = highlighted_key(app)
        await pilot.press(*opened)
        await pilot.pause()
        await press_h(pilot)
        assert_handed_over(app, key)
        assert commands == [["conveyor", "issues", "--json"]]


async def test_h_in_the_item_view_switches_to_the_operator_and_sends_it_the_handover_command():
    app, made = app_with_new_agents()
    async with app.run_test() as pilot:
        await open_board(pilot)
        await pilot.press("enter")  # the board is then opened from the item's tab
        await pilot.pause()
        await open_board(pilot)
        await pilot.press("down")
        key = highlighted_key(app)
        await view_item(pilot)
        await press_h(pilot)
        assert_handed_over(app, key)
        assert made[0].prompts == [f"/conveyor:carry {app.sessions[1].name}"]


NOT_HANDED_OVER = [
    ({"held": True}, "The belt holds AB-1."),
    ({"held": True, "agent": True}, "The belt holds AB-1."),
    ({"agent": True}, "AB-1 is already for the belt."),
    ({"epic": True}, "AB-1 is an epic: pick one of its items."),
]


@pytest.mark.parametrize(("flags", "why"), NOT_HANDED_OVER)
async def test_h_on_a_row_that_cannot_be_handed_over_sends_nothing_and_says_why(flags, why):
    app = app_with_items({"key": "AB-1", **flags})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await press_h(pilot)
        assert isinstance(app.screen, BoardScreen)
        assert board_texts(app, ".board-notice") == [why]
        assert app.screen.query_one(".board-notice").region.height == 1
        assert app.operator.agent.prompts == []


@pytest.mark.parametrize(("flags", "why"), NOT_HANDED_OVER)
async def test_h_in_the_view_of_an_item_that_cannot_be_handed_over_says_why_there(flags, why):
    app = app_with_items({"key": "AB-1", **flags})
    async with app.run_test() as pilot:
        await open_board(pilot)
        await view_item(pilot)
        view = app.screen
        await press_h(pilot)
        assert app.screen is view
        assert board_texts(app, ".item-notice") == [why]
        assert view.query_one(".item-notice").region.height == 1
        assert app.operator.agent.prompts == []


async def view_of_a_changing_item(pilot):
    await open_board(pilot)
    await view_item(pilot)


async def test_u_in_the_item_view_shows_the_new_status_of_a_changed_item():
    client = ChangingClient(entries("AB-1"), entries("AB-1", status="Active"))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        view = app.screen
        await reload(pilot)
        assert app.screen is view
        assert board_texts(app, ".item-line")[0] == "Status: Active"
        assert board_texts(app, ".item-title") == ["AB-1 t"]


async def test_a_failed_reload_in_the_item_view_keeps_the_lines_and_shows_the_error():
    client = ChangingClient(
        entries("AB-1"),
        ClientError("exited with 2:\n  no tracker"),
        entries("AB-1", status="Active"),
    )
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        view = app.screen
        shown = board_texts(app, "#item > *")
        await reload(pilot)
        assert app.is_running
        assert app.screen is view
        assert board_texts(app, "#item > *") == shown
        assert board_texts(app, ".item-notice") == ["exited with 2: no tracker"]
        assert view.query_one(".item-notice").region.area
        await reload(pilot)
        assert board_texts(app, ".item-line")[0] == "Status: Active"
        assert board_texts(app, ".item-notice") == [""]


async def test_u_in_the_view_of_an_item_no_longer_open_says_so_and_keeps_its_lines():
    client = ChangingClient(entries("AB-1", "AB-2"), entries("AB-2"))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        view = app.screen
        shown = board_texts(app, "#item > *")
        await reload(pilot)
        assert app.is_running
        assert app.screen is view
        assert board_texts(app, "#item > *") == shown
        assert board_texts(app, ".item-notice") == ["AB-1 is no longer open."]
        assert view.query_one(".item-notice").region.area


@pytest.mark.parametrize(
    ("held", "keys"),
    [
        (True, "enter start · t say · h hand over · o job · esc back"),
        (False, "enter start · t say · h hand over · esc back"),
    ],
    ids=["taken", "let go"],
)
async def test_the_key_line_of_the_item_view_follows_a_reload(held, keys):
    client = ChangingClient(entries("AB-1", held=not held), entries("AB-1", held=held))
    app = SyntropyApp(ScriptedAgent(), client=client)
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        await reload(pilot)
        assert str(app.screen.query_one(".key-hint").render()) == keys


async def test_enter_after_a_reload_starts_an_item_that_the_belt_has_let_go():
    client = ChangingClient(entries("AB-1", held=True), entries("AB-1"))
    app = SyntropyApp(ScriptedAgent(), client=client, new_agent=lambda item: ScriptedAgent())
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        await reload(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert [session.name for session in app.sessions] == ["operator", "AB-1"]


async def test_u_and_o_in_the_item_view_leave_a_running_reload_to_finish_alone():
    arrived = asyncio.Event()
    reads = []
    item = {"key": "AB-1", "title": "t", "status": "Open", "group": "", "held": True}

    async def runner(args):
        if args[1] == "jobs":
            return 0, "[]", ""
        reads.append(args)
        if len(reads) == 1:
            return 0, json.dumps([item]), ""
        await arrived.wait()
        return 0, json.dumps([{**item, "status": "Active"}]), ""

    app = SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))
    async with app.run_test() as pilot:
        await view_of_a_changing_item(pilot)
        await reload(pilot)
        await reload(pilot)
        await press_o(pilot)
        assert len(reads) == 2
        arrived.set()
        await pilot.pause()
        await pilot.pause()
        assert board_texts(app, ".item-line")[0] == "Status: Active"


def test_the_board_screen_holds_no_style_literals():
    source = (Path(syntropy.__file__).parent / "board_screen.py").read_text()
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:red|green|yellow|blue|magenta|cyan)\b", source)
    assert "styles." not in source
    assert "[bold" not in source and "[/" not in source
