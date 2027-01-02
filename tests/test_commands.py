import asyncio
import re
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, TextBlock
from test_agent import from_subagent, replying
from test_chat import ScriptedAgent, transcript
from test_client import RecordingRunner
from textual import events

from syntropy import commands
from syntropy.agent import Prompt, Say, UseTool
from syntropy.app import SyntropyApp
from syntropy.board_screen import BoardScreen
from syntropy.client import Client, FakeClient
from syntropy.jobs_screen import JobsScreen

NEW_NOTICE = "new conversation: the next prompt starts it"
ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text()


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch):
    monkeypatch.setattr(commands, "COMMANDS", dict(commands.COMMANDS))


async def send(pilot, line):
    await pilot.press(*line, "enter")
    await pilot.pause()


async def test_a_slash_line_runs_its_command_and_is_not_sent_to_the_agent():
    ran = []
    commands.register("ping", "Ping.", lambda app: ran.append("ping"))
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/ping")
        assert ran == ["ping"]
        assert agent.prompts == []


async def test_help_lists_every_registered_command():
    commands.register("board", "Show the issue board.", lambda app: None)
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        (help_text,) = transcript(pilot.app)
        for name in ("help", "clear", "quit", "board"):
            assert f"/{name}" in help_text
        assert "Show the issue board." in help_text


def test_every_registered_command_is_named_in_the_readme():
    missing = [name for name in commands.COMMANDS if not re.search(rf"`/{name}\b", README)]
    assert missing == []


def test_every_syntropy_variable_read_in_src_is_named_in_the_readme():
    sources = [path.read_text() for path in (ROOT / "src").rglob("*.py")]
    read = set(re.findall(r"\bSYNTROPY_[A-Z0-9_]+", "".join(sources)))
    assert "SYNTROPY_PLUGIN_DIR" in read
    assert sorted(name for name in read if not re.search(rf"\b{name}\b", README)) == []


async def test_help_names_the_key_that_adds_a_line():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "ctrl+j" in transcript(pilot.app)[0]


async def test_an_unknown_slash_line_is_sent_to_the_agent_unchanged():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/conveyor:carry CON-9")
        assert agent.prompts == ["/conveyor:carry CON-9"]
        assert transcript(pilot.app) == ["> /conveyor:carry CON-9"]
        assert len(pilot.app.query(".line.user")) == 1


async def test_a_registered_command_is_still_not_sent_to_the_agent():
    commands.register("ping", "Ping.", lambda app: None)
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/ping now")
        assert agent.prompts == []
        assert len(pilot.app.query(".line.user")) == 0


async def paste_and_send(pilot, text):
    pilot.app.post_message(events.Paste(text))
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


async def test_a_pasted_text_starting_with_clear_is_sent_whole_and_the_log_stays():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "hi")
        await paste_and_send(pilot, "/clear\nkeep me")
        assert agent.prompts == ["hi", "/clear\nkeep me"]
        assert transcript(pilot.app) == ["> hi", "> /clear\nkeep me"]


async def test_a_pasted_text_starting_with_help_is_sent_whole_and_shows_no_help():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await paste_and_send(pilot, "/help\nsecond")
        assert agent.prompts == ["/help\nsecond"]
        assert transcript(pilot.app) == ["> /help\nsecond"]


@pytest.mark.parametrize("text", ["/clear", "/clear\n", "/clear\n \n\t\n"])
async def test_clear_followed_only_by_blank_lines_runs_and_sends_nothing(text):
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "hi")
        await paste_and_send(pilot, text)
        assert transcript(pilot.app) == []
        assert agent.prompts == ["hi"]


async def test_clear_empties_the_log_and_quit_exits_the_app():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "hi")
        await send(pilot, "/clear")
        assert transcript(pilot.app) == []
        await send(pilot, "/quit")
        assert not pilot.app.is_running


async def test_new_is_listed_by_help():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/new" in transcript(pilot.app)[0]


async def test_new_clears_the_current_tabs_chat_and_says_so():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        await app.add_session(ScriptedAgent(), "CON-1")
        await pilot.press("alt+2")
        await send(pilot, "there")
        await send(pilot, "/new")
        assert [str(line.render()) for line in app.active.log.query(".line")] == [NEW_NOTICE]
        assert len(app.operator.log.query(".line")) == 1


