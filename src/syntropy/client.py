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


def report_command(window="24h"):
    return ["conveyor", "report", "--since", window, "--json"]


REPORT_COMMAND = report_command()
REPORT_ENV_VAR = "SYNTROPY_REPORT_COMMAND"
NUMBER_KEYS = ("merged", "runs", "cost_usd")
REPORT_KEYS = (*NUMBER_KEYS, "waiting")
CARD_FIELDS = ("kind", "key", "reason", "proposed_step")
# What a report may also list, and the fields each entry of a list carries.
LIST_FIELDS = {
    "questions": {
        "project": str,
        "repository": str,
        "id": str,
        "status": str,
        "requirement": str,
        "provisional": bool,
        "title": str,
        "question": str,
        "command": str,
    },
    "refused": {"project": str, "key": str, "reasons": list},
}
STATUS_COMMAND = ["conveyor", "status", "--json"]
STATUS_ENV_VAR = "SYNTROPY_STATUS_COMMAND"
STATUS_TIMEOUT = 10  # seconds, for the belt screen's read
# The job number and --json follow, also after a replacement.
JOB_COMMAND = ["conveyor", "job"]
JOB_ENV_VAR = "SYNTROPY_JOB_COMMAND"
JOBS_COMMAND = ["conveyor", "jobs", "--json"]
# The same variable replaces both job lists.
ALL_JOBS_COMMAND = ["conveyor", "jobs", "--all", "--json"]
JOBS_ENV_VAR = "SYNTROPY_JOBS_COMMAND"


class ClientError(Exception):
    """A command's output could not be read. The message says why and carries its stderr."""


async def run_command(args):
    """Run the argument list and return (exit code, stdout, stderr) as text."""
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        # Closing kills a child that still runs. It also drops the pipes, which a process the
        # child started may hold open: wait() would otherwise wait for that process too.
        process._transport.close()
        await process.wait()
        raise
    return process.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")


def parse_report(text):
    report = json.loads(text)
    night = {key: report[key] for key in REPORT_KEYS}
    for key in NUMBER_KEYS:
        if type(night[key]) not in (int, float):
            raise TypeError(f"{key} is not a number")
    if not isinstance(night["waiting"], list):
        raise TypeError("waiting is not a list")
    for card in night["waiting"]:
        # A group on hold and a held item are the entries conveyor sends without a title.
        untitled = card["kind"] in ("on_hold", "held_item") and "title" not in card
        for field in CARD_FIELDS if untitled else (*CARD_FIELDS, "title"):
            if not isinstance(card[field], str):
                raise TypeError(f"{field} of a waiting entry is not text")
        if type(card.get("job")) not in (int, type(None)):
            raise TypeError("job of a waiting entry is not a number")
        if type(card.get("change")) not in (int, float, str, type(None)):
            raise TypeError("change of a waiting entry is not a number or text")
    for name, fields in LIST_FIELDS.items():
        if name not in report:
            continue
        night[name] = report[name]
        if not isinstance(night[name], list):
            raise TypeError(f"{name} is not a list")
        for entry in night[name]:
            for field, kind in fields.items():
                if not isinstance(entry[field], kind):
                    raise TypeError(f"{field} in {name} is not a {kind.__name__}")
    for entry in night.get("refused", []):
        reasons = entry["reasons"]
        if not reasons or not all(isinstance(reason, str) for reason in reasons):
            raise TypeError("reasons in refused is not a list of texts")
    return night


def parse_job(text):
    view = json.loads(text)
    job, runs = view["job"], view["runs"]
    for field in ("stage", "phase"):
        if not isinstance(job[field], str):
            raise TypeError(f"{field} is not text")
    if not isinstance(job["last_error"], str | None):
        raise TypeError("last_error is not text")
    for field in ("outcome", "outcome_reason", "change_ref"):
        if not isinstance(job.get(field), str | None):
            raise TypeError(f"{field} is not text")
    history = job["history"]
    if not isinstance(history, list) or not all(isinstance(entry, str | dict) for entry in history):
        raise TypeError("history is not a list of entries")
    if not isinstance(runs, list):
        raise TypeError("runs is not a list")
    for run in runs:
        for field in ("role", "status"):
            if not isinstance(run[field], str):
                raise TypeError(f"{field} of a run is not text")
        if type(run["cost_usd"]) not in (int, float, type(None)):
            raise TypeError("cost_usd of a run is not a number")
    return view


