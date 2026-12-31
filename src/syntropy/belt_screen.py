"""The belt screen: the lanes and the waiting jobs. Escape goes back."""

from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static

KEYS = "esc back"


class BeltScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back")]

    def compose(self):
        yield Static(KEYS, classes="key-hint", markup=False)
