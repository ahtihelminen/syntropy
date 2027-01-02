"""The agent behind the chat: Claude Code, driven through the Agent SDK."""

import asyncio
import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultError,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
    get_session_messages,
    list_sessions,
)

PERMISSION_MODES = {"manual": "default", "auto": "acceptEdits"}
QUESTION_TOOL = "AskUserQuestion"
TODO_TOOL = "TodoWrite"
PATH_KEYS = ("file_path", "notebook_path")  # where a file tool's input names its file
# the SDK has no error class of its own for this, only the text
MISSING_CONVERSATION = "No conversation found with session ID"
# what Claude Code writes down as the person's, though they did not type it
NOT_TYPED = (
    "<local-command-",
    "<bash-",
    "<task-notification>",
    "<system-reminder>",
    "[Request interrupted by user",
    "This session is being continued from a previous conversation",  # after a compaction
)
COMMAND_TAGS = ("command-name", "command-args")  # a slash command is written down in these


@dataclass
class Prompt:
    """A prompt of the person's from earlier in the conversation."""

    text: str


@dataclass
class Say:
    text: str
    subagent: bool = False  # a subagent's text is not part of the reply


@dataclass
class SayPart:
    """The next piece of a text block that is still being written."""

    text: str


@dataclass
class SayEnd:
    """The text block written in parts is complete."""


@dataclass
class Failed:
    """The turn ended in an error."""

    reason: str


@dataclass
class StartedAfresh:
    """The conversation to resume no longer exists, so a new one has taken its place."""


@dataclass
class UseTool:
    name: str
    summary: str
    subagent: bool = False  # a subagent's step does not interrupt the reply


@dataclass
class Answered:
    """Questions of the agent's from earlier, with what the person chose."""

    summary: str


@dataclass
class Approval:
    """A change or a question of the agent's. `answer` resolves to (allowed, reason)."""

    tool: str
    summary: str
    tool_input: dict = field(default_factory=dict)
    answer: asyncio.Future = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    subagent: bool = False  # a subagent's request does not interrupt the reply
    answers: dict = field(default_factory=dict)  # of a question: its text to the chosen label

    def allow(self):
        if not self.answer.done():
            self.answer.set_result((True, ""))

    def deny(self, reason):
        if not self.answer.done():
            self.answer.set_result((False, reason))


