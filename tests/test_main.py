import pytest

from syntropy import read_arguments


def test_the_no_intro_option_is_gone(capsys):
    with pytest.raises(SystemExit) as stopped:
        read_arguments(["--no-intro"])
    assert stopped.value.code == 2
    assert "--no-intro" in capsys.readouterr().err


def test_the_new_flag_starts_a_fresh_conversation():
    assert read_arguments(["--new"]).new
    assert not read_arguments([]).new
