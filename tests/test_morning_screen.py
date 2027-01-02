import asyncio
import json
from pathlib import Path

import pytest
from test_chat import ScriptedAgent, transcript
from test_client import RecordingRunner
from textual.color import Color

from syntropy.app import SyntropyApp
from syntropy.client import Client
from syntropy.item_screen import ItemScreen
from syntropy.morning_screen import MorningScreen
from syntropy.prompt_box import PromptBox

NIGHT = json.loads((Path(__file__).parent / "fixtures" / "night.json").read_text())
EMPTY_NIGHT = {**NIGHT, "waiting": []}


def app_reading(runner):
    return SyntropyApp(ScriptedAgent(), client=Client(runner=runner, environ={}))


class NightRunner(RecordingRunner):
    """Replies to the report command with the night and to the issues command with the issues."""

    def __init__(self, night, issues=()):
        super().__init__()
        self.outputs = {"report": json.dumps(night), "issues": json.dumps(list(issues))}

    async def __call__(self, args):
        self.calls.append(args)
        if args[1] not in self.outputs:
            return 1, "", "no reply"
        return 0, self.outputs[args[1]], ""


def app_with(night, issues=()):
    return app_reading(NightRunner(night, issues))


def failing_app():
    return app_reading(RecordingRunner(exit_code=1, stderr="the report\nsaid [/no]"))


async def open_morning(pilot):
    await pilot.press(*"/morning", "enter")
    await pilot.pause()


def screen_text(app):
    return "\n".join(str(widget.render()) for widget in app.screen.query("Static"))


async def test_morning_shows_the_first_card_of_the_night():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert runner.calls == [
            ["conveyor", "report", "--since", "24h", "--json"],
            ["conveyor", "issues", "--json"],
            ["conveyor", "job", "231", "--json"],
        ]
        assert screen_text(app).splitlines() == [
            "last 24h · 37 runs · $18.40",
            "Handed back",
            "CON-380  Keep the log open across restarts",
            "The gate failed twice on [/test_log].",
            "Narrow the item to the [bold] writer and queue it again.",
            "1 of 3",
            "3 still to decide",
            "4 merged · 0 in the inbox",
            "enter accept · s skip · d defer · t say · n/p move · u reload · o job · esc back",
        ]


def shown(app, name):
    return str(app.screen.query_one(f"#{name}").render())


async def test_morning_with_a_window_reads_the_report_since_then():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await pilot.press(*"/morning 7d", "enter")
        await pilot.pause()
        assert runner.calls[0] == ["conveyor", "report", "--since", "7d", "--json"]
        assert isinstance(app.screen, MorningScreen)


async def test_the_headline_names_the_window():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await pilot.press(*"/morning 7d", "enter")
        await pilot.pause()
        assert shown(app, "headline") == "last 7d · 37 runs · $18.40"


async def test_morning_says_it_is_reading_until_the_report_arrives():
    arrived = asyncio.Event()

    runner = NightRunner(NIGHT)

    async def slow(args):
        await arrived.wait()
        return await runner(args)

    app = app_reading(slow)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert screen_text(app) == "Reading the night…\nesc back"
        arrived.set()
        await pilot.pause()
        assert shown(app, "card-position") == "1 of 3"


async def test_escape_leaves_while_the_night_is_still_being_read():
    async def never(args):
        await asyncio.Event().wait()

    app = app_reading(never)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, MorningScreen)


async def test_morning_shows_the_error_of_a_failing_report_command():
    app = failing_app()
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert screen_text(app).splitlines() == [
            "`conveyor report --since 24h --json` exited with 1: the report said [/no]",
            "esc back",
        ]


async def test_morning_shows_an_error_for_a_report_without_a_cost_and_esc_goes_back():
    app = app_with({**NIGHT, "cost_usd": None})
    async with app.run_test() as pilot:
        await open_morning(pilot)
        message = shown(app, "night-message")
        assert message.startswith(
            "`conveyor report --since 24h --json` printed a report that could not be read"
        )
        assert "cost_usd is not a number" in message
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, MorningScreen)


async def test_the_screen_names_the_card_keys_when_a_card_is_shown():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        keys = "enter accept · s skip · d defer · t say · n/p move · u reload · o job · esc back"
        assert str(hint.render()) == keys
        assert app.screen.region.contains_region(hint.region) and hint.region.area


async def test_the_key_line_names_t_and_wraps_rather_than_cut_the_longest_line():
    app = app_with(NIGHT, [issue("CON-380", "Keep the log", None)])
    async with app.run_test(size=(80, 24)) as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        keys = (
            "enter accept · s skip · d defer · t say · n/p move · u reload · o job · v view"
            " · esc back"
        )
        assert str(hint.render()) == keys
        assert hint.region.height == 2
        assert app.screen.region.contains_region(hint.region)


