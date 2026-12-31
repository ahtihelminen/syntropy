"""Read items, the night report and the belt by running a command and parsing what it prints.

The command line is the contract. Nothing here opens a database or imports the
tracker's own code.
"""

import asyncio
import json
import os
import shlex

from syntropy.board import parse_items

# Set the environment variable below to replace it.
DEFAULT_COMMAND = ["conveyor", "issues", "--json"]
ENV_VAR = "SYNTROPY_ITEMS_COMMAND"
REPORT_COMMAND = ["conveyor", "report", "--since", "24h", "--json"]
REPORT_ENV_VAR = "SYNTROPY_REPORT_COMMAND"
REPORT_KEYS = ("merged", "runs", "cost_usd", "waiting")
CARD_FIELDS = ("kind", "key", "title", "reason", "proposed_step")
STATUS_COMMAND = ["conveyor", "status", "--json"]
STATUS_ENV_VAR = "SYNTROPY_STATUS_COMMAND"


class ClientError(Exception):
    """A command's output could not be read. The message says why and carries its stderr."""


async def run_command(args):
    """Run the argument list and return (exit code, stdout, stderr) as text."""
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await process.communicate()
    return process.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")


def parse_report(text):
    report = json.loads(text)
    night = {key: report[key] for key in REPORT_KEYS}
    if type(night["cost_usd"]) not in (int, float):
        raise TypeError("cost_usd is not a number")
    for card in night["waiting"]:
        if any(field not in card for field in CARD_FIELDS):
            raise TypeError("a waiting entry lacks a field")
    return night


class Client:
    def __init__(self, runner=run_command, environ=os.environ):
        self.runner = runner
        self.environ = environ

    def command(self, env_var=ENV_VAR, default=DEFAULT_COMMAND):
        """The one place a command is chosen: the environment variable, else the default."""
        override = self.environ.get(env_var)
        return shlex.split(override) if override else list(default)

    async def items(self):
        return await self.read(self.command(), parse_items, "items")

    async def report(self):
        args = self.command(REPORT_ENV_VAR, REPORT_COMMAND)
        return await self.read(args, parse_report, "a report")

    async def status(self, parse):
        args = self.command(STATUS_ENV_VAR, STATUS_COMMAND)
        return await self.read(args, parse, "a status")

    async def read(self, args, parse, what):
        shown = shlex.join(args)
        try:
            exit_code, stdout, stderr = await self.runner(args)
        except OSError as error:
            raise ClientError(f"Could not run `{shown}`: {error}") from error
        if exit_code != 0:
            raise ClientError(f"`{shown}` exited with {exit_code}: {stderr.strip()}")
        try:
            return parse(stdout)
        except (ValueError, KeyError, TypeError) as error:
            raise ClientError(
                f"`{shown}` printed {what} that could not be read ({error!r}): {stderr.strip()}"
            ) from error


class FakeClient:
    """A stand-in for tests: returns the items parsed from the JSON text it is given."""

    def __init__(self, text):
        self.text = text

    async def items(self):
        return parse_items(self.text)
