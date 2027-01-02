"""One conversation: an agent, its log, its prompt queue, its mode and its approvals."""

import asyncio
import time

from textual.containers import VerticalScroll
from textual.widgets import Markdown

from syntropy.agent import (
    QUESTION_TOOL,
    Answered,
    Approval,
    Failed,
    Prompt,
    Say,
    SayEnd,
    SayPart,
    StartedAfresh,
    UseTool,
)
from syntropy.approval import ApprovalCard, card_for
from syntropy.header import Header
from syntropy.lines import chat_line


class ChatLog(VerticalScroll):
    """Stays at the bottom as lines arrive, until the reader scrolls up."""

    following = True  # not Textual's anchor(), which pushes a short chat to the bottom

    def watch_scroll_y(self, old, new):
        super().watch_scroll_y(old, new)
        self.following = new >= self.max_scroll_y

    def watch_virtual_size(self):  # a line arrived or grew
        self.call_next(self.follow)  # next, so that the new height is in place

    def on_resize(self):  # the chat got taller or shorter
        self.follow()

    def return_to_bottom(self):
        self.following = True
        self.follow()

    def follow(self):
        if self.following:
            self.scroll_end(animate=False, immediate=True)


GONE_NOTICE = "the remembered conversation no longer exists, so this is a new one"
FORGET = object()  # queued among the prompts: those after it start a new conversation
LONG_TURN_SECONDS = 30  # a person who is away is told when a turn this long ends


class PromptQueue(asyncio.Queue):
    def count_prompts(self):
        return sum(isinstance(entry, str) for entry in self._queue)  # not None or FORGET


