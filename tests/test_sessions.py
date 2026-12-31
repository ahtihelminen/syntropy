import asyncio
import gc
import warnings

from test_chat import ScriptedAgent, transcript

from syntropy.agent import Approval, Say
from syntropy.app import SyntropyApp
from syntropy.prompt_box import PromptBox


async def type_line(pilot, text):
    await pilot.press(*text, "enter")
    await pilot.pause()
    await pilot.pause()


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
