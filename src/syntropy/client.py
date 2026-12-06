"""Read open items by running a command line and parsing what it prints.

The command line is the contract. Nothing here opens a database or imports the
tracker's own code.
"""

import asyncio
import os
import shlex

from syntropy.board import parse_items

# This command does not exist yet. Set the environment variable below to replace it.
DEFAULT_COMMAND = ["conveyor", "issues", "--json"]
ENV_VAR = "SYNTROPY_ITEMS_COMMAND"


class ClientError(Exception):
    """The items could not be read. The message says why and carries the command's stderr."""


async def run_command(args):
    """Run the argument list and return (exit code, stdout, stderr) as text."""
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await process.communicate()
    return process.returncode, stdout.decode(), stderr.decode()


class Client:
    def __init__(self, runner=run_command, environ=os.environ):
        self.runner = runner
        self.environ = environ

    def command(self):
        """The one place the command is chosen: the environment variable, else the default."""
        override = self.environ.get(ENV_VAR)
        return shlex.split(override) if override else list(DEFAULT_COMMAND)

    async def items(self):
        args = self.command()
        shown = shlex.join(args)
        try:
            exit_code, stdout, stderr = await self.runner(args)
        except OSError as error:
            raise ClientError(f"Could not run `{shown}`: {error}") from error
        if exit_code != 0:
            raise ClientError(f"`{shown}` exited with {exit_code}: {stderr.strip()}")
        try:
            return parse_items(stdout)
        except (ValueError, KeyError, TypeError) as error:
            raise ClientError(
                f"`{shown}` printed items that could not be read ({error!r}): {stderr.strip()}"
            ) from error


class FakeClient:
    """A stand-in for tests: returns the items parsed from the JSON text it is given."""

    def __init__(self, text):
        self.text = text

    async def items(self):
        return parse_items(self.text)
