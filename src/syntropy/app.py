"""The chat screen."""

import asyncio

from textual.app import App
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input, Markdown, Static

from syntropy.agent import Say, UseTool
from syntropy.commands import run_command

NEXT_MODE = {"manual": "auto", "auto": "manual"}


class SyntropyApp(App):
    CSS_PATH = "app.tcss"
    AUTO_FOCUS = "Input"
    BINDINGS = [Binding("shift+tab", "toggle_mode", "manual/auto", priority=True)]

    def __init__(self, agent):
        super().__init__()
        self.agent = agent
        self.mode = "manual"
        self.prompts = asyncio.Queue()

    def compose(self):
        yield VerticalScroll(id="log")
        yield Static("working…", id="working")
        yield Input(placeholder="Ask, or type / for commands")

    def show(self, line):
        log = self.query_one("#log")
        log.mount(line)
        log.scroll_end()

    def on_mount(self):
        self.run_worker(self.answer_prompts())

    async def answer_prompts(self):
        while True:
            prompt = await self.prompts.get()
            self.set_class(True, "busy")
            async for event in self.agent.ask(prompt):
                match event:
                    case Say(text):
                        self.show(Markdown(text, classes="line agent"))
                    case UseTool(name, summary):
                        self.show(Static(f"· {name} {summary}", classes="line tool"))
            self.set_class(False, "busy")

    def on_input_submitted(self, submitted):
        prompt = submitted.value
        submitted.input.clear()
        if prompt.startswith("/"):
            run_command(self, prompt)
            return
        self.show(Static(f"> {prompt}", classes="line user"))
        self.prompts.put_nowait(prompt)

    async def action_toggle_mode(self):
        self.mode = NEXT_MODE[self.mode]
        await self.agent.set_mode(self.mode)
        self.sub_title = self.mode
