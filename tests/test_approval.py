import pytest
from claude_agent_sdk import PermissionResultDeny
from test_agent import questioning_agent
from test_chat import ScriptedAgent, transcript
from test_morning_screen import NIGHT, NightRunner
from textual.screen import Screen
from textual.widgets._toast import Toast

from syntropy.agent import Approval, Say
from syntropy.app import SyntropyApp
from syntropy.approval import ApprovalCard, preview
from syntropy.client import Client
from syntropy.prompt_box import PromptBox

EDIT = {"file_path": "a.py", "old_string": "x = 1\ny = 2", "new_string": "x = 3"}


def test_an_edit_preview_shows_removed_and_added_lines():
    assert preview("Edit", EDIT) == ["a.py", "- x = 1", "- y = 2", "+ x = 3"]


def test_a_multi_part_edit_preview_shows_every_part():
    edits = [
        {"old_string": "x = 1", "new_string": "x = 2"},
        {"old_string": "y = 1", "new_string": "y = 2\nz = 3"},
    ]
    lines = preview("MultiEdit", {"file_path": "a.py", "edits": edits})
    assert lines == ["a.py", "- x = 1", "+ x = 2", "- y = 1", "+ y = 2", "+ z = 3"]


def test_an_unknown_tool_preview_shows_one_line_per_field():
    fields = {"notebook_path": "n.ipynb", "edit_mode": "insert", "new_source": "a\nb"}
    assert preview("NotebookEdit", fields) == [
        "notebook_path: n.ipynb",
        "edit_mode: insert",
        "new_source: a",
        "b",
    ]


def test_the_existing_edit_command_and_cut_previews_still_pass():
    test_an_edit_preview_shows_removed_and_added_lines()
    test_a_long_preview_is_cut_with_a_count_of_hidden_lines()
    test_a_command_preview_is_the_command_itself()


def test_a_long_preview_is_cut_with_a_count_of_hidden_lines():
    lines = preview("Write", {"file_path": "a.py", "content": "\n".join("abcdefghij")}, limit=4)
    assert lines == ["a.py", "+ a", "+ b", "+ c", "… 7 more lines"]


def test_a_truncated_edit_shows_both_removed_and_added_lines():
    edit = {"file_path": "a.py", "old_string": "a\nb\nc\nd\ne", "new_string": "f\ng\nh"}
    lines = preview("Edit", edit, limit=5)
    assert lines == ["a.py", "- a", "- b", "+ f", "+ g", "… 4 more lines"]


def test_a_truncated_edit_gives_the_room_one_side_leaves_to_the_other():
    edit = {"file_path": "a.py", "old_string": "a\nb\nc\nd\ne", "new_string": "f"}
    lines = preview("Edit", edit, limit=5)
    assert lines == ["a.py", "- a", "- b", "- c", "+ f", "… 2 more lines"]


def test_a_command_preview_is_the_command_itself():
    assert preview("Bash", {"command": "rm -rf build"}) == ["rm -rf build"]


def test_a_blank_command_with_a_file_path_is_previewed_as_a_command():
    lines = preview("T", {"file_path": "a", "command": "\n" * 12})
    assert lines == [*[""] * 8, "… 4 more lines"]


def test_a_command_with_a_file_path_keeps_its_first_lines_in_order():
    command = "\n".join("abbcdefghijk")
    lines = preview("T", {"file_path": "a", "command": command})
    assert lines == [*"abbcdefg", "… 4 more lines"]


async def asking_app():
    approval = Approval("Edit", "a.py", EDIT)
    agent = ScriptedAgent(Say("before"), approval, Say("after"))
    app = SyntropyApp(agent)
    app.focus_mode = False
    return approval, agent, app


async def ask(pilot):
    await pilot.press(*"go", "enter")
    await pilot.pause()


async def test_an_approval_card_is_shown_and_y_allows():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert len(app.query(ApprovalCard)) == 1
        assert agent.answers == []
        assert transcript(app) == ["> go", "before"]
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]
        assert transcript(app) == ["> go", "before", "✓ allowed Edit a.py", "after"]
        assert not app.query(ApprovalCard)


async def test_n_denies_and_the_card_becomes_a_denied_line():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("n")
        await pilot.pause()
        assert agent.answers[0][0] is False
        assert "✗ denied Edit a.py" in transcript(app)
        assert not app.query(ApprovalCard)


