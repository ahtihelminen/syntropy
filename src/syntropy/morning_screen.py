"""The morning screen: the night's waiting work as a queue of cards."""

from textual.screen import Screen
from textual.widgets import Static

NO_NIGHT = "No night report to show."


def line(name, text=""):
    return Static(text, id=name, markup=False)


class MorningScreen(Screen):
    def __init__(self, night):
        super().__init__()
        self.night = night
        self.position = 0

    def compose(self):
        if self.night is None:
            yield line("no-night", NO_NIGHT)
            return
        yield line("headline", f"{self.night['runs']} runs · ${self.night['cost_usd']:.2f}")
        yield line("card-position")
        yield line("card-name")
        yield line("card-why")
        yield line("card-proposed")
        yield line("still-to-decide")
        yield line("merged", f"{self.night['merged']} merged")

    def on_mount(self):
        if self.night:
            self.show_card()

    def show_card(self):
        waiting = self.night["waiting"]
        card = waiting[self.position]
        kind = card["kind"].replace("_", " ")
        texts = {
            "card-position": f"{self.position + 1} of {len(waiting)} · {kind}",
            "card-name": f"{card['key']}  {card['title']}",
            "card-why": f"Why you: {card['reason']}",
            "card-proposed": f"Proposed: {card['proposed_step']}",
            "still-to-decide": f"{len(waiting)} still to decide",
        }
        for name, text in texts.items():
            self.query_one(f"#{name}", Static).update(text)
