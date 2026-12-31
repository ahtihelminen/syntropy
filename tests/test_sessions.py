import asyncio
import gc
import json
import warnings
from pathlib import Path

import pytest
from claude_agent_sdk import ResultError
from test_agent import SdkClient
from test_chat import ScriptedAgent, transcript
from test_main import start

from syntropy.agent import Approval, ClaudeAgent, Say, UseTool, session_file
from syntropy.app import SyntropyApp
from syntropy.board import parse_items
from syntropy.prompt_box import PromptBox


def app_started_with(monkeypatch, tmp_path, *arguments):
    """An app that makes its item agents as `syntropy` does, over a stand-in SDK client."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", SdkClient)
    new_agent = start(monkeypatch, *arguments)["new_agent"]
    return SyntropyApp(ScriptedAgent(), new_agent=new_agent)


async def open_item(app, pilot, key):
    """Open the item's tab and give its agent's reply time to end."""
    await app.open_item(key)
    await pilot.pause()
    await pilot.pause()
    return app.active.agent.client


async def test_opening_an_item_with_a_remembered_id_resumes_it_says_so_and_sends_no_carry(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await app.close_session(app.active)
        client = await open_item(app, pilot, "CON-1")
        assert client.options.resume == "session-1"
        assert not client.options.continue_conversation
        assert client.queries == []
        assert transcript(app) == ["continuing this item's conversation"]


async def type_line(pilot, text):
    await pilot.press(*text, "enter")
    await pilot.pause()
    await pilot.pause()


async def test_opening_an_item_with_no_remembered_id_starts_fresh_and_sends_carry(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        client = await open_item(app, pilot, "CON-2")
        assert client.options.resume is None
        assert not client.options.continue_conversation
        assert client.queries == ["/conveyor:carry CON-2"]


async def test_a_new_items_carry_that_could_not_connect_is_sent_ahead_of_the_next_prompt(
    tmp_path, monkeypatch
):
    failures = [ConnectionError("no network")]

    class FailsOnce(SdkClient):
        async def connect(self):
            if failures:
                raise failures.pop()
            await super().connect()

    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", FailsOnce)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]


async def test_a_new_items_carry_whose_query_failed_is_sent_ahead_of_the_next_prompt(
    tmp_path, monkeypatch
):
    failures = [ConnectionError("the process died")]

    class FailsTheFirstQuery(SdkClient):
        async def query(self, prompt):
            if failures:
                raise failures.pop()
            await super().query(prompt)

    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", FailsTheFirstQuery)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]


async def test_escape_while_a_new_item_connects_leaves_the_carry_still_to_send(
    tmp_path, monkeypatch
):
    connected = asyncio.Event()

    class SlowToConnect(SdkClient):
        async def connect(self):
            await connected.wait()
            await super().connect()

    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", SlowToConnect)
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        await pilot.press("escape")
        connected.set()
        await pilot.pause()
        await pilot.pause()
        assert client.queries == []
        await type_line(pilot, "hello")
        assert client.queries == ["/conveyor:carry CON-1", "hello"]


async def test_a_new_items_carry_that_got_through_is_sent_only_once(tmp_path, monkeypatch):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        assert client.queries == ["/conveyor:carry CON-1", "hello"]


async def test_the_new_flag_leaves_an_items_conversation_fresh(tmp_path, monkeypatch):
    app = app_started_with(monkeypatch, tmp_path, "--new")
    remembered = session_file(Path.cwd(), "CON-1")
    remembered.parent.mkdir(parents=True)
    remembered.write_text("an-earlier-run")
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        assert client.options.resume is None
        assert not client.options.continue_conversation
        assert client.queries == ["/conveyor:carry CON-1"]


async def test_the_new_flag_resumes_an_items_conversation_from_this_run_when_reopened(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path, "--new")
    async with app.run_test() as pilot:
        first = await open_item(app, pilot, "CON-1")
        assert first.queries == ["/conveyor:carry CON-1"]
        await app.close_session(app.active)
        client = await open_item(app, pilot, "CON-1")
        assert client is not first
        assert client.options.resume == "session-1"
        assert not client.options.continue_conversation
        assert client.queries == []
        assert transcript(app) == ["continuing this item's conversation"]


class ForgetfulClient(SdkClient):
    """An SDK client that no longer has the conversation "gone", as the real one reports it."""

    async def connect(self):
        if self.options.resume == "gone":
            raise ResultError(
                "Claude Code returned an error result: "
                "No conversation found with session ID: gone",
                exit_code=1,
            )
        await super().connect()


GONE_NOTICE = "the remembered conversation no longer exists, so this is a new one"


def remember_a_gone_conversation(monkeypatch, tmp_path, client=ForgetfulClient, item=None):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", client)
    remembered = session_file(Path.cwd(), item)
    remembered.parent.mkdir(parents=True)
    remembered.write_text("gone")
    return remembered


async def test_the_operators_prompt_is_answered_by_a_new_conversation_when_the_old_one_is_gone(
    tmp_path, monkeypatch
):
    remember_a_gone_conversation(monkeypatch, tmp_path)
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await type_line(pilot, "hello")
        client = app.agent.client
        assert client.options.resume is None
        assert not client.options.continue_conversation
        assert client.queries == ["hello"]
        assert transcript(app)[1:] == ["> hello", GONE_NOTICE]


async def test_the_new_conversations_first_reply_replaces_the_gone_id(tmp_path, monkeypatch):
    remembered = remember_a_gone_conversation(monkeypatch, tmp_path)
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await type_line(pilot, "hello")
        assert remembered.read_text() == "session-1"


class UnreachableClient(SdkClient):
    async def connect(self):
        raise ConnectionError("no network")


async def test_a_connection_error_keeps_the_remembered_id(tmp_path, monkeypatch):
    remembered = remember_a_gone_conversation(monkeypatch, tmp_path, UnreachableClient)
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await type_line(pilot, "hello")
        assert transcript(app)[1:] == ["> hello", "! no network"]
        assert app.agent.client.options.resume == "gone"
        assert remembered.read_text() == "gone"


async def test_opening_an_item_whose_conversation_is_gone_starts_a_new_one_and_sends_carry(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    remembered = remember_a_gone_conversation(monkeypatch, tmp_path, item="CON-1")
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        assert client.options.resume is None
        assert client.queries == ["/conveyor:carry CON-1"]
        assert transcript(app) == [
            "continuing this item's conversation",
            GONE_NOTICE,
            "> /conveyor:carry CON-1",
        ]
        assert remembered.read_text() == "session-1"


async def test_an_item_that_could_not_connect_still_sends_carry_ahead_of_the_next_prompt(
    tmp_path, monkeypatch
):
    failures = [ConnectionError("no network")]

    class FailsOnce(ForgetfulClient):
        async def connect(self):
            if failures:
                raise failures.pop()
            await super().connect()

    app = app_started_with(monkeypatch, tmp_path)
    remembered = remember_a_gone_conversation(monkeypatch, tmp_path, FailsOnce, item="CON-1")
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        assert transcript(app) == ["continuing this item's conversation", "! no network"]
        assert remembered.read_text() == "gone"
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]


async def test_a_prompt_typed_while_the_item_cannot_connect_is_shown_with_the_error(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    remember_a_gone_conversation(monkeypatch, tmp_path, UnreachableClient, item="CON-1")
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        assert transcript(app)[2:] == ["> hello", "! no network"]


def unreachable_once_after_gone():
    """A client whose first attempt at the new conversation fails to connect."""
    failures = [ConnectionError("no network")]

    class UnreachableOnceAfterGone(ForgetfulClient):
        async def connect(self):
            if self.options.resume is None and failures:
                raise failures.pop()
            await super().connect()

    return UnreachableOnceAfterGone


async def test_an_item_whose_new_conversation_could_not_connect_still_gets_carry_and_the_notice(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    client_class = unreachable_once_after_gone()
    remember_a_gone_conversation(monkeypatch, tmp_path, client_class, item="CON-1")
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]
        assert GONE_NOTICE in transcript(app)


async def test_the_operator_is_told_of_the_new_conversation_once_it_has_connected(
    tmp_path, monkeypatch
):
    remember_a_gone_conversation(monkeypatch, tmp_path, unreachable_once_after_gone())
    app = SyntropyApp(ClaudeAgent(Path.cwd(), operator=True))
    async with app.run_test() as pilot:
        await type_line(pilot, "hello")
        await type_line(pilot, "again")
        assert app.agent.client.queries == ["again"]
        assert transcript(app)[1:] == ["> hello", "! no network", "> again", GONE_NOTICE]


class LosingClient(SdkClient):
    """An SDK client that can no longer resume any conversation named in `lost`."""

    lost = set()

    async def connect(self):
        if self.options.resume in self.lost:
            raise ResultError(
                "No conversation found with session ID: " + self.options.resume, exit_code=1
            )
        await super().connect()


async def fail_a_turn(app, pilot):
    app.active.agent.client.fails_in = "query"
    await type_line(pilot, "one")


@pytest.mark.parametrize("remembered_id", [None, "kept"], ids=["opened new", "resumed"])
async def test_a_conversation_found_gone_after_a_failed_turn_gets_carry_before_the_next_prompt(
    tmp_path, monkeypatch, remembered_id
):
    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", LosingClient)
    monkeypatch.setattr(LosingClient, "lost", set())
    if remembered_id:
        remembered = session_file(Path.cwd(), "CON-1")
        remembered.parent.mkdir(parents=True)
        remembered.write_text(remembered_id)
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        await fail_a_turn(app, pilot)
        LosingClient.lost.add(client.options.resume or "session-1")
        await type_line(pilot, "two")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "two"]
        assert transcript(app)[-3:] == ["> two", GONE_NOTICE, "> /conveyor:carry CON-1"]


async def test_an_item_whose_conversation_is_still_there_gets_no_carry_after_a_reconnect(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await fail_a_turn(app, pilot)
        await type_line(pilot, "two")
        client = app.active.agent.client
        assert client.options.resume == "session-1"
        assert client.queries == ["two"]
        assert GONE_NOTICE not in transcript(app)


async def lose_the_conversation(monkeypatch, tmp_path, pilot, app, client_class):
    """Open CON-1, fail a turn and lose its conversation, for the next prompt to find out."""
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", client_class)
    client = await open_item(app, pilot, "CON-1")
    await fail_a_turn(app, pilot)
    client.lost.add("session-1")


async def test_a_carry_that_did_not_get_through_is_sent_again_ahead_of_any_prompt(
    tmp_path, monkeypatch
):
    failures = [ConnectionError("the process died")] * 2

    class FailsTheCarry(LosingClient):
        lost = set()

        async def query(self, prompt):
            if self.lost and failures and prompt.startswith("/conveyor:carry"):
                raise failures.pop()
            await super().query(prompt)

    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await lose_the_conversation(monkeypatch, tmp_path, pilot, app, FailsTheCarry)
        await type_line(pilot, "two")
        assert app.active.agent.client.queries == []
        assert "! not sent: two" in transcript(app)
        await type_line(pilot, "three")
        assert app.active.agent.client.queries == []
        await type_line(pilot, "four")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "four"]


async def test_escape_during_the_carry_drops_the_prompt_waiting_behind_it(tmp_path, monkeypatch):
    class SlowCarry(LosingClient):
        lost = set()

        async def receive_response(self):
            if self.lost:
                await self.finish.wait()
            async for message in super().receive_response():
                yield message

    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await lose_the_conversation(monkeypatch, tmp_path, pilot, app, SlowCarry)
        await type_line(pilot, "two")
        await pilot.press("escape")
        client = app.active.agent.client
        client.finish.set()
        await pilot.pause()
        assert client.queries == ["/conveyor:carry CON-1"]
        assert "stopped, 1 queued prompt dropped" in transcript(app)


async def test_escape_while_the_new_conversation_connects_leaves_the_carry_still_to_send(
    tmp_path, monkeypatch
):
    connected = asyncio.Event()

    class SlowNewConversation(LosingClient):
        lost = set()

        async def connect(self):
            if self.lost and self.options.resume is None:
                await connected.wait()
            await super().connect()

    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await lose_the_conversation(monkeypatch, tmp_path, pilot, app, SlowNewConversation)
        await type_line(pilot, "two")
        await pilot.press("escape")
        connected.set()
        await pilot.pause()
        await pilot.pause()
        assert app.active.agent.client.queries == []
        await type_line(pilot, "three")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "three"]


def card_text(app):
    return str(app.query_one("#item-card").render())


async def test_an_item_tab_keeps_a_card_with_key_and_title_above_the_scrolling_chat():
    long_answer = [Say(f"line {n}") for n in range(40)]
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: ScriptedAgent(*long_answer))
    async with app.run_test() as pilot:
        await app.open_item("CON-1", "Draw the outline")
        await pilot.pause()
        await pilot.pause()
        card = app.query_one("#item-card")
        assert card_text(app).splitlines()[0] == "CON-1 Draw the outline"
        assert card.display and card.region.bottom <= app.active.log.region.y
        top = card.region.y
        assert app.active.log.scroll_y > 0
        await pilot.press("pageup")
        await pilot.pause()
        assert card.region.y == top and card.display


async def test_the_operator_tab_has_no_card():
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: ScriptedAgent())
    async with app.run_test() as pilot:
        assert not app.query_one("#item-card").display
        await app.open_item("CON-1", "Draw the outline")
        await pilot.press("alt+1")
        assert not app.query_one("#item-card").display
        await pilot.press("alt+2")
        assert app.query_one("#item-card").display


async def test_a_tab_opened_from_the_board_has_the_items_title_on_its_card():
    class OneItem:
        async def items(self):
            entry = {"key": "AB-1", "title": "Draw the outline", "status": "Open", "group": ""}
            return parse_items(json.dumps([entry]))

    app = SyntropyApp(ScriptedAgent(), client=OneItem(), new_agent=lambda item: ScriptedAgent())
    async with app.run_test() as pilot:
        await type_line(pilot, "/issues")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert card_text(app).splitlines()[0] == "AB-1 Draw the outline"


def card_state(app):
    return card_text(app).splitlines()[1]


async def open_item_working_on(app, pilot, *prompt):
    await app.open_item("CON-1", "Draw the outline")
    await type_line(pilot, *prompt)


async def test_an_item_card_says_idle_when_nothing_runs():
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: ScriptedAgent(Say("done")))
    async with app.run_test() as pilot:
        await open_item_working_on(app, pilot, "go")
        assert card_state(app) == "idle"


async def test_an_item_card_says_running_with_the_seconds_and_the_latest_tool_call():
    gate = asyncio.Event()
    tools = UseTool("Read", "a.py"), UseTool("Bash", "make check")
    agent = ScriptedAgent(*tools, gate=gate)
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: agent)
    async with app.run_test() as pilot:
        await open_item_working_on(app, pilot, "go")
        app.active.turn_started -= 12
        app.show_working()
        assert card_state(app) == "running 12s · Read a.py"
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert card_state(app) == "idle"


async def test_an_item_card_keeps_the_latest_tool_call_with_focus_off():
    gate = asyncio.Event()
    agent = ScriptedAgent(UseTool("Read", "a.py"), gate=gate)
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: agent)
    async with app.run_test() as pilot:
        app.focus_mode = False
        await open_item_working_on(app, pilot, "go")
        assert card_state(app).endswith("· Read a.py")
        gate.set()


async def test_an_item_card_says_waits_for_you_while_an_approval_is_open():
    approval = Approval("Edit", "a.py", {})
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: ScriptedAgent(approval))
    async with app.run_test() as pilot:
        await open_item_working_on(app, pilot, "go")
        assert card_state(app) == "waits for you"
        await pilot.press("alt+1", "alt+2")
        assert card_state(app) == "waits for you"


async def test_a_prompt_typed_in_the_second_tab_reaches_only_its_agent():
    operator, issue = ScriptedAgent(Say("operator here")), ScriptedAgent(Say("issue here"))
    app = SyntropyApp(operator)
    async with app.run_test() as pilot:
        await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "hello")
        assert issue.prompts == ["hello"] and operator.prompts == []
        await pilot.press("alt+1")
        assert not app.sessions[0].log.query(".user")
        assert len(app.sessions[1].log.query(".user")) == 1


async def test_switching_back_shows_the_first_tabs_log_unchanged():
    operator, issue = ScriptedAgent(Say("operator answer")), ScriptedAgent(Say("issue answer"))
    app = SyntropyApp(operator)
    async with app.run_test() as pilot:
        await type_line(pilot, "first")
        before = [widget for widget in app.sessions[0].log.children]
        await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "second")
        await pilot.press("alt+1")
        assert list(app.sessions[0].log.children) == before
        assert app.sessions[0].log.display and not app.sessions[1].log.display


async def test_a_background_session_answers_and_marks_its_tab_until_opened():
    gate = asyncio.Event()
    operator, issue = ScriptedAgent(), ScriptedAgent(Say("done"), gate=gate)
    app = SyntropyApp(operator)
    async with app.run_test() as pilot:
        await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        await pilot.press("alt+1")
        assert "●" not in tab_text(app, 1)
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert "●" in tab_text(app, 1)
        await pilot.press("alt+2")
        assert "●" not in tab_text(app, 1)


async def test_an_approval_waiting_in_a_background_session_marks_its_tab():
    approval = Approval("Edit", "a.py", {})
    operator, issue = ScriptedAgent(), ScriptedAgent(approval)
    app = SyntropyApp(operator)
    async with app.run_test() as pilot:
        await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        await pilot.press("alt+1")
        assert "●" in tab_text(app, 1)
        assert not approval.answer.done()


def tab_text(app, index):
    return str(app.query_one("#tabs").children[index].render())


async def test_the_tab_strip_shows_only_when_there_are_several_sessions():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        assert not app.query_one("#tabs").display
        await app.add_session(ScriptedAgent(), "CON-140")
        assert app.query_one("#tabs").display
        assert [tab_text(app, 0), tab_text(app, 1)] == ["1 operator", "2 CON-140"]


async def test_the_operator_cannot_be_closed_and_another_session_can():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        issue = await app.add_session(ScriptedAgent(), "CON-140")
        await pilot.press("alt+2")
        assert not await app.close_session(app.sessions[0])
        assert await app.close_session(issue)
        assert [session.name for session in app.sessions] == ["operator"]
        assert app.active is app.sessions[0] and app.sessions[0].log.display
        assert not app.query_one("#tabs").display


async def test_closing_a_session_disconnects_its_agent():
    class Leaves(ScriptedAgent):
        left = False

        async def disconnect(self):
            self.left = True

    issue = Leaves()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        session = await app.add_session(issue, "CON-140")
        await app.close_session(session)
        assert issue.left


async def test_closing_a_session_at_once_leaves_no_coroutine_never_awaited():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        app = SyntropyApp(ScriptedAgent())
        async with app.run_test():
            session = await app.add_session(ScriptedAgent(), "CON-140")
            await app.close_session(session)
        del app, session
        gc.collect()
    never_awaited = "coroutine 'Session.answer_prompts' was never awaited"
    assert not [w for w in caught if never_awaited in str(w.message)]


async def test_tabs_cycle_with_ctrl_page_keys_and_wrap_around():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-140")
        await pilot.press("ctrl+pagedown")
        assert app.active is app.sessions[1]
        await pilot.press("ctrl+pagedown")
        assert app.active is app.sessions[0]
        await pilot.press("ctrl+pageup")
        assert app.active is app.sessions[1]


async def test_the_sessions_command_lists_the_tabs_and_names_the_active_one():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-140")
        await type_line(pilot, "/sessions")
        shown = "\n".join(transcript(app))
        assert "1 operator" in shown and "2 CON-140" in shown


async def test_mode_and_the_status_bar_belong_to_the_active_session():
    first, second = ScriptedAgent(), ScriptedAgent()
    app = SyntropyApp(first)
    async with app.run_test() as pilot:
        await app.add_session(second, "CON-140")
        await pilot.press("alt+2", "shift+tab")
        assert (first.mode, second.mode) == ("manual", "auto")
        assert str(app.query_one("#mode").render()) == "auto"
        await pilot.press("alt+1")
        assert str(app.query_one("#mode").render()) == "manual"
        assert app.query_one(PromptBox).has_focus


async def test_the_hint_follows_a_tab_switch_and_only_tabs_in_auto_say_auto():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-140")
        hint = app.query_one("#mode-hint")
        await pilot.press("alt+2", "shift+tab")
        await pilot.pause()
        assert [tab_text(app, 0), tab_text(app, 1)] == ["1 operator", "2 CON-140 auto"]
        assert str(hint.render()).startswith("the agent goes on by itself · ")
        await pilot.press("alt+1")
        await pilot.pause()
        assert [tab_text(app, 0), tab_text(app, 1)] == ["1 operator", "2 CON-140 auto"]
        assert str(hint.render()).startswith("you approve each change · ")
        await pilot.press("alt+2", "shift+tab")
        await pilot.pause()
        assert tab_text(app, 1) == "2 CON-140"


async def test_a_session_added_after_a_close_does_not_reuse_a_log_id():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        await app.add_session(ScriptedAgent(), "CON-1")
        second = await app.add_session(ScriptedAgent(), "CON-2")
        await app.close_session(app.sessions[1])
        again = await app.add_session(ScriptedAgent(), "CON-3")
        assert again.log.id != second.log.id
        assert len({session.log.id for session in app.sessions}) == len(app.sessions)


async def test_closing_a_busy_session_stops_its_worker_and_it_writes_nothing_more():
    gate = asyncio.Event()
    issue = ScriptedAgent(Say("late"), gate=gate)
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session = await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        await app.close_session(session)
        assert session.worker.is_cancelled or session.worker.is_finished
        gate.set()
        await pilot.pause()
        assert not session.log.is_attached


class SlowToSwitch(ScriptedAgent):
    """Keeps a mode switch pending until the test releases it."""

    def __init__(self):
        super().__init__()
        self.released = asyncio.Event()

    async def set_mode(self, mode):
        await self.released.wait()
        await super().set_mode(mode)


async def test_closing_a_session_while_its_mode_is_switching_raises_nothing():
    issue = SlowToSwitch()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session = await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        switching = asyncio.create_task(app.action_toggle_mode())
        await pilot.pause()
        await app.close_session(session)
        issue.released.set()
        await switching
        badge = app.query_one("#mode")
        assert str(badge.render()) == "manual"
        assert badge.has_class("mode-manual") and not badge.has_class("mode-auto")


async def test_switching_tabs_while_the_mode_is_switching_keeps_each_tabs_mode():
    issue = SlowToSwitch()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session = await app.add_session(issue, "CON-140")
        await pilot.press("alt+2")
        switching = asyncio.create_task(app.action_toggle_mode())
        await pilot.pause()
        await pilot.press("alt+1")
        issue.released.set()
        await switching
        badge = app.query_one("#mode")
        assert str(badge.render()) == "manual"
        assert badge.has_class("mode-manual") and not badge.has_class("mode-auto")
        assert str(session.log.query_one(".header-info").render()) == "CON-140 · auto"


async def test_another_tab_can_be_opened_while_a_session_is_still_closing():
    released = asyncio.Event()

    class SlowToLeave(ScriptedAgent):
        async def disconnect(self):
            await released.wait()

    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session = await app.add_session(SlowToLeave(), "CON-1")
        await app.add_session(ScriptedAgent(), "CON-2")
        closing = asyncio.create_task(app.close_session(session))
        await pilot.pause()
        await pilot.press("alt+2")
        assert app.active.name == "CON-2"
        assert [tab_text(app, 0), tab_text(app, 1)] == ["1 operator", "2 CON-2"]
        assert len(app.query_one("#tabs").children) == 2
        released.set()
        await closing
