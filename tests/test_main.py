from syntropy import read_arguments


def test_the_new_flag_starts_a_fresh_conversation():
    assert read_arguments(["--new"]).new
    assert not read_arguments([]).new
