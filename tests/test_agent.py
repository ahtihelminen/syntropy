import asyncio
import json
import os
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultError,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolPermissionContext,
    ToolUseBlock,
    project_key_for_directory,
)
from textual.widgets import Markdown

from syntropy.agent import (
    Approval,
    ClaudeAgent,
    Failed,
    Prompt,
    Say,
    SayEnd,
    SayPart,
    UseTool,
    session_file,
)
from syntropy.app import SyntropyApp
from syntropy.approval import ApprovalCard


class StubClient:
    """Stands in for the SDK client: its reply to a prompt ends when `finish` is set."""

    def __init__(self):
        self.finish = asyncio.Event()
        self.connect_finish = asyncio.Event()
        self.connect_finish.set()
        self.interrupted = False
        self.disconnected = False
        self.queries = []

    async def connect(self):
        await self.connect_finish.wait()

    async def get_server_info(self):
        compact = {"name": "compact", "description": "Compact the chat.", "argumentHint": ""}
        carry = {"name": "conveyor:carry", "description": "Carry an item.\nThen\tstop."}
        return {"commands": [compact, carry]}

    async def query(self, prompt):
        self.queries.append(prompt)

    async def disconnect(self):
        self.disconnected = True

    async def interrupt(self):
        self.interrupted = True

    async def receive_response(self):
        yield AssistantMessage([ToolUseBlock("1", "Bash", {"command": "ls"})], "model")
        await self.finish.wait()


def stubbed_agent(mode):
    agent = ClaudeAgent("/project")
    agent.client = StubClient()
    agent.mode = mode
    return agent


async def first_approval(agent):
    async for event in agent.ask("go"):
        if isinstance(event, Approval):
            return event


async def test_a_manual_mode_tool_call_yields_an_approval_and_waits_for_the_answer():
    agent = stubbed_agent("manual")
    context = ToolPermissionContext()
    asking = asyncio.create_task(agent.can_use_tool("Bash", {"command": "rm -rf x"}, context))
    approval = await first_approval(agent)
    assert (approval.tool, approval.summary) == ("Bash", "rm -rf x")
    await asyncio.sleep(0)
    assert not asking.done()
    approval.allow()
    assert isinstance(await asking, PermissionResultAllow)


async def test_a_denied_approval_returns_the_reason_to_the_agent():
    agent = stubbed_agent("manual")
    context = ToolPermissionContext()
    asking = asyncio.create_task(agent.can_use_tool("Bash", {"command": "rm -rf x"}, context))
    (await first_approval(agent)).deny("too risky")
    result = await asking
    assert isinstance(result, PermissionResultDeny)
    assert result.message == "too risky"


async def test_auto_mode_never_asks_for_approval():
    agent = stubbed_agent("auto")
    result = await agent.can_use_tool("Bash", {"command": "ls"}, None)
    assert isinstance(result, PermissionResultAllow)
    assert agent.events.empty()


QUESTIONS = [
    {
        "question": "Which database?",
        "header": "Database",
        "options": [{"label": "SQLite", "description": "a file"}, {"label": "Postgres"}],
        "multiSelect": False,
    },
    {
        "question": "Which port?",
        "header": "Port",
        "options": [{"label": "5432"}, {"label": "6543"}],
        "multiSelect": False,
    },
]


@pytest.mark.parametrize("mode", ["manual", "auto"])
async def test_a_question_is_asked_in_both_modes_and_returns_the_answers(mode):
    agent = stubbed_agent(mode)
    context = ToolPermissionContext()
    tool_input = {"questions": QUESTIONS}
    asking = asyncio.create_task(agent.can_use_tool("AskUserQuestion", tool_input, context))
    approval = await asyncio.wait_for(first_approval(agent), 1)
    answers = {"Which database?": "Postgres", "Which port?": "5432"}
    approval.answers.update(answers)
    approval.allow()
    result = await asking
    assert result.updated_input == {"questions": QUESTIONS, "answers": answers}


class QuestioningClient(StubClient):
    """Its reply asks the questions through the permission callback, as the SDK does."""

    def __init__(self, agent):
        super().__init__()
        self.agent = agent
        self.results = []

    async def receive_response(self):
        tool_input = {"questions": QUESTIONS}
        context = ToolPermissionContext()
        self.results.append(await self.agent.can_use_tool("AskUserQuestion", tool_input, context))
        yield AssistantMessage([TextBlock("thanks")], "model")


