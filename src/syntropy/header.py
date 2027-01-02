"""The header at the top of the chat log: a small logo, then the folder, branch and mode."""

import subprocess

from textual.containers import Vertical
from textual.widgets import Static

LOGO = "\n".join(
    [
        "┌─┐ ┬ ┬ ┌─┐ ┌┬┐ ┬─┐ ┌─┐ ┌─┐ ┬ ┬",
        "└─┐ └┬┘ │││  │  ├┬┘ │ │ ├─┘ └┬┘",
        "└─┘  ┴  ┘└┘  ┴  ┴└─ └─┘ ┴    ┴ ",
    ]
)


def current_branch():
    """The branch of the folder syntropy runs in. Empty outside a repository or when detached."""
    command = ["git", "branch", "--show-current"]
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


class Header(Vertical):
    def __init__(self, folder, mode):
        super().__init__(id="header")
        self.logo_text = LOGO
        self.folder = folder
        self.info_text = self.describe(mode)

    def describe(self, mode):
        return " · ".join(filter(None, [self.folder, current_branch(), mode]))

    def compose(self):
        yield Static(self.logo_text, classes="logo", markup=False)
        yield Static(self.info_text, classes="header-info", markup=False)

    def show_mode(self, mode):
        self.info_text = self.describe(mode)
        self.query_one(".header-info", Static).update(self.info_text)
