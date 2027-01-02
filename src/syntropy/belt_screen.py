"""The belt screen: the lanes and the waiting jobs. Enter opens a job, escape goes back."""

import json
from datetime import UTC

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError
from syntropy.job_screen import JobScreen
from syntropy.watch import STALE_AFTER, parse_time, utc_now

KEYS = "↑/↓ move · enter job · u reload · esc back"


def line(text, classes, name=None):
    # Static accepts any value and only fails at layout, which closes the app.
    if not isinstance(text, str):
        raise TypeError(f"{classes} is not text")
    return Static(text, classes=classes, name=name, markup=False)


def status_lines(text, now):
    """The widgets for the printed status: a stopped daemon, the breaker, then each project."""
    status = json.loads(text)
    widgets = [line(status["breaker"], "error")] if status.get("breaker") else []
    last_poll = parse_time(status.get("last_poll"))
    if last_poll and now - last_poll > STALE_AFTER:
        polled = f"{last_poll.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        widgets.insert(0, line(f"the daemon last polled {polled}", "error"))
    for project in status["belt"]:
        widgets.append(line(project["project"], "belt-project"))
        for belt in project.get("belts", []):
            if belt["paused"]:
                widgets.append(line(f"{belt['name']} paused", "belt-row"))
        for lane in project["lanes"]:
            if lane["subject"]:
                busy = f"{lane['subject']}  {lane['stage']}  {lane['phase']}"
                widgets.append(line(busy, "belt-row belt-job", lane["subject"]))
        free = sum(not lane["subject"] for lane in project["lanes"])
        widgets.append(line(f"{free} free", "belt-row belt-free"))
        for job in project.get("waiting", []):
            waits = f"{job['subject']}  {job['phase']}  waits for you"
            widgets.append(line(waits, "belt-row belt-job", job["subject"]))
    return widgets


class BeltScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"),
        # Priority, or the list scrolls instead once a click or tab has focused it.
        Binding("down", "move(1)", "next", priority=True),
        Binding("up", "move(-1)", "previous", priority=True),
        Binding("enter", "open_job", "job"),
        Binding("u", "reload", "reload"),
    ]

    def __init__(self, client, clock=utc_now):
        super().__init__()
        self.client = client
        self.clock = clock
        self.cursor = 0
        self.listed = False  # until a read succeeds

    def compose(self):
        yield VerticalScroll(id="belt-status")
        yield Static(classes="belt-notice", markup=False)
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        self.start_reading()

    def start_reading(self):
        # A worker, so that escape still works while the command runs.
        self.reading = self.run_worker(self.read_status())

    def action_reload(self):
        # One read at a time, so that an older status cannot arrive after a newer one.
        if self.reading.is_finished:
            self.start_reading()

    async def read_status(self):
        try:
            widgets = await self.client.status(lambda text: status_lines(text, self.clock()))
            self.listed = True
            self.say("")
        except ClientError as error:
            one_line = " ".join(str(error).split())
            # What an earlier read listed stays.
            if self.listed:
                self.say(one_line)
                return
            widgets = [line(one_line, "belt-message")]
        view = self.query_one("#belt-status")
        # Asked now, so that a move made while the command ran counts.
        highlighted = [row.name for row in self.query(".highlighted")]
        await view.remove_children()
        await view.mount_all(widgets)
        keys = [row.name for row in self.query(".belt-job")]
        if highlighted and highlighted[0] in keys:
            self.cursor = keys.index(highlighted[0])
        self.action_move(0)

    def action_move(self, step):
        rows = list(self.query(".belt-job"))
        if not rows:
            return
        self.cursor = max(0, min(len(rows) - 1, self.cursor + step))
        for position, row in enumerate(rows):
            row.set_class(position == self.cursor, "highlighted")
        rows[self.cursor].scroll_visible()
        self.say("")

    def action_open_job(self):
        # A worker, so that escape still works while the command runs.
        # Exclusive, so that a second press does not open a second job view;
        # in its own group, so that it does not cancel a reload.
        for row in self.query(".highlighted"):
            self.run_worker(self.open_job(row.name), group="job", exclusive=True)

    async def open_job(self, key):
        try:
            number = await self.client.job_number(key)
        except ClientError as error:
            self.say(" ".join(str(error).split()))
            return
        if number is None:
            self.say(f"The belt lists no job for {key}.")
            return
        self.say("")
        self.app.push_screen(JobScreen(self.client, number, key))

    def say(self, text):
        self.query_one(".belt-notice", Static).update(text)
