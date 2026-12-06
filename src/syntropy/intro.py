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
        self.done = False

    def compose(self):
        yield Static(id="swarm", markup=False)

    def on_mount(self):
        width, height = self.size
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            self.finish()
            return
        self.draw()
        self.set_interval(FRAME_SECONDS, self.tick)

    def draw(self):
        width, height = self.size
        lines = swarm.frame(width, height, self.number)
        self.query_one("#swarm", Static).update("\n".join(lines))

    def finish(self):
        if self.done:
            return
        self.done = True
        self.app.pop_screen()

    def tick(self):
        if self.done:
            return
        if self.number >= swarm.LAST_FRAME:
            self.finish()
            return
        self.number += 1
        self.draw()

    def on_key(self, event):
        event.stop()
        self.finish()
