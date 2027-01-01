"""The belt screen: the lanes and the waiting jobs. Escape goes back."""

import json

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError

KEYS = "esc back"


def line(text, classes):
    # Static accepts any value and only fails at layout, which closes the app.
    if not isinstance(text, str):
        raise TypeError(f"{classes} is not text")
    return Static(text, classes=classes, markup=False)


def status_lines(text):
    """The widgets for the printed status: the breaker first, then each project."""
    status = json.loads(text)
    widgets = [line(status["breaker"], "error")] if status.get("breaker") else []
    for project in status["belt"]:
        widgets.append(line(project["project"], "belt-project"))
        for belt in project.get("belts", []):
            if belt["paused"]:
                widgets.append(line(f"{belt['name']} paused", "belt-row"))
        for lane in project["lanes"]:
            if lane["subject"]:
                busy = f"{lane['subject']}  {lane['stage']}  {lane['phase']}"
                widgets.append(line(busy, "belt-row"))
        free = sum(not lane["subject"] for lane in project["lanes"])
        widgets.append(line(f"{free} free", "belt-row belt-free"))
        for job in project.get("waiting", []):
            waits = f"{job['subject']}  {job['phase']}  waits for you"
            widgets.append(line(waits, "belt-row"))
    return widgets


class BeltScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back")]

    def __init__(self, client):
        super().__init__()
        self.client = client

    def compose(self):
        yield VerticalScroll(id="belt-status")
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        # A worker, so that escape still works while the command runs.
        self.run_worker(self.read_status())

    async def read_status(self):
        try:
            widgets = await self.client.status(status_lines)
        except ClientError as error:
            widgets = [line(" ".join(str(error).split()), "belt-message")]
        await self.query_one("#belt-status").mount_all(widgets)
