"""The bottom line: the mode badge, the mode hint and the belt's state."""

from rich.cells import cell_len
from textual.containers import Horizontal

MODE_MEANINGS = {"manual": "you approve each change", "auto": "the agent goes on by itself"}


def mode_hint(mode):
    """What the mode does, then the keys: a narrow screen cuts the keys off first."""
    return f"{MODE_MEANINGS[mode]} · shift+tab to switch · ctrl+c to stop, twice to quit"


class StatusBar(Horizontal):
    """Shows the belt's full text when it fits beside the badge, else its short one."""

    belt_texts = None

    def show_belt(self, text, short):
        self.belt_texts = text, short
        self.fit_belt()

    def fit_belt(self):
        # No children: a poll or a resize can arrive after the app has closed.
        if not self.belt_texts or not self.children:
            return
        text, short = self.belt_texts
        mode, hint, belt = (self.query_one(name) for name in ("#mode", "#mode-hint", "#belt"))
        badge_width = cell_len(str(mode.render())) + mode.gutter.width
        margins = sum(
            widget.virtual_region_with_margin.width - widget.virtual_region.width
            for widget in (hint, belt)
        )
        # The hint keeps room for the mode's meaning; the belt text shortens first.
        meaning = MODE_MEANINGS[str(mode.render())]
        room = self.content_size.width - badge_width - margins - cell_len(meaning)
        belt.update(text if cell_len(text) <= room else short)

    def on_resize(self):
        self.fit_belt()
