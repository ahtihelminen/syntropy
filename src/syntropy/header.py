"""The header at the top of the chat log: a small logo, then the folder and the mode."""

from textual.containers import Vertical
from textual.widgets import Static

LOGO = "\n".join(
    [
        "┌─┐ ┬ ┬ ┌─┐ ┌┬┐ ┬─┐ ┌─┐ ┌─┐ ┬ ┬",
        "└─┐ └┬┘ │││  │  ├┬┘ │ │ ├─┘ └┬┘",
        "└─┘  ┴  ┘└┘  ┴  ┴└─ └─┘ ┴    ┴ ",
    ]
)


class Header(Vertical):
    def __init__(self, folder, mode):
        super().__init__(id="header")
        self.logo_text = LOGO
        self.folder = folder
        self.info_text = f"{folder} · {mode}"

    def compose(self):
        yield Static(self.logo_text, classes="logo", markup=False)
        yield Static(self.info_text, classes="header-info", markup=False)

    def show_mode(self, mode):
        self.info_text = f"{self.folder} · {mode}"
        self.query_one(".header-info", Static).update(self.info_text)