async def test_typing_in_the_input_does_not_answer_the_card():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        app.query_one(PromptBox).focus()
        await pilot.press("y", "n")
        assert agent.answers == []
        assert app.query_one(PromptBox).text == "yn"


async def test_the_card_takes_focus_when_shown():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert isinstance(app.focused, ApprovalCard)


async def ask_while_typing(pilot, app):
    app.operator.prompts.put_nowait("go")
    box = app.query_one(PromptBox)
    box.insert("tr")  # insert, not assign, so the cursor ends up after the text
    await pilot.pause()


async def test_a_new_card_leaves_the_typed_text_and_its_focus_alone():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask_while_typing(pilot, app)
        assert len(app.query(ApprovalCard)) == 1
        assert app.focused is app.query_one(PromptBox)
        await pilot.press("y", "n")
        assert app.query_one(PromptBox).text == "tryn"
        assert not approval.answer.done()


def hint(app):
    return str(app.query_one(".card-hint").render())


async def test_r_on_a_card_takes_a_reason_in_the_prompt_box_and_enter_denies_with_it():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        box = app.query_one(PromptBox)
        usual = box.placeholder
        await pilot.press("r")
        assert app.focused is box
        assert "reason for the denial" in str(box.placeholder)
        assert not approval.answer.done()
        await pilot.press(*"/no", "enter")
        await pilot.pause()
        assert agent.answers == [(False, "/no")]
        assert "✗ denied Edit a.py · /no" in transcript(app)
        assert not app.query(ApprovalCard)
        assert box.text == ""
        assert box.placeholder == usual
        assert agent.prompts == ["go"]
        await pilot.press(*"next", "enter")
        await pilot.pause()
        assert agent.prompts == ["go", "next"]


async def test_escape_while_typing_the_reason_returns_to_the_unanswered_card():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        box = app.query_one(PromptBox)
        usual = box.placeholder
        await pilot.press("r", *"no", "escape")
        await pilot.pause()
        assert app.focused is app.query_one(ApprovalCard)
        assert not approval.answer.done()
        assert agent.interrupts == 0
        assert box.text == ""
        assert box.placeholder == usual
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]


async def test_n_still_denies_at_once():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("n")
        await pilot.pause()
        assert agent.answers == [(False, "The person denied this change.")]
        assert not app.query(ApprovalCard)


async def test_the_denied_line_carries_the_typed_reason():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("r", *"use b.py", "enter")
        await pilot.pause()
        assert "✗ denied Edit a.py · use b.py" in transcript(app)


@pytest.mark.parametrize("keys", [["n"], ["r", "enter"], ["r", "space", "enter"]])
async def test_a_denial_without_a_reason_leaves_the_denied_line_as_it_was(keys):
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press(*keys)
        await pilot.pause()
        assert "✗ denied Edit a.py" in transcript(app)
        assert agent.answers == [(False, "The person denied this change.")]


async def test_with_focus_on_the_denied_line_with_a_typed_reason_is_shown():
    approval, agent, app = await asking_app()
    app.focus_mode = True
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("r", *"use b.py", "enter")
        await pilot.pause()
        assert "✗ denied Edit a.py · use b.py" in transcript(app)


@pytest.mark.parametrize("keys", [["n"], ["r", "enter"], ["r", "space", "enter"]])
async def test_with_focus_on_a_denial_without_a_reason_leaves_no_denied_line(keys):
    approval, agent, app = await asking_app()
    app.focus_mode = True
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press(*keys)
        await pilot.pause()
        assert agent.answers == [(False, "The person denied this change.")]
        assert transcript(app) == ["> go", "before", "after"]


async def test_the_hint_names_r_and_while_the_reason_is_typed_says_how_to_send_and_go_back():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert "r deny with reason" in hint(app)
        await pilot.press("r", *"no")
        await pilot.pause()
        assert hint(app) == "enter send the reason · esc back to the card"
        await pilot.press("escape")
        await pilot.pause()
        assert hint(app) == "y allow · n deny · r deny with reason"


