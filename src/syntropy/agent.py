"""The agent behind the chat: Claude Code, driven through the Agent SDK."""

from dataclasses import dataclass

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    TextBlock,
    ToolUseBlock,
)

PERMISSION_MODES = {"manual": "default", "auto": "acceptEdits"}


@dataclass
class Say:
    text: str


@dataclass
class UseTool:
    name: str
    summary: str


class ClaudeAgent:
    def __init__(self, project_dir, plugin_dir=None):
        plugins = [{"type": "local", "path": str(plugin_dir)}] if plugin_dir else []
        options = ClaudeAgentOptions(
            cwd=project_dir, plugins=plugins, setting_sources=["user", "project"]
        )
        self.client = ClaudeSDKClient(options)
        self.connected = False

    async def ask(self, prompt):
        if not self.connected:
            await self.client.connect()
            self.connected = True
        await self.client.query(prompt)
        async for message in self.client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        yield Say(block.text)
                    elif isinstance(block, ToolUseBlock):
                        yield UseTool(block.name, summarize(block.input))

    async def set_mode(self, mode):
        if self.connected:
            await self.client.set_permission_mode(PERMISSION_MODES[mode])
        else:
            self.client.options.permission_mode = PERMISSION_MODES[mode]


def summarize(tool_input):
    """The first value of a tool call's input, which is the file or command for most tools."""
    return str(next(iter(tool_input.values()), ""))
