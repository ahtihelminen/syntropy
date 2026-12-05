from syntropy.agent import Say, UseTool
from syntropy.app import SyntropyApp


class ScriptedAgent:
    """Answers every prompt with the same events and remembers what it was asked."""

    def __init__(self, *events):
        self.events = events
        self.prompts = []
        self.mode = "manual"

    async def ask(self, prompt):
        self.prompts.append(prompt)
        for event in self.events:
            yield event

    async def set_mode(self, mode):
        self.mode = mode


def transcript(app):
    return [str(line.render()) for line in app.query(".line")]


async def test_a_prompt_is_sent_to_the_agent_and_the_answer_is_shown():
    agent = ScriptedAgent(Say("hello"), UseTool("Read", "src/a.py"))
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press(*"hi there", "enter")
        await pilot.pause()
        assert agent.prompts == ["hi there"]
        assert transcript(app) == ["> hi there", "hello", "· Read src/a.py"]


async def test_the_input_is_cleared_after_sending():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one("Input").value == ""


async def test_shift_tab_toggles_between_manual_and_auto():
    agent = ScriptedAgent()
    app = SyntropyApp(agent)
    async with app.run_test() as pilot:
        await pilot.press("shift+tab")
        await pilot.pause()
        assert agent.mode == "auto"
        await pilot.press("shift+tab")
        await pilot.pause()
        assert agent.mode == "manual"
