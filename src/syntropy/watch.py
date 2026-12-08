"""Read the belt's state by running `conveyor status --json` and turn it into one short text."""

import json
import os
import shlex

from syntropy.client import run_command

DEFAULT_COMMAND = ["conveyor", "status", "--json"]
ENV_VAR = "SYNTROPY_STATUS_COMMAND"
UNKNOWN = "belt ?"


def belt_text(status):
    """One short text for the parsed status: busy lanes, the free count, and a tripped breaker."""
    lanes = [lane for project in status["belt"] for lane in project["lanes"]]
    busy = [f"{lane['subject']} {lane['stage']}" for lane in lanes if lane["subject"]]
    free = len(lanes) - len(busy)
    if busy:
        parts = ["belt " + ", ".join(busy)]
        if free:
            parts.append(f"{free} free")
    else:
        parts = ["belt free"]
    if status.get("breaker"):
        parts.append("breaker")
    return " · ".join(parts)


class Watch:
    def __init__(self, runner=run_command, environ=os.environ):
        self.runner = runner
        self.environ = environ

    def command(self):
        """The one place the command is chosen: the environment variable, else the default."""
        override = self.environ.get(ENV_VAR)
        return shlex.split(override) if override else list(DEFAULT_COMMAND)

    async def text(self):
        """The belt text, or `belt ?` when the command fails or prints something unreadable."""
        try:
            exit_code, stdout, _ = await self.runner(self.command())
            if exit_code != 0:
                return UNKNOWN
            return belt_text(json.loads(stdout))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return UNKNOWN