def questioning_agent(mode):
    agent = stubbed_agent(mode)
    agent.client = QuestioningClient(agent)
    return agent


@pytest.mark.parametrize("mode", ["manual", "auto"])
async def test_the_answers_picked_on_the_card_reach_the_agent_after_the_last_question(mode):
    agent = questioning_agent(mode)
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        await pilot.press("2")
        await pilot.pause()
        assert agent.client.results == []
        await pilot.press("1")
        await pilot.pause()
    [result] = agent.client.results
    assert isinstance(result, PermissionResultAllow)
    assert result.updated_input == {
        "questions": QUESTIONS,
        "answers": {"Which database?": "Postgres", "Which port?": "5432"},
    }


class ToolUsingClient(StubClient):
    """Its reply uses one tool and stays open until `finish` is set."""

    def __init__(self, tool, tool_input):
        super().__init__()
        self.block = ToolUseBlock("1", tool, tool_input)

    async def receive_response(self):
        yield AssistantMessage([self.block], "model")
        await self.finish.wait()


@pytest.mark.parametrize("focus_mode", [False, True])
async def test_the_tool_line_and_the_working_step_of_a_question_name_the_question(focus_mode):
    agent = stubbed_agent("manual")
    question = {"question": "Which port?", "options": [{"label": "5432"}]}
    agent.client = ToolUsingClient("AskUserQuestion", {"questions": [question]})
    app = SyntropyApp(agent)
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        shown = app.query_one("#working") if focus_mode else app.query_one(".line.tool")
        text = str(shown.render())
        assert "AskUserQuestion Which port?" in text
        assert "[{'question'" not in text
        agent.client.finish.set()


@pytest.mark.parametrize("tool_input", [{}, {"questions": "Which port?"}])
async def test_a_badly_formed_question_call_does_not_fail_the_reply(tool_input):
    agent = stubbed_agent("manual")
    agent.client = ToolUsingClient("AskUserQuestion", tool_input)
    agent.client.finish.set()
    [event] = await anext_all(agent)
    assert event.name == "AskUserQuestion"


async def anext_all(agent):
    return [event async for event in agent.ask("go")]


async def test_an_ask_closed_early_does_not_end_the_next_ask():
    agent = stubbed_agent("auto")
    first = agent.ask("one")
    await anext(first)
    await first.aclose()
    await asyncio.sleep(0)
    agent.client.finish.set()
    assert len(await anext_all(agent)) == 1


async def test_the_real_agent_interrupts_its_client():
    agent = stubbed_agent("auto")
    await agent.interrupt()
    assert not agent.client.interrupted
    await anext(agent.ask("go"))
    await agent.interrupt()
    assert agent.client.interrupted


def test_the_agent_continues_the_last_conversation_by_default():
    assert ClaudeAgent("/project").client.options.continue_conversation


def test_a_new_conversation_does_not_continue_the_last_one():
    agent = ClaudeAgent("/project", new_conversation=True)
    assert not agent.client.options.continue_conversation


def test_the_agent_says_whether_it_continues_the_last_conversation():
    assert ClaudeAgent("/project").continues_conversation
    assert not ClaudeAgent("/project", new_conversation=True).continues_conversation


async def test_an_interrupt_during_connect_stops_the_turn_before_the_question_is_sent():
    agent = stubbed_agent("auto")
    agent.client.connect_finish.clear()
    asking = asyncio.create_task(anext_all(agent))
    await asyncio.sleep(0)
    await agent.interrupt()
    agent.client.connect_finish.set()
    assert await asking == []
    assert agent.client.queries == []


async def test_leaving_the_app_disconnects_the_client():
    agent = stubbed_agent("auto")
    await anext(agent.ask("go"))
    async with SyntropyApp(agent).run_test() as pilot:
        await pilot.press("ctrl+c", "ctrl+c")
    assert agent.client.disconnected


class RepliesWithASessionId(StubClient):
    async def receive_response(self):
        yield ResultMessage("success", 1, 1, False, 1, "session-1")


