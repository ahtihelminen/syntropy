"""The board screen: open items grouped by status, read-only. Escape goes back to the chat."""

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy import board
from syntropy.client import ClientError

STATUS_CLASSES = 6
EMPTY_BOARD = "Nothing is open."


def line(text, classes):
    return Static(text, classes=classes, markup=False)


class BoardScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back")]

    def __init__(self, client):
        super().__init__()
        self.client = client

    def compose(self):
        yield VerticalScroll(id="board")

    async def on_mount(self):
        try:
            items = await self.client.items()
        except ClientError as error:
            one_line = " ".join(str(error).split())
            await self.query_one("#board").mount(line(one_line, "board-message"))
            return
        if not items:
            await self.query_one("#board").mount(line(EMPTY_BOARD, "board-message"))
            return
        open_keys = {item.key for item in items}
        widgets = []
        for position, (status, groups) in enumerate(board.group_items(items)):
            status_class = f"status-{position % STATUS_CLASSES}"
            widgets.append(line(status, f"board-heading {status_class}"))
            for group, group_rows in groups:
                widgets.append(line(group, f"board-group {status_class}"))
                for item in group_rows:
                    text = f"{item.key} {item.title}"
                    if item.blocked:
                        blockers = ", ".join(key for key in item.blocked_by if key in open_keys)
                        text += f"  ⊘ blocked by {blockers}"
                    widgets.append(line(text, f"board-row {status_class}"))
        await self.query_one("#board").mount_all(widgets)
