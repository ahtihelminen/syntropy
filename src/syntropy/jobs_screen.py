"""The jobs screen: the belt's jobs, newest first, and how each ended. Read only."""

from operator import itemgetter

from rich.text import Text
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from syntropy.client import ClientError
from syntropy.job_screen import JobScreen

KEYS = "↑/↓ move · enter job · u reload · esc back"


def job_row(job):
    """The item, then its outcome or else where it stands, then the reason."""
    state = job.get("outcome") or f"{job['stage']}  {job['phase']}"
    return "  ".join(filter(None, [job["subject"], state, job.get("outcome_reason")]))


class JobsScreen(Screen):
    AUTO_FOCUS = "OptionList"  # so that the arrows and enter reach the list
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("u", "reload", "reload")]

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.listed = False  # until a read succeeds

    def compose(self):
        yield OptionList(id="jobs")
        yield Static(classes="jobs-notice", markup=False)
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        self.start_reading()

    def start_reading(self):
        # A worker, so that escape still works while the command runs.
        self.reading = self.run_worker(self.read_jobs())

    def action_reload(self):
        # One read at a time, so that an older list cannot arrive after a newer one.
        if self.reading.is_finished:
            self.start_reading()

    async def read_jobs(self):
        listed = self.query_one("#jobs", OptionList)
        notice = self.query_one(".jobs-notice", Static)
        try:
            jobs = await self.client.all_jobs()
        except ClientError as error:
            one_line = " ".join(str(error).split())
            # What an earlier read listed stays.
            if self.listed:
                notice.update(one_line)
                return
            listed.clear_options()
            listed.add_option(Option(Text(one_line), disabled=True))
            return
        self.listed = True
        notice.update("")
        # Asked now, so that a move made while the command ran counts.
        at = listed.highlighted
        highlighted = None if at is None else self.jobs[at]["id"]
        listed.clear_options()
        if not jobs:
            listed.add_option(Option("No jobs.", disabled=True))
            return
        self.jobs = sorted(jobs, key=itemgetter("id"), reverse=True)
        listed.add_options(Option(Text(job_row(job))) for job in self.jobs)
        numbers = [job["id"] for job in self.jobs]
        listed.highlighted = numbers.index(highlighted) if highlighted in numbers else 0

    def on_option_list_option_selected(self, selected):
        job = self.jobs[selected.option_index]
        self.app.push_screen(JobScreen(self.client, job["id"], job["subject"]))
