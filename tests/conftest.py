import pytest


@pytest.fixture(autouse=True)
def temporary_state(monkeypatch, tmp_path_factory):
    """No test reads or writes the state the person's own syntropy keeps."""
    state = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    return state


@pytest.fixture(autouse=True)
def temporary_claude_folder(monkeypatch, tmp_path_factory):
    """No test reads the person's own conversations, which the SDK keeps under ~/.claude."""
    folder = tmp_path_factory.mktemp("claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder
