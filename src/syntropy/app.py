"""The chat screen."""

import itertools
import time
from collections import defaultdict
from pathlib import Path

from rich.cells import cell_len
from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from syntropy import commands
from syntropy.approval import ApprovalCard
from syntropy.board_screen import BoardPlace
from syntropy.client import Client
from syntropy.commands import run_command
from syntropy.files import partial_path, project_files
from syntropy.header import Header
from syntropy.lines import chat_line, spinner_frame, working_text
from syntropy.morning_memory import MorningMemory
from syntropy.prompt_box import PromptBox
from syntropy.session import Session
from syntropy.status_bar import StatusBar, mode_hint
from syntropy.tab_memory import TabMemory
from syntropy.watch import DOWN_NOTICE, DOWN_TEXT, START, UP_NOTICE, next_state

QUIT_WINDOW = 2.0
NEXT_MODE = {"manual": "auto", "auto": "manual"}
REASON_PLACEHOLDER = "Type the reason for the denial"
MAX_FILES = 50  # typing more of the path narrows a longer list


def tab_state(session):
    """What the session's conversation is doing, to follow its name in the tab line."""
    if session.busy:
        if session.waiting_card():
            return " waits for you"
        return f" {spinner_frame(session.ticks)} {session.seconds_running}s"
    return " finished" * session.has_run


class SyntropyApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "syntropy"
    AUTO_FOCUS = "PromptBox"
    BINDINGS = [
        Binding("shift+tab", "toggle_mode", "manual/auto", priority=True),
        Binding("down", "move_highlight(1)", priority=True),
        Binding("up", "move_highlight(-1)", priority=True),
        Binding("tab", "complete", priority=True),
        Binding("escape", "back_or_interrupt"),
        Binding("ctrl+o", "reach_card", show=False),
        Binding("pageup", "page_chat(-1)", show=False),
        Binding("pagedown", "page_chat(1)", show=False),
        Binding("ctrl+c", "stop_or_quit", priority=True),
        Binding("ctrl+q", "null", show=False),
        Binding("ctrl+pageup", "cycle(-1)", show=False, priority=True),
        Binding("ctrl+pagedown", "cycle(1)", show=False, priority=True),
        *[Binding(f"alt+{n}", f"switch({n - 1})", show=False, priority=True) for n in range(1, 10)],
    ]

    def __init__(
        self,
        agent,
        folder=None,
        client=None,
        clock=time.monotonic,
        belt=None,
        belt_interval=15,
        new_agent=None,
        reopen_tabs=True,
    ):
        super().__init__(ansi_color=True)
        self.new_agent = new_agent
        self.reopen_tabs = reopen_tabs  # the item tabs of the last run
        self.denying = None  # the card whose reason for the denial is being typed
        self.belt = belt
        self.belt_interval = belt_interval
        self.belt_timer = None
        self.belt_segment = None
        self.status_bar = StatusBar(id="status-bar")
        self.belt_state = START
        self.client = client or Client()
        self.morning = MorningMemory(Path.cwd())
        self.tab_memory = TabMemory(Path.cwd())
        self.board_place = BoardPlace()
        self.files = None  # the project's files, while an `@` word is being typed
        self.partial = None  # what follows the `@` of the word at the cursor
        self.folder = folder or Path.cwd().name
        self.theme = "ansi-dark"
        self.focus_mode = True
        self.clock = clock
        self.last_ctrl_c = None
        self.operator = Session(self, agent, "operator", self.folder, "log")
        self.sessions = [self.operator]
        self.active = self.operator
        self.log_numbers = itertools.count(2)
        # Each tab name has the prompts sent from it, oldest first. A closed tab keeps its own.
        self.sent = defaultdict(list)

    @property
    def agent(self):
        return self.active.agent

    @property
    def mode(self):
        return self.active.mode

    @property
    def prompts(self):
        return self.active.prompts

    def compose(self):
        yield Horizontal(Static("1 operator", classes="tab active", markup=False), id="tabs")
        yield self.operator.log
        yield Static(working_text(0, 0), id="working", markup=False)
        yield OptionList(id="suggestions")
        yield PromptBox(placeholder="Ask, or type / for commands", highlight_cursor_line=False)
        with self.status_bar:
            yield Static("manual", id="mode", classes="mode-manual")
            yield Static(mode_hint("manual"), id="mode-hint")
            if self.belt:
                self.belt_segment = Static("belt …", id="belt", markup=False)
                yield self.belt_segment

    def show(self, line):
        """Show a line in the session on screen."""
        self.active.show(line)

    def show_mode_badge(self):
        badge = self.query_one("#mode", Static)
        badge.update(self.mode)
        badge.set_classes(f"mode-{self.mode}")
        self.query_one("#mode-hint", Static).update(mode_hint(self.mode))
        self.status_bar.fit_belt()

    def tab_label(self, number, session, short):
        name, auto, state = session.name, " auto", tab_state(session)
        dot = " ●" * session.attention
        if short:
            name = "op" if session is self.operator else name.rsplit("-", 1)[-1]
            auto = " »"
            if state == " waits for you":
                state, dot = " waits", ""
        auto = auto * (session.mode == "auto")
        return f"{number} {name}{auto}{state}{dot}"

    def ring_if_away(self):
        """Ring the terminal bell for a person who is looking at another window."""
        if not self.app_focus:
            self.bell()

    def refresh_tabs(self):
        # A loop, not query_one: the timer can fire at shutdown, after the line is removed.
        for tabs in self.query("#tabs"):
            tabs.display = len(self.sessions) > 1
            tabs.remove_class("tight")  # measure with the usual gaps
            pairs = list(enumerate(zip(tabs.children, self.sessions, strict=False), 1))
            short = self.tabs_width(pairs, False) > self.size.width
            for number, (tab, session) in pairs:
                tab.update(self.tab_label(number, session, short))
                tab.set_class(session is self.active, "active")
            tabs.set_class(self.tabs_width(pairs, True) > self.size.width, "tight")

    def tabs_width(self, pairs, short):
        return sum(
            cell_len(self.tab_label(number, session, short)) + tab.gutter.width
            for number, (tab, session) in pairs
        )

    def on_resize(self):
        self.call_after_refresh(self.refresh_tabs)  # self.size still has the old width here

    def sync_busy(self):
        self.set_class(self.active.busy, "busy")
        if any(session.busy for session in self.sessions):
            self.spinner.resume()
        else:
            self.spinner.pause()
        self.show_working()
        self.refresh_tabs()

    async def add_session(self, agent, name, folder=None):
        """Open a tab with its own conversation and start answering its prompts."""
        session = Session(self, agent, name, folder or name, f"log-{next(self.log_numbers)}")
        session.log.display = False
        self.sessions.append(session)
        await self.query_one("#tabs").mount(Static("", classes="tab", markup=False))
        await self.mount(session.log, before=self.query_one("#working"))
        session.worker = self.run_worker(session.answer_prompts)
        self.refresh_tabs()
        return session

    async def open_item(self, key):
        """Go to the item's tab. A new one carries on the item's conversation, or starts to."""
        for index, session in enumerate(self.sessions):
            if session.name == key:
                self.switch_to(index)
                return
        session = await self.add_item_tab(key)
        self.switch_to(self.sessions.index(session))
        self.save_tabs()
        session.prompts.put_nowait(None)  # connect now: to check the old one, or to send the carry

    async def add_item_tab(self, key):
        """A tab for the item, which sends nothing and connects nothing until it is asked to."""
        session = await self.add_session(self.new_agent(item=key), key)
        session.carry = f"/conveyor:carry {key}"
        session.show_history()
        if session.agent.continues_conversation:
            session.show(chat_line("notice", "continuing this item's conversation"))
            session.unchecked = True
        else:
            session.carry_due = True
        return session

    def save_tabs(self):
        self.tab_memory.save([session.name for session in self.sessions[1:]])  # not the operator

    def switch_to(self, index):
        if not 0 <= index < len(self.sessions):
            return
        leaving = self.active
        leaving.log.display = False
        leaving.attention = leaving.attention or leaving.waiting_card() is not None
        self.active = self.sessions[index]
        self.active.log.display = True
        self.active.attention = False
        self.show_mode_badge()
        self.sync_busy()
        self.refresh_tabs()
        box = self.query_one(PromptBox)
        if self.active is not leaving:
            self.screen_stack[0].clear_selection()  # it would stay selected in the hidden chat
            self.end_reason()  # its card is in the tab that was left
            box.change_tab(self.active.name)
        card = None if box.text else self.active.waiting_card()
        (card or box).focus()

    def draft_for_operator(self, text):
        """Go to the operator and put `text` in the prompt box, for the person to finish."""
        self.switch_to(0)
        box = self.query_one(PromptBox)
        box.text = "\n".join(filter(None, [box.text, text]))
        box.move_cursor(box.document.end)
        box.focus()  # not an approval card the operator may have waiting

    def action_reach_card(self):
        if card := self.active.waiting_card():
            card.focus()

    def action_page_chat(self, step):
        log = self.active.log
        page = log.scroll_page_up if step < 0 else log.scroll_page_down
        page(animate=False)

    def action_switch(self, index):
        self.switch_to(index)

    def action_cycle(self, step):
        self.switch_to((self.sessions.index(self.active) + step) % len(self.sessions))

    async def close_session(self, session):
        """Close a tab and its agent. The operator stays."""
        if session is self.operator:
            return False
        if session is self.active:
            self.switch_to(0)
        session.deny_pending_approvals()
        session.worker.cancel()
        self.sessions.remove(session)
        self.save_tabs()
        await self.query_one("#tabs").children[-1].remove()
        await session.log.remove()
        self.sync_busy()  # the closed tab may have been the only one running
        await session.agent.disconnect()
        return True

    async def on_mount(self):
        self.operator.show_history()
        if self.agent.continues_conversation:
            notice = "continuing the last conversation (start fresh with --new)"
            self.show(chat_line("notice", notice))
        self.spinner = self.set_interval(0.1, self.tick_working, pause=True)
        self.refresh_tabs()
        self.screen_change_signal.subscribe(self, self.on_screen_change)
        self.operator.worker = self.run_worker(self.operator.answer_prompts())
        if self.belt:
            self.belt_timer = self.set_interval(self.belt_interval, self.tick_belt)
            self.run_worker(self.tick_belt())
        for key in self.tab_memory.read() if self.reopen_tabs else []:
            await self.add_item_tab(key)

    def on_screen_change(self, screen):
        if len(self.screen_stack) == 1:  # back on the chat, where the card itself shows
            self.clear_notifications()

    async def tick_belt(self):
        result = await self.belt.poll()
        self.belt_state, transition = next_state(self.belt_state, result)
        down = self.belt_state.name == "down"
        forms = [DOWN_TEXT] if down else [result.text, result.short, result.shortest]
        self.status_bar.show_belt(*filter(None, forms))
        self.belt_segment.set_class(down, "down")
        if transition == "down":
            self.operator.show(chat_line("error", DOWN_NOTICE))
        elif transition == "up":
            self.operator.show(chat_line("notice", UP_NOTICE))

    def tick_working(self):
        for session in self.sessions:
            session.ticks += session.busy
        self.show_working()
        self.refresh_tabs()

    def show_working(self):
        session = self.active
        step = session.step if self.focus_mode else ""  # with focus off the log shows every step
        # A loop, not query_one: the timer can fire at shutdown, after the line is removed.
        for working in self.query("#working"):
            queued = session.prompts.count_prompts()
            width = working.content_region.width
            text = working_text(session.ticks, session.seconds_running, step, queued, width)
            working.update(text)

    def on_text_area_changed(self, changed):
        self.suggest(changed.text_area)

    def on_text_area_selection_changed(self, changed):
        if "@" in changed.text_area.text:  # the cursor may have moved to or from an `@` word
            self.suggest(changed.text_area)

    def suggest(self, box):
        """List what the `@` word at the cursor, or else the `/` command line, could be."""
        row, column = box.cursor_location
        line = box.document.get_line(row)
        partial = partial_path(line[:column], line[column:])
        if box.shows_a_sent_prompt():
            partial = None  # the arrows go on to the other prompts
        self.partial = partial
        if partial is None:
            self.files = None  # the next `@` word lists the folder again
            rows = commands.command_rows(self.agent.commands)
            names = [name for name in rows if f"/{name}".startswith(box.text)]
            typed = box.text.removeprefix("/")
            command_line = box.text.startswith("/") and not self.denying
            self.show_suggestions(rows, names if command_line else [], typed)
            return
        if self.files is None:
            self.files = project_files(Path.cwd())
        typed = partial.casefold()

        def rank(path):
            """A file name that starts with the typed text, then one that contains it."""
            name = Path(path).name.casefold()
            return not name.startswith(typed), typed not in name

        matching = [path for path in self.files if typed in path.casefold()]
        paths = sorted(matching, key=rank)[:MAX_FILES]
        if paths == [partial]:
            paths = []  # the word already names the only match
        self.show_suggestions(dict(zip(paths, paths, strict=True)), paths, partial)

    def show_suggestions(self, rows, names, typed):
        suggestions = self.query_one("#suggestions", OptionList)
        suggestions.clear_options()
        suggestions.add_options(Option(Text(rows[name]), id=name) for name in names)
        suggestions.display = bool(names)
        # A whole name is highlighted over a longer one.
        suggestions.highlighted = names.index(typed) if typed in names else 0 if names else None

    def check_action(self, action, parameters):
        if action in ("move_highlight", "complete"):
            return self.query_one("#suggestions").display
        if action in ("reach_card", "page_chat"):
            return len(self.screen_stack) == 1
        return True

    def action_move_highlight(self, step):
        suggestions = self.query_one("#suggestions", OptionList)
        if step > 0:
            suggestions.action_cursor_down()
        else:
            suggestions.action_cursor_up()

    def highlighted_suggestion(self):
        suggestions = self.query_one("#suggestions", OptionList)
        return suggestions.get_option_at_index(suggestions.highlighted or 0).id

    def action_complete(self):
        box = self.query_one(PromptBox)
        if self.partial is None:
            box.text = "/" + self.highlighted_suggestion()
            box.move_cursor(box.document.end)
        else:
            row, column = box.cursor_location
            path = "@" + self.highlighted_suggestion()
            box.replace(
                path,
                (row, column - len(self.partial) - 1),
                (row, column),
                maintain_selection_offset=False,
            )

    def on_prompt_box_submitted(self, submitted):
        prompt = submitted.text
        if card := self.denying:
            self.end_reason()
            card.action_decide(False, prompt.strip())
            return
        one_word = prompt.startswith("/") and " " not in prompt
        if one_word and self.partial is None and self.query_one("#suggestions").display:
            prompt = "/" + self.highlighted_suggestion()
        submitted.prompt_box.clear()
        if not prompt.strip():
            return
        self.active.log.return_to_bottom()
        if prompt.startswith("/") and run_command(self, prompt):
            return
        self.sent[self.active.name].append(prompt)
        self.active.prompts.put_nowait(prompt)
        self.show_working()

    def ask_reason(self, card):
        """Have the prompt box take the reason for denying `card`."""
        box = self.query_one(PromptBox)
        self.denying = card
        self.usual_placeholder, box.placeholder = box.placeholder, REASON_PLACEHOLDER
        self.set_aside = box.text, box.browsed, box.place
        box.text, box.browsed = "", None
        box.focus()

    def end_reason(self):
        """Go back to taking prompts. What was typed of a reason is dropped."""
        if self.denying:
            box = self.screen_stack[0].query_one(PromptBox)  # another screen may be on top
            card, self.denying = self.denying, None
            card.hint.update(card.hint_text(card.has_focus))
            box.placeholder = self.usual_placeholder
            box.text, box.browsed, box.place = self.set_aside
            box.move_cursor(box.document.end)

    async def action_back_or_interrupt(self):
        if self.denying:
            self.denying.focus()
        else:
            await self.action_interrupt()

    def deny_pending_approvals(self):
        self.active.deny_pending_approvals()

    def exit(self, *args, **kwargs):
        for card in self.query(ApprovalCard):
            card.approval.deny("Syntropy was closed.")
        super().exit(*args, **kwargs)

    async def on_unmount(self):
        if self.belt_timer:
            self.belt_timer.stop()
        for session in self.sessions:
            await session.agent.disconnect()

    async def action_interrupt(self):
        await self.active.interrupt()

    async def action_stop_or_quit(self):
        """Like Claude Code: ctrl+c stops a running turn, and two presses within the window quit.

        With text selected in the chat it only copies that.
        """
        on_chat = len(self.screen_stack) == 1
        selected = self.screen.get_selected_text() if on_chat else None
        if selected:  # '' once the selected widgets were rebuilt, with nothing highlighted
            self.copy_to_clipboard(selected)
            return
        now = self.clock()
        pair = self.last_ctrl_c is not None and now - self.last_ctrl_c <= QUIT_WINDOW
        self.last_ctrl_c = now
        if pair:
            self.exit()
        elif self.active.busy:
            await self.action_interrupt()
        else:
            self.show(chat_line("notice", "press ctrl+c again to quit"))

    async def action_toggle_mode(self):
        session = self.active
        session.mode = NEXT_MODE[session.mode]
        await session.agent.set_mode(session.mode)
        self.show_mode_badge()
        self.refresh_tabs()
        if session in self.sessions:
            session.log.query_one(Header).show_mode(session.mode)
