import pytest
from test_chat import ScriptedAgent, transcript

from syntropy import commands
from syntropy.app import SyntropyApp


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch):
    monkeypatch.setattr(commands, "COMMANDS", dict(commands.COMMANDS))


async def send(pilot, line):
    await pilot.press(*line, "enter")
    await pilot.pause()


async def test_a_slash_line_runs_its_command_and_is_not_sent_to_the_agent():
    ran = []
    commands.register("ping", "Ping.", lambda app: ran.append("ping"))
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/ping")
        assert ran == ["ping"]
        assert agent.prompts == []


async def test_help_lists_every_registered_command():
    commands.register("board", "Show the issue board.", lambda app: None)
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "/help")
        (help_text,) = transcript(pilot.app)
        for name in ("help", "clear", "quit", "board"):
            assert f"/{name}" in help_text
        assert "Show the issue board." in help_text


async def test_an_unknown_command_shows_one_line_and_does_not_crash():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/nope")
        assert transcript(pilot.app) == ["Unknown command /nope. Type /help to see the commands."]
        assert agent.prompts == []


async def test_a_lone_slash_shows_the_unknown_line_and_does_not_crash():
    agent = ScriptedAgent()
    async with SyntropyApp(agent).run_test() as pilot:
        await send(pilot, "/")
        assert transcript(pilot.app) == ["Unknown command /. Type /help to see the commands."]
        assert agent.prompts == []


async def test_clear_empties_the_log_and_quit_exits_the_app():
    async with SyntropyApp(ScriptedAgent()).run_test() as pilot:
        await send(pilot, "hi")
        await send(pilot, "/clear")
        assert transcript(pilot.app) == []
        await send(pilot, "/quit")
        assert not pilot.app.is_running
