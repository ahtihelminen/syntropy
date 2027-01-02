import asyncio
import gc
import re
import time
import warnings
from pathlib import Path

import pytest
from claude_agent_sdk import ResultError
from test_agent import SdkClient, write_transcript
from test_chat import ScriptedAgent, count_bells, look_away, run_for, transcript
from test_main import start
from textual.screen import Screen

import syntropy.agent
from syntropy.agent import Approval, ClaudeAgent, Say, session_file
from syntropy.app import SyntropyApp
from syntropy.lines import WORKING_FRAMES
from syntropy.prompt_box import PromptBox
from syntropy.session import FORGET


def app_started_with(monkeypatch, tmp_path, *arguments):
    """An app that makes its item agents as `syntropy` does, over a stand-in SDK client."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", SdkClient)
    given = start(monkeypatch, *arguments)
    del given["agent"], given["belt"]
    return SyntropyApp(ScriptedAgent(), **given)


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


async def test_an_items_tab_shows_its_own_conversation_not_the_operators(tmp_path, monkeypatch):
    app = app_started_with(monkeypatch, tmp_path)
    items = "11111111-1111-4111-8111-111111111111"
    operators = "22222222-2222-4222-8222-222222222222"
    session_file(Path.cwd(), "CON-1").parent.mkdir(parents=True)
    session_file(Path.cwd(), "CON-1").write_text(items)
    write_transcript(Path.cwd(), items, ("user", "carry it"), ("assistant", answer("Carried.")))
    greeting = ("user", "good morning"), ("assistant", answer("Hi."))
    write_transcript(Path.cwd(), operators, *greeting)  # the folder's latest conversation
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        shown = ["> carry it", "Carried.", "continuing this item's conversation"]
        assert [line for line in transcript(app) if line in shown] == shown
        assert "> good morning" not in transcript(app)
        assert "Hi." not in transcript(app)
        await app.close_session(app.active)
        await open_item(app, pilot, "CON-1")
        assert app.sent["CON-1"] == ["carry it"]


def answer(text):
    return [{"type": "text", "text": text}]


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
                "Claude Code returned an error result: No conversation found with session ID: gone",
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


async def test_after_new_the_next_prompt_runs_in_a_new_conversation_and_other_tabs_keep_theirs(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        other = await open_item(app, pilot, "CON-1")
        old = await open_item(app, pilot, "CON-2")
        await type_line(pilot, "/new")
        assert not session_file(Path.cwd(), "CON-2").exists()
        assert session_file(Path.cwd(), "CON-1").read_text() == "session-1"
        await type_line(pilot, "hello")
        client = app.active.agent.client
        assert client is not old and old.disconnected
        assert client.connected
        assert client.options.resume is None
        assert not client.options.continue_conversation
        assert client.queries[-1] == "hello"
        assert app.sessions[1].agent.client is other and not other.disconnected


async def test_a_prompt_typed_while_the_old_conversation_is_still_closing_goes_to_the_new_one(
    tmp_path, monkeypatch
):
    closed = asyncio.Event()

    class SlowToClose(SdkClient):
        async def disconnect(self):
            await closed.wait()
            await super().disconnect()

    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", SlowToClose)
    async with app.run_test() as pilot:
        old = await open_item(app, pilot, "CON-1")
        await type_line(pilot, "/new")
        await type_line(pilot, "hello")
        closed.set()
        await pilot.pause()
        await pilot.pause()
        assert "hello" not in old.queries
        assert app.active.agent.client.queries[-1] == "hello"


async def test_after_new_in_an_item_tab_carry_is_sent_again_before_the_next_prompt(
    tmp_path, monkeypatch
):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await type_line(pilot, "/new")
        assert app.active.agent.client.queries == []
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]


NEW_NOTICE = "new conversation: the next prompt starts it"
WAITING_NOTICE = "a prompt is still waiting to be sent, so /new changed nothing"


def resume_slowly(monkeypatch, tmp_path):
    """An app whose item CON-1 resumes a conversation, and connects once `connected` is set."""
    connected = asyncio.Event()

    class SlowToConnect(SdkClient):
        async def connect(self):
            await connected.wait()
            await super().connect()

        async def receive_response(self):
            await self.finish.wait()
            async for message in super().receive_response():
                yield message

    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", SlowToConnect)
    remembered = session_file(Path.cwd(), "CON-1")
    remembered.parent.mkdir(parents=True)
    remembered.write_text("an-earlier-run")
    return app, connected


async def test_new_while_a_prompt_waits_for_the_connect_changes_nothing_and_says_so(
    tmp_path, monkeypatch
):
    app, connected = resume_slowly(monkeypatch, tmp_path)
    forgotten = []
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")

        async def forget():
            forgotten.append(True)

        app.active.agent.forget = forget
        await type_line(pilot, "hello")
        await type_line(pilot, "/new")
        assert transcript(app) == ["continuing this item's conversation", WAITING_NOTICE]
        connected.set()
        client.finish.set()
        await pilot.pause()
        await pilot.pause()
        assert client.queries == ["hello"]
        assert forgotten == []


async def test_new_while_a_prompt_is_retrying_the_connect_changes_nothing(tmp_path, monkeypatch):
    app, connected = resume_slowly(monkeypatch, tmp_path)
    failures = [ConnectionError("no network")]

    class FailsOnce(syntropy.agent.ClaudeSDKClient):
        async def connect(self):
            if failures:
                raise failures.pop()
            await super().connect()

    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", FailsOnce)
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")  # taken off the queue, and now connecting
        await type_line(pilot, "/new")
        assert transcript(app)[-1] == WAITING_NOTICE
        connected.set()
        client.finish.set()
        await pilot.pause()
        await pilot.pause()
        assert client.queries == ["hello"]


async def test_escape_after_a_refused_new_follows_no_announcement_of_a_new_conversation(
    tmp_path, monkeypatch
):
    app, connected = resume_slowly(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        client = await open_item(app, pilot, "CON-1")
        await type_line(pilot, "hello")
        await type_line(pilot, "/new")
        connected.set()
        await pilot.pause()
        await pilot.press("escape")
        client.finish.set()
        await pilot.pause()
        await pilot.pause()
        assert "stopped" in transcript(app)
        assert NEW_NOTICE not in transcript(app)
        await type_line(pilot, "again")
        assert app.active.agent.client is client
        assert client.options.resume == "an-earlier-run"
        assert client.queries == ["hello", "again"]


async def test_new_in_a_connecting_tab_with_no_prompt_waiting_starts_a_new_conversation(
    tmp_path, monkeypatch
):
    app, connected = resume_slowly(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        old = await open_item(app, pilot, "CON-1")
        await type_line(pilot, "/new")
        assert transcript(app) == [NEW_NOTICE]
        connected.set()
        await pilot.pause()
        await pilot.pause()
        await type_line(pilot, "hello")
        client = app.active.agent.client
        client.finish.set()
        await pilot.pause()
        await pilot.pause()
        assert client is not old
        assert client.options.resume is None
        assert client.queries == ["/conveyor:carry CON-1", "hello"]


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


@pytest.mark.parametrize(("away", "expected"), [(False, 0), (True, 2)], ids=["focused", "away"])
async def test_a_background_tab_rings_for_its_card_and_its_long_turn_only_while_away(
    away, expected
):
    gate = asyncio.Event()
    approval = Approval("Edit", "a.py", {})
    app = SyntropyApp(ScriptedAgent())
    rings = count_bells(app)
    async with app.run_test() as pilot:
        session = await app.add_session(ScriptedAgent(approval, gate=gate), "CON-140")
        if away:
            await look_away(app, pilot)
        session.prompts.put_nowait("work")
        await pilot.pause()
        run_for(session, 60)
        approval.allow()
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert app.active is app.operator and not session.busy
        assert len(rings) == expected


async def test_the_tab_strip_shows_only_when_there_are_several_sessions():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        assert not app.query_one("#tabs").display
        await app.add_session(ScriptedAgent(), "CON-140")
        assert app.query_one("#tabs").display
        assert [tab_text(app, 0), tab_text(app, 1)] == ["1 operator", "2 CON-140"]


async def start_a_turn(app, pilot):
    """Open a second tab, go there and send a prompt that is not answered until the gate opens."""
    gate = asyncio.Event()
    session = await app.add_session(ScriptedAgent(Say("late"), gate=gate), "CON-140")
    await pilot.press("alt+2")
    await type_line(pilot, "work")
    return session, gate


async def test_a_tab_whose_turn_is_running_shows_a_moving_spinner_and_the_seconds_it_has_run():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session, _ = await start_a_turn(app, pilot)
        session.turn_started = time.monotonic() - 12.5
        app.tick_working()
        first = tab_text(app, 1)
        app.tick_working()
        second = tab_text(app, 1)
        running = f"2 CON-140 [{WORKING_FRAMES}] 12s"
        assert re.fullmatch(running, first) and re.fullmatch(running, second)
        assert first != second
        assert tab_text(app, 0) == "1 operator"


async def test_a_tab_with_an_unanswered_card_says_it_waits_and_spins_again_once_answered():
    gate = asyncio.Event()
    approval = Approval("Edit", "a.py", {})
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(approval, gate=gate), "CON-140")
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        app.tick_working()
        assert tab_text(app, 1) == "2 CON-140 waits for you"
        await pilot.press("alt+1")
        app.tick_working()
        assert tab_text(app, 1) == "2 CON-140 waits for you ●"
        await pilot.press("alt+2", "y")
        app.tick_working()
        assert approval.answer.done()
        assert re.fullmatch(rf"2 CON-140 [{WORKING_FRAMES}] \d+s", tab_text(app, 1))


async def test_a_tab_says_finished_once_its_last_turn_has_ended_and_nothing_before_a_turn():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        _, gate = await start_a_turn(app, pilot)
        await app.add_session(ScriptedAgent(), "CON-1")
        gate.set()
        await pilot.pause()
        await pilot.pause()
        tabs = [tab_text(app, index) for index in range(3)]
        assert tabs == ["1 operator", "2 CON-140 finished", "3 CON-1"]
        gate.clear()
        await type_line(pilot, "more")
        assert "finished" not in tab_text(app, 1)


def watch_ticks(monkeypatch):
    """An event that each tick of the app's own spinner timer sets. Call before the app starts."""
    ticked = asyncio.Event()
    tick = SyntropyApp.tick_working

    def watched_tick(app):
        tick(app)
        ticked.set()

    monkeypatch.setattr(SyntropyApp, "tick_working", watched_tick)
    return ticked


