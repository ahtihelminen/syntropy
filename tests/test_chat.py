import re
from pathlib import Path

from textual.widgets import Markdown

import syntropy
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
    return [
        line.source if isinstance(line, Markdown) else str(line.render())
        for line in app.query(".line")
    ]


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


async def test_the_app_loads_the_stylesheet():
    css_path = Path(syntropy.__file__).parent / SyntropyApp.CSS_PATH
    assert css_path.suffix == ".tcss"
    assert css_path.is_file()
    async with SyntropyApp(ScriptedAgent()).run_test():
        pass


async def test_each_kind_of_line_gets_its_own_class():
    app = SyntropyApp(ScriptedAgent(Say("hello"), UseTool("Read", "src/a.py")))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert [len(app.query(f".line.{kind}")) for kind in ("user", "agent", "tool")] == [1, 1, 1]


async def test_agent_text_is_rendered_as_markdown():
    text = "Plan:\n\n- read\n- write\n\n```python\nprint('hi')\n```"
    app = SyntropyApp(ScriptedAgent(Say(text)))
    async with app.run_test() as pilot:
        await pilot.press(*"hi", "enter")
        await pilot.pause()
        assert app.query_one(".agent", Markdown).source == text


STYLE_LITERALS = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\("
    r"|styles\.[\w.]+\s*=|\bstyles\.(?:border|padding|margin)"
    r"|\.(?:border|padding|margin)\w*\s*="
    r"|\b(?:red|green|blue|yellow|white|black|grey|gray|cyan|magenta)\b",
)


def test_python_holds_no_style_literals():
    for source in Path(syntropy.__file__).parent.glob("*.py"):
        assert not STYLE_LITERALS.findall(source.read_text()), source.name


def test_the_style_literal_check_catches_each_kind():
    for sample in ('"#1a2b3c"', "rgb(1, 2, 3)", "hsl(1, 2%, 3%)", 'x.styles.border = "solid"',
                   'x.styles.padding = 1', 'x.styles.color = "red"'):
        assert STYLE_LITERALS.search(sample), sample