async def test_u_reads_the_report_again_and_the_key_line_names_it():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert "u reload" in str(app.screen.query_one(".key-hint").render())
        runner.outputs["report"] = json.dumps({**NIGHT, "waiting": NIGHT["waiting"][1:]})
        runner.calls.clear()
        await pilot.press("u")
        await pilot.pause()
        assert runner.calls[:2] == [
            ["conveyor", "report", "--since", "24h", "--json"],
            ["conveyor", "issues", "--json"],
        ]
        assert shown(app, "card-name").startswith("CON-381")
        assert shown(app, "card-position") == "1 of 2"


async def reload_queue(pilot):
    await pilot.press("u")
    await pilot.pause()


async def test_u_keeps_each_choice_and_a_deferred_card_waits_until_the_queue_is_opened_again():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "s", "d")
        await reload_queue(pilot)
        assert shown(app, "still-to-decide") == "Queue clear."
        places = []
        await pilot.press("p", "p")
        for _ in range(3):
            places.append(shown(app, "card-position"))
            await pilot.press("n")
        assert places == ["1 of 3 · accepted", "2 of 3 · skipped", "3 of 3 · deferred"]
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "3 of 3"
        assert shown(app, "still-to-decide") == "1 still to decide"


async def test_u_stays_on_the_card_on_screen_when_it_is_still_listed():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    first, second, third = NIGHT["waiting"]
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("n")
        runner.outputs["report"] = json.dumps({**NIGHT, "waiting": [third, first, second]})
        await reload_queue(pilot)
        assert shown(app, "card-name").startswith("CON-381")
        assert shown(app, "card-position") == "3 of 3"


async def test_a_failing_reload_keeps_the_queue_and_says_the_error():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        before = screen_text(app)
        del runner.outputs["report"]
        await reload_queue(pilot)
        assert screen_text(app) == before
        [said] = app._notifications
        assert said.message == "`conveyor report --since 24h --json` exited with 1: no reply"
        assert not said.markup


async def test_enter_s_and_d_mark_each_card_and_clear_the_queue():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        assert shown(app, "card-position") == "2 of 3"
        assert shown(app, "still-to-decide") == "2 still to decide"
        await pilot.press("s")
        assert shown(app, "card-position") == "3 of 3"
        assert shown(app, "still-to-decide") == "1 still to decide"
        await pilot.press("d")
        assert shown(app, "card-position") == "3 of 3 · deferred"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_n_p_and_the_arrows_move_between_cards_and_stop_at_the_ends():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        for key, position in [
            ("p", 1),
            ("left", 1),
            ("n", 2),
            ("right", 3),
            ("n", 3),
            ("right", 3),
            ("p", 2),
            ("left", 1),
        ]:
            await pilot.press(key)
            assert shown(app, "card-position").startswith(f"{position} of 3")
        assert shown(app, "still-to-decide") == "3 still to decide"


async def test_escape_goes_back_from_the_morning_to_the_chat():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert isinstance(app.screen, MorningScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, MorningScreen)


def step_prompt(card):
    return (
        f"Carry out the proposed step for {card['key']}. "
        f"Why it waits for me: {card['reason']} "
        f"Proposed step: {card['proposed_step']}"
    )


async def test_accepting_a_card_asks_the_agent_once_to_carry_out_its_step():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]
        await pilot.press("escape")
        await pilot.pause()
        assert f"> {step_prompt(NIGHT['waiting'][0])}" in transcript(app)


async def test_skip_and_defer_ask_the_agent_nothing():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s", "d")
        await pilot.pause()
        assert shown(app, "still-to-decide") == "1 still to decide"
        assert app.agent.prompts == []


async def test_accepting_two_cards_asks_the_agent_in_order():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(card) for card in NIGHT["waiting"][:2]]


async def test_accepting_a_card_again_asks_the_agent_nothing_more():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "p", "enter", "p", "s", "p", "enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]


async def test_accepting_with_an_issue_tab_active_sends_the_step_to_the_operator_only():
    app = app_with(NIGHT)
    issue_agent = ScriptedAgent()
    async with app.run_test() as pilot:
        await app.add_session(issue_agent, "CON-140")
        app.switch_to(1)
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.operator.agent.prompts == [step_prompt(NIGHT["waiting"][0])]
        assert issue_agent.prompts == []


async def test_the_screen_says_in_one_line_that_the_accepted_step_went_to_the_operator():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        assert not app.screen.query("#sent")
        for key in ["CON-381", "CON-382"]:
            await pilot.press("enter")
            await pilot.pause()
            sent = app.screen.query_one("#sent")
            assert str(sent.render()) == f"Sent the step for {key} to the operator."
            assert sent.region.height == 1
            assert app.screen.region.contains_region(sent.region)


async def reopen_morning(pilot):
    await pilot.press("escape")
    await pilot.pause()
    await open_morning(pilot)


async def test_a_reopened_queue_shows_each_choice_and_counts_only_the_undecided():
    app = app_with(NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "s", "d")
        await reopen_morning(pilot)
        assert shown(app, "still-to-decide") == "3 still to decide"
        await pilot.press("p", "p", "p", "p")
        positions = []
        for _ in range(4):
            positions.append(shown(app, "card-position"))
            await pilot.press("n")
        assert positions == [
            "1 of 5 · accepted",
            "2 of 5 · skipped",
            "3 of 5",
            "4 of 5",
        ]


