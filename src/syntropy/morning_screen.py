"""The morning screen: the night's waiting work as a queue of cards."""

from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError
from syntropy.job_screen import JobScreen, cost_text

READING = "Reading the night…"
BACK_KEY = "esc back"
CARD_KEYS = "enter accept · s skip · d defer · n/p move"
JOB_KEY = "o job"
INBOX_STEP = "Accept it, or close it"


def line(name, text=""):
    return Static(text, id=name, markup=False)


def inbox_card(item):
    return {"key": item.key, "title": item.title, "kind": "inbox", "proposed_step": INBOX_STEP}


def took_text(runs):
    costs = [run["cost_usd"] for run in runs if run["cost_usd"] is not None]
    noun = "run" if len(runs) == 1 else "runs"
    return f"after {len(runs)} {noun}, {cost_text(sum(costs) if costs else None)}"


def card_id(card):
    """A waiting card is its job, an inbox card its item key: positions change between reads."""
    return card.get("job") or card["key"]


class MorningScreen(Screen):
    BINDINGS = [
        Binding("enter", "choose('accepted')", "accept"),
        Binding("s", "choose('skipped')", "skip"),
        Binding("d", "choose('deferred')", "defer"),
        Binding("n,right", "move(1)", "next"),
        Binding("p,left", "move(-1)", "previous"),
        Binding("o", "open_job", "job"),
        Binding("escape", "app.pop_screen", "back"),
    ]

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.night = None
        self.message = READING
        self.waiting = []
        self.position = 0
        self.took = {}  # job number: what its runs took, once the job has been read

    def compose(self):
        if self.night is None:
            yield line("night-message", self.message)
        else:
            yield line("headline", f"{self.night['runs']} runs · ${self.night['cost_usd']:.2f}")
            yield line("card-headline")
            yield line("card-name")
            yield line("card-why")
            yield line("card-proposed")
            yield line("card-position")
            yield line("still-to-decide")
            inbox = sum(card["kind"] == "inbox" for card in self.waiting)
            yield line("merged", f"{self.night['merged']} merged · {inbox} in the inbox")
        yield Static(BACK_KEY, classes="key-hint", markup=False)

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
            titles = {item.key: item.title for item in items}
            waiting = [{"title": titles.get(card["key"], ""), **card} for card in night["waiting"]]
            inbox = [inbox_card(item) for item in items if item.status_role == "inbox"]
            self.waiting = waiting + inbox
            self.position = next(self.undecided(range(len(self.waiting))), 0)
        await self.recompose()
        if self.night:
            self.show_card()

    def check_action(self, action, parameters):
        if action == "open_job":
            return self.card_job() is not None
        return bool(self.waiting) or action not in ("choose", "move")

    def card_job(self):
        """The job behind the card on screen: an inbox card has none."""
        return self.waiting[self.position].get("job") if self.waiting else None

    def undecided(self, positions):
        choices = self.app.morning_choices
        return (i for i in positions if card_id(self.waiting[i]) not in choices)

    def show_card(self):
        undecided = len(list(self.undecided(range(len(self.waiting)))))
        status = f"{undecided} still to decide" if undecided else "Queue clear."
        self.query_one("#still-to-decide", Static).update(status)
        if not self.waiting:
            return
        card = self.waiting[self.position]
        place = [f"{self.position + 1} of {len(self.waiting)}"]
        if choice := self.app.morning_choices.get(card_id(card)):
            place.append(choice)
        self.show_headline()
        number = self.card_job()
        if number is not None and number not in self.took:
            # Exclusive: moving on drops the read of the card left behind.
            self.run_worker(self.read_job(number), group="job", exclusive=True)
        texts = {
            "card-position": " · ".join(place),
            "card-name": f"{card['key']}  {card['title']}".rstrip(),
            "card-why": f"Why you: {card['reason']}" if "reason" in card else "",
            "card-proposed": f"Proposed: {card['proposed_step']}",
        }
        for name, text in texts.items():
            self.query_one(f"#{name}", Static).update(text)
        job_keys = [JOB_KEY] if self.card_job() is not None else []
        keys = " · ".join([CARD_KEYS, *job_keys, BACK_KEY])
        self.query_one(".key-hint", Static).update(keys)

    def show_headline(self):
        card = self.waiting[self.position]
        text = card["kind"].replace("_", " ").capitalize()
        if took := self.took.get(self.card_job()):
            text = f"{text} {took}"
        headline = self.query_one("#card-headline", Static)
        headline.set_classes(f"kind-{card['kind']}")
        headline.update(text)

    async def read_job(self, number):
        try:
            view = await self.client.job(number)
        except ClientError:
            return  # the headline stays the kind alone
        self.took[number] = took_text(view["runs"])
        self.show_headline()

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

    def action_open_job(self):
        key = self.waiting[self.position]["key"]
        self.app.push_screen(JobScreen(self.client, self.card_job(), key))

    def action_choose(self, choice):
        """Mark the card and move to the next one still to decide, wrapping at the end."""
        card = self.waiting[self.position]
        self.app.morning_choices[card_id(card)] = choice
        if choice == "accepted" and card_id(card) not in self.app.morning_handed_over:
            self.app.morning_handed_over.add(card_id(card))
            why = f"Why it waits for me: {card['reason']} " if "reason" in card else ""
            self.app.operator.prompts.put_nowait(
                f"Carry out the proposed step for {card['key']}. "
                f"{why}Proposed step: {card['proposed_step']}"
            )
            self.say_sent(card["key"])
        count = len(self.waiting)
        after = ((self.position + step) % count for step in range(1, count))
        self.position = next(self.undecided(after), self.position)
        self.show_card()