class Session:
    def __init__(self, app, agent, name, folder, log_id):
        self.app = app
        self.agent = agent
        self.name = name
        self.mode = "manual"
        self.prompts = PromptQueue()
        self.taken = None  # what the worker took off the queue and is still handling
        self.busy = False
        self.has_run = False  # a turn, so that an idle tab can say it finished
        self.attention = False
        self.worker = None
        self.carry = None  # an item tab's command that tells a new conversation its item
        self.unchecked = False  # connect before any prompt, to learn whether the old one is there
        self.carry_due = False  # a new conversation has not had the carry yet
        self.held = None  # the prompt waiting for the carry to be answered first
        self.unsent = False  # the running turn was stopped before its prompt was sent
        self.stopped = False  # the person stopped the running turn
        self.ticks = 0
        self.turn_started = time.monotonic()
        self.step = ""  # the latest tool call, for the working line
        self.log = ChatLog(Header(folder, self.mode), id=log_id, classes="log")

    @property
    def active(self):
        return self.app.active is self

    @property
    def seconds_running(self):
        return int(time.monotonic() - self.turn_started)

    def show(self, line):
        return self.log.mount(line)

    def show_history(self):
        """Show the earlier lines of a conversation that is carried on, as live ones look."""
        sent = self.app.sent[self.name]
        recall = not sent  # a tab reopened in this run has its prompts already
        for event in self.agent.history():
            match event:
                case Prompt(text):
                    if recall:
                        sent.append(text)
                    self.show(chat_line("user", f"> {text}"))
                case Say(text):
                    self.show(Markdown(text, classes="line agent"))
                case UseTool(name, summary):
                    self.show_step(chat_line("tool", f"· {name} {summary}"))
                case Answered(summary):  # shown with focus on too, as the live choice is
                    self.show(chat_line("decision", f"✓ allowed {QUESTION_TOOL} {summary}"))

    def mark_attention(self):
        if not self.active:
            self.attention = True
            self.app.refresh_tabs()

    def waiting_card(self):
        """The oldest card still to be answered, or None."""
        cards = self.log.query(ApprovalCard)
        return next((card for card in cards if not card.approval.answer.done()), None)

    def deny_pending_approvals(self):
        for card in self.log.query(ApprovalCard):
            if not card.approval.answer.done():
                card.action_decide(False)

    def set_busy(self, busy):
        self.busy = busy
        self.app.sync_busy()

    def prompt_waiting(self):
        """True if a prompt is still to be sent. Meant for a tab that is not busy."""
        return isinstance(self.taken, str) or self.prompts.count_prompts() > 0

    async def answer_prompts(self):
        while True:
            self.taken = None
            prompt = self.taken = await self.prompts.get()  # None only asks for the check below
            if prompt is FORGET:
                await self.agent.forget()
                self.unchecked = False  # there is no old conversation left to check
                self.carry_due = bool(self.carry)
                continue
            if self.unchecked:
                try:
                    gone = await self.agent.connect()
                except Exception as error:  # still to be checked, so the prompt is not sent
                    if prompt:
                        self.show(chat_line("user", f"> {prompt}"))
                    self.show(chat_line("error", f"! {error}"))
                    self.mark_attention()
                    continue
                self.unchecked = False
                if gone:
                    self.start_afresh()
            if prompt or self.carry_due:
                await self.answer(prompt or self.carry)

    def start_afresh(self):
        self.show(chat_line("notice", GONE_NOTICE))
        self.carry_due = bool(self.carry)

    def owes_carry_before(self, prompt):
        return self.carry_due and prompt != self.carry

    async def answer(self, prompt):
        """Show the prompt and send it, after the carry if a new conversation has not had that."""
        self.show(chat_line("user", f"> {prompt}"))
        if not self.owes_carry_before(prompt) and await self.turn(prompt):
            return
        self.held = prompt
        await self.answer(self.carry)
        prompt, self.held = self.held, None
        if not prompt:  # stopped, and dropped like a queued prompt
            return
        if self.carry_due:
            self.show(chat_line("error", f"! not sent: {prompt}"))
        else:
            await self.turn(prompt)

    async def turn(self, prompt):
        """Show the agent's reply. False if the prompt was held back, unsent, for the carry."""
        sent = True
        self.unsent = False
        self.stopped = False
        self.ticks = 0
        self.turn_started = time.monotonic()
        self.has_run = True
        self.set_busy(True)
        reply = None  # the line that the next part of the text grows
        classes = "line agent opening"  # "opening" marks the turn's first line, for /copy
        try:
            async for event in self.agent.ask(prompt):
                match event:
                    case SayPart(text):
                        if reply is None or not reply.is_attached:  # /clear removed it
                            reply = Markdown(classes=classes)
                            classes = "line agent"
                            await self.show(reply)
                        await reply.append(text)
                    case SayEnd():
                        reply = None
                    case StartedAfresh():
                        self.start_afresh()
                        if self.owes_carry_before(prompt) and not self.unsent:
                            sent = False
                            break  # the agent has not sent the prompt yet
                    case Say(text, True):
                        self.show(Markdown(text, classes="line agent subagent"))
                    case Say(text):
                        self.show(Markdown(text, classes=classes))
                        classes = "line agent"
                    case Failed(reason) if not self.stopped:  # a stop is not an error
                        self.show(chat_line("error", f"! the turn ended in an error: {reason}"))
                    case UseTool(name, summary, subagent):
                        if not subagent:
                            reply = None
                        self.step = " ".join(f"{name} {summary}".split())
                        self.app.show_working()
                        self.show_step(chat_line("tool", f"· {name} {summary}"))
                    case Approval(subagent=subagent):
                        if not subagent:
                            reply = None
                        self.show(card_for(event, self))
                        self.mark_attention()
                        self.app.ring_if_away()
                        if len(self.app.screen_stack) > 1:  # another screen hides the chat
                            self.app.notify(f"{self.name} waits for approval", markup=False)
        except Exception as error:
            self.show(chat_line("error", f"! {error}"))
        else:
            if prompt == self.carry and not self.unsent:
                self.carry_due = False
        self.deny_pending_approvals()
        self.step = ""
        self.set_busy(False)
        self.mark_attention()
        if self.seconds_running >= LONG_TURN_SECONDS and not self.stopped:
            self.app.ring_if_away()
        return sent

    def show_step(self, line):
        """Show a line that is only a step on the way to the answer, unless focus hides it."""
        if not self.app.focus_mode:
            self.show(line)

    async def interrupt(self):
        if not self.busy:
            return
        self.stopped = True
        self.deny_pending_approvals()
        dropped = int(self.held is not None)
        self.held = None
        while not self.prompts.empty():
            self.prompts.get_nowait()
            dropped += 1
        self.app.show_working()
        self.unsent = await self.agent.interrupt()
        note = f", {dropped} queued prompt{'s' * (dropped != 1)} dropped" if dropped else ""
        self.show(chat_line("stopped", f"stopped{note}"))
