import ast
import asyncio
import json
import os
import shlex
import signal
import sys
from pathlib import Path

import pytest

from syntropy.board import parse_items
from syntropy.client import (
    DEFAULT_COMMAND,
    ENV_VAR,
    JOB_COMMAND,
    REPORT_COMMAND,
    STATUS_COMMAND,
    Client,
    ClientError,
    FakeClient,
    run_command,
)

FIXTURE = Path(__file__).parent / "fixtures" / "items.json"
NIGHT = Path(__file__).parent / "fixtures" / "night.json"
SOURCE = Path(__file__).parent.parent / "src" / "syntropy"


class RecordingRunner:
    """A runner that records the argument lists it is given and replies with a fixed result."""

    def __init__(self, exit_code=0, stdout="", stderr=""):
        self.calls = []
        self.result = (exit_code, stdout, stderr)

    async def __call__(self, args):
        self.calls.append(args)
        return self.result


async def test_items_runs_the_configured_command_and_parses_its_output():
    runner = RecordingRunner(stdout=FIXTURE.read_text())
    client = Client(runner=runner, environ={})

    items = await client.items()

    assert runner.calls == [DEFAULT_COMMAND]
    assert items == parse_items(FIXTURE.read_text())


async def test_the_default_command_is_conveyor_issues_as_json():
    runner = RecordingRunner(stdout="[]")

    await Client(runner=runner, environ={}).items()

    assert runner.calls == [["conveyor", "issues", "--json"]]


async def test_the_environment_variable_replaces_the_default_command():
    runner = RecordingRunner(stdout="[]")
    client = Client(runner=runner, environ={ENV_VAR: "my-tool 'two words' --json"})

    await client.items()

    assert runner.calls == [["my-tool", "two words", "--json"]]


@pytest.mark.parametrize(
    "runner",
    [
        RecordingRunner(exit_code=2, stdout="[]", stderr="the tracker said no"),
        RecordingRunner(exit_code=0, stdout="not json", stderr="the tracker said no"),
    ],
)
async def test_a_failing_command_raises_one_readable_error(runner):
    client = Client(runner=runner, environ={})

    with pytest.raises(ClientError) as error:
        await client.items()

    assert "the tracker said no" in str(error.value)
    assert "linear" not in str(error.value).lower()


async def test_a_command_that_cannot_start_raises_the_same_readable_error():
    async def missing(args):
        raise FileNotFoundError(args[0])

    with pytest.raises(ClientError, match="no-such-tool"):
        await Client(runner=missing, environ={ENV_VAR: "no-such-tool"}).items()


async def test_a_failing_command_that_prints_broken_text_raises_the_same_readable_error():
    program = "import sys; sys.stderr.buffer.write(b'no tracker \\xff'); sys.exit(1)"
    command = shlex.join([sys.executable, "-c", program])

    with pytest.raises(ClientError, match="no tracker"):
        await Client(environ={ENV_VAR: command}).items()


async def test_report_runs_conveyor_report_for_the_last_day_and_parses_its_output():
    runner = RecordingRunner(stdout=NIGHT.read_text())

    night = await Client(runner=runner, environ={}).report()

    assert runner.calls == [["conveyor", "report", "--since", "24h", "--json"]]
    assert night == json.loads(NIGHT.read_text())


async def test_the_environment_variable_replaces_the_report_command():
    runner = RecordingRunner(stdout=NIGHT.read_text())
    client = Client(runner=runner, environ={"SYNTROPY_REPORT_COMMAND": "my-tool 'two words'"})

    await client.report()

    assert runner.calls == [["my-tool", "two words"]]


async def test_a_replaced_report_command_runs_as_given_for_another_window():
    runner = RecordingRunner(stdout=NIGHT.read_text())
    environ = {"SYNTROPY_REPORT_COMMAND": "my-tool --since 1h"}

    await Client(runner=runner, environ=environ).report("7d")

    assert runner.calls == [["my-tool", "--since", "1h"]]


@pytest.mark.parametrize(
    "runner",
    [
        RecordingRunner(exit_code=2, stdout=NIGHT.read_text(), stderr="the report said no"),
        RecordingRunner(stdout="not json", stderr="the report said no"),
        RecordingRunner(stdout='{"merged": 1}', stderr="the report said no"),
        RecordingRunner(stdout="[]", stderr="the report said no"),
    ],
)
async def test_a_failing_report_raises_the_client_error(runner):
    with pytest.raises(ClientError, match="the report said no"):
        await Client(runner=runner, environ={}).report()