async def next_tick(ticked):
    ticked.clear()
    await asyncio.wait_for(ticked.wait(), 5)


async def test_a_background_tab_moves_on_its_own(monkeypatch):
    ticked = watch_ticks(monkeypatch)
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await start_a_turn(app, pilot)
        await pilot.press("alt+1")
        first = tab_text(app, 1)
        await next_tick(ticked)
        assert tab_text(app, 1) != first


async def test_a_background_tab_moves_on_its_own_while_another_screen_is_open(monkeypatch):
    ticked = watch_ticks(monkeypatch)
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await start_a_turn(app, pilot)
        await pilot.press("alt+1")
        tab = app.query_one("#tabs").children[1]
        await app.push_screen(Screen())
        first = str(tab.render())
        await next_tick(ticked)
        assert str(tab.render()) != first


async def test_a_tick_without_a_tab_line_does_nothing():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test():
        # As at shutdown: the chat screen loses its widgets while the timer can still fire.
        await app.query_one("#tabs").remove()
        app.tick_working()


def watch_spinner(app, monkeypatch):
    """The pauses and resumes of the spinner timer from here on, the latest last."""
    calls = []
    for name in ("pause", "resume"):
        real = getattr(app.spinner, name)

        def watched(name=name, real=real):
            calls.append(name)
            real()

        monkeypatch.setattr(app.spinner, name, watched)
    return calls