class ClaudeAgent:
    def __init__(
        self,
        project_dir,
        plugin_dir=None,
        new_conversation=False,
        operator=False,
        item=None,
        written=None,  # the session files written in this run, shared between agents
    ):
        plugins = [{"type": "local", "path": str(plugin_dir)}] if plugin_dir else []
        self.session_file = session_file(project_dir, item) if operator or item else None
        self.item = item
        self.written = set() if written is None else written
        remembered = None
        usable = not new_conversation or self.session_file in self.written
        if self.session_file and usable and self.session_file.exists():
            remembered = self.session_file.read_text()
        options = ClaudeAgentOptions(
            cwd=project_dir,
            plugins=plugins,
            resume=remembered or None,  # empty: /new dropped the conversation
            # never for an item: the folder's last conversation is not the item's
            continue_conversation=not (item or new_conversation or remembered is not None),
            setting_sources=["user", "project"],
            can_use_tool=self.can_use_tool,
            include_partial_messages=True,
        )
        self.options = options  # every client gets this one object, so it stays current
        self.client = ClaudeSDKClient(options)
        self.continues_conversation = bool(remembered or options.continue_conversation)
        self.connected = False
        self.failed = False  # the last turn raised, so the client is not to be used again
        self.gone = False  # the conversation was found gone, and no new one has connected yet
        self.session_id = None  # of the last finished reply
        self.interrupt_requested = False
        self.mode = "manual"
        self.events = asyncio.Queue()
        self.commands = {}  # the agent's slash commands, name to description, once connected

    def history(self):
        """The prompts, replies and tool steps of the conversation to carry on, oldest first.

        Nothing if the transcript cannot be read: it only serves to remind the person.
        """
        try:
            return self.read_history()
        except Exception:  # the file is Claude Code's own, and its format may change
            return []

    def read_history(self):
        folder = str(self.options.cwd)
        session_id = self.options.resume
        if not session_id and self.options.continue_conversation:
            latest = list_sessions(folder, limit=1, include_worktrees=False)
            session_id = latest[0].session_id if latest else None
        if not session_id:
            return []
        messages = get_session_messages(session_id, folder)
        results = tool_results(messages)
        return [event for message in messages for event in past_events(message, results, folder)]

    async def ask(self, prompt):
        self.interrupt_requested = False
        if self.failed:
            await self.replace_client()
        if not self.connected:
            if await self.connect():
                yield StartedAfresh()
            if self.interrupt_requested:
                return
        events = self.events = asyncio.Queue()
        try:
            await self.client.query(prompt)
            reading = asyncio.create_task(self.read_response(events))
            try:
                while (event := await events.get()) is not None:
                    yield event
                await reading
            finally:
                reading.cancel()
        except Exception:
            self.connected = False
            self.failed = True
            raise

    async def connect(self):
        """Connect. True if the conversation to resume was gone and a new one was started."""
        try:
            await self.client.connect()
        except ResultError as error:
            if MISSING_CONVERSATION not in str(error):
                raise
            self.gone = True  # kept until a new one has connected
            await self.forget(dropped=False)
            await self.client.connect()
        self.connected = True
        info = await self.client.get_server_info()
        self.commands = {  # each description on one line
            command["name"]: " ".join(command["description"].split())
            for command in info.get("commands", [])
        }
        gone, self.gone = self.gone, False
        return gone

    async def forget(self, dropped=True):
        """Drop the conversation's id, here and on disk, for a client that starts a new one.

        `dropped` is the person's /new: the operator's file stays, empty, so that a restart
        does not continue that conversation.
        """
        self.session_id = None
        if self.session_file:
            if dropped and not self.item:
                self.session_file.parent.mkdir(parents=True, exist_ok=True)
                self.session_file.write_text("")
            else:
                self.session_file.unlink(missing_ok=True)
        self.client.options.resume = None
        self.client.options.continue_conversation = False
        await self.replace_client()
        self.connected = False

    async def replace_client(self):
        """A new client, which takes up the conversation where the last finished reply left it."""
        await self.client.disconnect()
        options = self.client.options
        if self.session_id:
            options.resume = self.session_id
            options.continue_conversation = False
        options.permission_mode = PERMISSION_MODES[self.mode]
        self.client = ClaudeSDKClient(options)
        self.failed = False

    async def read_response(self, events):
        """Feed the reply's events to `ask`, which the permission callback also feeds."""
        streamed = ""  # the text sent in parts whose complete block has not arrived
        try:
            async for message in self.client.receive_response():
                if isinstance(message, StreamEvent):
                    if message.parent_tool_use_id:  # a subagent's, not part of the reply
                        continue
                    if message.event.get("type") == "message_start" and streamed:  # cut off
                        await events.put(SayEnd())
                        streamed = ""
                    delta = message.event.get("delta", {})
                    if delta.get("type") == "text_delta":
                        streamed += delta["text"]
                        await events.put(SayPart(delta["text"]))
                elif isinstance(message, AssistantMessage):
                    subagent = bool(message.parent_tool_use_id)
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            if subagent:
                                await events.put(Say(block.text, subagent))
                                continue
                            if streamed:
                                await events.put(SayEnd())
                            if block.text != streamed:  # not the block that was just streamed
                                await events.put(Say(block.text))
                            streamed = ""
                        elif isinstance(block, ToolUseBlock):
                            shown = shown_input(block.input, self.options.cwd)
                            summary = summarize(block.name, shown)
                            await events.put(UseTool(block.name, summary, subagent))
                elif isinstance(message, ResultMessage):
                    self.remember(message.session_id)
                    if message.is_error:
                        await events.put(Failed(ending(message)))
        finally:
            await events.put(None)

    def remember(self, session_id):
        """Keep the id for a reconnect, and on disk for the operator and for an item's tab."""
        self.session_id = session_id
        if not self.session_file:
            return
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.session_file.write_text(session_id)
        self.written.add(self.session_file)

    async def can_use_tool(self, tool, tool_input, context):
        question = tool == QUESTION_TOOL  # only the person can answer it, in any mode
        if self.mode == "auto" and not question:
            return PermissionResultAllow()
        subagent = bool(context.agent_id)
        shown = shown_input(tool_input, self.options.cwd)  # for the card, never sent back
        approval = Approval(tool, summarize(tool, shown), shown, subagent=subagent)
        await self.events.put(approval)
        allowed, reason = await approval.answer
        if not allowed:
            return PermissionResultDeny(message=reason)
        answered = {**tool_input, "answers": approval.answers} if question else None
        return PermissionResultAllow(updated_input=answered)

    async def interrupt(self):
        """Stop the turn. True if its prompt was not yet sent, and now will not be."""
        if self.connected:
            await self.client.interrupt()
        else:
            self.interrupt_requested = True
        return self.interrupt_requested

    async def disconnect(self):
        if self.connected or self.failed:
            await self.client.disconnect()

    async def set_mode(self, mode):
        self.mode = mode
        if self.connected:
            await self.client.set_permission_mode(PERMISSION_MODES[mode])
        else:
            self.client.options.permission_mode = PERMISSION_MODES[mode]