@pytest.mark.parametrize("ending", ["enter", "escape"])
async def test_a_draft_comes_back_after_the_reason(ending):
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask_while_typing(pilot, app)
        box = app.query_one(PromptBox)
        await pilot.press("ctrl+o", "r")
        assert box.text == ""
        await pilot.press(*"no", ending)
        await pilot.pause()
        assert box.text == "tr"
        box.focus()
        await pilot.press("y")
        assert box.text == "try"  # the cursor is at the end


@pytest.mark.parametrize("ending", ["enter", "escape"])
async def test_a_draft_set_aside_while_browsing_history_comes_back_after_the_reason(ending):
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        box = app.query_one(PromptBox)
        box.focus()
        await pilot.press(*"draft", "up")
        assert box.text == "go"
        await pilot.press("ctrl+o", "r", *"no", ending)
        await pilot.pause()
        assert box.text == "go"
        box.focus()
        await pilot.press("down")
        assert box.text == "draft"


async def test_a_newly_arriving_card_does_not_take_focus_from_the_reason():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("r")
        await app.operator.show(ApprovalCard(Approval("Edit", "a.py", EDIT), app.operator))
        await pilot.pause()
        assert app.focused is app.query_one(PromptBox)
        await pilot.press("y", "n")
        assert app.query_one(PromptBox).text == "yn"


@pytest.mark.parametrize("leave", ["switch tabs", "card closed"])
async def test_leaving_the_card_stops_asking_for_its_reason(leave):
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        other = ScriptedAgent()
        await app.add_session(other, "CON-140")
        box = app.query_one(PromptBox)
        usual = box.placeholder
        await pilot.press("r", *"no")
        if leave == "switch tabs":
            await pilot.press("alt+2")
        else:
            app.operator.deny_pending_approvals()
        await pilot.pause()
        assert box.placeholder == usual
        assert box.text == ""
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert "hi" in (other if leave == "switch tabs" else agent).prompts


async def test_a_reason_starting_with_a_slash_lists_no_commands():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("r", *"/c")
        await pilot.pause()
        assert not app.query_one("#suggestions").display


async def test_tab_leaves_a_reason_starting_with_a_slash_as_typed():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("r", *"/c")
        await pilot.pause()
        await pilot.press("tab")
        assert app.query_one(PromptBox).text == "/c"


async def test_a_command_draft_lists_its_suggestions_again_after_the_reason_is_left():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        app.operator.prompts.put_nowait("go")
        app.query_one(PromptBox).insert("/c")
        await pilot.pause()
        await pilot.press("ctrl+o", "r")
        await pilot.pause()
        assert not app.query_one("#suggestions").display
        await pilot.press("escape")
        await pilot.pause()
        assert app.focused is app.query_one(ApprovalCard)
        assert app.query_one("#suggestions").display


async def test_ctrl_o_reaches_a_waiting_card_from_the_prompt_box():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask_while_typing(pilot, app)
        assert hint(app) == "ctrl+o to answer · y allow · n deny · r deny with reason"
        await pilot.press("ctrl+o")
        assert isinstance(app.focused, ApprovalCard)
        assert hint(app) == "y allow · n deny · r deny with reason"
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]
        await pilot.press("y")
        assert app.query_one(PromptBox).text == "try"


async def test_a_card_left_for_the_prompt_box_names_the_key_again():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        app.query_one(PromptBox).focus()
        await pilot.pause()
        assert hint(app) == "ctrl+o to answer · y allow · n deny · r deny with reason"


async def test_ctrl_o_on_another_screen_does_not_reach_a_hidden_card():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask_while_typing(pilot, app)
        app.push_screen(Screen())
        await pilot.pause()
        await pilot.press("ctrl+o", "y")
        app.pop_screen()
        await pilot.pause()
        await pilot.press("y")
        assert not approval.answer.done()
        assert app.query_one(PromptBox).text == "try"


def notices(app):
    return [str(toast.render()) for toast in app.screen.query(Toast)]


async def ask_behind_another_screen(pilot, app, session):
    app.push_screen(Screen())
    session.prompts.put_nowait("go")
    await pilot.pause()


async def test_a_card_behind_another_screen_is_announced_once():
    approval, agent, app = await asking_app()
    async with app.run_test(notifications=True) as pilot:
        await ask_behind_another_screen(pilot, app, app.operator)
        assert notices(app) == ["operator waits for approval"]