async def test_the_spinner_stops_once_no_tab_is_running(monkeypatch):
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session, gate = await start_a_turn(app, pilot)
        await pilot.press("alt+1")
        calls = watch_spinner(app, monkeypatch)
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert not session.busy
        assert calls[-1] == "pause"
        assert tab_text(app, 1) == "2 CON-140 finished ●"


@pytest.mark.parametrize("closed_from", ["alt+1", "alt+2"], ids=["background", "on screen"])
async def test_the_spinner_stops_when_the_only_running_tab_is_closed(closed_from, monkeypatch):
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        session, _ = await start_a_turn(app, pilot)
        await pilot.press(closed_from)
        calls = watch_spinner(app, monkeypatch)
        await app.close_session(session)
        assert calls[-1] == "pause"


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


async def test_the_labels_shorten_when_the_whole_ones_do_not_fit_and_go_back_when_it_widens():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-140")
        await pilot.press("alt+2", "shift+tab")
        whole, short = ["1 operator", "2 CON-140 auto"], ["1 op", "2 140 »"]
        # The whole labels take 30 columns with their padding.
        for width, labels in [(30, whole), (29, short), (30, whole)]:
            await pilot.resize_terminal(width, 24)
            await pilot.pause()
            assert [tab_text(app, 0), tab_text(app, 1)] == labels


