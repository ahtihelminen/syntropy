"""The cards that ask the person to allow or deny a change, or to answer a question."""

from collections import Counter

from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Static

from syntropy.agent import QUESTION_TOOL, Approval
from syntropy.lines import chat_line
from syntropy.prompt_box import PromptBox

PREVIEW_LINES = 8
ANSWER_HINT = "y allow · n deny"
SHOW_ALL_HINT = "e every line"
REASONS = ("not now", "smaller change", "ask me first", "stop")
REASON_HINT = f"1-{len(REASONS)} deny with reason · enter deny · esc back"


def change_lines(change):
    """The removed and added lines of one edit."""
    removed = change.get("old_string", "").splitlines()
    added = change.get("new_string", change.get("content", "")).splitlines()
    return [*(f"- {line}" for line in removed), *(f"+ {line}" for line in added)]


def take_in_turn(changes, limit):
    """`limit` lines, taken in turn from the removed and the added ones, kept in their order."""
    seen = Counter()
    turns = []
    for index, line in enumerate(changes):
        turns.append((seen[line[0]], index))
        seen[line[0]] += 1
    return [changes[index] for index in sorted(index for _, index in sorted(turns)[:limit])]


def every_line(tool_input):
    """What the tool call would do, as lines: the command, or the removed and added lines."""
    match tool_input:
        case {"command": command}:
            return command.splitlines()
        case {"file_path": path, "edits": edits}:
            return [path, *(line for edit in edits for line in change_lines(edit))]
        case {"file_path": path}:
            return [path, *change_lines(tool_input)]
        case _:
            return "\n".join(f"{name}: {value}" for name, value in tool_input.items()).splitlines()


def preview(tool, tool_input, limit=PREVIEW_LINES):
    """Every line of a short tool call, or `limit` of them and a count of the rest."""
    lines = every_line(tool_input)
    hidden = len(lines) - limit
    if hidden <= 0:
        return lines
    if "file_path" in tool_input and "command" not in tool_input:  # the path, then both sides
        kept = [lines[0], *take_in_turn(lines[1:], limit - 1)]
    else:
        kept = lines[:limit]
    return [*kept, f"… {hidden} more lines"]


def card_line(line):
    kind = {"-": "removed", "+": "added"}.get(line[:1], "")
    return Static(line, markup=False, classes=f"card-line {kind}")


class ApprovalCard(Widget, can_focus=True):
    BINDINGS = [
        Binding("y", "decide(True)", "allow"),
        Binding("n", "list_reasons", "deny"),
        Binding("e", "show_all", "every line"),
        Binding("enter", "decide(False)", show=False),
        Binding("escape", "back", show=False),
        *[
            Binding(str(number), f"decide(False, {reason!r})", show=False)
            for number, reason in enumerate(REASONS, 1)
        ],
    ]

    def __init__(self, approval: Approval, session):
        super().__init__()
        self.approval = approval
        self.session = session
        self.cut = len(every_line(approval.tool_input)) > PREVIEW_LINES
        self.listing = False  # the reasons to deny, in place of the preview

    def compose(self):
        yield Static(self.approval.tool, markup=False, classes="card-title")
        if self.listing:
            lines = [f"  {number}. {reason}" for number, reason in enumerate(REASONS, 1)]
        elif self.cut:
            lines = preview(self.approval.tool, self.approval.tool_input)
        else:  # every line, whether the call is short or the person asked to see it
            lines = every_line(self.approval.tool_input) or [self.approval.summary]
        yield from map(card_line, lines)
        self.hint = Static(self.hint_text(self.has_focus), classes="card-hint")
        yield self.hint

    def hint_text(self, focused):
        if self.listing:
            keys = REASON_HINT
        else:
            keys = f"{SHOW_ALL_HINT} · {ANSWER_HINT}" if self.cut else ANSWER_HINT
        return keys if focused else f"ctrl+o to answer · {keys}"

    def check_action(self, action, parameters):
        """The list of reasons takes its own keys, and only those."""
        for_the_list = action == "back" or (action == "decide" and not parameters[0])
        return self.listing == for_the_list

    def action_list_reasons(self):
        self.listing = True
        self.refresh(recompose=True)

    def action_back(self):
        self.listing = False
        self.refresh(recompose=True)

    def on_mount(self):
        if self.session.active and not self.screen.query_one(PromptBox).text:
            self.focus()

    def on_focus(self):
        self.hint.update(self.hint_text(focused=True))

    def on_blur(self):
        self.hint.update(self.hint_text(focused=False))

    def action_show_all(self):
        if not self.cut:
            return
        self.cut = False
        self.query(".card-line").remove()
        self.mount_all(map(card_line, every_line(self.approval.tool_input)), before=self.hint)
        self.hint.update(self.hint_text(focused=True))

    def action_decide(self, allowed, reason=""):
        if allowed:
            self.approval.allow()
        else:
            why = f": {reason}" if reason else ""
            self.approval.deny(f"The person denied this change{why}.")
        verdict = "✓ allowed" if allowed else "✗ denied"
        record = f"{verdict} {self.approval.tool} {self.summary}"
        self.show_record(allowed, chat_line("decision", record))
        had_focus = self.has_focus
        self.remove()
        if had_focus:
            self.app.query_one(PromptBox).focus()

    def show_record(self, allowed, line):
        self.session.show_step(line)

    @property
    def summary(self):
        return self.approval.summary


class QuestionCard(ApprovalCard, inherit_bindings=False):
    """The agent's multiple-choice questions, answered one at a time with the number keys."""

    BINDINGS = [Binding(str(n), f"pick({n - 1})", show=False) for n in range(1, 10)]

    @property
    def questions(self):
        return self.approval.tool_input["questions"]

    @property
    def current(self):
        """The first question still to be answered, or the last one as the card closes."""
        return self.questions[min(len(self.approval.answers), len(self.questions) - 1)]

    @property
    def summary(self):
        answers = self.approval.answers
        if len(answers) < len(self.questions):  # denied
            return self.approval.summary
        return " · ".join(f"{question} → {label}" for question, label in answers.items())

    def show_record(self, allowed, line):
        if allowed:  # what the person chose is part of the conversation, not a step
            self.session.show(line)
        else:
            super().show_record(allowed, line)

    def compose(self):
        yield Static(self.approval.tool, markup=False, classes="card-title")
        for question in self.questions:
            text = question["question"]
            if text in self.approval.answers:
                line = f"{text} → {self.approval.answers[text]}"
                yield Static(line, markup=False, classes="card-line")
                continue
            current = " current" if question is self.current else ""
            yield Static(text, markup=False, classes=f"card-line{current}")
            for number, option in enumerate(question["options"], 1):
                parts = (option["label"], option.get("description"))
                line = f"  {number}. {' · '.join(filter(None, parts))}"
                yield Static(line, markup=False, classes="card-line")
        self.hint = Static(self.hint_text(self.has_focus), classes="card-hint")
        yield self.hint

    def hint_text(self, focused):
        keys = f"1-{len(self.current['options'])} pick · esc deny"
        return keys if focused else f"ctrl+o to answer · {keys}"

    def action_pick(self, index):
        if self.approval.answer.done():  # a key that was on its way when the card closed
            return
        question = self.current
        if index >= len(question["options"]):
            return
        self.approval.answers[question["question"]] = question["options"][index]["label"]
        if len(self.approval.answers) == len(self.questions):
            self.action_decide(True)
        else:
            self.refresh(recompose=True)


def card_for(approval, session):
    card = QuestionCard if approval.tool == QUESTION_TOOL else ApprovalCard
    return card(approval, session)