async def test_new_during_a_turn_changes_nothing_and_says_so():
    class Remembers(ScriptedAgent):
        forgotten = False

        async def forget(self):
            self.forgotten = True

    gate = asyncio.Event()
    agent = Remembers(Say("working"), gate=gate)
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "hi")
        await send(pilot, "/new")
        assert transcript(pilot.app) == [
            "> hi",
            "working",
            "a turn is running, so /new changed nothing (escape stops it)",
        ]
        gate.set()
        await pilot.pause()
        assert not agent.forgotten


def suggested(app):
    suggestions = app.query_one("#suggestions")
    shown = suggestions.display
    names = [suggestions.get_option_at_index(i).id for i in range(suggestions.option_count)]
    return names if shown else []


async def test_typing_a_slash_lists_the_commands_and_filters_by_prefix():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press("/")
        names = ["help", "clear", "new", "quit", "focus", "issues", "sessions", "morning", "belt"]
        names += ["jobs", "close", "copy"]
        assert suggested(pilot.app) == names
        await pilot.press("c")
        assert suggested(pilot.app) == ["clear", "close", "copy"]


async def test_close_in_a_second_tab_removes_it_disconnects_its_agent_and_shows_the_operator():
    class Leaves(ScriptedAgent):
        left = False
        disconnected = asyncio.Event()

        async def disconnect(self):
            self.left = True
            self.disconnected.set()

    issue = Leaves()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await send(pilot, "/close")
        await asyncio.wait_for(issue.disconnected.wait(), timeout=5)
        assert app.sessions == [app.operator]
        assert issue.left
        assert app.active is app.operator and app.operator.log.display


async def test_close_on_the_operator_tab_keeps_it_and_says_why_in_one_line():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await send(pilot, "/close")
        assert app.sessions == [app.operator]
        (line,) = transcript(app)
        assert line == "the operator tab stays: it cannot be closed"


def record_clipboard(app):
    copied = []
    app.copy_to_clipboard = copied.append
    return copied


async def test_copy_puts_the_source_of_the_tabs_last_reply_on_the_clipboard():
    app = SyntropyApp(ScriptedAgent(Say("operator reply")))
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        agent = ScriptedAgent(Say("first"), Say("**run** `make check`\n\n- now"))
        await app.add_session(agent, "CON-1")
        await pilot.press("alt+2")
        await send(pilot, "there")
        await send(pilot, "/copy")
        assert copied == ["first\n\n**run** `make check`\n\n- now"]
        assert transcript(app)[-1] == "copied the last reply to the clipboard"


async def test_copy_joins_the_texts_around_a_tool_step_with_a_blank_line():
    app = SyntropyApp(ScriptedAgent(Say("before"), UseTool("Bash", "ls"), Say("after")))
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        await send(pilot, "/copy")
        assert copied == ["before\n\nafter"]


async def test_copy_takes_the_whole_last_reply_of_a_carried_on_conversation():
    class CarriedOn(ScriptedAgent):
        def history(self):
            earlier = [Prompt("one"), Say("old")]
            return [*earlier, Prompt("two"), Say("before"), UseTool("Bash", "ls"), Say("after")]

    app = SyntropyApp(CarriedOn(continues_conversation=True))
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        await send(pilot, "/copy")
        assert copied == ["before\n\nafter"]


def said(text):
    return AssistantMessage([TextBlock(text)], "model")


async def test_copy_leaves_out_a_subagents_text_and_the_earlier_turns_reply():
    agent = replying(said("old"))
    app = SyntropyApp(agent)
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        await send(pilot, "one")
        aside = from_subagent(TextBlock("found it"))
        agent.client = replying(said("before"), aside, said("after"), aside).client
        await send(pilot, "two")
        await send(pilot, "/copy")
        assert copied == ["before\n\nafter"]


async def test_copy_leaves_out_the_carrys_reply_when_a_prompt_waited_behind_it():
    class Answers(ScriptedAgent):
        async def ask(self, prompt):
            yield Say(f"reply to {prompt}")

    app = SyntropyApp(Answers())
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        app.operator.carry, app.operator.carry_due = "carry it", True
        await send(pilot, "hi")
        await send(pilot, "/copy")
        assert copied == ["reply to hi"]


