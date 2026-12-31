import asyncio
import json
from pathlib import Path

import pytest
from test_chat import ScriptedAgent, transcript
from test_client import RecordingRunner

from syntropy.app import SyntropyApp
from syntropy.client import Client
from syntropy.morning_screen import MorningScreen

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
            return 1, "", f"no {args[1]} here"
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
            "37 runs · $18.40",
            "1 of 3 · handed back",
            "CON-380  Keep the log open across restarts",
            "Why you: The gate failed twice on [/test_log].",
            "Proposed: Narrow the item to the [bold] writer and queue it again.",
            "3 still to decide",
            "4 merged · 0 in the inbox",
            "enter accept · s skip · d defer · n/p move · o job · esc back",
        ]


def shown(app, name):
    return str(app.screen.query_one(f"#{name}").render())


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
        assert shown(app, "card-position") == "1 of 3 · handed back"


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
        assert str(hint.render()) == "enter accept · s skip · d defer · n/p move · o job · esc back"
        assert app.screen.region.contains_region(hint.region) and hint.region.area


async def test_enter_s_and_d_mark_each_card_and_clear_the_queue():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        assert shown(app, "card-position") == "2 of 3 · awaiting merge"
        assert shown(app, "still-to-decide") == "2 still to decide"
        await pilot.press("s")
        assert shown(app, "card-position") == "3 of 3 · parked"
        assert shown(app, "still-to-decide") == "1 still to decide"
        await pilot.press("d")
        assert shown(app, "card-position") == "3 of 3 · parked · deferred"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_n_p_and_the_arrows_move_between_cards_and_stop_at_the_ends():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        for key, position in [
            ("p", 1), ("left", 1), ("n", 2), ("right", 3),
            ("n", 3), ("right", 3), ("p", 2), ("left", 1),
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
        assert shown(app, "still-to-decide") == "2 still to decide"
        await pilot.press("p", "p", "p", "p")
        positions = []
        for _ in range(4):
            positions.append(shown(app, "card-position"))
            await pilot.press("n")
        assert positions == [
            "1 of 5 · handed back · accepted",
            "2 of 5 · awaiting merge · skipped",
            "3 of 5 · parked · deferred",
            "4 of 5 · inbox",
        ]


async def test_a_reopened_queue_opens_on_the_first_undecided_card():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await reopen_morning(pilot)
        assert shown(app, "card-position") == "2 of 3 · awaiting merge"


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
        assert shown(app, "still-to-decide") == "2 still to decide"
        assert shown(app, "card-position") == "2 of 5 · awaiting merge"
        cards = []
        await pilot.press("p")
        for _ in range(5):
            cards.append((shown(app, "card-name").split()[0], shown(app, "card-position")))
            await pilot.press("n")
        assert cards == [
            ("CON-382", "1 of 5 · parked · deferred"),
            ("CON-381", "2 of 5 · awaiting merge"),
            ("CON-380", "3 of 5 · handed back · accepted"),
            ("CON-504", "4 of 5 · inbox"),
            ("CON-501", "5 of 5 · inbox · skipped"),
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


@pytest.mark.parametrize("make_app", [failing_app, lambda: app_with(EMPTY_NIGHT)])
async def test_the_card_keys_do_nothing_when_there_is_no_card(make_app):
    app = make_app()
    async with app.run_test() as pilot:
        await open_morning(pilot)
        before = screen_text(app)
        await pilot.press("enter", "s", "d", "n", "right", "p", "left")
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


async def test_inbox_cards_follow_the_waiting_cards_and_other_roles_get_none():
    app = app_with(NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        cards = []
        for _ in range(5):
            cards.append((shown(app, "card-position"), shown(app, "card-name")))
            await pilot.press("n")
        assert cards == [
            ("1 of 5 · handed back", "CON-380  Keep the log open across restarts"),
            ("2 of 5 · awaiting merge", "CON-381  Show the runner's version"),
            ("3 of 5 · parked", "CON-382  Pick a packaging format"),
            ("4 of 5 · inbox", "CON-501  Name the tabs"),
            ("5 of 5 · inbox", "CON-504  Show the [bold] cost"),
        ]
        assert shown(app, "card-why") == ""
        assert shown(app, "card-proposed") == "Proposed: Accept it, or close it"
        assert shown(app, "still-to-decide") == "5 still to decide"


async def test_accepting_an_inbox_card_hands_its_step_to_the_agent_without_a_reason():
    app = app_with(EMPTY_NIGHT, ISSUES)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [
            "Carry out the proposed step for CON-501. Proposed step: Accept it, or close it"
        ]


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
            "Last error: The gate failed on [/test_log].",
            "History",
            "queued",
            "implementing · [bold] try",
            "Runs",
            "implementer · failed · $0.42",
            "reviewer · stopped · no cost",
            "esc back",
        ]


async def test_a_job_without_an_error_says_none():
    view = {**JOB_VIEW, "job": {**JOB_VIEW["job"], "last_error": None}}
    app = app_reading(JobRunner(view))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert "Last error: none" in screen_text(app).splitlines()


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
        assert shown(app, "card-position") == "2 of 3 · awaiting merge"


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
            "esc back",
        ]
        await pilot.press("escape")
        await pilot.pause()
        assert shown(app, "card-position") == "1 of 3 · handed back"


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
        assert shown(app, "card-position") == "4 of 5 · inbox"
        assert str(hint.render()) == "enter accept · s skip · d defer · n/p move · esc back"
        assert "o" not in app.screen.active_bindings
        calls = len(runner.calls)
        await open_job(pilot)
        assert isinstance(app.screen, MorningScreen)
        assert len(runner.calls) == calls
        await pilot.press("p")
        assert str(hint.render()) == "enter accept · s skip · d defer · n/p move · o job · esc back"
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
        assert shown(app, "card-position").endswith(" · on hold")
        assert shown(app, "card-name") == name


async def test_a_group_on_hold_can_be_accepted():
    app = app_with(HELD_NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert app.agent.prompts == [step_prompt(HELD_GROUP)]
        assert shown(app, "card-position") == "1 of 1 · on hold · accepted"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_a_group_on_hold_can_be_skipped():
    app = app_with(HELD_NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("s")
        await pilot.pause()
        assert app.agent.prompts == []
        assert shown(app, "card-position") == "1 of 1 · on hold · skipped"
        assert shown(app, "still-to-decide") == "Queue clear."


async def test_o_shows_the_job_behind_a_group_on_hold():
    runner = JobRunner(night=HELD_NIGHT)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await open_job(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "240", "--json"]
        assert screen_text(app).splitlines()[0] == "Job 240 · CON-558"


def view_with_history(history):
    return {**JOB_VIEW, "job": {**JOB_VIEW["job"], "history": history}}


def card_lines(app):
    """The lines of the card, from its title down to its reason."""
    lines = screen_text(app).splitlines()
    start = lines.index(shown(app, "card-name"))
    return lines[start : lines.index(shown(app, "card-why")) + 1]


async def test_a_card_shows_the_five_latest_history_entries_of_its_job_oldest_first():
    history = ["one", "two", "three", "four", {"phase": "five", "by": None}, "[bold] six", "seven"]
    runner = JobRunner(view_with_history(history))
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert runner.calls[-1] == ["conveyor", "job", "231", "--json"]
        assert card_lines(app) == [
            "CON-380  Keep the log open across restarts",
            "three",
            "four",
            "five",
            "[bold] six",
            "seven",
            "Why you: The gate failed twice on [/test_log].",
        ]


async def test_a_card_whose_job_command_fails_shows_no_history_and_keeps_its_keys():
    app = app_with(NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert card_lines(app) == [
            "CON-380  Keep the log open across restarts",
            "Why you: The gate failed twice on [/test_log].",
        ]
        await pilot.press("n")
        assert shown(app, "card-position") == "2 of 3 · awaiting merge"
        await pilot.press("s")
        assert shown(app, "card-position") == "3 of 3 · parked"


async def test_a_card_without_a_job_shows_no_history_and_keeps_its_keys():
    app = app_reading(JobRunner(night=EMPTY_NIGHT, issues=ISSUES))
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert "queued" not in screen_text(app)
        await pilot.press("s")
        assert shown(app, "card-position") == "2 of 2 · inbox"
        assert "queued" not in screen_text(app)


class HeldJobRunner(JobRunner):
    """Holds each job command until the test releases that job."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.released = {card["job"]: asyncio.Event() for card in NIGHT["waiting"]}

    async def __call__(self, args):
        if args[1] != "job":
            return await super().__call__(args)
        number = int(args[2])
        await self.released[number].wait()
        return 0, json.dumps(view_with_history([f"history of {number}"])), ""


def history_lines(app):
    return [line for line in screen_text(app).splitlines() if line.startswith("history of")]


async def test_history_that_returns_after_moving_on_stays_off_the_next_card():
    runner = HeldJobRunner()
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert shown(app, "card-position") == "1 of 3 · handed back"
        assert history_lines(app) == []
        await pilot.press("n")
        runner.released[231].set()
        await pilot.pause()
        assert history_lines(app) == []
        runner.released[NIGHT["waiting"][1]["job"]].set()
        await pilot.pause()
        assert history_lines(app) == [f"history of {NIGHT['waiting'][1]['job']}"]


async def test_history_leaves_with_its_card_for_a_card_without_a_job():
    runner = HeldJobRunner(night={**NIGHT, "waiting": NIGHT["waiting"][:1]}, issues=ISSUES)
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        await pilot.press("n")
        assert shown(app, "card-position") == "2 of 3 · inbox"
        runner.released[231].set()
        await pilot.pause()
        assert history_lines(app) == []
        await pilot.press("p")
        await pilot.pause()
        assert history_lines(app) == ["history of 231"]
        await pilot.press("n")
        await pilot.pause()
        assert history_lines(app) == []


@pytest.mark.parametrize("make_app", [failing_app, lambda: app_with(EMPTY_NIGHT)])
async def test_only_the_back_key_is_named_when_there_is_no_card(make_app):
    app = make_app()
    async with app.run_test() as pilot:
        await open_morning(pilot)
        hint = app.screen.query_one(".key-hint")
        assert str(hint.render()) == "esc back"
        assert app.screen.region.contains_region(hint.region) and hint.region.area
