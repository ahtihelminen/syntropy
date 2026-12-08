"""The chat screen."""

import asyncio
import time
from pathlib import Path

from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Input, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from syntropy import commands
from syntropy.agent import Approval, Say, UseTool
from syntropy.approval import ApprovalCard
from syntropy.client import Client
from syntropy.commands import run_command
from syntropy.header import Header
from syntropy.lines import chat_line, working_text
from syntropy.watch import DOWN_NOTICE, DOWN_TEXT, START, UP_NOTICE, next_state

QUIT_WINDOW = 2.0
NEXT_MODE ={"manual": "auto", "auto": "manual"}


class SyntropyApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "syntropy"
    AUTO_FOCUS = "Input"
    BINDINGS = [
        Binding("shift+tab", "toggle_mode", "manual/auto", priority=True),
        Binding("down", "move_highlight(1)", priority=True),
        Binding("up", "move_highlight(-1)", priority=True),
        Binding("tab", "complete", priority=True),
        Binding("escape", "interrupt"),
        Binding("ctrl+c", "stop_or_quit", priority=True),
        Binding("ctrl+q", "null", show=False),
    ]

    def __init__(
        self, agent, folder=None, client=None, clock=time.monotonic, belt=None, belt_interval=15
    ):
        super().__init__(ansi_color=True)
        self.belt = belt
        self.belt_interval = belt_interval
        self.belt_timer = None
        self.belt_segment = None
        self.belt_state = START
        self.client = client or Client()
        self.folder = folder or Path.cwd().name
        self.theme = "ansi-dark"
        self.agent = agent
        self.mode = "manual"
        self.focus_mode = True
        self.prompts = asyncio.Queue()
        self.ticks = 0
        self.turn_started = time.monotonic()
        self.clock = clock
        self.last_ctrl_c = None

    def compose(self):
        with VerticalScroll(id="log"):
            yield Header(self.folder, self.mode)
        yield Static(working_text(0, 0), id="working", markup=False)
        yield OptionList(id="suggestions")
        yield Input(placeholder="Ask, or type / for commands")
        with Horizontal(id="status-bar"):
            yield Static("manual", id="mode", classes="mode-manual")
            yield Static("shift+tab to switch · ctrl+c to stop, twice to quit", id="mode-hint")
            if self.belt:
                self.belt_segment = Static("belt …", id="belt", markup=False)
                yield self.belt_segment

    def show(self, line):
        log = self.query_one("#log")
        log.mount(line)
        log.scroll_end()

    def show_step(self, line):
        """Show a line that is only a step on the way to the answer, unless focus hides it."""
        if not self.focus_mode:
            self.show(line)

    def on_mount(self):
        if self.agent.continues_conversation:
            notice = "continuing the last conversation (start fresh with --new)"
            self.show(chat_line("notice", notice))
        self.spinner = self.set_interval(0.1, self.tick_working, pause=True)
        self.run_worker(self.answer_prompts())
        if self.belt:
            self.belt_timer = self.set_interval(self.belt_interval, self.tick_belt)
            self.run_worker(self.tick_belt())

    async def tick_belt(self):
        result = await self.belt.poll()
        self.belt_state, transition = next_state(self.belt_state, result)
        down = self.belt_state.name == "down"
        self.belt_segment.update(DOWN_TEXT if down else result.text)
        self.belt_segment.set_class(down, "down")
        if transition == "down":
            self.show(chat_line("error", DOWN_NOTICE))
        elif transition == "up":
            self.show(chat_line("notice", UP_NOTICE))

    def tick_working(self):
        self.ticks += 1
        seconds = int(time.monotonic() - self.turn_started)
        self.query_one("#working", Static).update(working_text(self.ticks, seconds))

    async def answer_prompts(self):
        while True:
            prompt = await self.prompts.get()
            self.show(chat_line("user", f"> {prompt}"))
            self.set_class(True, "busy")
            self.ticks = 0
            self.turn_started = time.monotonic()
            self.spinner.resume()
            try:
                async for event in self.agent.ask(prompt):
                    match event:
                        case Say(text):
                            self.show(Markdown(text, classes="line agent"))
                        case UseTool(name, summary):
                            self.show_step(chat_line("tool", f"· {name} {summary}"))
                        case Approval():
                            self.show(ApprovalCard(event))
            except Exception as error:
                self.show(chat_line("error", f"! {error}"))
            self.deny_pending_approvals()
            self.set_class(False, "busy")
            self.spinner.pause()

    def on_input_changed(self, changed):
        suggestions = self.query_one("#suggestions", OptionList)
        line = changed.value
        names = [name for name in commands.COMMANDS if f"/{name}".startswith(line)]
        rows = commands.command_rows()
        suggestions.clear_options()
        suggestions.add_options(Option(Text(rows[name]), id=name) for name in names)
        suggestions.display = line.startswith("/") and bool(names)
        suggestions.highlighted = 0 if names else None

    def check_action(self, action, parameters):
        if action in ("move_highlight", "complete"):
            return self.query_one("#suggestions").display
        return True

    def action_move_highlight(self, step):
        suggestions = self.query_one("#suggestions", OptionList)
        if step > 0:
            suggestions.action_cursor_down()
        else:
            suggestions.action_cursor_up()

    def highlighted_command(self):
        suggestions = self.query_one("#suggestions", OptionList)
        return "/" + suggestions.get_option_at_index(suggestions.highlighted or 0).id

    def action_complete(self):
        line = self.query_one(Input)
        line.value = self.highlighted_command()
        line.cursor_position = len(line.value)

    def on_input_submitted(self, submitted):
        prompt = submitted.value
        one_word = prompt.startswith("/") and " " not in prompt
        if one_word and self.query_one("#suggestions").display:
            prompt = self.highlighted_command()
        submitted.input.clear()
        if prompt.startswith("/") and run_command(self, prompt):
            return
        self.prompts.put_nowait(prompt)

    def deny_pending_approvals(self):
        for card in self.query(ApprovalCard):
            if not card.approval.answer.done():
                card.action_decide(False)

    def exit(self, *args, **kwargs):
        for card in self.query(ApprovalCard):
            card.approval.deny("Syntropy was closed.")
        super().exit(*args, **kwargs)

    async def on_unmount(self):
        if self.belt_timer:
            self.belt_timer.stop()
        await self.agent.disconnect()

    async def action_interrupt(self):
        if not self.has_class("busy"):
            return
        self.deny_pending_approvals()
        dropped = 0
        while not self.prompts.empty():
            self.prompts.get_nowait()
            dropped += 1
        await self.agent.interrupt()
        note = f", {dropped} queued prompt{'s' * (dropped != 1)} dropped" if dropped else ""
        self.show(chat_line("stopped", f"stopped{note}"))

    async def action_stop_or_quit(self):
        """Like Claude Code: ctrl+c stops a running turn, and two presses within the window quit."""
        now = self.clock()
        pair = self.last_ctrl_c is not None and now - self.last_ctrl_c <= QUIT_WINDOW
        self.last_ctrl_c = now
        if pair:
            self.exit()
        elif self.has_class("busy"):
            await self.action_interrupt()
        else:
            self.show(chat_line("notice", "press ctrl+c again to quit"))

    async def action_toggle_mode(self):
        self.mode = NEXT_MODE[self.mode]
        await self.agent.set_mode(self.mode)
        badge = self.query_one("#mode", Static)
        badge.update(self.mode)
        badge.set_classes(f"mode-{self.mode}")
