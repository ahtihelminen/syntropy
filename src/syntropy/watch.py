"""Read the belt's state by running `conveyor status --json` and turn it into one short text."""

import asyncio
import json
import os
import shlex
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from syntropy.client import STATUS_COMMAND as DEFAULT_COMMAND
from syntropy.client import STATUS_ENV_VAR as ENV_VAR
from syntropy.client import run_command

UNKNOWN = "belt ?"


def belt_text(status, short=False, free_count=True):
    """One short text for the parsed status: lanes, jobs waiting for you, a breaker, a paused belt.

    The short form counts the busy lanes instead of listing them. Without the free count it is
    shorter still.
    """
    lanes = [lane for project in status["belt"] for lane in project["lanes"]]
    busy = [f"{lane['subject']} {lane['stage']}" for lane in lanes if lane["subject"]]
    free = len(lanes) - len(busy)
    if busy:
        parts = [f"belt {len(busy)} busy" if short else "belt " + ", ".join(busy)]
        if free and free_count:
            parts.append(f"{free} free")
    else:
        parts = ["belt free"]
    waiting = sum(len(project.get("waiting", [])) for project in status["belt"])
    if waiting:
        parts.append(f"{waiting} for you")
    if status.get("breaker"):
        parts.append("breaker")
    if any(belt["paused"] for project in status["belt"] for belt in project.get("belts", [])):
        parts.append("paused")
    return " · ".join(parts)


DOWN_NOTICE = "the belt stopped: its status command fails or its daemon has not polled lately"
UP_NOTICE = "the belt is back"
DOWN_TEXT = "belt DOWN"
FAILURES_TO_DOWN = 2
STALE_AFTER = timedelta(minutes=3)


@dataclass(frozen=True)
class Result:
    """One poll: the text to show and its kind.

    Kinds: ok (fresh last_poll), unfielded (no usable last_poll), stale (last_poll too old),
    failed (the command failed), unreadable (the command ran but printed something unusable).
    """

    text: str
    kind: str
    short: str | None = None  # for a screen too narrow for the text
    shortest: str | None = None  # for a screen too narrow for the short one


@dataclass(frozen=True)
class State:
    name: str  # up, down or unknown
    failures: int  # failed polls in a row


START = State("unknown", 0)


def next_state(previous, result):
    """The state after a poll, and the transition ("down" or "up") when the belt changed."""
    if result.kind == "failed":
        failures = previous.failures + 1
        if failures < FAILURES_TO_DOWN and previous.name != "down":
            return State(previous.name, failures), None
        return State("down", failures), None if previous.name == "down" else "down"
    if result.kind == "stale":
        return State("down", 0), None if previous.name == "down" else "down"
    if result.kind == "unreadable":
        return State(previous.name, 0), None
    name = "up" if result.kind == "ok" else "unknown"
    return State(name, 0), "up" if previous.name == "down" else None


def parse_time(value):
    """A timezone-aware datetime from an ISO string, or None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def utc_now():
    return datetime.now(UTC)


POLL_TIMEOUT = 10  # seconds, less than the time between two polls


class Watch:
    def __init__(self, runner=run_command, environ=os.environ, clock=utc_now, timeout=POLL_TIMEOUT):
        self.runner = runner
        self.environ = environ
        self.clock = clock
        self.timeout = timeout

    def command(self):
        """The one place the command is chosen: the environment variable, else the default."""
        override = self.environ.get(ENV_VAR)
        args = shlex.split(override) if override else list(DEFAULT_COMMAND)
        if not args:
            raise ValueError(f"{ENV_VAR} holds no command")
        return args

    async def poll(self):
        """Run the command once and say what came of it."""
        try:
            async with asyncio.timeout(self.timeout):  # cancels the call, which kills the command
                exit_code, stdout, _ = await self.runner(self.command())
        except (OSError, ValueError):  # a TimeoutError is an OSError
            return Result(UNKNOWN, "failed")
        if exit_code != 0:
            return Result(UNKNOWN, "failed")
        try:
            status = json.loads(stdout)
            text, short = belt_text(status), belt_text(status, short=True)
            shortest = belt_text(status, short=True, free_count=False)
        except (ValueError, KeyError, TypeError, AttributeError):
            return Result(UNKNOWN, "unreadable")
        last_poll = parse_time(status.get("last_poll"))
        if last_poll is None:
            return Result(text, "unfielded", short, shortest)
        if self.clock() - last_poll > STALE_AFTER:
            return Result(text, "stale", short, shortest)
        return Result(text, "ok", short, shortest)

    async def text(self):
        """The belt text, or `belt ?` when the command fails or prints something unreadable."""
        return (await self.poll()).text
