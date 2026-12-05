"""The chat screen."""

from textual.app import App
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from syntropy.agent import Say, UseTool

NEXT_MODE = {"manual": "auto", "auto": "manual"}


class SyntropyApp(App):
    AUTO_FOCUS = "Input"
    BINDINGS = [Binding("shift+tab", "toggle_mode", "manual/auto", priority=True)]

    def __init__(self, agent):
        super().__init__()
        self.agent = agent
        self.mode = "manual"

    def compose(self):
        yield VerticalScroll(id="log")
        yield Input(placeholder="Ask, or type / for commands")

    def show(self, text):
        log = self.query_one("#log")
        log.mount(Static(text, classes="line"))
        log.scroll_end()

    async def on_input_submitted(self, submitted):
        prompt = submitted.value
        submitted.input.clear()
        self.show(f"> {prompt}")
        async for event in self.agent.ask(prompt):
            match event:
                case Say(text):
                    self.show(text)
                case UseTool(name, summary):
                    self.show(f"· {name} {summary}")

    async def action_toggle_mode(self):
        self.mode = NEXT_MODE[self.mode]
        await self.agent.set_mode(self.mode)
        self.sub_title = self.mode