async def test_the_notice_names_the_tab_that_waits():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test(notifications=True) as pilot:
        session = await app.add_session(ScriptedAgent(Approval("Edit", "a.py", EDIT)), "CON-140")
        await ask_behind_another_screen(pilot, app, session)
        assert notices(app) == ["CON-140 waits for approval"]


async def accept_a_morning_card(pilot):
    await pilot.press(*"/morning", "enter")
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


def morning_app():
    approval = Approval("Edit", "a.py", EDIT)
    agent = ScriptedAgent(approval)
    client = Client(runner=NightRunner(NIGHT), environ={})
    return approval, agent, SyntropyApp(agent, client=client)


async def test_escape_leads_from_the_notice_to_the_undecided_card():
    approval, agent, app = morning_app()
    async with app.run_test(notifications=True) as pilot:
        await accept_a_morning_card(pilot)
        assert notices(app) == ["operator waits for approval"]
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert not approval.answer.done()
        assert agent.interrupts == 0
        assert app.focused is app.query_one(ApprovalCard)
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]


async def test_the_notice_does_not_follow_to_the_chat():
    approval, agent, app = morning_app()
    async with app.run_test(notifications=True) as pilot:
        await accept_a_morning_card(pilot)
        await pilot.press("escape")
        await pilot.pause()
        assert notices(app) == []


async def test_a_card_that_arrives_on_the_chat_brings_no_notice():
    approval, agent, app = await asking_app()
    async with app.run_test(notifications=True) as pilot:
        await ask(pilot)
        session = await app.add_session(ScriptedAgent(Approval("Edit", "a.py", EDIT)), "CON-140")
        session.prompts.put_nowait("go")
        await pilot.pause()
        assert len(app.query(ApprovalCard)) == 2
        assert notices(app) == []


async def test_switching_to_a_waiting_card_leaves_typed_text_and_its_focus_alone():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await app.add_session(ScriptedAgent(), "CON-140")
        await ask_while_typing(pilot, app)
        await pilot.press("alt+2", "alt+1", "y")
        assert app.query_one(PromptBox).text == "try"
        assert not approval.answer.done()


async def ask_in_a_background_tab(pilot, app):
    approval = Approval("Bash", "rm -rf build", {"command": "rm -rf build"})
    session = await app.add_session(ScriptedAgent(approval), "CON-140")
    session.prompts.put_nowait("go")
    await pilot.pause()
    return approval, session


async def test_a_card_in_a_background_tab_takes_no_focus_and_no_keys():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        approval, session = await ask_in_a_background_tab(pilot, app)
        assert session.waiting_card()
        assert session.attention
        assert app.focused is app.query_one(PromptBox)
        await pilot.press("y", "n")
        assert app.query_one(PromptBox).text == "yn"
        assert not approval.answer.done()


async def test_switching_to_the_tab_of_a_waiting_card_focuses_it_and_y_allows():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        approval, session = await ask_in_a_background_tab(pilot, app)
        await pilot.press("alt+2")
        await pilot.pause()
        assert app.focused is session.waiting_card()
        await pilot.press("y")
        await pilot.pause()
        assert approval.answer.result() == (True, "")


async def test_a_background_card_leaves_the_visible_card_focused():
    visible, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        card = app.focused
        hidden, session = await ask_in_a_background_tab(pilot, app)
        assert app.focused is card
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]
        assert not hidden.answer.done()


@pytest.mark.parametrize("key", ["y", "n"])
async def test_the_input_regains_focus_after_the_answer(key):
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert isinstance(app.focused, ApprovalCard)
        await pilot.press(key)
        await pilot.pause()
        assert isinstance(app.focused, PromptBox)


class EndsWithoutWaiting(ScriptedAgent):
    """A reply that ends while its approvals are still pending."""

    async def ask(self, prompt):
        for event in self.events:
            yield event


async def test_a_background_reply_ending_leaves_the_visible_card_focused():
    visible, agent, app = await asking_app()
    hidden = Approval("Bash", "rm -rf build", {"command": "rm -rf build"})
    async with app.run_test() as pilot:
        await ask(pilot)
        card = app.focused
        session = await app.add_session(EndsWithoutWaiting(hidden), "CON-140")
        session.prompts.put_nowait("go")
        await pilot.pause()
        assert hidden.answer.result()[0] is False
        assert app.focused is card
        await pilot.press("y")
        await pilot.pause()
        assert agent.answers == [(True, "")]


