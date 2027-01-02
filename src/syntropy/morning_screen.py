"""The morning screen: the night's waiting work as a queue of cards."""

from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static

from syntropy.client import ClientError
from syntropy.item_screen import ItemScreen
from syntropy.job_screen import JobScreen, cost_text

READING = "Reading the night…"
BACK_KEY = "esc back"
CARD_KEYS = "enter accept · s skip · d defer · t say · n/p move · u reload"
JOB_KEY = "o job"
ITEM_KEY = "v view"
INBOX_REASON = "The item is in the inbox and not yet accepted."
INBOX_STEP = "Accept the item"
# The person answers a question: the operator only records what it is told.
QUESTION_STEP = "Ask me for the answer, then record it with:"
REFUSED_STEP = "Fix what keeps the belt from taking the item"
SENT = "Step sent to the operator."
AGAIN = "Step already sent. Press enter again to send it again."


def line(name, text=""):
    return Static(text, id=name, markup=False)


def inbox_card(item):
    card = {"key": item.key, "title": item.title, "kind": "inbox"}
    return {**card, "reason": INBOX_REASON, "proposed_step": INBOX_STEP}


def question_card(question):
    where = "/".join(filter(None, (question["project"], question["repository"])))
    return {
        "memory_id": f"question {where} {question['id']}",
        "key": question["id"],
        "title": question["title"],
        "kind": "question",
        "reason": f"Decision {question['status']} in {where}: {question['question']}",
        "proposed_step": f"{QUESTION_STEP} {question['command']}",
    }


def refused_card(entry, title):
    card = {"key": entry["key"], "title": title, "kind": "refused"}
    card["memory_id"] = f"refused {entry['project']} {entry['key']}"
    reason = f"The belt will not take it: {'; '.join(entry['reasons'])}"
    return {**card, "reason": reason, "proposed_step": REFUSED_STEP}


def took_text(runs):
    costs = [run["cost_usd"] for run in runs if run["cost_usd"] is not None]
    noun = "run" if len(runs) == 1 else "runs"
    return f"after {len(runs)} {noun}, {cost_text(sum(costs) if costs else None)}"


def card_id(card):
    """A waiting card is its job, an inbox card its item key: positions change between reads.

    A question or refused card names its own, since its key alone can be another card's.
    """
    return card.get("job") or card.get("memory_id") or card["key"]


