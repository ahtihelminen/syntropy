import asyncio

from test_chat import ScriptedAgent, transcript
from test_commands import send

from syntropy.agent import Approval, Say, UseTool
from syntropy.app import SyntropyApp
from syntropy.approval import ApprovalCard

TURN = (UseTool("Read", "src/a.py"), Say("the answer"))


async def test_focus_is_on_at_start_and_the_log_holds_the_answer_and_no_tool_line():
    app = SyntropyApp(ScriptedAgent(*TURN))
    async with app.run_test() as pilot:
        assert app.focus_mode
        await send(pilot, "hi")
        assert transcript(app) == ["> hi", "the answer"]
        assert not app.query(".line.tool")


def working_lines(app):
    """The rows of the working line as they are drawn."""
    working = app.query_one("#working")
    return [working.render_line(y).text.rstrip() for y in range(working.size.height)]


async def test_the_working_line_names_the_latest_step_on_one_line_at_80_columns():
    command = "uv run pytest -q\n" + "tests/test_focus.py " * 10
    turn = (UseTool("Read", "src/a.py"), UseTool("Bash", command))
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(*turn, gate=gate))
    async with app.run_test(size=(80, 24)) as pilot:
        await send(pilot, "hi")
        [line] = working_lines(app)
        assert "working 0s · Read src/a.py" in line
        gate.set()
        gate.clear()
        await pilot.pause()
        app.tick_working()
        await pilot.pause()
        [line] = working_lines(app)
        assert "· Bash uv run pytest -q tests/test_focus.py" in line
        assert "Read" not in line
        assert line.endswith("…")


async def test_the_step_is_gone_when_the_turn_ends():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(UseTool("Read", "src/a.py"), gate=gate))
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        gate.set()
        await pilot.pause()
        gate.clear()
        assert "Read" not in str(app.query_one("#working").render())
        app.agent.events = ()
        await send(pilot, "again")
        app.tick_working()
        assert "Read" not in str(app.query_one("#working").render())


async def test_switching_tabs_shows_the_step_of_that_tab():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(UseTool("Read", "src/a.py"), gate=gate))
    async with app.run_test() as pilot:
        await send(pilot, "one")
        other = ScriptedAgent(UseTool("Bash", "ls"), gate=gate)
        await app.add_session(other, "CON-1")
        app.switch_to(1)
        await send(pilot, "two")
        app.spinner.pause()  # only the switch may redraw the line from here on
        working = app.query_one("#working")
        app.switch_to(0)
        app.spinner.pause()
        assert "· Read src/a.py" in str(working.render())
        app.switch_to(1)
        app.spinner.pause()
        assert "· Bash ls" in str(working.render())
        gate.set()


async def test_focus_toggles_the_tool_line_back_and_forth():
    app = SyntropyApp(ScriptedAgent(*TURN))
    async with app.run_test() as pilot:
        await send(pilot, "/focus")
        assert not app.focus_mode
        await send(pilot, "one")
        assert transcript(app)[1:] == ["> one", "· Read src/a.py", "the answer"]
        await send(pilot, "/focus")
        await send(pilot, "two")
        assert transcript(app)[5:] == ["> two", "the answer"]


async def test_focus_says_every_step_is_shown():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/focus")
        assert transcript(pilot.app) == ["focus off: every step is shown"]


async def test_a_second_focus_says_only_answers_are_shown():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/focus")
        await send(pilot, "/focus")
        assert transcript(pilot.app)[1:] == ["focus on: only answers are shown"]


async def test_say_user_and_error_lines_are_shown_while_focus_is_on():
    class Fails(ScriptedAgent):
        async def ask(self, prompt):
            yield Say("partial")
            raise RuntimeError("boom")

    app = SyntropyApp(Fails())
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        lines = transcript(app)
        assert lines[:2] == ["> hi", "partial"]
        assert "boom" in lines[2]


async def test_an_approval_card_appears_with_focus_on_and_its_result_line_is_hidden():
    approval = Approval("Edit", "a.py", {"file_path": "a.py", "new_string": "x"})
    agent = ScriptedAgent(approval, Say("after"))
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        assert app.focus_mode
        await send(pilot, "go")
        assert len(app.query(ApprovalCard)) == 1
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]
        assert transcript(app) == ["> go", "after"]


async def test_the_approval_result_line_is_shown_with_focus_off():
    approval = Approval("Edit", "a.py", {"file_path": "a.py", "new_string": "x"})
    app = SyntropyApp(ScriptedAgent(approval, Say("after")))
    async with app.run_test() as pilot:
        await send(pilot, "/focus")
        await send(pilot, "go")
        await pilot.press("y")
        await pilot.pause()
        assert transcript(app)[1:] == ["> go", "✓ allowed Edit a.py", "after"]


async def test_focus_is_in_help_and_in_the_suggestions():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/focus" in transcript(pilot.app)[0]
        await pilot.press("/", "f")
        suggestions = pilot.app.query_one("#suggestions")
        ids = [suggestions.get_option_at_index(i).id for i in range(suggestions.option_count)]
        assert "focus" in ids