async def test_a_reopened_queue_opens_on_the_first_undecided_card():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "2 of 3"


async def test_a_reopened_accepted_card_sends_nothing_more():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await reopen_morning(pilot)
        await pilot.press("p", "enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]


async def test_a_choice_follows_its_card_when_the_nights_list_has_changed():
    runner = NightRunner(NIGHT, ISSUES)
    app = app_reading(runner)
    first, second, third = NIGHT["waiting"]
    requeued = {**second, "job": 240}
    async with app.run_test() as pilot:
        await open_morning(pilot)
        # Accept CON-380, skip CON-381, defer CON-382, skip the inbox item CON-501.
        await pilot.press("enter", "s", "d", "s")
        runner.outputs["report"] = json.dumps({**NIGHT, "waiting": [third, requeued, first]})
        runner.outputs["issues"] = json.dumps([ISSUES[3], ISSUES[0]])
        await reopen_morning(pilot)
        assert shown(app, "still-to-decide") == "3 still to decide"
        assert shown(app, "card-position") == "1 of 5"
        cards = []
        await pilot.press("p")
        for _ in range(5):
            cards.append((shown(app, "card-name").split()[0], shown(app, "card-position")))
            await pilot.press("n")
        assert cards == [
            ("CON-382", "1 of 5"),
            ("CON-381", "2 of 5"),
            ("CON-380", "3 of 5 · accepted"),
            ("CON-504", "4 of 5"),
            ("CON-501", "5 of 5 · skipped"),
        ]
        await pilot.press("p", "p", "enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(first)]


async def test_a_choice_for_a_card_that_left_the_list_is_not_counted():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        runner.outputs["report"] = json.dumps({**NIGHT, "waiting": NIGHT["waiting"][1:]})
        await reopen_morning(pilot)
        assert shown(app, "still-to-decide") == "2 still to decide"


async def decide(*keys):
    """Run an app over the night, press the keys on its morning screen and close it."""
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press(*keys)
        await pilot.pause()


async def test_a_new_app_for_the_same_folder_shows_the_earlier_choices():
    await decide("enter", "s")
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "3 of 3"
        assert shown(app, "still-to-decide") == "1 still to decide"
        await pilot.press("p")
        assert shown(app, "card-position") == "2 of 3 · skipped"
        await pilot.press("p")
        assert shown(app, "card-position") == "1 of 3 · accepted"


async def test_d_marks_a_card_deferred_and_the_queue_moves_on():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("d")
        assert shown(app, "card-position") == "2 of 3"
        assert shown(app, "still-to-decide") == "2 still to decide"
        await pilot.press("p")
        assert shown(app, "card-position") == "1 of 3 · deferred"


async def test_the_next_morning_counts_a_deferred_card_as_still_to_decide():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("d")
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "1 of 3"
        assert shown(app, "still-to-decide") == "3 still to decide"


async def test_after_a_restart_only_the_deferred_card_is_still_to_decide():
    await decide("enter", "s", "d")
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "3 of 3"
        assert shown(app, "still-to-decide") == "1 still to decide"
        await pilot.press("p")
        assert shown(app, "card-position") == "2 of 3 · skipped"
        await pilot.press("p")
        assert shown(app, "card-position") == "1 of 3 · accepted"


async def test_a_card_accepted_then_deferred_comes_back_and_sends_nothing_more():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "p", "d")
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "1 of 3"
        assert shown(app, "still-to-decide") == "3 still to decide"
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]


@pytest.mark.parametrize("later", ["s", "d"], ids=["then skipped", "then deferred"])
async def test_accepting_a_card_accepted_before_the_restart_sends_no_prompt(later):
    # Whatever came after the accept, the step is with the operator all the same.
    await decide("enter", "p", later)
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("p", "p", "enter")
        await pilot.pause()
        assert app.agent.prompts == []
        assert not app.screen.query("#sent")


SENT = "Step sent to the operator."


async def test_a_card_whose_step_was_sent_says_so_also_after_a_restart():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert SENT not in screen_text(app)
        await pilot.press("enter")
        assert SENT not in screen_text(app)  # the next card
        await pilot.press("p")
        assert SENT in shown(app, "card-proposed").splitlines()
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("p")
        assert SENT in shown(app, "card-proposed").splitlines()


AGAIN = "Step already sent. Press enter again to send it again."


async def test_enter_on_a_sent_card_says_how_to_send_again_and_the_next_one_sends_once():
    await decide("enter")
    app = app_with(NIGHT)
    prompt = step_prompt(NIGHT["waiting"][0])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("p", "enter")
        await pilot.pause()
        assert app.agent.prompts == []
        assert shown(app, "card-position") == "1 of 3 · accepted"
        assert AGAIN in shown(app, "card-proposed").splitlines()
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [prompt]
        assert shown(app, "card-position") == "2 of 3"
        await pilot.press("p")
        assert SENT in shown(app, "card-proposed").splitlines()
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [prompt]


