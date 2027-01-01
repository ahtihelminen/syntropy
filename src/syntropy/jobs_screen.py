"""The jobs screen: the belt's jobs, newest first, and how each ended. Read only."""

from operator import itemgetter

from rich.text import Text
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

KEYS = "↑/↓ move · esc back"


def job_row(job):
    """The item, then its outcome or else where it stands, then the reason."""
    state = job.get("outcome") or f"{job['stage']}  {job['phase']}"
    return "  ".join(filter(None, [job["subject"], state, job.get("outcome_reason")]))


class JobsScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back")]

    def __init__(self, client):
        super().__init__()
        self.client = client

    def compose(self):
        yield OptionList(id="jobs")
        yield Static(KEYS, classes="key-hint", markup=False)

    def on_mount(self):
        # A worker, so that escape still works while the command runs.
        self.run_worker(self.read_jobs())

    async def read_jobs(self):
        jobs = sorted(await self.client.all_jobs(), key=itemgetter("id"), reverse=True)
        options = (Option(Text(job_row(job)), id=str(job["id"])) for job in jobs)
        self.query_one("#jobs", OptionList).add_options(options)
