import json
from pathlib import Path

from test_chat import ScriptedAgent

from syntropy.app import SyntropyApp

NIGHT = json.loads((Path(__file__).parent / "fixtures" / "night.json").read_text())


async def open_morning(pilot):
    await pilot.press(*"/morning", "enter")
    await pilot.pause()


def screen_text(app):
    return "\n".join(str(widget.render()) for widget in app.screen.query("Static"))


async def test_morning_shows_the_first_card_of_the_night():
    app = SyntropyApp(ScriptedAgent(), night=NIGHT)
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert screen_text(app).splitlines() == [
            "37 runs · $18.40",
            "1 of 3 · handed back",
            "CON-380  Keep the log open across restarts",
            "Why you: The gate failed twice on [/test_log].",
            "Proposed: Narrow the item to the [bold] writer and queue it again.",
            "3 still to decide",
            "4 merged",
        ]


async def test_morning_says_there_is_no_night_report_when_no_night_is_given():
    app = SyntropyApp(ScriptedAgent())
    async with app.run_test() as pilot:
        await open_morning(pilot)
        assert screen_text(app) == "No night report to show."
