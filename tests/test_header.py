from test_chat import ScriptedAgent, transcript
from test_commands import send

from syntropy.app import SyntropyApp
from syntropy.header import LOGO, Header


async def test_the_app_opens_on_the_chat_with_the_header_as_the_first_child_of_the_log():
    app = SyntropyApp(ScriptedAgent(), folder="belt")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert app.focused is app.query_one("PromptBox")
        header = app.query_one("#log").children[0]
        assert isinstance(header, Header)
        assert str(header.query_one(".logo").render()) == LOGO


async def test_the_header_logo_is_at_most_6_lines_and_40_columns_and_names_the_folder():
    app = SyntropyApp(ScriptedAgent(), folder="belt")
    async with app.run_test() as pilot:
        await pilot.pause()
        header = app.query_one(Header)
        lines = header.logo_text.splitlines()
        assert 0 < len(lines) <= 6
        assert max(len(line) for line in lines) <= 40
        assert "belt" in header.info_text
        assert "manual" in header.info_text
    other = SyntropyApp(ScriptedAgent(), folder="other")
    async with other.run_test() as pilot:
        await pilot.pause()
        assert "other" in other.query_one(Header).info_text
        assert "belt" not in other.query_one(Header).info_text


async def test_switching_the_mode_updates_the_header_info_line_and_switching_back_restores_it():
    app = SyntropyApp(ScriptedAgent(), folder="belt")
    async with app.run_test() as pilot:
        await pilot.pause()
        info = app.query_one("#header .header-info")
        original = str(info.render())
        await pilot.press("shift+tab")
        assert str(info.render()) == "belt · auto"
        await pilot.press("shift+tab")
        assert str(info.render()) == original


async def test_clear_empties_the_log_but_keeps_the_header():
    app = SyntropyApp(ScriptedAgent(), folder="belt")
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        assert transcript(app) == ["> hi"]
        await send(pilot, "/clear")
        assert transcript(app) == []
        assert list(app.query_one("#log").children) == [app.query_one(Header)]