ITEMS = ["CON-140", "CON-141", "CON-142"]


OPERATOR_LABELS = {
    "idle": "1 op{auto}",
    "finished": "1 op{auto} finished",
    "unread": "1 op{auto} finished ●",
    "waits": "1 op{auto} waits",
}


@pytest.mark.parametrize("operator", OPERATOR_LABELS)
@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("state", ["waits", "finished"])
@pytest.mark.parametrize("items", [ITEMS, ["CON-1400", "CON-1401", "CON-1402"]])
async def test_three_item_tabs_keep_their_whole_short_labels_on_one_line(
    items, state, mode, operator
):
    gate = asyncio.Event()
    operator_gate = asyncio.Event()
    reply = Approval("Edit", "a.py", {}) if operator == "waits" else Say("done")
    app = SyntropyApp(ScriptedAgent(reply, gate=operator_gate))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press(*["shift+tab"] * (mode == "auto"))
        if operator != "idle":
            await type_line(pilot, "work")
        if operator == "finished":
            operator_gate.set()
            await pilot.pause()
        for number, key in enumerate(items, 2):
            reply = Approval("Edit", "a.py", {}) if state == "waits" else Say("done")
            await app.add_session(ScriptedAgent(reply, gate=gate), key)
            await pilot.press(f"alt+{number}", *["shift+tab"] * (mode == "auto"))
            await type_line(pilot, "work")
        if operator == "unread":
            operator_gate.set()
        else:
            await pilot.press("alt+1")
        if state == "finished":
            gate.set()
        await pilot.pause()
        await pilot.pause()
        auto = " »" * (mode == "auto")
        labels = [OPERATOR_LABELS[operator].format(auto=auto)]
        for number, key in enumerate(items, 2):
            # The tab on screen has been read.
            read = operator == "unread" and number == 4
            end = state if state == "waits" else "finished" + " ●" * (not read)
            labels.append(f"{number} {key.removeprefix('CON-')}{auto} {end}")
        tabs = app.query_one("#tabs").children
        assert [tab_text(app, index) for index in range(4)] == labels
        for tab, label in zip(tabs, labels, strict=True):
            assert tab.content_region.y == tabs[0].content_region.y
            assert tab.content_region.width == len(label) and tab.content_region.right <= 80


