"""The morning screen: the night's waiting work as a queue of cards."""

from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError

READING = "Reading the night…"
BACK_KEY = "esc back"
CARD_KEYS = f"enter accept · s skip · d defer · n/p move · {BACK_KEY}"
INBOX_STEP = "Accept it, or close it"


def line(name, text=""):
    return Static(text, id=name, markup=False)


def inbox_card(item):
    return {"key": item.key, "title": item.title, "kind": "inbox", "proposed_step": INBOX_STEP}


class MorningScreen(Screen):
    BINDINGS = [
        Binding("enter", "choose('accepted')", "accept"),
        Binding("s", "choose('skipped')", "skip"),
        Binding("d", "choose('deferred')", "defer"),
        Binding("n,right", "move(1)", "next"),
        Binding("p,left", "move(-1)", "previous"),
        Binding("escape", "app.pop_screen", "back"),
    ]

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.night = None
        self.message = READING
        self.waiting = []
        self.position = 0

    def compose(self):
        if self.night is None:
            yield line("night-message", self.message)
        else:
            yield line("headline", f"{self.night['runs']} runs · ${self.night['cost_usd']:.2f}")
            yield line("card-position")
            yield line("card-name")
            yield line("card-why")
            yield line("card-proposed")
            yield line("still-to-decide")
            inbox = sum(card["kind"] == "inbox" for card in self.waiting)
            yield line("merged", f"{self.night['merged']} merged · {inbox} in the inbox")
        yield Static(CARD_KEYS if self.waiting else BACK_KEY, classes="key-hint", markup=False)

    def on_mount(self):
        # A worker, so that escape still works while the command runs.
        self.run_worker(self.read_night())

    async def read_night(self):
        try:
            night = await self.client.report()
            items = await self.client.items()
        except ClientError as error:
            self.message = " ".join(str(error).split())
        else:
            self.night = night
            inbox = [inbox_card(item) for item in items if item.status_role == "inbox"]
            self.waiting = night["waiting"] + inbox
            cards = range(len(self.waiting))
            self.position = next((i for i in cards if i not in self.app.morning_choices), 0)
        await self.recompose()
        if self.night:
            self.show_card()

    def check_action(self, action, parameters):
        return bool(self.waiting) or action not in ("choose", "move")

    def show_card(self):
        choices = self.app.morning_choices
        undecided = len(self.waiting) - len(choices)
        status = f"{undecided} still to decide" if undecided else "Queue clear."
        self.query_one("#still-to-decide", Static).update(status)
        if not self.waiting:
            return
        card = self.waiting[self.position]
        heading = [f"{self.position + 1} of {len(self.waiting)}", card["kind"].replace("_", " ")]
        if self.position in choices:
            heading.append(choices[self.position])
        texts = {
            "card-position": " · ".join(heading),
            "card-name": f"{card['key']}  {card['title']}",
            "card-why": f"Why you: {card['reason']}" if "reason" in card else "",
            "card-proposed": f"Proposed: {card['proposed_step']}",
        }
        for name, text in texts.items():
            self.query_one(f"#{name}", Static).update(text)

    def say_sent(self, key):
        """Say where the step went, on a line that exists only once a step has been sent."""
        text = f"Sent the step for {key} to the operator."
        if self.query("#sent"):
            self.query_one("#sent", Static).update(text)
        else:
            self.mount(line("sent", text), after="#still-to-decide")

    def action_move(self, step):
        last = len(self.waiting) - 1
        self.position = max(0, min(last, self.position + step))
        self.show_card()

    def action_choose(self, choice):
        """Mark the card and move to the next one still to decide, wrapping at the end."""
        choices = self.app.morning_choices
        choices[self.position] = choice
        if choice == "accepted" and self.position not in self.app.morning_handed_over:
            self.app.morning_handed_over.add(self.position)
            card = self.waiting[self.position]
            why = f"Why it waits for me: {card['reason']} " if "reason" in card else ""
            self.app.operator.prompts.put_nowait(
                f"Carry out the proposed step for {card['key']}. "
                f"{why}Proposed step: {card['proposed_step']}"
            )
            self.say_sent(card["key"])
        count = len(self.waiting)
        after = ((self.position + step) % count for step in range(1, count))
        self.position = next((i for i in after if i not in choices), self.position)
        self.show_card()