class EndsWith(StubClient):
    """Its reply is only the result that ends the turn."""

    def __init__(self, subtype, is_error, **fields):
        super().__init__()
        self.result = ResultMessage(subtype, 1, 1, is_error, 1, "session-1", **fields)

    async def receive_response(self):
        yield self.result


@pytest.mark.parametrize(
    ("subtype", "fields", "reason"),
    [
        ("error_max_turns", {"errors": ["Reached 3 turns", "Gave up"]}, "Reached 3 turns; Gave up"),
        ("success", {"result": "API Error: 529 Overloaded"}, "API Error: 529 Overloaded"),
        ("error_max_turns", {"terminal_reason": "max_turns"}, "max_turns"),
        ("error_during_execution", {"errors": []}, "error_during_execution"),
    ],
)
async def test_an_error_result_yields_an_event_that_says_what_ended_the_turn(
    subtype, fields, reason
):
    agent = stubbed_agent("manual")
    agent.client = EndsWith(subtype, True, **fields)
    assert await anext_all(agent) == [Failed(reason)]


async def test_the_operators_session_id_is_written_after_a_reply_and_a_later_agent_resumes_it(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    agent.client = RepliesWithASessionId()
    await anext_all(agent)
    [remembered] = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert remembered.read_text() == "session-1"
    later = ClaudeAgent("/project", operator=True).client.options
    assert later.resume == "session-1"
    assert not later.continue_conversation
    assert ClaudeAgent("/elsewhere", operator=True).client.options.resume is None


async def test_an_issue_tabs_reply_leaves_the_session_file_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    remembered = session_file("/project")
    remembered.parent.mkdir(parents=True)
    remembered.write_text("the-operators")
    tab = ClaudeAgent("/project", new_conversation=True)
    tab.client = RepliesWithASessionId()
    await anext_all(tab)
    assert remembered.read_text() == "the-operators"


async def test_an_issue_tabs_session_id_is_written_under_its_folder_and_key(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    operators = session_file("/project")
    operators.parent.mkdir(parents=True)
    operators.write_text("the-operators")
    tab = ClaudeAgent("/project", item="CON-1")
    tab.client = RepliesWithASessionId()
    await anext_all(tab)
    assert session_file("/project", "CON-1").read_text() == "session-1"
    assert not session_file("/project", "CON-2").exists()
    assert not session_file("/elsewhere", "CON-1").exists()
    assert operators.read_text() == "the-operators"


def stream_event(event):
    return StreamEvent("uuid", "session-1", event)


def text_delta(text):
    delta = {"type": "text_delta", "text": text}
    return stream_event({"type": "content_block_delta", "delta": delta})


class StreamsThenCompletes(StubClient):
    async def receive_response(self):
        yield stream_event({"type": "message_start", "message": {}})
        yield text_delta("Hel")
        yield text_delta("lo")
        yield AssistantMessage([TextBlock("Hello")], "model")
        yield stream_event({"type": "message_delta", "delta": {"stop_reason": "end_turn"}})
        yield AssistantMessage([TextBlock("never streamed")], "model")


async def test_the_complete_block_that_follows_the_deltas_is_not_shown_a_second_time():
    agent = stubbed_agent("auto")
    agent.client = StreamsThenCompletes()
    assert await anext_all(agent) == [
        SayPart("Hel"),
        SayPart("lo"),
        SayEnd(),
        Say("never streamed"),
    ]


def replying(*messages):
    """An agent whose reply to a prompt is exactly these SDK messages."""

    class Replies(StubClient):
        async def receive_response(self):
            for message in messages:
                yield message

    agent = stubbed_agent("auto")
    agent.client = Replies()
    return agent


async def test_a_subagents_text_delta_adds_nothing_to_the_reply():
    subagents = text_delta("sub")
    subagents.parent_tool_use_id = "task-1"
    agent = replying(text_delta("Hel"), subagents, text_delta("lo"))
    assert await anext_all(agent) == [SayPart("Hel"), SayPart("lo")]


async def test_an_error_message_after_a_cut_off_stream_is_shown():
    error = AssistantMessage([TextBlock("API Error")], "model", error="server_error")
    agent = replying(text_delta("Hel"), error)
    assert await anext_all(agent) == [SayPart("Hel"), SayEnd(), Say("API Error")]


async def test_a_block_streamed_again_after_a_cut_off_stream_is_shown_once_on_its_own_line():
    start = stream_event({"type": "message_start", "message": {}})
    complete = AssistantMessage([TextBlock("Hello")], "model")
    agent = replying(start, text_delta("Hel"), start, text_delta("Hello"), complete)
    assert await anext_all(agent) == [SayPart("Hel"), SayEnd(), SayPart("Hello"), SayEnd()]


def from_subagent(*blocks):
    return AssistantMessage(list(blocks), "model", parent_tool_use_id="task-1")


async def test_a_subagents_tool_step_does_not_split_the_reply_in_the_chat():
    step = from_subagent(ToolUseBlock("2", "Read", {"file_path": "a.py"}))
    complete = AssistantMessage([TextBlock("Hello")], "model")
    app = SyntropyApp(replying(text_delta("Hel"), step, text_delta("lo"), complete))
    async with app.run_test() as pilot:
        await pilot.press(*"/focus", "enter")  # so that tool steps are shown
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert [reply.source for reply in app.query(Markdown)] == ["Hello"]
        assert [str(line.render()) for line in app.query(".line.tool")] == ["· Read a.py"]


async def test_a_subagents_complete_text_does_not_end_the_streamed_reply():
    complete = AssistantMessage([TextBlock("Hello")], "model")
    aside = from_subagent(TextBlock("found it"))
    agent = replying(text_delta("Hel"), aside, text_delta("lo"), complete)
    aside = Say("found it", subagent=True)
    assert await anext_all(agent) == [SayPart("Hel"), aside, SayPart("lo"), SayEnd()]


async def reply_lines_and_cards_with_an_approval_mid_stream(context):
    """What the chat shows when the SDK asks for permission between 'Hel' and 'lo'."""

    class AsksMidStream(StubClient):
        async def receive_response(self):
            yield text_delta("Hel")
            asking = asyncio.create_task(agent.can_use_tool("Bash", {"command": "ls"}, context))
            await asyncio.sleep(0)  # so that the approval is queued before the next delta
            yield text_delta("lo")
            yield AssistantMessage([TextBlock("Hello")], "model")
            await asking

    agent = stubbed_agent("manual")
    agent.client = AsksMidStream()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        replies = [reply.source for reply in app.query(Markdown)]
        cards = len(app.query(ApprovalCard))
        await pilot.press("y")  # so that the turn ends
    return replies, cards


async def test_a_subagents_approval_does_not_split_the_reply_in_the_chat():
    context = ToolPermissionContext(agent_id="agent-1")
    assert await reply_lines_and_cards_with_an_approval_mid_stream(context) == (["Hello"], 1)


async def test_the_main_agents_approval_starts_a_new_reply_line():
    context = ToolPermissionContext()
    assert await reply_lines_and_cards_with_an_approval_mid_stream(context) == (["Hel", "lo"], 1)


async def test_the_agent_gives_its_commands_once_it_has_connected(clients):
    agent = ClaudeAgent("/project", new_conversation=True)
    assert agent.commands == {}
    await agent.connect()
    assert agent.commands == {
        "compact": "Compact the chat.",
        "conveyor:carry": "Carry an item. Then stop.",
    }


def write_transcript(project_dir, session_id, *messages):
    """A transcript as Claude Code keeps it: ("user" or "assistant", content) in order."""
    key = project_key_for_directory(project_dir)
    folder = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / key
    folder.mkdir(parents=True, exist_ok=True)
    entries, parent = [], None
    for number, (role, content) in enumerate(messages):
        entry = {"type": role, "uuid": f"{session_id}-{number}", "parentUuid": parent}
        entry |= {"sessionId": session_id, "message": {"role": role, "content": content}}
        entries.append(json.dumps(entry))
        parent = entry["uuid"]
    transcript = folder / f"{session_id}.jsonl"
    transcript.write_text("\n".join(entries) + "\n")
    return transcript


EARLIER = "33333333-3333-4333-8333-333333333333"


async def shown_at_start(agent):
    """The chat's lines after start, without the notice that it is continuing."""
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.pause()
        return [
            line.source if isinstance(line, Markdown) else str(line.render())
            for line in app.query(".line")
            if not line.has_class("notice")
        ]


async def test_the_new_flag_shows_no_earlier_lines():
    write_transcript(Path.cwd(), EARLIER, ("user", "hello"))
    assert await shown_at_start(ClaudeAgent(Path.cwd(), operator=True)) == ["> hello"]
    fresh = ClaudeAgent(Path.cwd(), new_conversation=True, operator=True)
    assert await shown_at_start(fresh) == []


async def test_new_shows_no_earlier_lines_then_or_after_a_restart(clients):
    write_transcript(Path.cwd(), EARLIER, ("user", "hello"))
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await pilot.press(*"/new", "enter")
        await pilot.pause()
        assert not app.query(".line.user")
    assert await shown_at_start(ClaudeAgent(Path.cwd(), operator=True)) == []


def delete(transcript):
    transcript.unlink()


def lock(transcript):
    transcript.chmod(0)


def garble(transcript):
    transcript.write_bytes(b"\xff\xfe not text")


def empty_a_message(transcript):
    entry = {"type": "user", "uuid": "1", "sessionId": EARLIER, "message": None}
    transcript.write_text(json.dumps(entry) + "\n")


@pytest.mark.parametrize("damage", [delete, lock, garble, empty_a_message])
async def test_a_missing_or_unreadable_transcript_shows_no_earlier_lines_and_no_error(damage):
    damage(write_transcript(Path.cwd(), EARLIER, ("user", "hello")))
    session_file(Path.cwd()).parent.mkdir(parents=True)
    session_file(Path.cwd()).write_text(EARLIER)
    assert await shown_at_start(ClaudeAgent(Path.cwd(), operator=True)) == []


@pytest.mark.parametrize(
    ("tool", "key"), [("Read", "file_path"), ("NotebookEdit", "notebook_path")]
)
async def test_a_path_under_the_project_folder_is_shown_relative_live_and_from_the_history(
    tool, key
):
    tool_input = {key: str(Path.cwd() / "src" / "a.py")}
    call = {"type": "tool_use", "id": "1", "name": tool, "input": tool_input}
    write_transcript(Path.cwd(), EARLIER, ("user", "read it"), ("assistant", [call]))
    agent = ClaudeAgent(Path.cwd())
    assert agent.history() == [Prompt("read it"), UseTool(tool, "src/a.py")]
    agent.client = ToolUsingClient(tool, tool_input)
    agent.client.finish.set()
    assert await anext_all(agent) == [UseTool(tool, "src/a.py")]


async def test_a_card_and_its_denied_line_show_a_path_under_the_project_folder_relative():
    class AsksToEdit(StubClient):
        async def receive_response(self):
            tool_input = {"file_path": "/project/src/a.py", "old_string": "a", "new_string": "b"}
            await agent.can_use_tool("Edit", tool_input, ToolPermissionContext())
            yield AssistantMessage([TextBlock("done")], "model")

    agent = stubbed_agent("manual")
    agent.client = AsksToEdit()
    app = SyntropyApp(agent)
    app.focus_mode = False
    async with app.run_test() as pilot:
        await pilot.press(*"go", "enter")
        await pilot.pause()
        assert str(app.query_one(ApprovalCard).query(".card-line").first().render()) == "src/a.py"
        await pilot.press("n")
        await pilot.pause()
        assert str(app.query_one(".line.decision").render()) == "✗ denied Edit src/a.py"


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Write", {"file_path": "/project/a.py", "content": "b"}),
        ("AskUserQuestion", {"questions": QUESTIONS, "file_path": "/project/a.py"}),
    ],
)
async def test_the_tool_input_sent_back_to_the_agent_is_unchanged(tool, tool_input):
    agent = stubbed_agent("manual")
    sent = dict(tool_input)
    context = ToolPermissionContext()
    asking = asyncio.create_task(agent.can_use_tool(tool, tool_input, context))
    (await first_approval(agent)).allow()
    result = await asking
    assert tool_input == sent
    # None leaves the input as the agent gave it
    assert result.updated_input in (None, {**sent, "answers": {}})


