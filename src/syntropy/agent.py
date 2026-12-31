"""The agent behind the chat: Claude Code, driven through the Agent SDK."""

import asyncio
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
)

PERMISSION_MODES = {"manual": "default", "auto": "acceptEdits"}


@dataclass
class Say:
    text: str


@dataclass
class SayPart:
    """The next piece of a text block that is still being written."""

    text: str


@dataclass
class SayEnd:
    """The text block written in parts is complete."""


@dataclass
class UseTool:
    name: str
    summary: str


@dataclass
class Approval:
    """A change the agent wants to make. `answer` resolves to (allowed, reason) once decided."""

    tool: str
    summary: str
    tool_input: dict = field(default_factory=dict)
    answer: asyncio.Future = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )

    def allow(self):
        if not self.answer.done():
            self.answer.set_result((True, ""))

    def deny(self, reason):
        if not self.answer.done():
            self.answer.set_result((False, reason))


class ClaudeAgent:
    def __init__(self, project_dir, plugin_dir=None, new_conversation=False, operator=False):
        plugins = [{"type": "local", "path": str(plugin_dir)}] if plugin_dir else []
        self.session_file = session_file(project_dir) if operator else None
        remembered = None
        if operator and not new_conversation and self.session_file.exists():
            remembered = self.session_file.read_text()
        options = ClaudeAgentOptions(
            cwd=project_dir,
            plugins=plugins,
            resume=remembered,
            continue_conversation=not new_conversation and not remembered,
            setting_sources=["user", "project"],
            can_use_tool=self.can_use_tool,
            include_partial_messages=True,
        )
        self.client = ClaudeSDKClient(options)
        self.continues_conversation = not new_conversation
        self.connected = False
        self.failed = False  # the last turn raised, so the client is not to be used again
        self.session_id = None  # of the last finished reply
        self.interrupt_requested = False
        self.mode = "manual"
        self.events = asyncio.Queue()

    async def ask(self, prompt):
        self.interrupt_requested = False
        if self.failed:
            await self.replace_client()
        if not self.connected:
            await self.client.connect()
            self.connected = True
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
        streamed = False  # whether the next complete text block was already sent in parts
        try:
            async for message in self.client.receive_response():
                if isinstance(message, StreamEvent):
                    delta = message.event.get("delta", {})
                    if delta.get("type") == "text_delta":
                        streamed = True
                        await events.put(SayPart(delta["text"]))
                elif isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            await events.put(SayEnd() if streamed else Say(block.text))
                            streamed = False
                        elif isinstance(block, ToolUseBlock):
                            await events.put(UseTool(block.name, summarize(block.input)))
                elif isinstance(message, ResultMessage):
                    self.remember(message.session_id)
        finally:
            await events.put(None)

    def remember(self, session_id):
        """Only the operator's conversation is resumed after a restart; issue tabs keep no file."""
        self.session_id = session_id
        if not self.session_file:
            return
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.session_file.write_text(session_id)

    async def can_use_tool(self, tool, tool_input, context):
        if self.mode == "auto":
            return PermissionResultAllow()
        approval = Approval(tool, summarize(tool_input), tool_input)
        await self.events.put(approval)
        allowed, reason = await approval.answer
        return PermissionResultAllow() if allowed else PermissionResultDeny(message=reason)

    async def interrupt(self):
        if self.connected:
            await self.client.interrupt()
        else:
            self.interrupt_requested = True

    async def disconnect(self):
        if self.connected or self.failed:
            await self.client.disconnect()

    async def set_mode(self, mode):
        self.mode = mode
        if self.connected:
            await self.client.set_permission_mode(PERMISSION_MODES[mode])
        else:
            self.client.options.permission_mode = PERMISSION_MODES[mode]


def session_file(project_dir):
    """Where the session id to resume in this project folder is kept."""
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    name = hashlib.sha256(str(project_dir).encode()).hexdigest()
    return Path(state) / "syntropy" / "sessions" / name


def summarize(tool_input):
    """The first value of a tool call's input, which is the file or command for most tools."""
    return str(next(iter(tool_input.values()), ""))
