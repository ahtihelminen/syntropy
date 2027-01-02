import asyncio
import os
import re
import subprocess
import time
from pathlib import Path

import pytest
from test_agent import EndsWith, write_transcript
from textual import events
from textual.screen import Screen
from textual.widgets import Markdown, Static

import syntropy
from syntropy.agent import Approval, ClaudeAgent, Failed, Say, SayEnd, SayPart, UseTool
from syntropy.app import MAX_FILES, SyntropyApp
from syntropy.header import Header
from syntropy.lines import WORKING_FRAMES, chat_line, working_text


class ScriptedAgent:
    """Answers every prompt with the same events and remembers what it was asked."""

    commands = {}

    def __init__(self, *events, gate=None, continues_conversation=False):
        self.events = events
        self.continues_conversation = continues_conversation
        self.gate = gate
        self.prompts = []
        self.mode = "manual"
        self.answers = []
        self.interrupts = 0

    def history(self):
        return []

    async def ask(self, prompt):
        self.prompts.append(prompt)
        for event in self.events:
            yield event
            if isinstance(event, Approval):
                self.answers.append(await event.answer)
            if self.gate:
                await self.gate.wait()
            if self.interrupts:
                return

    async def interrupt(self):
        self.interrupts += 1

    async def set_mode(self, mode):
        self.mode = mode

    async def forget(self):
        pass

    async def disconnect(self):
        pass


class FailsOnce(ScriptedAgent):
    async def ask(self, prompt):
        if not self.prompts:
            self.prompts.append(prompt)
            raise RuntimeError("boom")
        async for event in super().ask(prompt):
            yield event


def transcript(app):
    return [
        line.source if isinstance(line, Markdown) else str(line.render())
        for line in app.query(".line")
    ]


async def settle(pilot):
    """One pause lays out the new lines, the next lets the chat scroll to them."""
    await pilot.pause()
    await pilot.pause()


async def test_a_continuing_agent_gets_a_notice_at_start():
    app = SyntropyApp(ScriptedAgent(continues_conversation=True))
    async with app.run_test() as pilot:
        await pilot.pause()
        [notice] = transcript(app)
        assert "continuing the last conversation" in notice
        assert "--new" in notice


EARLIER = "0f1e2d3c-4b5a-4978-8a6b-5c4d3e2f1a0b"
COMMAND = (
    "<command-message>conveyor:carry</command-message>\n"
    "<command-name>/conveyor:carry</command-name>\n"
    "<command-args>CON-1</command-args>"
)


def earlier_conversation():
    """One that used a tool, ran a command and was stopped, as Claude Code writes it down."""
    tool = {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "ls"}}
    result = {"type": "tool_result", "tool_use_id": "1", "content": "a.py"}
    write_transcript(
        Path.cwd(),
        EARLIER,
        ("user", "list the files"),
        ("assistant", [{"type": "text", "text": "Looking."}]),
        ("assistant", [tool]),
        ("user", [result]),
        ("assistant", [{"type": "text", "text": "Only `a.py`."}]),
        ("user", [{"type": "text", "text": "[Request interrupted by user]"}]),
        ("user", COMMAND),
        ("user", "<local-command-stdout>done</local-command-stdout>"),
        ("assistant", [{"type": "text", "text": "Carried."}]),
    )


@pytest.mark.parametrize("focus_mode", [True, False])
async def test_a_carried_on_conversation_shows_its_earlier_lines_like_live_ones(focus_mode):
    earlier_conversation()
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await settle(pilot)
        lines = transcript(app)
        tools = ["· Bash ls"] * (not focus_mode)
        assert lines[:-1] == [
            "> list the files",
            "Looking.",
            *tools,
            "Only `a.py`.",
            "> /conveyor:carry CON-1",
            "Carried.",
        ]
        assert "continuing the last conversation" in lines[-1]
        assert [reply.source for reply in app.query(".line.agent")] == [
            "Looking.",
            "Only `a.py`.",
            "Carried.",
        ]
        assert len(app.query(".line.user")) == 2
        assert all(isinstance(reply, Markdown) for reply in app.query(".line.agent"))


def answered_result(pairs):
    """A question's result as Claude Code words it."""
    return (
        f"Your questions have been answered: {pairs}. "
        "You can now continue with these answers in mind."
    )


def asked_conversation(questions, **result):
    """One in which the agent asked the questions. Without `result`, they have none."""
    tool_input = {"questions": [{"question": question} for question in questions]}
    call = {"type": "tool_use", "id": "q", "name": "AskUserQuestion", "input": tool_input}
    outcome = [("user", [{"type": "tool_result", "tool_use_id": "q", **result}])]
    write_transcript(
        Path.cwd(),
        EARLIER,
        ("user", "serve it"),
        ("assistant", [{"type": "text", "text": "One thing first."}]),
        ("assistant", [call]),
        *(outcome if result else []),
        ("assistant", [{"type": "text", "text": "Serving."}]),
    )


async def carried_on_lines(focus_mode):
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await settle(pilot)
        return transcript(app)[:-1]  # the last is the notice that it is continuing


@pytest.mark.parametrize("focus_mode", [True, False])
async def test_an_answered_question_of_a_carried_on_conversation_shows_the_choice(focus_mode):
    asked_conversation(["Which port?"], content=answered_result('"Which port?"="5432"'))
    assert await carried_on_lines(focus_mode) == [
        "> serve it",
        "One thing first.",
        "✓ allowed AskUserQuestion Which port? → 5432",
        "Serving.",
    ]


