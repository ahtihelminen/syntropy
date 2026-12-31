"""The item view: one open item, read only."""

from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy import board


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
    widgets = [line(f"{item.key} {item.title}", "item-title")]
    widgets += [line(f"{name}: {value or 'none'}", "item-line") for name, value in fields]
    return widgets


class ItemScreen(Screen):
    AUTO_FOCUS = "VerticalScroll"  # so that the arrows scroll a long item

    def __init__(self, item, items):
        super().__init__()
        self.item = item
        self.items = items

    def compose(self):
        with VerticalScroll(id="item"):
            yield from item_lines(self.item, self.items)
