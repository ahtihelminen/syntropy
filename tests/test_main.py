import pytest

import syntropy
from syntropy import read_arguments


def test_the_no_intro_option_is_gone(capsys):
    with pytest.raises(SystemExit) as stopped:
        read_arguments(["--no-intro"])
    assert stopped.value.code == 2
    assert "--no-intro" in capsys.readouterr().err


def test_the_agent_made_for_a_new_tab_starts_a_fresh_conversation(monkeypatch):
    given = {}

    class NeverShown:
        def __init__(self, agent, **options):
            given.update(options, agent=agent)

        def run(self):
            pass

    monkeypatch.setattr(syntropy, "SyntropyApp", NeverShown)
    monkeypatch.setattr("sys.argv", ["syntropy"])
    syntropy.main()
    tab_agent = given["new_agent"]()
    assert given["agent"].client.options.continue_conversation
    assert tab_agent is not given["agent"]
    assert not tab_agent.client.options.continue_conversation
    assert not tab_agent.continues_conversation


def test_the_new_flag_starts_a_fresh_conversation():
    assert read_arguments(["--new"]).new
    assert not read_arguments([]).new
