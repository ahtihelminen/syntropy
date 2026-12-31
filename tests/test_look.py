import re
from pathlib import Path

import pytest
from test_chat import ScriptedAgent
from test_watch import BUSY, TWO, Runner, lane, status
from textual.screen import Screen

import syntropy
from syntropy.app import SyntropyApp
from syntropy.watch import Watch

TERMINAL_DEFAULT = -1


async def test_the_app_runs_in_ansi_colour_mode_with_the_terminals_own_background():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        app = pilot.app
        assert app.ansi_color
        assert app.screen.styles.background.ansi == TERMINAL_DEFAULT
        assert app.query_one("#log").styles.background.a == 0
        assert app.query_one("PromptBox").styles.background.ansi == TERMINAL_DEFAULT
        assert app.query_one("#mode").styles.background.ansi is not None


@pytest.mark.parametrize("size", [(80, 24), (140, 40)])
async def test_the_chat_and_input_span_the_whole_terminal(size):
    width, height = size
    async with SyntropyApp(ScriptedAgent()).run_test(size=size) as pilot:
        log = pilot.app.query_one("#log")
        field = pilot.app.query_one("PromptBox")
        status = pilot.app.query_one("#status-bar")
        assert pilot.app.screen.size == (width, height)
        assert (log.outer_size.width, log.region.x, log.region.y) == (width, 0, 0)
        assert (field.outer_size.width, field.region.x) == (width - 4, 2)
        assert status.region.bottom == height
        assert log.region.bottom <= field.region.y


@pytest.mark.parametrize("size", [(80, 24), (140, 40)])
async def test_the_belt_segment_lies_inside_the_screen(size):
    watch = Watch(Runner(BUSY), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        assert str(belt.render()) == "belt CON-150 review · 1 free"
        assert belt.region.width == len("belt CON-150 review · 1 free")
        assert app.screen.region.contains_region(belt.region)


async def test_a_long_belt_text_stays_inside_an_80_column_screen():
    watch = Watch(Runner(TWO), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        assert str(belt.render()) == "belt CON-150 review, OTH-7 build · 3 free"
        assert belt.region.width == len("belt CON-150 review, OTH-7 build · 3 free")
        assert app.screen.region.contains_region(belt.region)


FOUR = status(("syntropy", [lane(n, f"CON-15{n}", "implement", "running") for n in range(1, 5)]))
FOUR_FULL = (
    "belt CON-151 implement, CON-152 implement, CON-153 implement, CON-154 implement"
)


@pytest.mark.parametrize(
    ("belt_status", "size", "text"),
    [
        (FOUR, (80, 24), "belt 4 busy"),
        (dict(FOUR, breaker="BREAKER TRIPPED"), (80, 24), "belt 4 busy · breaker"),
        (FOUR, (140, 40), FOUR_FULL),
    ],
)
async def test_the_belt_shows_the_longest_text_that_fits(belt_status, size, text):
    watch = Watch(Runner(belt_status), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        assert str(belt.render()) == text
        assert belt.region.width == len(text)
        assert app.screen.region.contains_region(belt.region)


async def test_the_count_waiting_for_you_stays_on_an_80_column_screen():
    belt_status = dict(FOUR, breaker="BREAKER TRIPPED")
    belt_status["belt"] = [dict(FOUR["belt"][0], waiting=[{}, {}])]
    watch = Watch(Runner(belt_status), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        text = str(belt.render())
        assert "2 for you" in text
        assert belt.region.width == len(text)
        assert app.screen.region.contains_region(belt.region)


async def test_the_belt_text_follows_the_terminal_width_after_a_resize():
    watch = Watch(Runner(FOUR), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        for width, text in [(80, "belt 4 busy"), (140, FOUR_FULL)]:
            await pilot.resize_terminal(width, 24)
            await pilot.pause()
            assert str(belt.render()) == text
            assert belt.region.width == len(text)
            assert app.screen.region.contains_region(belt.region)


async def test_the_belt_text_is_chosen_again_when_the_mode_badge_changes_width():
    watch = Watch(Runner(FOUR), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    # At 117 columns the full text fits beside "manual" and its meaning, not beside "auto" and its.
    async with app.run_test(size=(117, 24)) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        for text in [FOUR_FULL, "belt 4 busy", FOUR_FULL]:
            assert str(belt.render()) == text
            assert app.screen.region.contains_region(belt.region)
            await pilot.press("shift+tab")
            await pilot.pause()


async def test_a_poll_behind_another_screen_still_picks_a_text_that_fits():
    watch = Watch(Runner(FOUR), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    # At 116 columns the full text is one cell too wide beside "manual" and its meaning.
    async with app.run_test(size=(116, 24)) as pilot:
        await pilot.pause()
        belt = app.query_one("#belt")
        await app.push_screen(Screen())
        await app.tick_belt()
        await app.pop_screen()
        await pilot.pause()
        assert str(belt.render()) == "belt 4 busy"


@pytest.mark.parametrize("belt_status", [TWO, FOUR])
async def test_the_meaning_of_each_mode_is_wholly_visible_beside_the_belt(belt_status):
    watch = Watch(Runner(belt_status), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        hint, belt = app.query_one("#mode-hint"), app.query_one("#belt")
        for meaning in ["you approve each change", "the agent goes on by itself"]:
            assert meaning in hint.render_line(0).text
            assert hint.region.y < 24 and hint.region.right <= 80
            assert belt.region.width == len(str(belt.render()))
            assert app.screen.region.contains_region(belt.region)
            await pilot.press("shift+tab")
            await pilot.pause()


async def test_the_waiting_count_and_breaker_leave_the_meaning_of_each_mode_whole():
    lanes = [
        lane(1, "CON-151", "implement", "running"),
        lane(2, "CON-152", "implement", "running"),
        lane(3),
        lane(4),
    ]
    belt_status = status(("syntropy", lanes), breaker="BREAKER TRIPPED")
    belt_status["belt"][0]["waiting"] = [{}, {}, {}]
    watch = Watch(Runner(belt_status), environ={})
    app = SyntropyApp(ScriptedAgent(), belt=watch, belt_interval=3600)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        hint, belt = app.query_one("#mode-hint"), app.query_one("#belt")
        for meaning in ["you approve each change", "the agent goes on by itself"]:
            assert meaning in hint.render_line(0).text
            text = str(belt.render())
            assert "3 for you" in text and "breaker" in text
            assert belt.region.width == len(text)
            assert app.screen.region.contains_region(belt.region)
            await pilot.press("shift+tab")
            await pilot.pause()


def test_the_stylesheet_holds_no_hex_colours():
    stylesheet = Path(syntropy.__file__).parent / "app.tcss"
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b\s*[;%]", stylesheet.read_text())