class MorningScreen(Screen):
    BINDINGS = [
        Binding("enter", "choose('accepted')", "accept"),
        Binding("s", "choose('skipped')", "skip"),
        Binding("d", "choose('deferred')", "defer"),
        Binding("t", "tell", "say"),
        Binding("n,right", "move(1)", "next"),
        Binding("p,left", "move(-1)", "previous"),
        Binding("u", "reload", "reload"),
        Binding("o", "open_job", "job"),
        Binding("v", "view_item", "view"),
        Binding("escape", "app.pop_screen", "back"),
    ]

    def __init__(self, client, window="24h"):
        super().__init__()
        self.client = client
        self.window = window
        self.night = None
        self.message = READING
        self.items = []
        self.waiting = []
        self.position = 0
        self.resend = None  # the sent card whose step the next enter sends again

    def compose(self):
        if self.night is None:
            yield line("night-message", self.message)
        else:
            totals = f"{self.night['runs']} runs · ${self.night['cost_usd']:.2f}"
            yield line("headline", f"last {self.window} · {totals}")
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
        self.app.morning.forget_deferred()  # once for each opening, not on a reload
        # A worker, so that escape still works while the command runs.
        self.run_worker(self.read_night())

    async def read_night(self):
        try:
            night = await self.client.report(self.window)
            items = await self.client.items()
        except ClientError as error:
            self.message = " ".join(str(error).split())
            if self.night:  # a reload that failed: the queue read before stays on screen
                self.app.notify(self.message, severity="error", markup=False)
                return
        else:
            on_screen = card_id(self.waiting[self.position]) if self.waiting else None
            self.night = night
            self.items = items
            titles = {item.key: item.title for item in items}
            waiting = [{"title": titles.get(card["key"], ""), **card} for card in night["waiting"]]
            questions = [question_card(question) for question in night.get("questions", [])]
            refused = [
                refused_card(entry, titles.get(entry["key"], ""))
                for entry in night.get("refused", [])
            ]
            inbox = [inbox_card(item) for item in items if item.status_role == "inbox"]
            self.waiting = waiting + questions + refused + inbox
            listed = [card_id(card) for card in self.waiting]
            if on_screen in listed:
                self.position = listed.index(on_screen)
            else:
                self.position = next(self.undecided(range(len(listed))), 0)
        await self.recompose()
        if self.night:
            self.show_card()

    def check_action(self, action, parameters):
        if action == "open_job":
            return self.card_job() is not None
        if action == "view_item":
            return self.card_item() is not None
        return bool(self.waiting) or action not in ("choose", "move", "tell", "reload")

    def card_job(self):
        """The job behind the card on screen: an inbox card has none."""
        return self.waiting[self.position].get("job") if self.waiting else None

    def card_item(self):
        """The open item behind the card on screen, if the items list has its key."""
        key = self.waiting[self.position]["key"] if self.waiting else None
        return next((item for item in self.items if item.key == key), None)

    def undecided(self, positions):
        choices = self.app.morning.choices
        return (i for i in positions if card_id(self.waiting[i]) not in choices)

    def show_card(self):
        undecided = len(list(self.undecided(range(len(self.waiting)))))
        status = f"{undecided} still to decide" if undecided else "Queue clear."
        self.query_one("#still-to-decide", Static).update(status)
        if not self.waiting:
            return
        card = self.waiting[self.position]
        proposed = [card["proposed_step"]]
        if card.get("change") is not None:
            proposed.append(f"Change: {card['change']}")
        if card_id(card) in self.app.morning.handed_over:
            proposed.append(AGAIN if self.resend == card_id(card) else SENT)
        place = [f"{self.position + 1} of {len(self.waiting)}"]
        if choice := self.app.morning.choices.get(card_id(card)):
            place.append(choice)
        headline = self.query_one("#card-headline", Static)
        headline.set_classes(f"kind-{card['kind']}")
        kind = card["kind"].replace("_", " ").capitalize()
        headline.update(kind)
        if self.card_job() is not None:
            self.run_worker(self.read_job(self.card_job(), kind))
        texts = {
            "card-position": " · ".join(place),
            "card-name": f"{card['key']}  {card['title']}".rstrip(),
            "card-why": card["reason"],
            "card-proposed": "\n".join(proposed),
        }
        for name, text in texts.items():
            self.query_one(f"#{name}", Static).update(text)
        job_keys = [JOB_KEY] if self.card_job() is not None else []
        item_keys = [ITEM_KEY] if self.card_item() is not None else []
        keys = " · ".join([CARD_KEYS, *job_keys, *item_keys, BACK_KEY])
        self.query_one(".key-hint", Static).update(keys)

    async def read_job(self, number, kind):
        """Add what the job took to the headline, which says the kind alone until then."""
        try:
            view = await self.client.job(number)
        except ClientError:
            return
        if number == self.card_job():
            self.query_one("#card-headline", Static).update(f"{kind} {took_text(view['runs'])}")

    def say_sent(self, key):
        """Say where the step went, on a line that exists only once a step has been sent."""
        text = f"Sent the step for {key} to the operator."
        if self.query("#sent"):
            self.query_one("#sent", Static).update(text)
        else:
            self.mount(line("sent", text), after="#still-to-decide")

    def action_reload(self):
        self.run_worker(self.read_night())

    def action_move(self, step):
        last = len(self.waiting) - 1
        self.position = max(0, min(last, self.position + step))
        self.resend = None
        self.show_card()

    def action_open_job(self):
        key = self.waiting[self.position]["key"]
        self.app.push_screen(JobScreen(self.client, self.card_job(), key))

    def action_view_item(self):
        view = ItemScreen(self.client, self.card_item(), self.items, can_start=False)
        self.app.push_screen(view)

    def action_tell(self):
        """Leave the queue so that the person can say what to do about the card."""
        card = self.waiting[self.position]
        app = self.app
        app.pop_screen()
        app.draft_for_operator(f"{card['key']}: {card['reason']} ")

    def action_choose(self, choice):
        """Mark the card and move to the next one still to decide, wrapping at the end.

        Accepting a card whose step was sent stays on it: only a second accept sends it again.
        """
        card = self.waiting[self.position]
        memory = self.app.morning
        memory.choices[card_id(card)] = choice
        sent = card_id(card) in memory.handed_over
        send = choice == "accepted" and (not sent or self.resend == card_id(card))
        self.resend = None
        if choice == "accepted" and not send:
            self.resend = card_id(card)
            memory.save()
            self.show_card()
            return
        if send:
            memory.handed_over.add(card_id(card))
        memory.save()  # before the step is sent: stopping in between must not send it twice
        if send:
            change = f" Change: {card['change']}" if card.get("change") is not None else ""
            self.app.operator.prompts.put_nowait(
                f"Carry out the proposed step for {card['key']}. "
                f"Why it waits for me: {card['reason']} "
                f"Proposed step: {card['proposed_step']}{change}"
            )
            self.say_sent(card["key"])
        count = len(self.waiting)
        after = ((self.position + step) % count for step in range(1, count))
        self.position = next(self.undecided(after), self.position)
        self.show_card()