async def test_two_answered_questions_of_one_call_show_on_one_line():
    pairs = '"Which port?"="5432", "Which host?"="db, the "main" one"'
    asked_conversation(["Which port?", "Which host?"], content=answered_result(pairs))
    assert (await carried_on_lines(focus_mode=True))[2] == (
        '✓ allowed AskUserQuestion Which port? → 5432 · Which host? → db, the "main" one'
    )


@pytest.mark.parametrize(
    "result",
    [
        pytest.param({}, id="no result"),
        pytest.param(
            {"content": answered_result('"Which port?"="5432"'), "is_error": True}, id="denied"
        ),
        pytest.param({"content": "The user did not answer the questions."}, id="no answer"),
        pytest.param({"content": [{"type": "text", "text": "5432"}]}, id="not text"),
        pytest.param({"is_error": False}, id="no content"),
    ],
)
async def test_a_question_without_a_readable_answer_shows_none(result):
    asked_conversation(["Which port?"], **result)
    assert await carried_on_lines(focus_mode=True) == ["> serve it", "One thing first.", "Serving."]


async def test_up_recalls_the_prompts_of_the_carried_on_conversation():
    earlier_conversation()
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await settle(pilot)
        box = app.query_one("PromptBox")
        await pilot.press("up")
        assert box.text == "/conveyor:carry CON-1"
        await pilot.press("up")
        assert box.text == "list the files"
        await pilot.press("up")
        assert box.text == "list the files"


async def test_a_fresh_agent_gets_no_notice():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.pause()
        assert transcript(app) == []


async def test_a_prompt_is_sent_to_the_agent_and_the_answer_is_shown():
    agent = ScriptedAgent(Say("hello"), UseTool("Read", "src/a.py"))
    app = SyntropyApp(agent)
    app.focus_mode = False
    async with app.run_test() as pilot:
        await pilot.press(*"hi there", "enter")
        await pilot.pause()
        assert agent.prompts == ["hi there"]
        assert transcript(app) == ["> hi there", "hello", "· Read src/a.py"]


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n"])
async def test_a_pasted_three_line_text_reaches_the_agent_with_all_three_lines(newline):
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        app.post_message(events.Paste(newline.join(["one", "two", "three"])))
        await pilot.pause()
        assert app.query_one("PromptBox").content_region.height == 3
        await pilot.press("enter")
        await pilot.pause()
        assert agent.prompts == ["one\ntwo\nthree"]
        assert app.query_one("PromptBox").content_region.height == 1


async def test_ctrl_j_breaks_the_line_at_the_cursor_and_sends_nothing():
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"onetwo", "left", "left", "left", "ctrl+j")
        await pilot.pause()
        box = app.query_one("PromptBox")
        assert box.text == "one\ntwo"
        assert box.cursor_location == (1, 0)
        assert agent.prompts == []
        assert transcript(app) == []


async def test_enter_sends_all_the_lines_typed_with_ctrl_j_as_one_prompt():
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"one", "ctrl+j", *"two", "ctrl+j", *"six", "enter")
        await pilot.pause()
        assert agent.prompts == ["one\ntwo\nsix"]


@pytest.mark.parametrize("keys", [(), ("space", "space")])
async def test_enter_on_an_empty_or_blank_box_sends_nothing(keys):
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*keys, "enter")
        await pilot.pause()
        assert agent.prompts == []
        assert transcript(app) == []


async def test_enter_on_a_pasted_text_of_blank_lines_sends_nothing():
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        app.post_message(events.Paste(" \n\n\t"))
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert agent.prompts == []
        assert transcript(app) == []


async def test_an_agent_error_shows_one_line_and_the_chat_goes_on():
    agent = FailsOnce(Say("back"))
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"one", "enter")
        await pilot.pause()
        errors = [str(line.render()) for line in app.query(".line.error")]
        assert len(errors) == 1
        assert "boom" in errors[0]
        assert not app.query_one("#working").display
        await pilot.press(*"two", "enter")
        await pilot.pause()
        assert agent.prompts == ["one", "two"]
        assert transcript(app)[-1] == "back"


@pytest.mark.parametrize("focus_mode", [True, False])
async def test_a_turn_that_ends_in_an_error_shows_an_error_line_and_marks_its_tab(focus_mode):
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent())
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        session = await app.add_session(ScriptedAgent(Failed("max_turns"), gate=gate), "CON-1")
        session.prompts.put_nowait("go")
        await pilot.pause()
        gate.set()
        await pilot.pause()
        assert transcript(session.log) == ["> go", "! the turn ended in an error: max_turns"]
        assert session.log.query_one(".line.error")
        assert "●" in str(app.query(".tab")[1].render())


@pytest.mark.parametrize("focus_mode", [True, False])
async def test_a_successful_result_adds_no_line(focus_mode):
    agent = ClaudeAgent("/project", new_conversation=True)
    agent.client = EndsWith("success", False, result="done")
    app = SyntropyApp(agent)
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await send(pilot, "go")
        assert not app.operator.busy
        assert transcript(app) == ["> go"]


class RunsUntilInterrupted(EndsWith):
    """Its turn goes on until it is stopped, and then ends in an error result."""

    async def receive_response(self):
        await self.finish.wait()
        yield self.result

    async def interrupt(self):
        self.finish.set()


@pytest.mark.parametrize("focus_mode", [True, False])
async def test_a_turn_the_person_stopped_adds_no_error_line(focus_mode):
    agent = ClaudeAgent("/project", new_conversation=True)
    agent.client = RunsUntilInterrupted(
        "error_during_execution", True, terminal_reason="aborted_streaming"
    )
    app = SyntropyApp(agent)
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await send(pilot, "go")
        await pilot.press("escape")
        await pilot.pause()
        assert not app.operator.busy
        assert transcript(app) == ["> go", "stopped"]