def ending(result):
    """What ended a turn in an error, by the most telling field the result has."""
    errors = "; ".join(result.errors or [])
    return errors or result.result or result.terminal_reason or result.subtype


def content_blocks(message):
    content = message.message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def tool_results(messages):
    """The text of each tool call that succeeded in a transcript, by the call's id."""
    return {
        block["tool_use_id"]: block["content"]
        for message in messages
        if message.type == "user"
        for block in content_blocks(message)
        if block["type"] == "tool_result"
        and not block.get("is_error")  # denied or failed
        and isinstance(block.get("content"), str)
    }


def chosen_answers(tool_input, result):
    """Each question with its answer, read from Claude Code's wording: "question"="answer"."""
    chosen = []
    for question in (question["question"] for question in tool_input["questions"]):
        pair = f'"{re.escape(question)}"="(.*?)"(?=, "|\\. | selected preview:| notes:)'
        if answer := re.search(pair, result, re.DOTALL):
            chosen.append(f"{question} → {answer[1]}")
    return " · ".join(chosen)


def past_events(message, results, folder):
    """What one message of a transcript showed in the chat."""
    blocks = content_blocks(message)
    texts = [block["text"] for block in blocks if block["type"] == "text"]
    if message.type == "user":
        if prompt := typed_prompt("\n".join(texts)):
            yield Prompt(prompt)
        return
    for block in blocks:
        if block["type"] == "text":
            yield Say(block["text"])
        elif block["type"] == "tool_use":
            name, tool_input, result = block["name"], block["input"], results.get(block["id"])
            if name == QUESTION_TOOL and result and (chosen := chosen_answers(tool_input, result)):
                yield Answered(chosen)
            else:
                yield UseTool(name, summarize(name, shown_input(tool_input, folder)))


def typed_prompt(text):
    """The prompt as the person typed it, or "" for a message that is not one of theirs."""
    if text.startswith(NOT_TYPED):
        return ""
    if not text.startswith(("<command-message>", "<command-name>")):
        return text
    parts = [re.search(f"<{tag}>(.*?)</{tag}>", text, re.DOTALL) for tag in COMMAND_TAGS]
    return " ".join(part[1] for part in parts if part and part[1])


def state_folder():
    """Where syntropy keeps what must outlive a run."""
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(state) / "syntropy"


def session_file(project_dir, item=None):
    """Where the session id to resume is kept: the operator's in this folder, or an item's."""
    owner = f"{project_dir}\0{item}" if item else str(project_dir)
    name = hashlib.sha256(owner.encode()).hexdigest()
    return state_folder() / "sessions" / name


def shown_input(tool_input, folder):
    """A copy of the input to show, with a file under the project folder named from there."""
    shown = dict(tool_input)
    for key in PATH_KEYS:
        # a tool line comes before the input has been checked
        if isinstance(path := shown.get(key), str):
            shown[key] = shown_path(path, folder)
    return shown


def shown_path(path, folder):
    file = Path(path)
    if ".." in file.parts or not file.is_relative_to(folder):  # ".." may lead out again
        return path
    return str(file.relative_to(folder))


def summarize_todos(todos):
    for item in todos:
        if item["status"] == "in_progress":
            return item["content"]
    return "1 item" if len(todos) == 1 else f"{len(todos)} items"


def summarize(tool, tool_input):
    """The questions asked, the to-do list's current item or else the first value of the input.

    That value is a file or command for most. A list or object is not shown: the first plain
    text of the input stands in for it.
    """
    try:
        if tool == QUESTION_TOOL:
            return " · ".join(question["question"] for question in tool_input["questions"])
        if tool == TODO_TOOL:
            return summarize_todos(tool_input["todos"])
    except (KeyError, TypeError):  # a tool line comes before the input has been checked
        pass
    first = next(iter(tool_input.values()), "")
    if isinstance(first, list | dict):
        return next((value for value in tool_input.values() if isinstance(value, str)), "")
    return str(first)