def night_with(**values):
    return {**json.loads(NIGHT.read_text()), **values}


def night_without_card_field(field):
    card = json.loads(NIGHT.read_text())["waiting"][0]
    del card[field]
    return night_with(waiting=[card])


@pytest.mark.parametrize(
    "night",
    [
        night_with(cost_usd=None),
        night_with(waiting=None),
        night_without_card_field("kind"),
        night_without_card_field("key"),
        night_without_card_field("title"),
        night_without_card_field("reason"),
        night_without_card_field("proposed_step"),
    ],
)
async def test_a_report_with_a_missing_value_raises_the_client_error(night):
    runner = RecordingRunner(stdout=json.dumps(night))

    with pytest.raises(ClientError, match="a report that could not be read"):
        await Client(runner=runner, environ={}).report()


def night_with_card_value(field, value):
    card = json.loads(NIGHT.read_text())["waiting"][0]
    return night_with(waiting=[{**card, field: value}])


@pytest.mark.parametrize(
    "night",
    [
        night_with(merged="4"),
        night_with(merged=None),
        night_with(runs="37"),
        night_with(runs=True),
        night_with(waiting={}),
        night_with(waiting=""),
        night_with(waiting=["CON-380"]),
        night_with_card_value("kind", 3),
        night_with_card_value("kind", None),
        night_with_card_value("title", None),
    ],
)
async def test_a_report_with_a_wrong_value_raises_the_client_error(night):
    runner = RecordingRunner(stdout=json.dumps(night))

    with pytest.raises(ClientError, match="a report that could not be read"):
        await Client(runner=runner, environ={}).report()


HELD_GROUP = {
    "kind": "on_hold",
    "job": 240,
    "project": "syn",
    "key": "CON-558",
    "reason": "The review left the group to you.",
    "proposed_step": "Read the review and decide.",
}


async def test_a_report_with_a_group_on_hold_without_a_title_is_read():
    night = night_with(waiting=[HELD_GROUP])

    read = await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()

    assert read == night


HELD_ITEM = {**HELD_GROUP, "kind": "held_item", "job": None}


async def test_a_report_with_a_held_item_without_a_title_is_read():
    night = night_with(waiting=[HELD_ITEM])

    read = await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()

    assert read == night


async def test_a_handed_back_entry_without_a_title_is_still_refused():
    night = night_with(waiting=[{**HELD_GROUP, "kind": "handed_back"}])

    with pytest.raises(ClientError, match=r"KeyError\('title'\)"):
        await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()


@pytest.mark.parametrize("title", [None, 3])
async def test_a_group_on_hold_with_a_title_that_is_not_text_raises_a_one_line_error(title):
    night = night_with(waiting=[{**HELD_GROUP, "title": title}])

    with pytest.raises(ClientError, match="title of a waiting entry is not text") as error:
        await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()

    assert "\n" not in str(error.value)


@pytest.mark.parametrize("job", [[1], {}, "231", True])
async def test_a_report_with_a_wrong_job_value_raises_a_one_line_client_error(job):
    runner = RecordingRunner(stdout=json.dumps(night_with_card_value("job", job)))

    with pytest.raises(ClientError, match="a report that could not be read") as error:
        await Client(runner=runner, environ={}).report()

    assert "\n" not in str(error.value)


@pytest.mark.parametrize("change", [[12], {}, True])
async def test_a_report_with_a_wrong_change_value_raises_a_one_line_client_error(change):
    runner = RecordingRunner(stdout=json.dumps(night_with_card_value("change", change)))

    with pytest.raises(ClientError, match="change of a waiting entry is not") as error:
        await Client(runner=runner, environ={}).report()

    assert "\n" not in str(error.value)


@pytest.mark.parametrize(
    "night",
    [
        night_with_card_value("change", 12),
        night_with_card_value("change", "https://example.test/pull/12"),
        night_with_card_value("change", None),
        night_without_card_field("change"),
    ],
)
async def test_a_report_accepts_a_number_text_null_or_absent_change(night):
    runner = RecordingRunner(stdout=json.dumps(night))

    assert await Client(runner=runner, environ={}).report() == night


@pytest.mark.parametrize(
    "night",
    [
        night_with_card_value("job", 231),
        night_with_card_value("job", None),
        night_without_card_field("job"),
    ],
)
async def test_a_report_accepts_an_integer_null_or_absent_job(night):
    runner = RecordingRunner(stdout=json.dumps(night))

    assert await Client(runner=runner, environ={}).report() == night