async def test_the_first_event_is_shown_before_the_reply_ends():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("first"), Say("second"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert transcript(app) == ["> hi", "first"]
        await pilot.press(*"more")
        assert app.query_one("PromptBox").text == "more"
        gate.set()
        await pilot.pause()
        assert transcript(app) == ["> hi", "first", "second"]


async def test_text_deltas_grow_one_markdown_line_before_the_block_is_complete():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(SayPart("**Hel"), SayPart("lo**"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert transcript(app) == ["> hi", "**Hel"]
        gate.set()
        await pilot.pause()
        assert transcript(app) == ["> hi", "**Hello**"]
        assert app.query_one(".agent", Markdown).source == "**Hello**"


async def test_the_log_follows_a_reply_that_grows_past_the_screen():
    parts = [SayPart(f"paragraph {number}\n\n") for number in range(40)]
    app = SyntropyApp(ScriptedAgent(*parts))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        log = app.operator.log
        assert log.max_scroll_y > 0
        assert log.scroll_y == log.max_scroll_y


LONG_REPLY = "\n\n".join(f"paragraph {number}" for number in range(60))


async def test_pageup_and_pagedown_scroll_the_active_chat_while_the_prompt_keeps_focus():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session = await app.add_session(ScriptedAgent(Say(LONG_REPLY)), "ABC-1")
        app.switch_to(1)
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        bottom = session.log.max_scroll_y
        page = session.log.scrollable_content_region.height
        await pilot.press("pageup")
        await settle(pilot)
        assert session.log.scroll_y == bottom - page
        assert app.focused is app.query_one("PromptBox")
        await pilot.press("pagedown")
        await settle(pilot)
        assert session.log.scroll_y == bottom


@pytest.mark.parametrize("event", [Say, SayPart])
async def test_a_reply_that_arrives_while_the_chat_is_scrolled_up_leaves_the_view(event):
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(event(LONG_REPLY), event("\n\nlate"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        await pilot.press("pageup")
        await settle(pilot)
        log = app.operator.log
        place = log.scroll_y
        gate.set()
        await settle(pilot)
        assert "late" in transcript(app)[-1]
        assert log.scroll_y == place


@pytest.mark.parametrize("key", ["pageup", "pagedown"])
async def test_a_page_key_that_moves_nothing_keeps_the_chat_following(key):
    app = SyntropyApp(ScriptedAgent(Say(LONG_REPLY)))
    async with app.run_test() as pilot:
        log = app.operator.log
        await pilot.press(key)
        await settle(pilot)
        assert log.query_one(Header).region.y == log.content_region.y
        if key == "pagedown":
            await pilot.press(*"hi", "enter")
            await settle(pilot)
            await pilot.press(key)
        else:
            app.operator.prompts.put_nowait("hi")
        await settle(pilot)
        app.show(chat_line("notice", "more"))
        await settle(pilot)
        assert log.max_scroll_y > 0
        assert log.scroll_y == log.max_scroll_y


async def test_new_lines_follow_again_once_the_reader_pages_back_to_the_bottom():
    app = SyntropyApp(ScriptedAgent(Say(LONG_REPLY)))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        await pilot.press("pageup", "pagedown")
        app.show(chat_line("notice", "more"))
        await settle(pilot)
        log = app.operator.log
        assert log.scroll_y == log.max_scroll_y


@pytest.mark.parametrize("prompt", ["again", "/help"])
async def test_sending_a_prompt_returns_to_the_bottom(prompt):
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say(LONG_REPLY), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        await pilot.press("pageup")
        await pilot.press(*prompt, "enter")  # the agent is busy, so "again" only queues
        await settle(pilot)
        log = app.operator.log
        assert log.scroll_y == log.max_scroll_y
        app.show(chat_line("notice", "more"))
        await settle(pilot)
        assert log.scroll_y == log.max_scroll_y


async def test_a_reply_in_another_tab_leaves_its_scrolled_up_view():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        agent = ScriptedAgent(Say(LONG_REPLY), Say("late"), gate=gate)
        session = await app.add_session(agent, "ABC-1")
        app.switch_to(1)
        await pilot.press(*"hi", "enter")
        await settle(pilot)
        await pilot.press("pageup")
        await settle(pilot)
        place = session.log.scroll_y
        app.switch_to(0)
        await settle(pilot)
        gate.set()
        await settle(pilot)
        app.switch_to(1)
        await settle(pilot)
        assert "late" in transcript(app)[-1]
        assert session.log.scroll_y == place


async def test_a_tool_step_after_some_text_starts_a_new_line_for_the_text_that_follows():
    events = (SayPart("bef"), SayPart("ore"), UseTool("Read", "a.py"), SayPart("after"))
    app = SyntropyApp(ScriptedAgent(*events))
    async with app.run_test() as pilot:
        assert app.focus_mode
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert transcript(app) == ["> hi", "before", "after"]


async def test_an_approval_card_after_some_text_starts_a_new_line_for_the_text_that_follows():
    approval = Approval("Edit", "a.py", {"file_path": "a.py", "new_string": "x"})
    app = SyntropyApp(ScriptedAgent(SayPart("before"), approval, SayPart("after")))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert transcript(app) == ["> hi", "before", "after"]


async def test_the_text_after_a_finished_block_starts_a_new_line():
    events = (SayPart("one"), SayEnd(), SayPart("two"), SayEnd())
    app = SyntropyApp(ScriptedAgent(*events))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert transcript(app) == ["> hi", "one", "two"]


async def test_clearing_the_log_during_a_reply_shows_the_rest_on_a_new_line():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(SayPart("before"), SayPart("after"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        await pilot.press(*"/clear", "enter")
        await pilot.pause()
        gate.set()
        await pilot.pause()
        assert transcript(app) == ["after"]


async def test_the_working_indicator_shows_only_while_the_agent_answers():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("first"), gate=gate))
    async with app.run_test() as pilot:
        assert not app.query_one("#working").display
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one("#working").display
        gate.set()
        await pilot.pause()
        assert not app.query_one("#working").display


def test_the_working_frame_changes_every_tick_and_wraps_after_the_last_frame():
    frames = [working_text(tick, 0) for tick in range(len(WORKING_FRAMES))]
    assert len(set(frames)) == len(WORKING_FRAMES)
    assert working_text(len(WORKING_FRAMES), 0) == frames[0]


def test_the_working_text_shows_the_elapsed_seconds():
    assert working_text(0, 12).endswith(" 12s")
    assert "working" in working_text(0, 12)


async def test_the_spinner_ticks_while_the_agent_answers_and_hides_when_it_ends():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("first"), gate=gate))
    async with app.run_test() as pilot:
        working = app.query_one("#working", Static)
        assert not working.display
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert working.display
        before = str(working.render())
        app.tick_working()
        assert str(working.render()) != before
        gate.set()
        await pilot.pause()
        assert not working.display


async def test_a_tick_without_a_working_line_does_nothing():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        # As at shutdown: the chat screen loses its widgets while the timer can still fire.
        await app.query_one("#working").remove()
        await app.push_screen(Screen())
        app.tick_working()


async def test_the_spinner_is_hidden_after_escape_during_a_waiting_turn():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("first"), Say("second"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one("#working").display
        await pilot.press("escape")
        gate.set()
        await pilot.pause()
        assert not app.query_one("#working").display


async def test_a_prompt_sent_while_busy_is_queued_and_reaches_the_agent_once_in_order():
    gate = asyncio.Event()
    agent = ScriptedAgent(Say("ok"), gate=gate)
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"one", "enter")
        await pilot.pause()
        await pilot.press(*"two", "enter")
        await pilot.pause()
        assert agent.prompts == ["one"]
        gate.set()
        await pilot.pause()
        assert agent.prompts == ["one", "two"]
        assert transcript(app) == ["> one", "ok", "> two", "ok"]


async def test_the_input_is_cleared_after_sending():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one("PromptBox").text == ""


async def test_shift_tab_toggles_between_manual_and_auto():
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press("shift+tab")
        await pilot.pause()
        assert agent.mode == "auto"
        await pilot.press("shift+tab")
        await pilot.pause()
        assert agent.mode == "manual"


async def test_the_status_bar_shows_the_mode_and_follows_shift_tab():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        badge = app.query_one("#mode", Static)
        assert str(badge.render()) == "manual"
        assert badge.has_class("mode-manual") and not badge.has_class("mode-auto")
        await pilot.press("shift+tab")
        await pilot.pause()
        assert str(badge.render()) == "auto"
        assert badge.has_class("mode-auto") and not badge.has_class("mode-manual")
        await pilot.press("shift+tab")
        await pilot.pause()
        assert str(badge.render()) == "manual"


async def test_the_hint_says_what_the_mode_means_and_follows_shift_tab():
    app = SyntropyApp(ScriptedAgent())
    keys = "shift+tab to switch · ctrl+c to stop, twice to quit"
    async with app.run_test() as pilot:
        hint = app.query_one("#mode-hint", Static)
        assert str(hint.render()) == f"you approve each change · {keys}"
        await pilot.press("shift+tab")
        await pilot.pause()
        assert str(hint.render()) == f"the agent goes on by itself · {keys}"
        await pilot.press("shift+tab")
        await pilot.pause()
        assert str(hint.render()) == f"you approve each change · {keys}"


async def test_each_kind_of_line_gets_its_own_class():
    app = SyntropyApp(ScriptedAgent(Say("hello"), UseTool("Read", "src/a.py")))
    app.focus_mode = False
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert [len(app.query(f".line.{kind}")) for kind in ("user", "agent", "tool")] == [1, 1, 1]


async def test_agent_text_is_rendered_as_markdown():
    text = "Plan:\n\n- read\n- write\n\n```python\nprint('hi')\n```"
    app = SyntropyApp(ScriptedAgent(Say(text)))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one(".agent", Markdown).source == text


STYLE_LITERALS = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\("
    r"|styles\.[\w.]+\s*=|\bstyles\.(?:border|padding|margin)"
    r"|\.(?:border|padding|margin)\w*\s*="
    r"|\b(?:red|green|blue|yellow|white|black|grey|gray|cyan|magenta)\b",
)


def test_python_holds_no_style_literals():
    for source in Path(syntropy.__file__).parent.glob("*.py"):
        assert not STYLE_LITERALS.findall(source.read_text()), source.name


def test_the_style_literal_check_catches_each_kind():
    for sample in (
        '"#1a2b3c"',
        "rgb(1, 2, 3)",
        "hsl(1, 2%, 3%)",
        'x.styles.border = "solid"',
        "x.styles.padding = 1",
        'x.styles.color = "red"',
    ):
        assert STYLE_LITERALS.search(sample), sample


async def test_the_window_is_titled_syntropy():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        assert pilot.app.title == "syntropy"


async def test_escape_while_busy_interrupts_the_agent_and_shows_a_stopped_line():
    agent = ScriptedAgent(Say("first"), Say("second"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        await pilot.press("escape")
        agent.gate.set()
        await pilot.pause()
        assert agent.interrupts == 1
        assert transcript(app) == ["> go", "first", "stopped"]
        assert not app.query_one("#working").display


async def test_escape_when_idle_does_nothing():
    agent = ScriptedAgent(Say("hi"))
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press("escape")
        await pilot.pause()
        assert agent.interrupts == 0
        assert transcript(app) == []


async def test_ctrl_c_while_busy_interrupts_the_agent_and_the_app_keeps_running():
    agent = ScriptedAgent(Say("first"), Say("second"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        await pilot.press("ctrl+c")
        agent.gate.set()
        await pilot.pause()
        assert agent.interrupts == 1
        assert transcript(app) == ["> go", "first", "stopped"]
        assert app.is_running
        assert not app._notifications


async def test_ctrl_c_once_when_idle_shows_the_hint_and_twice_quits():
    app = SyntropyApp(ScriptedAgent())
    app.clock = lambda: 100.0
    async with app.run_test() as pilot:
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert transcript(app) == ["press ctrl+c again to quit"]
        assert app.is_running
        assert not app._notifications
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert not app.is_running


async def test_a_ctrl_c_after_the_window_shows_the_hint_again_and_does_not_quit():
    now = [100.0]
    app = SyntropyApp(ScriptedAgent())
    app.clock = lambda: now[0]
    async with app.run_test() as pilot:
        await pilot.press("ctrl+c")
        now[0] += 2.5
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.is_running
        assert transcript(app) == ["press ctrl+c again to quit"] * 2


async def test_ctrl_c_that_stopped_a_turn_counts_towards_quitting():
    agent = ScriptedAgent(Say("first"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    app.clock = lambda: 100.0
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        await pilot.press("ctrl+c")
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert agent.interrupts == 1
        assert not app.is_running


async def drag_across(pilot, line):
    """Select the text of a chat line with the mouse, as a person does."""
    await pilot.mouse_down(line)
    await pilot.hover(line, offset=(line.size.width - 1, 0))
    await pilot.mouse_up(line, offset=(line.size.width - 1, 0))
    await pilot.pause()


async def test_ctrl_c_with_text_selected_in_the_chat_copies_it_and_stops_nothing():
    agent = ScriptedAgent(Say("make check"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    app.clock = lambda: 100.0
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await settle(pilot)
        await drag_across(pilot, app.query_one(".line.user"))
        await pilot.press("ctrl+c", "ctrl+c")
        await pilot.pause()
        assert copied == ["> go", "> go"]
        assert agent.interrupts == 0
        assert app.is_running
        assert transcript(app) == ["> go", "make check"]
        agent.gate.set()


@pytest.mark.parametrize("leave", [(*"/clear", "enter"), ("alt+2",)], ids=["cleared", "tab"])
async def test_ctrl_c_after_the_selected_text_left_the_screen_behaves_as_with_none(leave):
    app = SyntropyApp(ScriptedAgent())
    app.clock = lambda: 100.0
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-1")
        await send(pilot, "go")
        await drag_across(pilot, app.query_one(".line.user"))
        app.query_one("PromptBox").focus()  # the drag took the focus, and a click would deselect
        await pilot.press(*leave)
        await pilot.pause()
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert copied == []
        assert transcript(app.active.log) == ["press ctrl+c again to quit"]


async def test_ctrl_c_after_the_streaming_reply_rebuilt_the_selected_item_stops_the_turn():
    more, end = asyncio.Event(), asyncio.Event()

    class ListAgent(ScriptedAgent):
        async def ask(self, prompt):
            yield SayPart("- one\n- two")
            await more.wait()
            yield SayPart("\n- three")
            await end.wait()

    agent = ListAgent()
    app = SyntropyApp(agent)
    app.clock = lambda: 100.0
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await settle(pilot)
        await drag_across(pilot, list(app.query(".agent MarkdownParagraph"))[-1])
        assert app.screen.get_selected_text() == "two"
        more.set()
        await settle(pilot)
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert copied == []
        assert agent.interrupts == 1
        end.set()


async def test_ctrl_q_does_nothing_and_shows_no_notification():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.press("ctrl+q")
        await pilot.pause()
        assert app.is_running
        assert not app._notifications
        assert transcript(app) == []


async def test_the_status_bar_and_help_mention_ctrl_c_not_ctrl_q():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        hint = str(app.query_one("#mode-hint").render())
        assert "ctrl+c" in hint
        assert "ctrl+q" not in hint
        await pilot.press(*"/help", "enter")
        await pilot.pause()
        (help_text,) = transcript(app)
        assert "ctrl+c" in help_text
        assert "ctrl+q" not in help_text


async def test_a_prompt_with_brackets_is_shown_literally_and_does_not_crash():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.press(*"[/x] and [bold]y", "enter")
        await pilot.pause()
        assert app.is_running
        assert transcript(app) == ["> [/x] and [bold]y"]


async def test_a_tool_line_with_brackets_is_shown_literally():
    app = SyntropyApp(ScriptedAgent(UseTool("Bash", "echo [/x]")))
    app.focus_mode = False
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        assert app.is_running
        assert transcript(app) == ["> go", "· Bash echo [/x]"]


async def test_a_queued_prompt_is_shown_only_when_it_starts():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("answer"), gate=gate))
    async with app.run_test() as pilot:
        await pilot.press(*"one", "enter")
        await pilot.pause()
        await pilot.press(*"two", "enter")
        await pilot.pause()
        assert transcript(app) == ["> one", "answer"]
        gate.set()
        await pilot.pause()
        assert transcript(app) == ["> one", "answer", "> two", "answer"]


async def test_escape_drops_the_queued_prompts_and_says_how_many():
    agent = ScriptedAgent(Say("first"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        for prompt in ("one", "two", "three"):
            await pilot.press(*prompt, "enter")
            await pilot.pause()
        await pilot.press("escape")
        agent.gate.set()
        await pilot.pause()
        assert agent.prompts == ["one"]
        assert transcript(app) == ["> one", "first", "stopped, 2 queued prompts dropped"]


async def send(pilot, *prompts):
    for prompt in prompts:
        await pilot.press(*prompt, "enter")
        await pilot.pause()


def working_line(app):
    return str(app.query_one("#working").render())


def count_bells(app):
    """One entry for each ring of the bell, which a headless app does not sound."""
    rings = []
    app.bell = lambda: rings.append("ring")
    return rings


async def look_away(app, pilot):
    app.post_message(events.AppBlur())
    await pilot.pause()


EDIT = ("Edit", "a.py", {"file_path": "a.py", "new_string": "x"})
QUESTION = (
    "AskUserQuestion",
    "Which?",
    {"questions": [{"question": "Which?", "options": [{"label": "a"}, {"label": "b"}]}]},
)


@pytest.mark.parametrize("request_of", [EDIT, QUESTION], ids=["approval", "question"])
async def test_a_card_that_arrives_while_the_app_is_not_focused_rings_once(request_of):
    app = SyntropyApp(ScriptedAgent(Approval(*request_of)))
    rings = count_bells(app)
    async with app.run_test() as pilot:
        await look_away(app, pilot)
        app.operator.prompts.put_nowait("hi")
        await settle(pilot)
        assert app.query_one("ApprovalCard, QuestionCard")
        assert rings == ["ring"]


def run_for(session, seconds):
    """As if the running turn had started that long ago."""
    session.turn_started = time.monotonic() - seconds


@pytest.mark.parametrize(("seconds", "expected"), [(30, ["ring"]), (29, [])])
async def test_a_turn_that_ends_while_away_rings_once_if_it_ran_30_seconds_or_longer(
    seconds, expected
):
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("done"), gate=gate))
    rings = count_bells(app)
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        await look_away(app, pilot)
        run_for(app.operator, seconds)
        gate.set()
        await pilot.pause()
        assert not app.operator.busy
        assert rings == expected


@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
async def test_a_long_turn_the_person_stopped_does_not_ring_and_the_next_one_does(key):
    gate = asyncio.Event()
    agent = ScriptedAgent(Say("first"), gate=gate)
    app = SyntropyApp(agent)
    rings = count_bells(app)
    async with app.run_test() as pilot:
        await send(pilot, "one")
        run_for(app.operator, 60)
        await pilot.press(key)
        await look_away(app, pilot)
        gate.set()
        await pilot.pause()
        assert not app.operator.busy
        assert rings == []
        gate.clear()
        agent.interrupts = 0
        app.operator.prompts.put_nowait("two")
        await pilot.pause()
        run_for(app.operator, 60)
        gate.set()
        await pilot.pause()
        assert rings == ["ring"]


async def test_the_working_line_ends_with_the_number_of_prompts_queued():
    app = SyntropyApp(ScriptedAgent(Say("ok"), gate=asyncio.Event()))
    async with app.run_test() as pilot:
        await send(pilot, "one")
        assert "queued" not in working_line(app)
        await send(pilot, "two")
        assert working_line(app).endswith(" · 1 queued")
        await send(pilot, "three")
        assert working_line(app).endswith(" · 2 queued")


async def test_a_long_step_is_cut_short_so_that_the_working_line_still_ends_with_the_count():
    step = UseTool("Bash", "uv run pytest -q " * 10)
    app = SyntropyApp(ScriptedAgent(step, gate=asyncio.Event()))
    async with app.run_test(size=(80, 24)) as pilot:
        await send(pilot, "one", "two")
        working = app.query_one("#working")
        drawn = working.render_line(0).text.rstrip()
        assert "· Bash uv run" in drawn
        assert drawn.endswith("… · 1 queued")


async def test_the_queued_count_drops_as_each_prompt_starts_and_is_gone_when_none_wait():
    turns = asyncio.Semaphore(0)

    class OneTurnAtATime(ScriptedAgent):
        async def ask(self, prompt):
            await turns.acquire()
            yield Say("ok")

    app = SyntropyApp(OneTurnAtATime())
    async with app.run_test() as pilot:
        await send(pilot, "one", "two", "three")
        turns.release()
        await pilot.pause()
        assert working_line(app).endswith(" · 1 queued")
        turns.release()
        await pilot.pause()
        assert app.query_one("#working").display
        assert "queued" not in working_line(app)
        turns.release()


async def test_the_queued_count_is_gone_once_escape_drops_the_prompts():
    agent = ScriptedAgent(Say("first"), gate=asyncio.Event())
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await send(pilot, "one", "two")
        app.spinner.pause()  # only escape may redraw the line from here on
        await pilot.press("escape")
        await pilot.pause()
        assert app.query_one("#working").display
        assert "queued" not in working_line(app)
        agent.gate.set()


async def test_up_brings_back_the_previous_prompt_and_again_goes_further_back():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "one", "two")
        await pilot.press("up")
        assert box.text == "two"
        assert box.cursor_location == (0, 3)
        await pilot.press("up")
        assert box.text == "one"
        await pilot.press("up")
        assert box.text == "one"


async def test_down_goes_forward_and_past_the_newest_brings_back_what_was_being_typed():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "one", "two")
        await pilot.press(*"draft", "up", "up", "down")
        assert box.text == "two"
        assert box.cursor_location == (0, 3)
        await pilot.press("down")
        assert box.text == "draft"
        assert box.cursor_location == (0, 5)
        await pilot.press("down")
        assert box.text == "draft"
        await pilot.press("up")
        assert box.text == "two"


async def test_a_correction_to_a_recalled_prompt_is_kept_while_the_arrows_go_on():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "one", "two")
        await pilot.press("up", "s", "up", "down")
        assert box.text == "twos"


async def test_inside_a_multi_line_prompt_the_arrows_move_the_cursor():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "old")
        app.post_message(events.Paste("one\ntwo\nsix"))
        await pilot.pause()
        await pilot.press("up")
        assert box.cursor_location == (1, 3)
        await pilot.press("up", "down")
        assert box.cursor_location == (1, 3)
        assert box.text == "one\ntwo\nsix"
        await pilot.press("up", "up")
        assert box.text == "old"


async def test_the_rows_of_a_wrapped_prompt_count_as_lines():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test(size=(40, 20)) as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "old")
        long = "word " * 20
        app.post_message(events.Paste(long))
        await pilot.pause()
        await pilot.press("up")
        assert box.text == long
        assert box.cursor_location < (0, len(long))


async def test_a_recalled_multi_line_prompt_leaves_the_cursor_on_the_line_to_go_on_from():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "old")
        app.post_message(events.Paste("one\ntwo"))
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("up")
        assert box.text == "one\ntwo"
        assert box.cursor_location == (0, 3)
        await pilot.press("up")
        assert box.text == "old"
        await pilot.press("down")
        assert box.cursor_location == (1, 3)


async def test_selecting_with_shift_and_an_arrow_recalls_nothing():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "one")
        await pilot.press(*"two", "shift+up")
        assert box.text == "two"
        assert box.selected_text == "two"


async def test_while_suggestions_show_the_arrows_move_the_highlight_and_recall_nothing():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        suggestions = app.query_one("#suggestions")
        await send(pilot, "one")
        await pilot.press("/", "down", "down", "up")
        assert suggestions.highlighted == 1
        assert box.text == "/"


class HasCommands(ScriptedAgent):
    """Has its commands only once the first prompt has connected it, as the real agent does."""

    def __init__(self, **offered):
        super().__init__()
        self.offered = offered

    async def ask(self, prompt):
        self.commands = self.offered
        async for event in super().ask(prompt):
            yield event


def suggested(app):
    suggestions = app.query_one("#suggestions")
    options = range(suggestions.option_count * suggestions.display)
    return [suggestions.get_option_at_index(i).id for i in options]


async def test_once_connected_a_slash_lists_syntropys_commands_and_then_the_agents():
    agent = HasCommands(compact="Compact the chat.", cost="Show the cost.")
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press("/")
        own = suggested(app)
        assert "compact" not in own
        await pilot.press("backspace")
        await send(pilot, "hi")
        await pilot.press("/")
        assert suggested(app) == [*own, "compact", "cost"]
        await pilot.press("c")
        assert suggested(app) == ["clear", "close", "copy", "compact", "cost"]
        await pilot.press("o", "m")
        assert suggested(app) == ["compact"]
        row = app.query_one("#suggestions").get_option_at_index(0).prompt
        assert str(row).startswith("/compact ") and str(row).endswith("Compact the chat.")


async def test_a_command_both_have_is_listed_once_as_syntropys():
    app = SyntropyApp(HasCommands(clear="The agent's own clear.", compact="Compact the chat."))
    async with app.run_test() as pilot:
        await send(pilot, "hi")
        await pilot.press(*"/c")
        assert suggested(app) == ["clear", "close", "copy", "compact"]
        row = str(app.query_one("#suggestions").get_option_at_index(0).prompt)
        assert row.endswith("Clear the conversation on screen.")


async def test_tab_completes_an_agent_command_and_enter_passes_that_line_to_the_agent():
    offered = {"conveyor:carry-all": "Carry every item.", "conveyor:carry": "Carry an item."}
    agent = HasCommands(**offered)
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        box = app.query_one("PromptBox")
        await send(pilot, "hi")
        await pilot.press(*"/conv", "down", "tab")
        assert box.text == "/conveyor:carry"
        await send(pilot, "")
        assert agent.prompts == ["hi", "/conveyor:carry"]
        assert transcript(app)[-1] == "> /conveyor:carry"


async def test_a_long_list_scrolls_and_leaves_the_prompt_box_on_an_80_by_24_window():
    description = "Does one of many things, and says so at far more length than a row holds."
    app = SyntropyApp(HasCommands(**{f"skill-{n:02}": description for n in range(60)}))
    async with app.run_test(size=(80, 24)) as pilot:
        await send(pilot, "hi")
        await pilot.press("/")
        await settle(pilot)
        suggestions = app.query_one("#suggestions")
        box = app.query_one("PromptBox")
        assert suggestions.virtual_size.height == suggestions.option_count  # a row each
        assert app.screen.region.contains_region(box.region)
        assert box.region.height
        assert suggestions.region.bottom <= box.region.y
        await pilot.press(*["down"] * (suggestions.option_count - 1))
        await settle(pilot)
        assert suggestions.scroll_y == suggestions.max_scroll_y > 0
        assert app.screen.region.contains_region(box.region)


def write_files(folder, *paths):
    for path in paths:
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text("")


@pytest.fixture
def project(monkeypatch, tmp_path):
    """A git repository as the project folder, untouched by the person's own git settings."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    subprocess.run(["git", "init", "--quiet", tmp_path], check=True)
    write_files(tmp_path, "README.md", "src/app.py", "src/lines.py")
    subprocess.run(["git", "-C", tmp_path, "add", "src/app.py"], check=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def offered(app):
    suggestions = app.query_one("#suggestions")
    ids = [suggestions.get_option_at_index(n).id for n in range(suggestions.option_count)]
    return ids if suggestions.display else []


async def test_an_at_word_anywhere_in_the_prompt_lists_the_matching_project_files(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press(*"read @src/")
        assert offered(pilot.app) == ["src/app.py", "src/lines.py"]  # tracked and not yet added
        await pilot.press(*"li")
        assert offered(pilot.app) == ["src/lines.py"]
        await pilot.press("space")
        assert offered(pilot.app) == []
        await pilot.press("ctrl+j", "@", "z", "z")
        assert offered(pilot.app) == []  # nothing matches
        await pilot.press("backspace", "backspace", "M", "E")
        assert offered(pilot.app) == ["README.md"]


async def test_the_files_follow_the_cursor_and_only_a_word_that_starts_with_at(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press(*"@READ now")
        assert offered(pilot.app) == []
        await pilot.press("left", "left", "left", "left")
        assert offered(pilot.app) == ["README.md"]
        await pilot.press("left")  # inside the word
        assert offered(pilot.app) == []
        await pilot.press("end", *" me@app")
        assert offered(pilot.app) == []


async def test_tab_puts_the_highlighted_file_in_place_of_the_at_word(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        box = pilot.app.query_one("PromptBox")
        await pilot.press(*"see  now", *["left"] * 4, "@", "s", "r", "c")
        suggestions = pilot.app.query_one("#suggestions")
        await pilot.press("down")
        assert suggestions.highlighted == 1
        await pilot.press("up")
        assert suggestions.highlighted == 0
        await pilot.press("down", "tab")
        assert box.text == "see @src/lines.py now"
        assert box.cursor_location == (0, len("see @src/lines.py"))
        assert offered(pilot.app) == []  # the word now names the only match
        assert pilot.app.focused is box


async def test_an_at_word_finds_a_file_whatever_its_case_and_tab_puts_its_real_path(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press(*"@readme")
        assert offered(pilot.app) == ["README.md"]
        await pilot.press("tab")
        assert pilot.app.query_one("PromptBox").text == "@README.md"


async def test_the_best_match_is_listed_when_more_files_than_fit_contain_the_text(project):
    write_files(project, *[f"app/{n:02}.txt" for n in range(MAX_FILES)])
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press(*"@app")
        assert offered(pilot.app)[0] == "src/app.py"
        assert len(offered(pilot.app)) == MAX_FILES


async def test_file_names_that_start_with_the_text_come_first_then_those_that_contain_it(project):
    write_files(project, "docs/app-notes/index.md", "docs/my_app.md", "lib/App.md")
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press(*"@app")
        ranked = ["lib/App.md", "src/app.py", "docs/my_app.md", "docs/app-notes/index.md"]
        assert offered(pilot.app) == ranked


async def test_files_that_git_ignores_are_not_offered(project):
    write_files(project, "build/out.py", "secret.env", "src/new.py")
    (project / ".gitignore").write_text("build/\n*.env\n")
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await pilot.press("@")
        shown = [".gitignore", "README.md", "src/app.py", "src/lines.py", "src/new.py"]
        assert offered(pilot.app) == shown


async def test_a_folder_that_is_not_a_repository_offers_nothing_and_shows_no_error(
    monkeypatch, tmp_path
):
    write_files(tmp_path, "notes.md")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await pilot.press(*"@no")
        assert offered(pilot.app) == []
        assert transcript(pilot.app) == []
        await pilot.press("enter")
        await pilot.pause()
        assert agent.prompts == ["@no"]


@pytest.mark.parametrize(
    "prompt",
    ["read @READ", "@src", "/unknown\n@src"],
)
async def test_enter_with_files_listed_sends_the_prompt_as_typed(project, prompt):
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await pilot.press(*["ctrl+j" if key == "\n" else key for key in prompt])
        assert offered(pilot.app)
        await pilot.press("enter")
        await pilot.pause()
        assert agent.prompts == [prompt]
        assert offered(pilot.app) == []


async def test_the_arrows_go_on_past_a_recalled_prompt_that_ends_in_an_at_word(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        box = pilot.app.query_one("PromptBox")
        for prompt in ("first", "see @src"):
            await pilot.press(*prompt, "enter")
        await pilot.press("up")
        assert box.text == "see @src"
        assert offered(pilot.app) == []
        await pilot.press("up")
        assert box.text == "first"
        await pilot.press("down", "backspace")  # an edit asks for the files again
        assert offered(pilot.app) == ["src/app.py", "src/lines.py"]


async def test_slash_commands_are_still_listed_and_completed_in_a_project_with_files(project):
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        box = pilot.app.query_one("PromptBox")
        await pilot.press("/", "c")
        assert offered(pilot.app) == ["clear", "close", "copy"]
        await pilot.press("down", "tab")
        assert box.text == "/close"