async def test_copy_with_no_reply_yet_says_so_and_leaves_the_clipboard_alone():
    app = SyntropyApp(ScriptedAgent())
    copied = record_clipboard(app)
    async with app.run_test() as pilot:
        await send(pilot, "/copy")
        assert copied == []
        assert transcript(app) == ["nothing to copy: there is no reply yet"]


async def test_help_lists_copy():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/copy" in transcript(pilot.app)[0]


async def test_help_lists_close():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/close" in transcript(pilot.app)[0]


async def test_help_lists_belt():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/belt" in transcript(pilot.app)[0]


async def test_jobs_opens_the_screen_and_help_lists_it():
    agent = ScriptedAgent()
    client = Client(runner=RecordingRunner(stdout="[]"), environ={})
    async with SyntropyApp(agent, client=client).run_test() as pilot:
        await send(pilot, "/help")
        assert "/jobs" in transcript(pilot.app)[0]
        await send(pilot, "/jobs")
        assert isinstance(pilot.app.screen, JobsScreen)
        assert agent.prompts == []


@pytest.mark.parametrize("value", ["7", "d", "0d", "0.0h", "-2d", "7w", "7D", "7 d", "7d now"])
async def test_a_morning_window_that_is_not_hours_or_days_shows_one_notice(value):
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, f"/morning {value}")
        assert transcript(pilot.app) == [
            f"`{value}` is not a window: give hours or days, such as 72h or 7d"
        ]
        assert len(pilot.app.screen_stack) == 1
        assert agent.prompts == []


async def test_help_says_that_morning_takes_a_window():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert "/morning 7d" in transcript(pilot.app)[0]


async def test_arrows_move_the_highlight_and_enter_runs_the_highlighted_command():
    ran = []
    commands.register("ping", "Ping.", lambda app: ran.append("ping"))
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        last = len(commands.COMMANDS) - 1
        await pilot.press("/", *["down"] * last, "enter")
        assert ran == ["ping"]
        quit_row = list(commands.COMMANDS).index("quit")
        await pilot.press("/", *["down"] * last, *["up"] * (last - quit_row), "enter")
        assert not pilot.app.is_running


async def test_enter_on_a_partial_command_opens_the_board_and_sends_nothing():
    agent = ScriptedAgent()
    async with SyntropyApp(agent, client=FakeClient("[]")).run_test() as pilot:
        await send(pilot, "/iss")
        assert isinstance(pilot.app.screen, BoardScreen)
        assert agent.prompts == []


async def test_enter_after_one_down_runs_the_second_suggestion():
    ran = []
    commands.COMMANDS.clear()
    commands.register("one", "One.", lambda app: ran.append("one"))
    commands.register("two", "Two.", lambda app: ran.append("two"))
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await pilot.press("/", "down", "enter")
        await pilot.pause()
        assert ran == ["two"]
        assert agent.prompts == []


async def test_a_partial_line_with_no_match_is_sent_to_the_agent_unchanged():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/zzz")
        assert agent.prompts == ["/zzz"]


async def test_tab_completes_the_highlighted_command():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press("/", "q", "tab")
        assert pilot.app.query_one("PromptBox").text == "/quit"


async def test_the_list_hides_when_the_line_no_longer_starts_with_a_slash():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press("/")
        assert suggested(pilot.app)
        await pilot.press("backspace")
        assert suggested(pilot.app) == []
        await pilot.press("h", "i")
        assert suggested(pilot.app) == []


async def test_suggestion_summaries_start_in_one_column():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press("/")
        suggestions = pilot.app.query_one("#suggestions")
        shown = range(len(commands.COMMANDS))
        rows = [str(suggestions.get_option_at_index(i).prompt) for i in shown]
        summaries = [command.summary for command in commands.COMMANDS.values()]
        columns = {row.index(summary) for row, summary in zip(rows, summaries, strict=True)}
        assert len(columns) == 1


async def test_a_notice_with_brackets_is_shown_literally():
    commands.register("odd", "Close [/x] it.", lambda app: None)
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        assert pilot.app.is_running
        assert "/odd" in transcript(pilot.app)[0]
        assert "Close [/x] it." in transcript(pilot.app)[0]