async def test_a_report_keeps_extra_fields_of_a_waiting_entry():
    night = night_with_card_value("added_later", {"any": None})

    read = await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()

    assert read == night


def without(values, field):
    return {key: value for key, value in values.items() if key != field}


QUESTION = {
    "project": "syntropy",
    "repository": "",
    "id": "D6",
    "status": "open",
    "requirement": "R2",
    "provisional": False,
    "title": "How the board shows blocking",
    "question": "How should the board show what blocks what?",
    "command": "conveyor decide decisions/D6.md --chosen TEXT",
}
REFUSED = {"project": "syntropy", "key": "CON-1", "reasons": ["has no acceptance criteria"]}


async def read_report(night):
    return await Client(runner=RecordingRunner(stdout=json.dumps(night)), environ={}).report()


async def test_a_report_with_questions_and_refused_items_is_read():
    night = night_with(questions=[QUESTION], refused=[REFUSED])

    assert await read_report(night) == night


async def test_a_report_without_questions_and_refused_items_is_read():
    read = await read_report(night_with())

    assert "questions" not in read and "refused" not in read


@pytest.mark.parametrize(
    "lists",
    [
        {"questions": None},
        {"questions": {}},
        {"questions": ["D6"]},
        *[{"questions": [without(QUESTION, field)]} for field in QUESTION],
        *[{"questions": [{**QUESTION, field: 3}]} for field in QUESTION],
        {"refused": None},
        {"refused": {}},
        {"refused": ["CON-1"]},
        *[{"refused": [without(REFUSED, field)]} for field in REFUSED],
        *[{"refused": [{**REFUSED, field: 3}]} for field in REFUSED],
        {"refused": [{**REFUSED, "reasons": []}]},
        {"refused": [{**REFUSED, "reasons": "no criteria"}]},
        {"refused": [{**REFUSED, "reasons": [3]}]},
    ],
)
async def test_questions_or_refused_items_of_a_wrong_shape_raise_a_one_line_error(lists):
    with pytest.raises(ClientError, match="a report that could not be read") as error:
        await read_report(night_with(**lists))

    assert "\n" not in str(error.value)


JOB = {
    "job": {
        "stage": "implement",
        "phase": "handed_back",
        "last_error": "gate failed",
        "history": ["queued"],
    },
    "runs": [{"role": "implementer", "status": "failed", "cost_usd": 0.42}],
}


@pytest.mark.parametrize(
    ("environ", "args"),
    [
        ({}, ["conveyor", "job", "231", "--json"]),
        ({"SYNTROPY_JOB_COMMAND": "my-tool 'a b'"}, ["my-tool", "a b", "231", "--json"]),
    ],
)
async def test_job_runs_the_job_command_for_the_number_and_parses_its_output(environ, args):
    runner = RecordingRunner(stdout=json.dumps(JOB))

    view = await Client(runner=runner, environ=environ).job(231)

    assert runner.calls == [args]
    assert view == JOB


def job_with(**values):
    return {**JOB, "job": {**JOB["job"], **values}}


def run_with(**values):
    return {**JOB, "runs": [{**JOB["runs"][0], **values}]}


@pytest.mark.parametrize(
    "view",
    [
        [],
        without(JOB, "job"),
        without(JOB, "runs"),
        {**JOB, "job": None},
        {**JOB, "runs": None},
        {**JOB, "runs": {}},
        {**JOB, "runs": ["implementer"]},
        *[{**JOB, "job": without(JOB["job"], field)} for field in JOB["job"]],
        *[{**JOB, "runs": [without(JOB["runs"][0], field)]} for field in JOB["runs"][0]],
        job_with(stage=None),
        job_with(phase=3),
        job_with(last_error={}),
        job_with(outcome=1),
        job_with(outcome_reason=["gate failed"]),
        job_with(change_ref={}),
        job_with(history="queued"),
        job_with(history=[None]),
        run_with(role=None),
        run_with(status=1),
        run_with(cost_usd="0.42"),
        run_with(cost_usd=True),
    ],
)
async def test_a_job_with_a_missing_or_wrong_value_raises_a_one_line_error(view):
    runner = RecordingRunner(stdout=json.dumps(view))

    with pytest.raises(ClientError, match="a job that could not be read") as error:
        await Client(runner=runner, environ={}).job(231)

    assert "\n" not in str(error.value)


