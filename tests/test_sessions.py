import asyncio
import gc
import re
import time
import warnings
from pathlib import Path

import pytest
from claude_agent_sdk import ResultError
from test_agent import SdkClient
from test_chat import ScriptedAgent, transcript
from test_main import start
from textual.screen import Screen

from syntropy.agent import Approval, ClaudeAgent, Say, session_file
from syntropy.app import SyntropyApp
from syntropy.lines import WORKING_FRAMES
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


async def run_a_turn_in_a_second_tab(app, pilot, agent):
    """Send a prompt in a new tab and come back to the operator."""
    session = await app.add_session(agent, "CON-140")
    await pilot.press("alt+2")
    await type_line(pilot, "work")
    await pilot.press("alt+1")
    return session


async def test_a_tab_whose_turn_is_running_shows_a_spinner_and_the_seconds_it_has_run():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        issue = ScriptedAgent(Say("late"), gate=asyncio.Event())
        session = await run_a_turn_in_a_second_tab(app, pilot, issue)
        session.turn_started = time.monotonic() - 12.5
        app.tick_working()
        first = tab_text(app, 1)
        app.tick_working()
        second = tab_text(app, 1)
        assert re.fullmatch(f"2 CON-140 [{WORKING_FRAMES}] 12s", first)
        assert re.fullmatch(f"2 CON-140 [{WORKING_FRAMES}] 12s", second)
        assert first != second
        assert tab_text(app, 0) == "1 operator"


async def test_the_spinner_of_a_background_tab_moves_by_itself(monkeypatch):
    ticked = asyncio.Event()
    tick = SyntropyApp.tick_working

    def watched_tick(app):
        tick(app)
        ticked.set()

    monkeypatch.setattr(SyntropyApp, "tick_working", watched_tick)
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        issue = ScriptedAgent(Say("late"), gate=asyncio.Event())
        await run_a_turn_in_a_second_tab(app, pilot, issue)
        ticked.clear()
        await asyncio.wait_for(ticked.wait(), 5)


async def test_the_tabs_keep_ticking_while_another_screen_hides_the_chat():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        gate = asyncio.Event()
        await run_a_turn_in_a_second_tab(app, pilot, ScriptedAgent(Say("late"), gate=gate))
        await app.push_screen(Screen())
        app.tick_working()
        gate.set()
        await pilot.pause()
        await pilot.pause()
        await app.pop_screen()
        assert not app.sessions[1].busy


async def test_a_tab_with_an_unanswered_approval_card_says_it_waits_for_you():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        approval = Approval("Edit", "a.py", {})
        await run_a_turn_in_a_second_tab(app, pilot, ScriptedAgent(approval))
        assert tab_text(app, 1) == "2 CON-140 waits for you ●"
        await pilot.press("alt+2")
        assert tab_text(app, 1) == "2 CON-140 waits for you"
        await pilot.press("y")
        await pilot.pause()
        await pilot.pause()
        assert tab_text(app, 1) == "2 CON-140 finished"


async def test_a_tab_whose_last_turn_has_ended_says_finished():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        gate = asyncio.Event()
        session = await app.add_session(ScriptedAgent(Say("reply"), gate=gate), "CON-140")
        assert tab_text(app, 1) == "2 CON-140"  # no turn has run yet
        await pilot.press("alt+2")
        await type_line(pilot, "work")
        await pilot.press("alt+1")
        gate.set()
        await pilot.pause()
        await pilot.pause()
        assert tab_text(app, 1) == "2 CON-140 finished ●"
        await pilot.press("alt+2")
        assert tab_text(app, 1) == "2 CON-140 finished"
        gate.clear()
        await type_line(pilot, "more")
        assert re.fullmatch(f"2 CON-140 [{WORKING_FRAMES}] 0s", tab_text(app, 1))
        assert session.busy


async def open_three_waiting_item_tabs(app, pilot):
    """Leave the operator and three item tabs each with an unanswered card."""
    await type_line(pilot, "work")
    for number, key in enumerate(["CON-1001", "CON-1002", "CON-1003"], 2):
        await app.add_session(ScriptedAgent(Approval("Edit", "a.py", {})), key)
        await pilot.press(f"alt+{number}")
        await type_line(pilot, "work")
    await pilot.press("alt+1")
    await pilot.pause()


def labels_cut_off(app, width):
    """The tab labels that do not show whole on the tab line."""
    tabs = app.query_one("#tabs")
    assert tabs.size.height == 1
    return [
        str(tab.render())
        for tab in tabs.children
        if tab.content_region.right > width
        or tab.content_region.height != 1
        or tab.content_region.width < len(str(tab.render()))
    ]


async def test_the_labels_stay_on_one_line_with_three_item_tabs_at_80_columns():
    app = SyntropyApp(ScriptedAgent(Approval("Edit", "a.py", {})))
    async with app.run_test(size=(80, 24)) as pilot:
        await open_three_waiting_item_tabs(app, pilot)
        assert labels_cut_off(app, 80) == []
        for session in app.sessions:
            session.mode = "auto"
        app.refresh_tabs()
        await pilot.pause()
        assert labels_cut_off(app, 80) == []
        assert [tab_text(app, n) for n in range(4)] == [
            "op» waits for you",
            "1001» waits for you",
            "1002» waits for you",
            "1003» waits for you",
        ]


async def test_a_narrow_tab_line_marks_the_finished_tabs_not_yet_read():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test(size=(80, 24)) as pilot:
        for number, key in enumerate(["CON-1001", "CON-1002", "CON-1003"], 2):
            gate = asyncio.Event()
            await app.add_session(ScriptedAgent(Say("reply"), gate=gate), key)
            await pilot.press(f"alt+{number}")
            await type_line(pilot, "work")
            await pilot.press("alt+1")
            gate.set()  # the turn ends unread
            await pilot.pause()
        await pilot.pause()
        await pilot.pause()
        assert [tab_text(app, n) for n in range(1, 4)] == [
            "1001 finished ●",
            "1002 finished ●",
            "1003 finished ●",
        ]
        assert labels_cut_off(app, 80) == []


async def test_the_tab_labels_are_whole_again_once_the_terminal_is_wide_enough():
    app = SyntropyApp(ScriptedAgent(Approval("Edit", "a.py", {})))
    async with app.run_test(size=(80, 24)) as pilot:
        await open_three_waiting_item_tabs(app, pilot)
        await pilot.resize_terminal(120, 24)
        await pilot.pause()
        assert tab_text(app, 1) == "2 CON-1001 waits for you ●"
        assert labels_cut_off(app, 120) == []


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
