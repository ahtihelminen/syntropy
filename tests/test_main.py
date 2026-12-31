from pathlib import Path

import pytest

import syntropy
from syntropy import read_arguments
from syntropy.agent import session_file


def test_the_no_intro_option_is_gone(capsys):
    with pytest.raises(SystemExit) as stopped:
        read_arguments(["--no-intro"])
    assert stopped.value.code == 2
    assert "--no-intro" in capsys.readouterr().err


def start(monkeypatch, *arguments):
    """What `syntropy` hands to the app when started with these arguments."""
    given = {}

    class NeverShown:
        def __init__(self, agent, **options):
            given.update(options, agent=agent)

        def run(self):
            pass

    monkeypatch.setattr(syntropy, "SyntropyApp", NeverShown)
    monkeypatch.setattr("sys.argv", ["syntropy", *arguments])
    syntropy.main()
    return given


def test_the_new_flag_ignores_the_remembered_session_id(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    remembered = session_file(Path.cwd())
    remembered.parent.mkdir(parents=True)
    remembered.write_text("session-1")
    assert start(monkeypatch)["agent"].client.options.resume == "session-1"
    fresh = start(monkeypatch, "--new")["agent"].client.options
    assert fresh.resume is None
    assert not fresh.continue_conversation


def test_the_agent_made_for_a_new_tab_starts_a_fresh_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    given = start(monkeypatch)
    tab_agent = given["new_agent"](item="CON-1")
    assert given["agent"].client.options.continue_conversation
    assert tab_agent is not given["agent"]
    assert not tab_agent.client.options.continue_conversation
    assert not tab_agent.continues_conversation


def test_the_new_flag_starts_a_fresh_conversation():
    assert read_arguments(["--new"]).new
    assert not read_arguments([]).new