@pytest.mark.parametrize(
    ("tool", "tool_input", "summary"),
    [
        ("Read", {"file_path": "/elsewhere/a.py"}, "/elsewhere/a.py"),
        ("Read", {"file_path": "/project-two/a.py"}, "/project-two/a.py"),
        ("Read", {"file_path": "/project/../a.py"}, "/project/../a.py"),
        ("Read", {"file_path": None}, "None"),
        ("Bash", {"command": "/project/run.sh --all"}, "/project/run.sh --all"),
        ("AskUserQuestion", {"questions": [{"question": "/project/a?"}]}, "/project/a?"),
    ],
)
async def test_a_path_outside_the_project_a_command_and_a_question_are_shown_as_they_are(
    tool, tool_input, summary
):
    agent = stubbed_agent("auto")
    agent.client = ToolUsingClient(tool, tool_input)
    agent.client.finish.set()
    assert await anext_all(agent) == [UseTool(tool, summary)]


@pytest.mark.parametrize(
    ("tool_input", "summary"),
    [
        ({"ids": [1, 2], "limit": 3, "reason": "tidy up"}, "tidy up"),
        ({"filter": {"state": "open"}, "query": "bugs"}, "bugs"),
        ({"ids": [1, 2], "filter": {"state": "open"}, "limit": 3}, ""),
        ({"ids": []}, ""),
    ],
)
async def test_a_list_or_object_first_value_gives_way_to_the_first_plain_text(tool_input, summary):
    agent = replying(AssistantMessage([ToolUseBlock("1", "Search", tool_input)], "model"))
    assert await anext_all(agent) == [UseTool("Search", summary)]