async def test_closing_a_tab_with_a_card_leaves_focus_on_the_operators_card():
    visible, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        card = app.focused
        await app.add_session(ScriptedAgent(), "CON-140")
        await pilot.press("alt+2")
        closing = Approval("Bash", "rm -rf build", {"command": "rm -rf build"})
        app.active.agent.events = (closing,)
        app.active.prompts.put_nowait("go")
        await pilot.pause()
        assert app.focused is app.active.waiting_card()
        app.query_one(PromptBox).focus()
        await pilot.press(*"/close", "enter")
        await pilot.pause()
        assert app.active is app.operator
        assert closing.answer.result()[0] is False
        assert app.focused is card
        assert not visible.answer.done()


class AsksOnlyInManualMode(ScriptedAgent):
    async def ask(self, prompt):
        if self.mode == "manual":
            approval = Approval("Edit", "a.py", EDIT)
            yield approval
            await approval.answer
        yield Say("done")


async def test_the_card_appears_in_manual_mode_and_not_in_auto_mode():
    app = SyntropyApp(AsksOnlyInManualMode())
    async with app.run_test() as pilot:
        await ask(pilot)
        assert len(app.query(ApprovalCard)) == 1
        await pilot.press("y")
        await pilot.pause()
        await pilot.press("shift+tab")
        await ask(pilot)
        assert not app.query(ApprovalCard)
        assert transcript(app)[-1] == "done"


async def test_the_key_hint_is_its_own_line_below_the_preview():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert str(app.query_one(".card-title").render()) == "Edit"
        assert str(app.query_one(".card-hint").render()) == "y allow · n deny · r deny with reason"


LONG_EDIT = {"file_path": "a.py", "old_string": "a\nb\nc\nd\ne", "new_string": "f\ng\nh\ni\nj"}
EVERY_LINE = ["a.py", "- a", "- b", "- c", "- d", "- e", "+ f", "+ g", "+ h", "+ i", "+ j"]


def long_app():
    return SyntropyApp(ScriptedAgent(Approval("Edit", "a.py", LONG_EDIT)))


def card_lines(app):
    return [str(line.render()) for line in app.query(".card-line")]


async def test_e_on_a_focused_card_shows_every_line_and_the_hint_drops_the_key():
    app = long_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        assert card_lines(app)[-1] == "… 3 more lines"
        assert hint(app) == "e every line · y allow · n deny · r deny with reason"
        await pilot.press("e")
        await pilot.pause()
        assert card_lines(app) == EVERY_LINE
        assert len(app.query(".card-line.removed")) == 5
        assert len(app.query(".card-line.added")) == 5
        assert hint(app) == "y allow · n deny · r deny with reason"
        assert isinstance(app.focused, ApprovalCard)


async def test_the_hint_of_a_cut_card_left_for_the_prompt_box_names_every_key():
    app = long_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        app.query_one(PromptBox).focus()
        await pilot.pause()
        keys = "e every line · y allow · n deny · r deny with reason"
        assert hint(app) == f"ctrl+o to answer · {keys}"
        await pilot.press("e")
        assert app.query_one(PromptBox).text == "e"
        assert card_lines(app)[-1] == "… 3 more lines"
        await pilot.press("ctrl+o", "e")
        app.query_one(PromptBox).focus()
        await pilot.pause()
        assert hint(app) == "ctrl+o to answer · y allow · n deny · r deny with reason"


async def test_escape_denies_a_pending_approval_and_removes_the_card():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("escape")
        await pilot.pause()
        assert agent.answers[0][0] is False
        assert agent.interrupts == 1
        assert not app.query(ApprovalCard)
        assert transcript(app)[-1] == "stopped"


def question_app(mode="manual"):
    agent = questioning_agent(mode)
    return agent, SyntropyApp(agent)