async def test_a_short_label_keeps_the_unread_dot_unless_the_tab_waits_for_you():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test(size=(30, 24)) as pilot:
        await app.add_session(ScriptedAgent(Say("done"), gate=gate), "CON-140")
        await app.add_session(ScriptedAgent(Approval("Edit", "a.py", {})), "CON-141")
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        await pilot.press("alt+3")
        await type_line(pilot, "work")
        await pilot.press("alt+1")
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert tab_text(app, 1) == "2 140 finished ●"
        assert tab_text(app, 2) == "3 141 waits"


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


async def test_switching_tabs_while_the_mode_is_switching_keeps_each_tabs_mode(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)  # no branch for the header to name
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


async def test_each_tab_brings_back_only_its_own_prompts():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one(PromptBox)
        await type_line(pilot, "first")
        await type_line(pilot, "second")
        await app.add_session(ScriptedAgent(), "CON-1")
        app.switch_to(1)
        await pilot.press("up")
        assert box.text == ""
        await type_line(pilot, "other")
        await pilot.press("up", "up")
        assert box.text == "other"
        box.clear()
        app.switch_to(0)
        await pilot.press("up")
        assert box.text == "second"


async def test_switching_tabs_while_recalling_starts_again_in_the_new_tab():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        box = app.query_one(PromptBox)
        await type_line(pilot, "first")
        await app.add_session(ScriptedAgent(), "CON-1")
        app.switch_to(1)
        await type_line(pilot, "other")
        app.switch_to(0)
        await pilot.press("up")
        app.switch_to(1)
        await pilot.press("up")
        assert box.text == "other"
        await pilot.press("down")
        assert box.text == "first"


@pytest.mark.parametrize("key", ["alt+1", "ctrl+pagedown"])
async def test_switching_to_the_tab_on_screen_keeps_the_draft(key):
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await type_line(pilot, "first")
        await pilot.press(*"draft", "up", key, "down")
        assert app.query_one(PromptBox).text == "draft"


async def test_switching_to_another_tab_and_back_keeps_the_draft():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await type_line(pilot, "first")
        await app.add_session(ScriptedAgent(), "CON-1")
        await pilot.press(*"draft", "up", "alt+2", "alt+1", "down")
        assert app.query_one(PromptBox).text == "draft"


async def test_a_closed_items_history_is_there_when_it_is_opened_again():
    app = SyntropyApp(ScriptedAgent(), new_agent=lambda item: ScriptedAgent())
    async with app.run_test() as pilot:
        await app.open_item("CON-1")
        await type_line(pilot, "hello")
        await app.close_session(app.active)
        await app.open_item("CON-1")
        await pilot.press("up")
        assert app.query_one(PromptBox).text == "hello"


async def run_and_quit(monkeypatch, tmp_path, *keys):
    """A run of syntropy that opens these items and is then quit."""
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        for key in keys:
            await open_item(app, pilot, key)


def open_tabs(app):
    return [session.name for session in app.sessions]


async def test_after_a_restart_the_item_tabs_are_back_in_order_and_the_operator_is_active(
    tmp_path, monkeypatch
):
    await run_and_quit(monkeypatch, tmp_path, "CON-2", "CON-1")
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert open_tabs(app) == ["operator", "CON-2", "CON-1"]
        assert app.active is app.operator
        assert [session.log.display for session in app.sessions] == [True, False, False]
        assert app.query_one("#tabs").children[0].has_class("active")
        assert app.query_one(PromptBox).has_focus


async def test_a_closed_tab_does_not_come_back_after_a_restart(tmp_path, monkeypatch):
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await open_item(app, pilot, "CON-1")
        await open_item(app, pilot, "CON-2")
        await app.close_session(app.sessions[1])
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert open_tabs(app) == ["operator", "CON-2"]


