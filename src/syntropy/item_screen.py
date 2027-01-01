"""The item view: one open item, read only. Escape goes back.

Where the caller can start the item, enter asks to.
"""

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy import board

BACK_KEY = "esc back"
KEYS = f"enter start · {BACK_KEY}"
EXCERPT_LENGTH = 300  # conveyor cuts the body here, so an excerpt this long has more to it


def line(text, classes):
    return Static(text, classes=classes, markup=False)


def item_lines(item, items):
    """The widgets that show item; items are all the open ones, to title its parent."""
    titles = {other.key: other.title for other in items}
    parent = "" if item.group == board.NO_GROUP else item.group
    if parent in titles:
        parent = f"{parent} {titles[parent]}"
    fields = [
        ("Status", item.status),
        ("Parent", parent),
        ("Assignee", item.assignee),
        ("Labels", ", ".join(item.labels)),
        ("Branch", item.branch),
    ]
    if board.several_projects(items):
        fields.insert(0, ("Project", item.project))
    widgets = [line(f"{item.key} {item.title}", "item-title")]
    widgets += [line(f"{name}: {value or 'none'}", "item-line") for name, value in fields]
    if item.excerpt:
        cut = "…" if len(item.excerpt) >= EXCERPT_LENGTH else ""
        widgets.append(line(item.excerpt + cut, "item-excerpt"))
    blockers = [other for other in items if other.key in item.blocked_by]
    blocked = [other for other in items if item.key in other.blocked_by]
    for heading, related in (("Blocked by", blockers), ("Blocks", blocked)):
        widgets.append(line(heading, "item-heading"))
        rows = [f"{other.key} {other.title}" for other in related] or ["none"]
        widgets += [line(row, "item-row") for row in rows]
    return widgets


class ItemScreen(Screen):
    AUTO_FOCUS = "VerticalScroll"  # so that the arrows scroll a long item
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"),
        Binding("enter", "start", "start"),
    ]

    def __init__(self, item, items, can_start=True):
        super().__init__()
        self.item = item
        self.items = items
        self.can_start = can_start

    def compose(self):
        with VerticalScroll(id="item"):
            yield from item_lines(self.item, self.items)
        yield line("", "item-notice")
        yield Static(KEYS if self.can_start else BACK_KEY, classes="key-hint", markup=False)

    def check_action(self, action, parameters):
        return self.can_start or action != "start"

    def action_start(self):
        if self.item.refusal:
            self.query_one(".item-notice", Static).update(self.item.refusal)
            return
        self.dismiss()
