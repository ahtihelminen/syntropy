"""The card that asks the person to allow or deny a change."""

from collections import Counter

from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Static

from syntropy.agent import Approval
from syntropy.lines import chat_line
from syntropy.prompt_box import PromptBox

PREVIEW_LINES = 8
ANSWER_HINT = "y allow · n deny"
REACH_HINT = f"ctrl+o to answer · {ANSWER_HINT}"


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


def preview(tool, tool_input, limit=PREVIEW_LINES):
    """What the tool call would do, as lines: the command, or the removed and added lines."""
    match tool_input:
        case {"command": command}:
            lines = command.splitlines()
        case {"file_path": path, "edits": edits}:
            lines = [path, *(line for edit in edits for line in change_lines(edit))]
        case {"file_path": path}:
            lines = [path, *change_lines(tool_input)]
        case _:
            lines = "\n".join(f"{name}: {value}" for name, value in tool_input.items()).splitlines()
    hidden = len(lines) - limit
    if hidden <= 0:
        return lines
    if "file_path" in tool_input:  # the path, then both sides of the change
        kept = [lines[0], *take_in_turn(lines[1:], limit - 1)]
    else:
        kept = lines[:limit]
    return [*kept, f"… {hidden} more lines"]


class ApprovalCard(Widget, can_focus=True):
    BINDINGS = [
        Binding("y", "decide(True)", "allow"),
        Binding("n", "decide(False)", "deny"),
    ]

    def __init__(self, approval: Approval, session):
        super().__init__()
        self.approval = approval
        self.session = session

    def compose(self):
        yield Static(self.approval.tool, markup=False, classes="card-title")
        lines = preview(self.approval.tool, self.approval.tool_input) or [self.approval.summary]
        for line in lines:
            kind = {"-": "removed", "+": "added"}.get(line[:1], "")
            yield Static(line, markup=False, classes=f"card-line {kind}")
        self.hint = Static(REACH_HINT, classes="card-hint")
        yield self.hint

    def on_mount(self):
        if not self.screen.query_one(PromptBox).text:
            self.focus()

    def on_focus(self):
        self.hint.update(ANSWER_HINT)

    def on_blur(self):
        self.hint.update(REACH_HINT)

    def action_decide(self, allowed):
        if allowed:
            self.approval.allow()
        else:
            self.approval.deny("The person denied this change.")
        verdict = "✓ allowed" if allowed else "✗ denied"
        record = f"{verdict} {self.approval.tool} {self.approval.summary}"
        self.session.show_step(chat_line("decision", record))
        self.remove()
        self.app.query_one(PromptBox).focus()
