# Decision: the morning review is a queue of cards (variant A)

Date: 2026-12-26. Chosen by the owner; no reason was given with the pick.

## Question
How should syntropy present the owner's morning review?

## Chosen
A: a headline line for the night, then what needs the owner as a queue, one card at a time
(what, why you, one proposed step). Enter accepts the step, s skips, d defers, n/p move. Merged
and inbox counts sit in one line at the bottom. Built as a throwaway prototype.

## Rejected
- B, narrative digest: read-only, nothing to act on.
- C, dense dashboard: duplicates the board, helps nobody decide.
- D, numbered briefing in the chat: the nearest alternative; whole list on one screen, answers
  by number. Rejected on the owner's pick only.

## Assumptions this rests on (check them when the screen is used for real)
1. Clearing the queue takes the owner under ten minutes.
2. One item at a time suits the owner better than seeing the whole list.
3. The proposed step can come from the belt's data. Every variant hardcoded it per cause, so
   the real work needs a step field in the report.
4. Inbox items belong in the queue as cards; A only counted them.

## Known gaps in A
Much of the screen is empty; no "queue clear" recap; acting on a card only records the choice
in memory and calls nothing.