async def test_reopening_sends_nothing_until_the_person_does_and_then_carry_goes_first(
    tmp_path, monkeypatch
):
    await run_and_quit(monkeypatch, tmp_path, "CON-1", "CON-2")
    session_file(Path.cwd(), "CON-2").unlink()  # CON-1 keeps its conversation
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        kept, unkept = (session.agent for session in app.sessions[1:])
        for agent in (kept, unkept):
            assert not agent.client.connected
            assert agent.client.queries == []
        assert [session.prompts.qsize() for session in app.sessions[1:]] == [0, 0]
        await pilot.press("alt+2")
        await type_line(pilot, "hello")
        assert kept.client.queries == ["hello"]
        assert unkept.client.queries == []
        await pilot.press("alt+3")
        await type_line(pilot, "hi")
        assert unkept.client.queries == ["/conveyor:carry CON-2", "hi"]


async def test_a_reopened_tab_whose_conversation_is_gone_sends_carry_ahead_of_the_first_prompt(
    tmp_path, monkeypatch
):
    await run_and_quit(monkeypatch, tmp_path, "CON-1")
    session_file(Path.cwd(), "CON-1").write_text("gone")
    app = app_started_with(monkeypatch, tmp_path)
    monkeypatch.setattr("syntropy.agent.ClaudeSDKClient", ForgetfulClient)
    async with app.run_test() as pilot:
        await pilot.press("alt+2")
        await type_line(pilot, "hello")
        assert app.active.agent.client.queries == ["/conveyor:carry CON-1", "hello"]
        assert GONE_NOTICE in transcript(app)


async def test_the_new_flag_opens_no_item_tabs(tmp_path, monkeypatch):
    await run_and_quit(monkeypatch, tmp_path, "CON-1")
    app = app_started_with(monkeypatch, tmp_path, "--new")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert open_tabs(app) == ["operator"]


@pytest.mark.parametrize(
    "content",
    [b"[", b"\xff", b"7", None],
    ids=["cut off", "not text", "not a list", "a folder"],
)
async def test_an_unreadable_tab_file_opens_no_item_tabs_and_raises_nothing(
    tmp_path, monkeypatch, content
):
    await run_and_quit(monkeypatch, tmp_path, "CON-1")
    (saved,) = (tmp_path / "syntropy" / "tabs").iterdir()
    if content is None:
        saved.unlink()
        saved.mkdir()
    else:
        saved.write_bytes(content)
    app = app_started_with(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert open_tabs(app) == ["operator"]


def working_line(app):
    return str(app.query_one("#working").render())


async def test_the_queue_entries_that_are_not_prompts_are_not_counted():
    app = SyntropyApp(ScriptedAgent(Say("ok"), gate=asyncio.Event()))
    async with app.run_test() as pilot:
        await type_line(pilot, "one")
        app.active.prompts.put_nowait(None)
        app.active.prompts.put_nowait(FORGET)
        app.tick_working()
        assert "queued" not in working_line(app)
        await type_line(pilot, "two")
        assert working_line(app).endswith(" · 1 queued")


async def test_each_tab_shows_its_own_count_of_queued_prompts():
    gate = asyncio.Event()
    app = SyntropyApp(ScriptedAgent(Say("ok"), gate=gate))
    async with app.run_test() as pilot:
        await type_line(pilot, "one")
        await type_line(pilot, "two")
        await app.add_session(ScriptedAgent(Say("ok"), gate=gate), "CON-1")
        await pilot.press("alt+2")
        for prompt in ("one", "two", "three"):
            await type_line(pilot, prompt)
        assert working_line(app).endswith(" · 2 queued")
        await pilot.press("alt+1")
        assert working_line(app).endswith(" · 1 queued")
        await pilot.press("alt+2")
        assert working_line(app).endswith(" · 2 queued")