def parse_jobs(text):
    jobs = json.loads(text)
    if not isinstance(jobs, list):
        raise TypeError("the jobs are not a list")
    for job in jobs:
        if type(job["id"]) is not int:
            raise TypeError("id of a job is not a number")
        if not isinstance(job["subject"], str):
            raise TypeError("subject of a job is not text")
    return jobs


def parse_all_jobs(text):
    """A job list that also says where each job stands."""
    jobs = parse_jobs(text)
    for job in jobs:
        for field in ("stage", "phase"):
            if not isinstance(job[field], str):
                raise TypeError(f"{field} of a job is not text")
        for field in ("outcome", "outcome_reason"):
            if not isinstance(job.get(field), str | None):
                raise TypeError(f"{field} of a job is not text")
    return jobs


class Client:
    def __init__(self, runner=run_command, environ=os.environ, status_timeout=STATUS_TIMEOUT):
        self.runner = runner
        self.environ = environ
        self.status_timeout = status_timeout

    def command(self, env_var=ENV_VAR, default=DEFAULT_COMMAND):
        """The one place a command is chosen: the environment variable, else the default."""
        override = self.environ.get(env_var)
        try:
            args = shlex.split(override) if override else list(default)
        except ValueError as error:
            raise ClientError(f"{env_var} could not be split: {error}") from error
        if not args:
            raise ClientError(f"{env_var} holds no command")
        return args

    async def items(self):
        return await self.read(self.command(), parse_items, "items")

    async def report(self, window="24h"):
        args = self.command(REPORT_ENV_VAR, report_command(window))
        return await self.read(args, parse_report, "a report")

    async def job(self, number):
        args = [*self.command(JOB_ENV_VAR, JOB_COMMAND), str(number), "--json"]
        return await self.read(args, parse_job, "a job")

    async def jobs(self):
        args = self.command(JOBS_ENV_VAR, JOBS_COMMAND)
        return await self.read(args, parse_jobs, "a job list")

    async def all_jobs(self):
        """Every job of the belt, the finished ones too."""
        args = self.command(JOBS_ENV_VAR, ALL_JOBS_COMMAND)
        return await self.read(args, parse_all_jobs, "a job list")

    async def job_number(self, key):
        """The number of the belt's job for this subject, None when it lists none."""
        return next((job["id"] for job in await self.jobs() if job["subject"] == key), None)

    async def status(self, parse):
        args = self.command(STATUS_ENV_VAR, STATUS_COMMAND)
        return await self.read(args, parse, "a status", self.status_timeout)

    async def read(self, args, parse, what, timeout=None):
        shown = shlex.join(args)
        try:
            async with asyncio.timeout(timeout):  # cancels the call, which kills the command
                exit_code, stdout, stderr = await self.runner(args)
        except TimeoutError as error:  # before OSError, which it is a subclass of
            raise ClientError(f"`{shown}` did not answer in time") from error
        except OSError as error:
            raise ClientError(f"Could not run `{shown}`: {error}") from error
        if exit_code != 0:
            raise ClientError(f"`{shown}` exited with {exit_code}: {stderr.strip()}")
        try:
            return parse(stdout)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ClientError(
                f"`{shown}` printed {what} that could not be read ({error!r}): {stderr.strip()}"
            ) from error


class FakeClient:
    """A stand-in for tests: returns the items parsed from the JSON text it is given."""

    def __init__(self, text):
        self.text = text

    async def items(self):
        return parse_items(self.text)