@pytest.mark.parametrize(
    "view",
    [
        job_with(last_error=None, history=[]),
        job_with(history=[{"phase": "queued", "at": None}]),
        {**JOB, "runs": []},
        run_with(cost_usd=None),
        run_with(cost_usd=2),
    ],
)
async def test_a_job_without_an_error_history_runs_or_cost_is_read(view):
    runner = RecordingRunner(stdout=json.dumps(view))

    assert await Client(runner=runner, environ={}).job(231) == view


JOBS = [{"id": 231, "subject": "AB-1", "phase": "parked"}, {"id": 232, "subject": "AB-2"}]


@pytest.mark.parametrize(
    ("environ", "args"),
    [
        ({}, ["conveyor", "jobs", "--json"]),
        ({"SYNTROPY_JOBS_COMMAND": "my-tool 'a b'"}, ["my-tool", "a b"]),
    ],
)
async def test_jobs_runs_the_jobs_command_and_parses_its_output(environ, args):
    runner = RecordingRunner(stdout=json.dumps(JOBS))

    jobs = await Client(runner=runner, environ=environ).jobs()

    assert runner.calls == [args]
    assert jobs == JOBS


@pytest.mark.parametrize(
    "jobs",
    [
        {},
        "",
        None,
        [231],
        [{"subject": "AB-1"}],
        [{"id": 231}],
        [{"id": "231", "subject": "AB-1"}],
        [{"id": True, "subject": "AB-1"}],
        [{"id": 231, "subject": None}],
        [{"id": 231, "subject": 1}],
    ],
)
async def test_a_job_list_with_a_missing_or_wrong_value_raises_a_one_line_error(jobs):
    runner = RecordingRunner(stdout=json.dumps(jobs))

    with pytest.raises(ClientError, match="a job list that could not be read") as error:
        await Client(runner=runner, environ={}).jobs()

    assert "\n" not in str(error.value)


LISTED_JOB = {"id": 231, "subject": "AB-1", "stage": "implement", "phase": "running"}


@pytest.mark.parametrize(
    ("environ", "all_args", "number_args"),
    [
        ({}, ["conveyor", "jobs", "--all", "--json"], ["conveyor", "jobs", "--json"]),
        ({"SYNTROPY_JOBS_COMMAND": "my-tool 'a b'"}, ["my-tool", "a b"], ["my-tool", "a b"]),
    ],
)
async def test_all_jobs_asks_for_all_jobs_and_job_number_asks_as_before(
    environ, all_args, number_args
):
    runner = RecordingRunner(stdout=json.dumps([LISTED_JOB]))
    client = Client(runner=runner, environ=environ)

    assert await client.all_jobs() == [LISTED_JOB]
    assert await client.job_number("AB-1") == 231

    assert runner.calls == [all_args, number_args]


@pytest.mark.parametrize(
    "job",
    [
        {"id": 231, "subject": "AB-1", "phase": "running"},
        {"id": 231, "subject": "AB-1", "stage": "implement"},
        {**LISTED_JOB, "id": "231"},
        {**LISTED_JOB, "stage": None},
        {**LISTED_JOB, "outcome": 1},
        {**LISTED_JOB, "outcome_reason": []},
    ],
)
async def test_all_jobs_with_a_missing_or_wrong_value_raise_a_one_line_error(job):
    runner = RecordingRunner(stdout=json.dumps([job]))

    with pytest.raises(ClientError, match="a job list that could not be read") as error:
        await Client(runner=runner, environ={}).all_jobs()

    assert "\n" not in str(error.value)


@pytest.mark.parametrize(
    ("env_var", "read"),
    [
        ("SYNTROPY_ITEMS_COMMAND", lambda client: client.items()),
        ("SYNTROPY_REPORT_COMMAND", lambda client: client.report()),
        ("SYNTROPY_JOB_COMMAND", lambda client: client.job(231)),
        ("SYNTROPY_JOBS_COMMAND", lambda client: client.jobs()),
        ("SYNTROPY_STATUS_COMMAND", lambda client: client.status(json.loads)),
    ],
)
async def test_an_override_that_cannot_be_split_raises_a_one_line_error(env_var, read):
    client = Client(runner=RecordingRunner(), environ={env_var: "conveyor 'job"})

    with pytest.raises(ClientError, match=env_var) as error:
        await read(client)

    assert "\n" not in str(error.value)


