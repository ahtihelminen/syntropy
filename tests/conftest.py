import pytest


@pytest.fixture(autouse=True)
def temporary_state(monkeypatch, tmp_path_factory):
    """No test reads or writes the state the person's own syntropy keeps."""
    state = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    return state
