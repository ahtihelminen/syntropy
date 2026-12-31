"""The board screen: open items by status. Enter starts work on one, escape goes back."""

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy import board
from syntropy.client import ClientError
from syntropy.item_screen import ItemScreen

STATUS_CLASSES = 6
READING = "Reading the board…"
EMPTY_BOARD = "Nothing is open."
NOTHING_READY = "Nothing is ready to start."
KEYS = "↑/↓ move · enter start · v view · r ready · esc back"
BLOCKED = "⊘"
BLOCKING = "→"


def line(text, classes, name=None):
    return Static(text, classes=classes, name=name, markup=False)


def blocking_text(item, items):
    """One line naming what blocks item and what it blocks, empty when neither."""
    parts = []
    headings = ("Blocked by", "Blocks")
    for heading, related in zip(headings, board.relations(item, items), strict=True):
        if related:
            names = ", ".join(f"{other.key} {other.title}" for other in related)
            parts.append(f"{heading} {names}")
    return " · ".join(parts)


class BoardScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "previous", "previous", show=False),
        Binding("enter", "start", "start"),
        Binding("v", "view", "view"),
        Binding("r", "toggle_ready", "ready"),
    ]

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.cursor = 0
        self.items = []
        self.ready_only = False
        self.held_keys = set()
        self.epic_keys = set()

    def compose(self):
        with VerticalScroll(id="board"):
            yield line(READING, "board-message")
        yield line("", "board-blocking")
        yield line("", "board-notice")
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        # A worker, so that escape still works while the command runs.
        self.run_worker(self.read_items())

    async def read_items(self):
        try:
            items = await self.client.items()
        except ClientError as error:
            one_line = " ".join(str(error).split())
            await self.query_one("#board").remove_children()
            await self.query_one("#board").mount(line(one_line, "board-message"))
            return
        await self.query_one("#board").remove_children()
        if not items:
            await self.query_one("#board").mount(line(EMPTY_BOARD, "board-message"))
            return
        self.items = items
        self.held_keys = {item.key for item in items if item.held}
        self.epic_keys = {item.key for item in items if item.epic}
        await self.show_items()

    async def show_items(self):
        titles = {item.key: item.title for item in self.items}
        listed = [item for item in self.items if item.ready or not self.ready_only]
        widgets = []
        for position, (status, groups) in enumerate(board.group_items(listed)):
            status_class = f"status-{position % STATUS_CLASSES}"
            widgets.append(line(status, f"board-heading {status_class}"))
            for group, group_rows in groups:
                heading = f"{group} {titles[group]}" if group in titles else group
                widgets.append(line(heading, f"board-group {status_class}"))
                for item in group_rows:
                    text = f"{item.key} {item.title}"
                    if item.epic:
                        text += "  epic"
                    if item.held:
                        text += "  on the belt"
                    elif item.agent:
                        text += "  for the belt"
                    if item.blocked:
                        text += f"  {BLOCKED}"
                    if item.blocks:
                        text += f"  {BLOCKING}"
                    widgets.append(line(text, f"board-row {status_class}", item.key))
        if not listed:
            widgets = [line(NOTHING_READY, "board-message")]
        rows = self.rows()
        highlighted = rows[self.cursor].name if rows else None
        view = self.query_one("#board")
        # Locked, so that a key pressed during the first listing cannot list the rows twice.
        async with view.batch():
            await view.remove_children()
            await view.mount_all(widgets)
        keys = [row.name for row in self.rows()]
        self.cursor = keys.index(highlighted) if highlighted in keys else 0
        self.show_cursor()

    def rows(self):
        return list(self.query(".board-row"))

    def show_cursor(self):
        rows = self.rows()
        for position, row in enumerate(rows):
            row.set_class(position == self.cursor, "highlighted")
        text = ""
        if rows:
            item = next(item for item in self.items if item.key == rows[self.cursor].name)
            text = blocking_text(item, self.items)
        self.query_one(".board-blocking", Static).update(text)
        if rows:
            # After the refresh, as a longer line under the board leaves the rows less room.
            self.call_after_refresh(rows[self.cursor].scroll_visible)

    def move(self, step):
        rows = self.rows()
        if not rows:
            return
        self.cursor = max(0, min(len(rows) - 1, self.cursor + step))
        self.show_cursor()
        self.say("")

    def say(self, text):
        self.query_one(".board-notice", Static).update(text)

    def action_start(self):
        rows = self.rows()
        if not rows:
            return
        key = rows[self.cursor].name
        if key in self.held_keys:
            self.say(f"The belt holds {key}.")
            return
        if key in self.epic_keys:
            self.say(f"{key} is an epic: pick one of its items.")
            return
        self.app.pop_screen()
        self.app.call_later(self.app.open_item, key)

    def action_view(self):
        rows = self.rows()
        if not rows:
            return
        key = rows[self.cursor].name
        item = next(item for item in self.items if item.key == key)
        self.app.push_screen(ItemScreen(item, self.items))

    async def action_toggle_ready(self):
        self.ready_only = not self.ready_only
        # Before the items arrive, or on an empty board, the message stays.
        if self.items:
            self.say("")
            await self.show_items()

    def action_next(self):
        self.move(1)

    def action_previous(self):
        self.move(-1)