@pytest.mark.parametrize(
    ("env_var", "read"),
    [
        ("SYNTROPY_ITEMS_COMMAND", lambda client: client.items()),
        ("SYNTROPY_REPORT_COMMAND", lambda client: client.report()),
        ("SYNTROPY_JOB_COMMAND", lambda client: client.job(231)),
        ("SYNTROPY_JOBS_COMMAND", lambda client: client.jobs()),
        ("SYNTROPY_STATUS_COMMAND", lambda client: client.status(json.loads)),
    ],
)
async def test_an_override_of_only_whitespace_raises_a_one_line_error(env_var, read):
    calls = []

    async def runner(args):
        calls.append(args)
        return await run_command(args)

    with pytest.raises(ClientError, match=env_var) as error:
        await read(Client(runner=runner, environ={env_var: " "}))

    assert "\n" not in str(error.value)
    assert calls == []


@pytest.mark.parametrize(
    ("env_var", "read", "default"),
    [
        ("SYNTROPY_ITEMS_COMMAND", lambda client: client.items(), DEFAULT_COMMAND),
        ("SYNTROPY_REPORT_COMMAND", lambda client: client.report(), REPORT_COMMAND),
        ("SYNTROPY_JOB_COMMAND", lambda client: client.job(231), [*JOB_COMMAND, "231", "--json"]),
        ("SYNTROPY_STATUS_COMMAND", lambda client: client.status(json.loads), STATUS_COMMAND),
        ("SYNTROPY_JOBS_COMMAND", lambda client: client.jobs(), ["conveyor", "jobs", "--json"]),
    ],
)
async def test_an_unset_or_empty_override_uses_the_default_command(env_var, read, default):
    for environ in ({}, {env_var: ""}):
        runner = RecordingRunner(exit_code=1)

        with pytest.raises(ClientError):
            await read(Client(runner=runner, environ=environ))

        assert runner.calls == [default]


async def test_the_fake_client_and_the_real_client_return_the_same_items():
    text = FIXTURE.read_text()
    real = Client(runner=RecordingRunner(stdout=text), environ={})

    assert await FakeClient(text).items() == await real.items()


async def test_the_real_runner_reads_the_fixture_through_the_python_interpreter():
    program = "import sys; print(open(sys.argv[1]).read())"
    command = shlex.join([sys.executable, "-c", program, str(FIXTURE)])

    items = await Client(environ={ENV_VAR: command}).items()

    assert items == parse_items(FIXTURE.read_text())


@pytest.fixture
async def started(monkeypatch):
    """The child processes run_command starts, in a queue. Any left running is killed."""
    queue = asyncio.Queue()
    processes = []
    start = asyncio.create_subprocess_exec

    async def recording_start(*args, **options):
        process = await start(*args, **options)
        processes.append(process)
        queue.put_nowait(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recording_start)
    yield queue
    for process in processes:
        if process.returncode is None:
            process.kill()
            await process.wait()


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


async def test_cancelling_a_command_read_kills_and_reaps_the_child(started):
    task = asyncio.create_task(run_command(SLEEPER))
    process = await started.get()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.cancelled()
    with pytest.raises(ProcessLookupError):
        os.kill(process.pid, 0)


async def test_cancelling_a_read_whose_child_has_already_exited_still_ends_cancelled(
    started, monkeypatch
):
    communicate = asyncio.subprocess.Process.communicate
    finished = asyncio.Event()

    async def communicate_without_returning(process):
        await communicate(process)
        finished.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncio.subprocess.Process, "communicate", communicate_without_returning)
    task = asyncio.create_task(run_command([sys.executable, "-c", "pass"]))
    await finished.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.cancelled()


async def test_cancelling_a_read_does_not_wait_for_what_the_child_started(started, tmp_path):
    ready = tmp_path / "ready"
    os.mkfifo(ready)
    program = (
        "import pathlib, subprocess, sys, time\n"
        "sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path(sys.argv[1]).write_text(str(sleeper.pid))\n"
        "time.sleep(60)\n"
    )
    task = asyncio.create_task(run_command([sys.executable, "-c", program, str(ready)]))
    grandchild = int(await asyncio.to_thread(ready.read_text))

    task.cancel()
    try:
        done, _ = await asyncio.wait([task], timeout=10)

        assert task in done
        assert task.cancelled()
    finally:
        os.kill(grandchild, signal.SIGKILL)


def test_no_source_file_opens_a_database_or_imports_conveyor():
    imported = set()
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])

    assert not imported & {"conveyor", "sqlite3", "sqlalchemy", "psycopg", "psycopg2"}