def todos(*statuses):
    return [
        {"content": f"Step {number}", "status": status, "activeForm": f"Doing step {number}"}
        for number, status in enumerate(statuses, 1)
    ]


@pytest.mark.parametrize(
    ("items", "summary"),
    [
        (todos("completed", "in_progress", "pending"), "Step 2"),
        (todos("completed", "pending", "pending"), "3 items"),
        (todos("completed"), "1 item"),
        ([], "0 items"),
        (["not an item"], ""),  # a tool line comes before the input has been checked
        ([{"status": "in_progress"}], ""),
    ],
)
async def test_a_to_do_list_is_summarised_by_the_item_in_progress_or_the_count(items, summary):
    agent = replying(AssistantMessage([ToolUseBlock("1", "TodoWrite", {"todos": items})], "model"))
    assert await anext_all(agent) == [UseTool("TodoWrite", summary)]


@pytest.mark.parametrize(
    ("tool", "tool_input", "summary"),
    [
        ("Bash", {"command": "ls -l", "description": "List the files"}, "ls -l"),
        ("Read", {"file_path": "/elsewhere/a.py", "limit": 5}, "/elsewhere/a.py"),
        ("AskUserQuestion", {"questions": QUESTIONS}, "Which database? · Which port?"),
    ],
)
async def test_commands_paths_and_questions_are_summarised_alike_live_and_from_the_history(
    tool, tool_input, summary
):
    call = {"type": "tool_use", "id": "1", "name": tool, "input": tool_input}
    write_transcript(Path.cwd(), EARLIER, ("user", "go"), ("assistant", [call]))
    agent = ClaudeAgent(Path.cwd())
    assert agent.history() == [Prompt("go"), UseTool(tool, summary)]
    agent.client = ToolUsingClient(tool, tool_input)
    agent.client.finish.set()
    assert await anext_all(agent) == [UseTool(tool, summary)]


