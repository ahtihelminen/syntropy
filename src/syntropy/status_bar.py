"""The bottom line: the mode badge, the mode hint and the belt's state."""

from rich.cells import cell_len
from textual.containers import Horizontal

MODE_MEANINGS = {"manual": "you approve each change", "auto": "the agent goes on by itself"}


def mode_hint(mode):
    """What the mode does, then the keys: a narrow screen cuts the keys off first."""
    return f"{MODE_MEANINGS[mode]} · shift+tab to switch · ctrl+c to stop, twice to quit"


class StatusBar(Horizontal):
    """Shows the longest form of the belt's text that fits beside the badge, else the last one."""

    belt_texts = None

    def show_belt(self, *texts):
        """Take the forms of the belt's text, the longest first."""
        self.belt_texts = texts
        self.fit_belt()

    def fit_belt(self):
        # No children: a poll or a resize can arrive after the app has closed.
        if not self.belt_texts or not self.children:
            return
        mode, hint, belt = (self.query_one(name) for name in ("#mode", "#mode-hint", "#belt"))
        badge_width = cell_len(str(mode.render())) + mode.gutter.width
        margins = sum(
            widget.virtual_region_with_margin.width - widget.virtual_region.width
            for widget in (hint, belt)
        )
        # The hint keeps room for the mode's meaning; the belt text shortens first.
        meaning = MODE_MEANINGS[str(mode.render())]
        room = self.content_size.width - badge_width - margins - cell_len(meaning)
        fitting = (text for text in self.belt_texts if cell_len(text) <= room)
        belt.update(next(fitting, self.belt_texts[-1]))

    def on_resize(self):
        self.fit_belt()