@pytest.mark.parametrize("mode", ["manual", "auto"])
async def test_a_question_card_shows_each_question_with_numbered_options(mode):
    agent, app = question_app(mode)
    async with app.run_test() as pilot:
        await ask(pilot)
        assert card_lines(app) == [
            "Which database?",
            "  1. SQLite · a file",
            "  2. Postgres",
            "Which port?",
            "  1. 5432",
            "  2. 6543",
        ]
        assert isinstance(app.focused, ApprovalCard)
        assert hint(app) == "1-2 pick · esc deny"
        app.query_one(PromptBox).focus()
        await pilot.pause()
        assert hint(app) == "ctrl+o to answer · 1-2 pick · esc deny"


@pytest.mark.parametrize("mode", ["manual", "auto"])
async def test_a_number_key_picks_an_option_and_moves_to_the_next_question(mode):
    agent, app = question_app(mode)
    app.focus_mode = False
    async with app.run_test() as pilot:
        await ask(pilot)
        assert str(app.query_one(".card-line.current").render()) == "Which database?"
        await pilot.press("2")
        await pilot.pause()
        assert card_lines(app) == [
            "Which database? → Postgres",
            "Which port?",
            "  1. 5432",
            "  2. 6543",
        ]
        assert str(app.query_one(".card-line.current").render()) == "Which port?"
        assert hint(app) == "1-2 pick · esc deny"
        await pilot.press("1")
        await pilot.pause()
        assert not app.query(ApprovalCard)
        assert isinstance(app.focused, PromptBox)
        record = "✓ allowed AskUserQuestion Which database? → Postgres · Which port? → 5432"
        assert record in transcript(app)


@pytest.mark.parametrize("focus_mode", [False, True])
async def test_the_record_of_answered_questions_shows_each_chosen_label(focus_mode):
    agent, app = question_app()
    app.focus_mode = focus_mode
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("2", "1")
        await pilot.pause()
        record = "✓ allowed AskUserQuestion Which database? → Postgres · Which port? → 5432"
        assert record in transcript(app)


async def test_keys_that_name_no_option_leave_the_question_unanswered():
    agent, app = question_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("3", "0", "y", "n", "e")
        await pilot.pause()
        assert agent.client.results == []
        assert card_lines(app)[0] == "Which database?"


async def test_a_number_pressed_after_the_last_answer_is_ignored():
    agent, app = question_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        card = app.query_one(ApprovalCard)
        await pilot.press("1", "1")
        card.action_pick(1)
        await pilot.pause()
        assert agent.client.results[0].updated_input["answers"] == {
            "Which database?": "SQLite",
            "Which port?": "5432",
        }


async def test_escape_on_a_question_card_denies_the_call():
    agent, app = question_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("1", "escape")
        await pilot.pause()
        assert isinstance(agent.client.results[0], PermissionResultDeny)
        assert not app.query(ApprovalCard)


async def test_a_number_key_does_not_answer_another_tools_card():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        await pilot.press("1")
        await pilot.pause()
        assert not approval.answer.done()
        assert len(app.query(ApprovalCard)) == 1


async def test_answering_an_approval_twice_is_harmless():
    approval = Approval("Edit", "a.py", EDIT)
    approval.allow()
    approval.deny("too late")
    assert approval.answer.result() == (True, "")
    cancelled = Approval("Edit", "a.py", EDIT)
    cancelled.answer.cancel()
    cancelled.allow()


async def test_clear_with_a_pending_card_denies_it_and_the_next_prompt_is_answered():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        app.query_one(PromptBox).focus()
        await pilot.press(*"/clear", "enter")
        await pilot.pause()
        assert agent.answers[0][0] is False
        assert not app.query(ApprovalCard)
        assert not app.has_class("busy")
        await pilot.press(*"again", "enter")
        await pilot.pause()
        assert agent.prompts == ["go", "again"]


async def test_a_card_does_not_outlive_its_reply():
    approval = Approval("Edit", "a.py", EDIT)

    class Unwaiting(ScriptedAgent):
        async def ask(self, prompt):
            yield approval

    app = SyntropyApp(Unwaiting())
    async with app.run_test() as pilot:
        await ask(pilot)
        assert approval.answer.result()[0] is False
        assert not app.query(ApprovalCard)


async def test_quitting_denies_a_pending_approval():
    approval, agent, app = await asking_app()
    async with app.run_test() as pilot:
        await ask(pilot)
        app.query_one(PromptBox).focus()
        await pilot.press(*"/quit", "enter")
        await pilot.pause()
    assert approval.answer.result()[0] is False
