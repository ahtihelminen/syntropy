import re
from pathlib import Path

import pytest
from test_chat import ScriptedAgent

import syntropy
from syntropy.app import SyntropyApp

TERMINAL_DEFAULT = -1


async def test_the_app_runs_in_ansi_colour_mode_with_the_terminals_own_background():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        app = pilot.app
        assert app.ansi_color
        assert app.screen.styles.background.ansi == TERMINAL_DEFAULT
        assert app.query_one("#log").styles.background.a == 0
        assert app.query_one("Input").styles.background.ansi == TERMINAL_DEFAULT
        assert app.query_one("#mode").styles.background.ansi is not None


@pytest.mark.parametrize("size", [(80, 24), (140, 40)])
async def test_the_chat_and_input_span_the_whole_terminal(size):
    width, height = size
    async with SyntropyApp(ScriptedAgent()).run_test(size=size) as pilot:
        log = pilot.app.query_one("#log")
        field = pilot.app.query_one("Input")
        status = pilot.app.query_one("#status-bar")
        assert pilot.app.screen.size == (width, height)
        assert (log.outer_size.width, log.region.x, log.region.y) == (width, 0, 0)
        assert (field.outer_size.width, field.region.x) == (width - 4, 2)
        assert status.region.bottom == height
        assert log.region.bottom <= field.region.y


def test_the_stylesheet_holds_no_hex_colours():
    stylesheet = Path(syntropy.__file__).parent / "app.tcss"
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b\s*[;%]", stylesheet.read_text())