async def test_moving_off_a_sent_card_asks_for_both_presses_again():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "p", "enter", "n", "p")
        assert SENT in shown(app, "card-proposed").splitlines()
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]


def as_a_folder(path):
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize(
    "spoil",
    [
        Path.unlink,
        as_a_folder,  # cannot be read at all
        lambda path: path.write_bytes(b"\xff"),
        lambda path: path.write_text('{"choices": [[231, "acc'),
        lambda path: path.write_text("{}"),
        lambda path: path.write_text("[]"),
    ],
    ids=["missing", "a folder", "not text", "cut short", "no lists", "not an object"],
)
async def test_a_missing_or_unreadable_state_file_leaves_every_card_undecided(
    temporary_state, spoil
):
    await decide("enter", "s")
    [saved] = [path for path in temporary_state.rglob("*") if path.is_file()]
    spoil(saved)
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "1 of 3"
        assert shown(app, "still-to-decide") == "3 still to decide"


async def test_another_project_folder_sees_none_of_the_choices(
    tmp_path, monkeypatch, temporary_state
):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    folders = [tmp_path / "belt", tmp_path / "other"]
    for folder in folders:
        folder.mkdir()
    monkeypatch.chdir(folders[0])
    await decide("enter", "s")
    monkeypatch.chdir(folders[1])
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "1 of 3"
        assert shown(app, "still-to-decide") == "3 still to decide"
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(NIGHT["waiting"][0])]
    assert any(path.is_file() for path in temporary_state.rglob("*"))
    assert not home.exists()


def instruction_start(card):
    return f"{card['key']}: {card['reason']} "


async def test_t_puts_the_card_in_the_operators_prompt_box_and_sends_nothing():
    app = app_with(NIGHT)
    issue_agent = ScriptedAgent()
    async with app.run_test() as pilot:
        await app.add_session(issue_agent, "CON-140")
        app.switch_to(1)
        await open_morning(pilot)
        await pilot.press("t")
        await pilot.pause()
        assert not isinstance(app.screen, MorningScreen)
        assert app.active is app.operator
        box = app.query_one(PromptBox)
        assert box.text == instruction_start(NIGHT["waiting"][0])
        assert box.cursor_location == box.document.end
        assert app.focused is box
        assert app.operator.agent.prompts == []
        assert issue_agent.prompts == []


async def test_t_keeps_what_was_typed_and_adds_the_card_on_a_new_line():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        # Opening the queue by command empties the box, so the draft is put there afterwards.
        app.screen_stack[0].query_one(PromptBox).text = "first do this"
        await pilot.press("t")
        await pilot.pause()
        box = app.query_one(PromptBox)
        assert box.text == f"first do this\n{instruction_start(NIGHT['waiting'][0])}"
        assert box.cursor_location == box.document.end
        assert app.agent.prompts == []


async def test_t_leaves_the_card_undecided():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("t")
        await pilot.pause()
        await open_morning_again(pilot)
        assert shown(app, "card-position") == "1 of 3"
        assert shown(app, "still-to-decide") == "3 still to decide"


async def open_morning_again(pilot):
    """Clear what `t` left in the box, so that the command can be typed."""
    pilot.app.query_one(PromptBox).clear()
    await open_morning(pilot)


@pytest.mark.parametrize("make_app", [failing_app, lambda: app_with(EMPTY_NIGHT)])
async def test_the_card_keys_do_nothing_when_there_is_no_card(make_app):
    app = make_app()
    async with app.run_test() as pilot:
        await open_morning(pilot)
        before = screen_text(app)
        await pilot.press("enter", "s", "d", "t", "n", "right", "p", "left")
        assert app.is_running
        assert screen_text(app) == before


async def test_a_night_with_nothing_waiting_shows_a_clear_queue():
    app = app_with(EMPTY_NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "still-to-decide") == "Queue clear."
        assert shown(app, "merged") == "4 merged · 0 in the inbox"


async def test_the_last_line_counts_the_inbox_items():
    app = app_with(NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "merged") == "4 merged · 2 in the inbox"


def issue(key, title, status_role):
    entry = {"key": key, "title": title, "status": "Open", "group": ""}
    return entry if status_role is None else {**entry, "status_role": status_role}


ISSUES = [
    issue("CON-501", "Name the tabs", "inbox"),
    issue("CON-502", "Already queued", "ready"),
    issue("CON-503", "Carries no role", None),
    issue("CON-504", "Show the [bold] cost", "inbox"),
]


QUESTION = {
    "project": "syntropy",
    "repository": "",
    "id": "D6",
    "status": "open",
    "requirement": "R2",
    "provisional": False,
    "title": "How the board shows [bold] blocking",
    "question": "How should the board show what blocks what?",
    "command": "conveyor decide decisions/D6.md --chosen TEXT",
}
OTHER_QUESTION = {**QUESTION, "repository": "site", "id": "D7", "status": "reopened"}
REFUSED = {
    "project": "syntropy",
    "key": "CON-1",
    "reasons": ["has no acceptance criteria", "has no [/size]"],
}
OTHER_REFUSED = {**REFUSED, "key": "CON-2", "reasons": ["is blocked"]}
ASKING_NIGHT = {
    **EMPTY_NIGHT,
    "questions": [QUESTION, OTHER_QUESTION],
    "refused": [REFUSED, OTHER_REFUSED],
}


