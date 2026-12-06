"""The intro screen: plays the dot swarm, then pops itself. Any key skips it."""

from textual.screen import Screen
from textual.widgets import Static

from syntropy import swarm

FRAME_SECONDS = 0.05
MIN_WIDTH = 31
MIN_HEIGHT = 5


class IntroScreen(Screen):
    def __init__(self):
        super().__init__()
        self.number = 0

    def compose(self):
        yield Static(id="swarm", markup=False)

    def on_mount(self):
        width, height = self.size
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            self.app.pop_screen()
            return
        self.draw()
        self.set_interval(FRAME_SECONDS, self.tick)

    def draw(self):
        width, height = self.size
        lines = swarm.frame(width, height, self.number)
        self.query_one("#swarm", Static).update("\n".join(lines))

    def tick(self):
        if self.number >= swarm.LAST_FRAME:
            self.app.pop_screen()
            return
        self.number += 1
        self.draw()

    def on_key(self, event):
        event.stop()
        self.app.pop_screen()