def test_no_test_reads_the_real_claude_folder():
    folder = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    assert not folder.is_relative_to(Path.home() / ".claude")


def test_the_agent_asks_the_sdk_for_partial_messages():
    assert ClaudeAgent("/project").client.options.include_partial_messages


async def test_an_interrupt_after_the_reply_ended_is_harmless():
    agent = stubbed_agent("auto")
    agent.client.finish.set()
    await anext_all(agent)
    await agent.interrupt()
    assert len(await anext_all(agent)) == 1
    assert agent.client.queries == ["go", "go"]


class SdkClient(StubClient):
    """The SDK client as the agent builds it. Set `fails_in` to the call that is to raise."""

    def __init__(self, options):
        super().__init__()
        self.options = options
        self.connected = False
        self.fails_in = None

    async def connect(self):
        self.connected = True

    async def query(self, prompt):
        if self.fails_in == "query":
            raise ConnectionError("the process died")
        await super().query(prompt)

    async def receive_response(self):
        if self.fails_in == "receive_response":
            raise ConnectionError("the process died")
        yield ResultMessage("success", 1, 1, False, 1, "session-1")

    async def set_permission_mode(self, mode):
        if self.fails_in:
            raise ConnectionError("the process died")


@pytest.fixture
def clients(monkeypatch):
    """Every SDK client the agent builds, oldest first."""
    built = []

    def build(options):
        built.append(SdkClient(options))
        return built[-1]

    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", build)
    return built