async def test_each_question_and_each_refused_item_is_a_card_with_a_reason_and_a_step():
    app = app_with(ASKING_NIGHT, [issue("CON-1", "Name the tabs", "ready")])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        cards, colours = [], []
        for _ in range(4):
            names = ("card-headline", "card-name", "card-why", "card-proposed")
            cards.append(tuple(shown(app, name) for name in names))
            colours.append(app.screen.query_one("#card-headline").styles.color)
            await pilot.press("n")
        assert cards == [
            (
                "Question",
                "D6  How the board shows [bold] blocking",
                "Decision open in syntropy: How should the board show what blocks what?",
                "Ask me for the answer, then record it with: "
                "conveyor decide decisions/D6.md --chosen TEXT",
            ),
            (
                "Question",
                "D7  How the board shows [bold] blocking",
                "Decision reopened in syntropy/site: How should the board show what blocks what?",
                "Ask me for the answer, then record it with: "
                "conveyor decide decisions/D6.md --chosen TEXT",
            ),
            (
                "Refused",
                "CON-1  Name the tabs",
                "The belt will not take it: has no acceptance criteria; has no [/size]",
                "Fix what keeps the belt from taking the item",
            ),
            (
                "Refused",
                "CON-2",
                "The belt will not take it: is blocked",
                "Fix what keeps the belt from taking the item",
            ),
        ]
        assert colours[0] == colours[1] != colours[2] == colours[3]
        assert app.screen.query_one("#card-name").styles.color not in colours
        assert shown(app, "still-to-decide") == "4 still to decide"


async def test_question_and_refused_cards_take_each_choice_and_keep_it_across_a_restart():
    # Decision numbers are counted per repository, so two projects can both have a D6.
    night = {**ASKING_NIGHT, "questions": [QUESTION, {**QUESTION, "project": "other"}]}
    app = app_with(night)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter", "s", "d", "enter")
        await pilot.pause()
        assert app.agent.prompts == [
            "Carry out the proposed step for D6. Why it waits for me: Decision open in syntropy: "
            "How should the board show what blocks what? Proposed step: Ask me for the answer, "
            "then record it with: conveyor decide decisions/D6.md --chosen TEXT",
            "Carry out the proposed step for CON-2. Why it waits for me: The belt will not take "
            "it: is blocked Proposed step: Fix what keeps the belt from taking the item",
        ]
    app = app_with(night)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "3 of 4"
        assert shown(app, "still-to-decide") == "1 still to decide"
        await pilot.press("p", "p")
        places = []
        for _ in range(4):
            places.append(shown(app, "card-position"))
            await pilot.press("n")
        assert places == ["1 of 4 · accepted", "2 of 4 · skipped", "3 of 4", "4 of 4 · accepted"]


async def test_a_refused_item_is_undecided_after_its_inbox_card_was_accepted():
    runner = NightRunner(EMPTY_NIGHT, [issue("CON-1", "Name the tabs", "inbox")])
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        runner.outputs["report"] = json.dumps({**EMPTY_NIGHT, "refused": [REFUSED]})
        runner.outputs["issues"] = json.dumps([issue("CON-1", "Name the tabs", "ready")])
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "1 of 1"
        assert shown(app, "still-to-decide") == "1 still to decide"


