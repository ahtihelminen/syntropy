"""The job view: one job and its runs, read only. Escape goes back."""

import time

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError

READING = "Reading the job…"
KEYS = "u reload · esc back"


def line(text, classes):
    return Static(text, classes=classes, markup=False)


def history_text(entry):
    """An entry as conveyor prints it: text, or the values of an object."""
    if isinstance(entry, str):
        return entry
    return " · ".join(str(value) for value in entry.values() if value is not None)


def cost_text(cost):
    return "no cost" if cost is None else f"${cost:.2f}"


def is_time(value):
    """Whether value is a number that can be turned into a local time."""
    if type(value) not in (int, float):  # a bool is an int, but not a time
        return False
    try:
        time.localtime(value)  # fails on NaN, Infinity and numbers out of range
    except (OverflowError, OSError, ValueError):
        return False
    return True


def time_text(run):
    """When a run started, local time, and how long it took. Nothing if that is not known."""
    match run:
        case {"started": started, "ended": None} if is_time(started):
            duration = "still running"
        case {"started": started, "ended": ended} if is_time(started) and is_time(ended):
            duration = f"{int(ended - started) // 60} min"
        case _:
            return ""
    return f" · {time.strftime('%H:%M', time.localtime(started))} · {duration}"


def job_lines(view):
    job = view["job"]
    widgets = [
        line(f"Stage: {job['stage']}", "job-line"),
        line(f"Phase: {job['phase']}", "job-line"),
        line(f"Outcome: {job.get('outcome') or 'none'}", "job-line"),
        line(f"Reason: {job.get('outcome_reason') or 'none'}", "job-line"),
        line(f"Change: {job.get('change_ref') or 'none'}", "job-line"),
        line(f"Last error: {job['last_error'] or 'none'}", "job-line"),
        line("History", "job-heading"),
    ]
    widgets += [line(history_text(entry), "job-row") for entry in job["history"]]
    widgets.append(line("Runs", "job-heading"))
    for run in view["runs"]:
        text = f"{run['role']} · {run['status']} · {cost_text(run['cost_usd'])}"
        widgets.append(line(text + time_text(run), "job-row"))
    return widgets


async def open_job(screen, key):
    """Open the job view of the belt's job for key over screen, or have screen say why not."""
    try:
        number = await screen.client.job_number(key)
    except ClientError as error:
        screen.say(" ".join(str(error).split()))
        return
    if number is None:
        screen.say(f"The belt lists no job for {key}.")
        return
    screen.say("")
    screen.app.push_screen(JobScreen(screen.client, number, key))


class JobScreen(Screen):
    AUTO_FOCUS = "VerticalScroll"  # so that the arrows scroll a long history
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("u", "reload", "reload")]

    def __init__(self, client, number, key):
        super().__init__()
        self.client = client
        self.number = number
        self.key = key
        self.listed = False  # until a read succeeds

    def compose(self):
        with VerticalScroll(id="job"):
            yield line(f"Job {self.number} · {self.key}", "job-title")
            yield line(READING, "job-message")
        yield Static(classes="job-notice", markup=False)
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        self.start_reading()

    def start_reading(self):
        # A worker, so that escape still works while the command runs.
        self.reading = self.run_worker(self.read_job())

    def action_reload(self):
        # One read at a time, so that an older job cannot arrive after a newer one.
        if self.reading.is_finished:
            self.start_reading()

    async def read_job(self):
        try:
            widgets = job_lines(await self.client.job(self.number))
            self.listed = True
            self.say("")
        except ClientError as error:
            one_line = " ".join(str(error).split())
            # What an earlier read listed stays.
            if self.listed:
                self.say(one_line)
                return
            widgets = [line(one_line, "job-message")]
        view = self.query_one("#job")
        await view.remove_children(view.children[1:])  # all but the title
        await view.mount_all(widgets)

    def say(self, text):
        self.query_one(".job-notice", Static).update(text)
