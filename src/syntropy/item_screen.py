"""The item view: one open item, read only. u reads it again, escape goes back.

Where the caller can start the item, enter asks to, t asks to tell the operator about it, and h
asks to hand it to the belt. On an item the belt holds, o opens its job.
"""

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy import board
from syntropy.client import ClientError
from syntropy.job_screen import open_job

START_KEY = "enter start"
TELL_KEY = "t say"
HAND_OVER_KEY = "h hand over"
JOB_KEY = "o job"
BACK_KEY = "esc back"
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
        Binding("t", "tell", "say"),
        Binding("h", "hand_over", "hand over"),
        Binding("o", "open_job", "job"),
        Binding("u", "reload", "reload"),
    ]

    def __init__(self, client, item, items, can_start=True):
        super().__init__()
        self.client = client
        self.item = item
        self.items = items
        self.can_start = can_start
        self.reading = None  # until the first reload

    def compose(self):
        with VerticalScroll(id="item"):
            yield from item_lines(self.item, self.items)
        yield line("", "item-notice")
        yield Static(self.key_line(), classes="key-hint", markup=False)

    def key_line(self):
        start_keys = [START_KEY, TELL_KEY, HAND_OVER_KEY] if self.can_start else []
        job_keys = [JOB_KEY] if self.item.held else []
        return " · ".join([*start_keys, *job_keys, BACK_KEY])

    def check_action(self, action, parameters):
        if action == "open_job":
            return self.item.held
        return self.can_start or action not in ("start", "tell", "hand_over")

    def action_open_job(self):
        # A worker, so that escape still works while the command runs.
        # Exclusive, so that a second press does not open a second job view;
        # in its own group, so that it does not cancel a reload.
        self.run_worker(open_job(self, self.item.key), group="job", exclusive=True)

    def action_reload(self):
        # A worker, so that escape still works while the command runs.
        # One read at a time, so that an older listing cannot arrive after a newer one.
        if self.reading is None or self.reading.is_finished:
            self.reading = self.run_worker(self.read_item())

    async def read_item(self):
        try:
            items = await self.client.items()
        except ClientError as error:
            self.say(" ".join(str(error).split()))
            return
        item = next((item for item in items if item.key == self.item.key), None)
        if item is None:
            self.say(f"{self.item.key} is no longer open.")
            return
        self.say("")
        self.item, self.items = item, items
        view = self.query_one("#item")
        await view.remove_children()
        await view.mount_all(item_lines(self.item, self.items))
        self.query_one(".key-hint", Static).update(self.key_line())

    def say(self, text):
        self.query_one(".item-notice", Static).update(text)

    def action_start(self):
        if self.item.refusal:
            self.say(self.item.refusal)
            return
        self.dismiss("start")

    def action_tell(self):
        self.dismiss("tell")

    def action_hand_over(self):
        if self.item.handover_refusal:
            self.say(self.item.handover_refusal)
            return
        self.dismiss("hand_over")