async def test_inbox_cards_follow_the_waiting_cards_and_other_roles_get_none():
    app = app_with(NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        cards = []
        for _ in range(5):
            cards.append((shown(app, "card-position"), shown(app, "card-name")))
            await pilot.press("n")
        assert cards == [
            ("1 of 5", "CON-380  Keep the log open across restarts"),
            ("2 of 5", "CON-381  Show the runner's version"),
            ("3 of 5", "CON-382  Pick a packaging format"),
            ("4 of 5", "CON-501  Name the tabs"),
            ("5 of 5", "CON-504  Show the [bold] cost"),
        ]
        assert shown(app, "card-proposed") == "Accept the item"
        assert shown(app, "still-to-decide") == "5 still to decide"


INBOX_WHY = "The item is in the inbox and not yet accepted."


async def test_an_inbox_card_says_why_it_waits():
    app = app_with(EMPTY_NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-why") == INBOX_WHY


async def test_accepting_an_inbox_card_sends_one_prompt_with_its_key_reason_and_step():
    app = app_with(EMPTY_NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [
            f"Carry out the proposed step for CON-501. Why it waits for me: {INBOX_WHY} "
            "Proposed step: Accept the item"
        ]


async def test_an_inbox_card_proposes_accepting_the_item_only():
    app = app_with(EMPTY_NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        step = shown(app, "card-proposed")
        assert step == "Accept the item"
        assert "close" not in step.lower()


@pytest.mark.parametrize("key", ["s", "d"], ids=["skip", "defer"])
async def test_skipping_or_deferring_an_inbox_card_sends_the_operator_nothing(key):
    app = app_with(EMPTY_NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press(key)
        await pilot.pause()
        assert shown(app, "still-to-decide") == "1 still to decide"
        assert app.operator.agent.prompts == []


async def test_morning_shows_the_error_of_a_failing_issues_command():
    async def issues_fail(args):
        if args[1] == "issues":
            return 1, "", "no issues today"
        return 0, json.dumps(NIGHT), ""

    app = app_reading(issues_fail)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert screen_text(app).splitlines() == [
            "`conveyor issues --json` exited with 1: no issues today",
            "esc back",
        ]


JOB_VIEW = {
    "job": {
        "stage": "implement",
        "phase": "handed_back",
        "last_error": "The gate failed on [/test_log].",
        "history": ["queued", {"phase": "implementing", "note": "[bold] try", "by": None}],
    },
    "runs": [
        {"role": "implementer", "status": "failed", "cost_usd": 0.42},
        {"role": "reviewer", "status": "stopped", "cost_usd": None},
    ],
}


class JobRunner(NightRunner):
    """Also replies to the job command."""

    def __init__(self, view=JOB_VIEW, night=NIGHT, issues=()):
        super().__init__(night, issues)
        self.outputs["job"] = json.dumps(view)


async def open_job(pilot):
    await pilot.press("o")
    await pilot.pause()


async def test_o_shows_the_job_behind_the_card():
    runner = JobRunner()
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "231", "--json"]
        assert screen_text(app).splitlines() == [
            "Job 231 · CON-380",
            "Stage: implement",
            "Phase: handed_back",
            "Outcome: none",
            "Reason: none",
            "Change: none",
            "Last error: The gate failed on [/test_log].",
            "History",
            "queued",
            "implementing · [bold] try",
            "Runs",
            "implementer · failed · $0.42",
            "reviewer · stopped · no cost",
            "",  # the notice, empty until a reload fails
            "u reload · esc back",
        ]


async def test_a_job_without_an_error_says_none():
    view = {**JOB_VIEW, "job": {**JOB_VIEW["job"], "last_error": None}}
    app = app_reading(JobRunner(view))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert "Last error: none" in screen_text(app).splitlines()


@pytest.mark.parametrize(
    ("values", "lines"),
    [
        (
            {"outcome": "failed", "outcome_reason": "The review said [/no]."},
            ["Outcome: failed", "Reason: The review said [/no]."],
        ),
        ({"outcome": None, "outcome_reason": None}, ["Outcome: none", "Reason: none"]),
        ({}, ["Outcome: none", "Reason: none"]),
    ],
)
async def test_a_job_says_its_outcome_and_reason_under_the_phase(values, lines):
    view = {**JOB_VIEW, "job": {**JOB_VIEW["job"], **values}}
    app = app_reading(JobRunner(view))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert screen_text(app).splitlines()[2:5] == ["Phase: handed_back", *lines]


@pytest.mark.parametrize(
    ("values", "text"),
    [
        ({"change_ref": "owner/repo#12 [/no]"}, "Change: owner/repo#12 [/no]"),
        ({"change_ref": None}, "Change: none"),
        ({}, "Change: none"),
    ],
)
async def test_a_job_says_its_change(values, text):
    view = {**JOB_VIEW, "job": {**JOB_VIEW["job"], **values}}
    app = app_reading(JobRunner(view))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert screen_text(app).splitlines()[5] == text


async def test_the_arrows_scroll_a_job_with_a_long_history():
    history = [f"step {number}" for number in range(100)]
    app = app_reading(JobRunner({**JOB_VIEW, "job": {**JOB_VIEW["job"], "history": history}}))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        body = app.screen.query_one("#job")
        await pilot.press("down", "down")
        await pilot.pause()
        assert body.scroll_offset.y > 0


async def test_escape_returns_from_the_job_to_the_same_card():
    app = app_reading(JobRunner())
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        morning = app.screen
        before = screen_text(app)
        await open_job(pilot)
        assert app.screen is not morning
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is morning
        assert screen_text(app) == before
        assert shown(app, "card-position") == "2 of 3"


async def test_a_failing_job_command_shows_one_line():
    runner = JobRunner()

    async def job_fails(args):
        if args[1] == "job":
            return 1, "", "no such job\nsaid [/no]"
        return await runner(args)

    app = app_reading(job_fails)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert screen_text(app).splitlines() == [
            "Job 231 · CON-380",
            "`conveyor job 231 --json` exited with 1: no such job said [/no]",
            "",  # the notice, empty until a reload fails
            "u reload · esc back",
        ]
        await pilot.press("escape")
        await pilot.pause()
        assert shown(app, "card-position") == "1 of 3"


async def test_escape_leaves_while_the_job_is_still_being_read():
    runner = JobRunner()

    async def job_never_arrives(args):
        if args[1] == "job":
            await asyncio.Event().wait()
        return await runner(args)

    app = app_reading(job_never_arrives)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert "Reading the job…" in screen_text(app)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, MorningScreen)


async def test_a_card_without_a_job_offers_no_o():
    runner = JobRunner(issues=ISSUES)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        await pilot.press("n", "n", "n")
        assert shown(app, "card-position") == "4 of 5"
        keys = "enter accept · s skip · d defer · t say · n/p move · u reload · v view · esc back"
        assert str(hint.render()) == keys
        assert "o" not in app.screen.active_bindings
        calls = len(runner.calls)
        await open_job(pilot)
        assert isinstance(app.screen, MorningScreen)
        assert len(runner.calls) == calls
        await pilot.press("p")
        keys = "enter accept · s skip · d defer · t say · n/p move · u reload · o job · esc back"
        assert str(hint.render()) == keys
        assert "o" in app.screen.active_bindings


HELD_GROUP = {
    "kind": "on_hold",
    "job": 240,
    "project": "syn",
    "key": "CON-558",
    "reason": "The review left the group to you.",
    "proposed_step": "Read the review and decide.",
}
HELD_NIGHT = {**NIGHT, "waiting": [HELD_GROUP]}


@pytest.mark.parametrize(
    "issues, name",
    [
        ([issue("CON-558", "Read the [bold] night", None)], "CON-558  Read the [bold] night"),
        (ISSUES, "CON-558"),
    ],
)
async def test_the_card_of_a_group_on_hold_takes_its_title_from_the_items(issues, name):
    app = app_with(HELD_NIGHT, issues)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position").startswith("1 of ")
        assert shown(app, "card-headline") == "On hold"
        assert shown(app, "card-name") == name


async def test_a_group_on_hold_can_be_accepted():
    app = app_with(HELD_NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(HELD_GROUP)]
        assert shown(app, "card-position") == "1 of 1 · accepted"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_a_group_on_hold_can_be_skipped():
    app = app_with(HELD_NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        await pilot.pause()
        assert app.agent.prompts == []
        assert shown(app, "card-position") == "1 of 1 · skipped"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_o_shows_the_job_behind_a_group_on_hold():
    runner = JobRunner(night=HELD_NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "240", "--json"]
        assert screen_text(app).splitlines()[0] == "Job 240 · CON-558"


HELD_ITEM = {**HELD_GROUP, "kind": "held_item", "job": None}


@pytest.mark.parametrize(
    "issues, name",
    [
        ([issue("CON-558", "Read the [bold] night", None)], "CON-558  Read the [bold] night"),
        (ISSUES, "CON-558"),
    ],
)
async def test_the_card_of_a_held_item_takes_its_title_from_the_items(issues, name):
    app = app_with({**NIGHT, "waiting": [HELD_ITEM]}, issues)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-headline") == "Held item"
        assert shown(app, "card-name") == name


async def test_the_headline_of_a_held_item_has_the_colour_of_something_on_hold():
    app = app_with({**NIGHT, "waiting": [HELD_ITEM]})
    async with app.run_test() as pilot:
        await open_morning(pilot)
        colour = app.screen.query_one("#card-headline").styles.color
        assert colour == Color.parse(app.get_css_variables()["secondary"])
        assert colour != app.screen.query_one("#card-name").styles.color


def night_with_change(change):
    return {**NIGHT, "waiting": [{**NIGHT["waiting"][0], "change": change}]}


@pytest.mark.parametrize("change", [12, 0, "https://example.test/pull/[bold]12"])
async def test_a_card_with_a_change_shows_it_as_written(change):
    app = app_with(night_with_change(change))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert f"Change: {change}" in screen_text(app).splitlines()


@pytest.mark.parametrize(
    "without",
    [
        {**NIGHT["waiting"][1], "change": None},
        {key: value for key, value in NIGHT["waiting"][1].items() if key != "change"},
    ],
)
async def test_a_card_without_a_change_shows_no_change_line(without):
    with_change = {**NIGHT["waiting"][0], "change": 12}
    app = app_with({**NIGHT, "waiting": [with_change, without]})
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert "Change: 12" in screen_text(app).splitlines()
        await pilot.press("n")
        assert "Change:" not in screen_text(app)


async def test_accepting_a_card_with_a_change_names_the_change_to_the_operator():
    night = night_with_change("https://example.test/pull/12")
    app = app_with(night)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.operator.agent.prompts == [
            f"{step_prompt(night['waiting'][0])} Change: https://example.test/pull/12"
        ]


async def test_each_card_opens_with_a_headline_in_the_colour_of_its_kind():
    night = {**NIGHT, "waiting": [*NIGHT["waiting"], HELD_GROUP]}
    app = app_with(night, ISSUES[:1])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        headline = app.screen.query_one("#card-headline")
        name = app.screen.query_one("#card-name")
        assert headline.region.y < name.region.y
        headlines, colours = [], []
        for _ in range(5):
            headlines.append(shown(app, "card-headline"))
            colours.append(headline.styles.color)
            await pilot.press("n")
        assert headlines == ["Handed back", "Awaiting merge", "Parked", "On hold", "Inbox"]
        assert len(set(colours)) == 5
        assert name.styles.color not in colours


async def test_the_place_in_the_queue_and_the_choice_show_below_the_card():
    app = app_with(night_with_change(12))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        proposed = app.screen.query_one("#card-proposed")
        place = app.screen.query_one("#card-position")
        assert str(place.render()) == "1 of 1 · skipped"
        assert place.region.y >= proposed.region.bottom
        assert place.region.bottom <= app.screen.query_one("#still-to-decide").region.y


async def test_the_proposed_step_is_set_apart_by_a_gap_and_a_left_border():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        why = app.screen.query_one("#card-why")
        proposed = app.screen.query_one("#card-proposed")
        assert proposed.region.y - why.region.bottom == 1
        assert proposed.styles.border_left[0] == "thick"


def job_view(*costs):
    runs = [{"role": "implementer", "status": "failed", "cost_usd": cost} for cost in costs]
    return {**JOB_VIEW, "runs": runs}


@pytest.mark.parametrize(
    "costs, headline",
    [
        ((1.5, 2.7, None), "Handed back after 3 runs, $4.20"),
        ((0.5,), "Handed back after 1 run, $0.50"),
        ((None, None), "Handed back after 2 runs, no cost"),
    ],
)
async def test_the_headline_says_what_the_job_took(costs, headline):
    runner = JobRunner(job_view(*costs))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "231", "--json"]
        assert shown(app, "card-headline") == headline


async def test_the_headline_says_the_kind_alone_while_the_job_is_read():
    runner = JobRunner()

    async def job_never_arrives(args):
        if args[1] == "job":
            await asyncio.Event().wait()
        return await runner(args)

    app = app_reading(job_never_arrives)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-headline") == "Handed back"


async def test_the_headline_says_the_kind_alone_when_the_job_cannot_be_read():
    runner = NightRunner(NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "231", "--json"]
        assert shown(app, "card-headline") == "Handed back"


async def test_the_headline_of_a_card_without_a_job_says_the_kind_alone():
    runner = JobRunner(night=EMPTY_NIGHT, issues=ISSUES)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-headline") == "Inbox"
        assert [call[1] for call in runner.calls] == ["report", "issues"]


@pytest.mark.parametrize(
    "moves, headline",
    [(("n",), "Awaiting merge"), (("n", "n", "n"), "Inbox")],
)
async def test_a_job_read_late_does_not_reach_the_headline_of_another_card(moves, headline):
    arrived = asyncio.Event()
    runner = JobRunner(job_view(1), issues=ISSUES)

    async def first_job_is_slow(args):
        if args[1] == "job":
            if args[2] == "231":
                await arrived.wait()
            else:
                await asyncio.Event().wait()
        return await runner(args)

    app = app_reading(first_job_is_slow)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press(*moves)
        arrived.set()
        await pilot.pause()
        assert shown(app, "card-headline") == headline


async def view_item(pilot):
    await pilot.press("v")
    await pilot.pause()


async def test_v_opens_the_item_behind_the_card():
    app = app_with(NIGHT, [issue("CON-380", "Keep the [bold] log", None)])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await view_item(pilot)
        assert isinstance(app.screen, ItemScreen)
        assert screen_text(app).splitlines()[0] == "CON-380 Keep the [bold] log"


async def test_escape_returns_from_the_item_to_the_same_card():
    app = app_with(NIGHT, [issue("CON-381", "Show the version", None)])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        morning = app.screen
        before = screen_text(app)
        await view_item(pilot)
        assert app.screen is not morning
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is morning
        assert screen_text(app) == before
        assert shown(app, "card-position") == "2 of 3"


async def test_a_card_whose_key_is_not_in_the_items_offers_no_v():
    app = app_with(NIGHT, [issue("CON-381", "Show the version", None)])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        keys = "enter accept · s skip · d defer · t say · n/p move · u reload · o job · esc back"
        assert str(hint.render()) == keys
        assert "v" not in app.screen.active_bindings
        await view_item(pilot)
        assert isinstance(app.screen, MorningScreen)
        await pilot.press("n")
        assert str(hint.render()) == (
            "enter accept · s skip · d defer · t say · n/p move · u reload · o job · v view"
            " · esc back"
        )
        assert "v" in app.screen.active_bindings


async def test_the_item_opened_from_a_card_offers_no_enter_start():
    app = app_with(NIGHT, [issue("CON-380", "Keep the log", None)])
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await view_item(pilot)
        view = app.screen
        assert str(view.query_one(".key-hint").render()) == "esc back"
        assert "enter" not in view.active_bindings
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is view


@pytest.mark.parametrize("make_app", [failing_app, lambda: app_with(EMPTY_NIGHT)])
async def test_only_the_back_key_is_named_when_there_is_no_card(make_app):
    app = make_app()
    async with app.run_test() as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        assert str(hint.render()) == "esc back"
        assert app.screen.region.contains_region(hint.region) and hint.region.area