@pytest.mark.parametrize("failing_call", ["query", "receive_response"])
async def test_the_ask_after_a_failed_turn_disconnects_the_old_client_and_connects_again(
    clients, failing_call
):
    agent = ClaudeAgent("/project", new_conversation=True)
    clients[0].fails_in = failing_call
    with pytest.raises(ConnectionError):
        await anext_all(agent)
    await anext_all(agent)
    old, new = clients
    assert old.disconnected
    assert new.connected
    assert new.queries == ["go"]


@pytest.mark.parametrize("mode_set", ["before the failure", "after the failure"])
async def test_the_new_connection_resumes_the_last_finished_reply_and_keeps_the_mode(
    clients, mode_set
):
    agent = ClaudeAgent("/project", new_conversation=True)
    await anext_all(agent)
    if mode_set == "before the failure":
        await agent.set_mode("auto")
    clients[0].fails_in = "query"
    with pytest.raises(ConnectionError):
        await anext_all(agent)
    if mode_set == "after the failure":
        await agent.set_mode("auto")
    await anext_all(agent)
    options = clients[-1].options
    assert options.resume == "session-1"
    assert not options.continue_conversation
    assert options.permission_mode == "acceptEdits"
    assert agent.mode == "auto"


async def test_the_ask_after_forget_connects_a_new_conversation(clients, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    await anext_all(agent)
    await agent.forget()
    assert session_file("/project").read_text() == ""
    await anext_all(agent)
    old, new = clients
    assert old.disconnected
    assert new.connected
    assert new.options.resume is None
    assert not new.options.continue_conversation
    assert new.queries == ["go"]


async def test_after_forget_a_restart_does_not_continue_the_dropped_conversation(
    clients, tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    await anext_all(agent)
    await agent.forget()
    restarted = ClaudeAgent("/project", operator=True).client.options
    assert restarted.resume is None
    assert not restarted.continue_conversation


async def test_after_forget_a_restart_does_not_say_it_continues(clients, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    await anext_all(agent)
    await agent.forget()
    restarted = ClaudeAgent("/project", operator=True)
    assert not restarted.continues_conversation
    app = SyntropyApp(restarted)
    async with app.run_test():
        assert not app.query(".line.notice")


async def test_a_reply_after_forget_is_resumed_on_the_next_start(clients, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    await agent.forget()
    await anext_all(agent)
    restarted = ClaudeAgent("/project", operator=True)
    assert restarted.client.options.resume == "session-1"
    assert not restarted.client.options.continue_conversation
    assert restarted.continues_conversation


def test_an_operator_who_never_used_new_continues_the_last_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agent = ClaudeAgent("/project", operator=True)
    assert agent.client.options.resume is None
    assert agent.client.options.continue_conversation
    assert agent.continues_conversation


async def test_a_conversation_found_gone_leaves_no_session_file(clients, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    session_file("/project").parent.mkdir(parents=True)
    session_file("/project").write_text("gone")
    agent = ClaudeAgent("/project", operator=True)

    async def find_it_gone():
        raise ResultError("No conversation found with session ID: gone", exit_code=1)

    clients[0].connect = find_it_gone
    assert await agent.connect()
    assert not session_file("/project").exists()


async def test_a_failed_client_is_disconnected_when_no_other_ask_follows(clients):
    agent = ClaudeAgent("/project", new_conversation=True)
    clients[0].fails_in = "query"
    with pytest.raises(ConnectionError):
        await anext_all(agent)
    await agent.disconnect()
    assert clients[0].disconnected
