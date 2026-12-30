# syntropy

syntropy is the terminal client for conveyor. It looks like a terminal coding harness and adds the
issue board to it. It is for a person who wants to read the open issues, pick one and work on it with
an agent in a single window. It exists because switching between a chat tool and a tracker costs the
focus that the hardest work needs.

## The problem

The belt carries simple, checked work by itself. The person is left with the items that are too
complex for the belt or that shape the project. Today they work on those in two places: a coding
agent in one terminal and the tracker in a browser. Each switch breaks their concentration.

## Objectives

1. **One window for the day's work.** The person chats with the agent and sees the open issues
   without leaving the terminal. (R1)
2. **The issue board is one command away.** `/issues` shows the open items by status, group and
   blocking relation, and it is easy to read at a glance. (R2)
3. **Working an issue starts from the board.** The person picks an item and the agent carries it
   with the conveyor skills, with no copying of keys or text. (R3)
4. **The agent is the only editor.** An item changes only through the agent, so there are no edit
   forms or settings menus to build and learn. (R4)
5. **Manual and auto modes.** In manual mode the person approves each change. In auto mode the agent
   goes on, so human involvement outside pair sessions is as small as possible. (R5)
6. **It is a pleasure to use.** It looks good, answers at once, streams text smoothly and is
   usable from the keyboard alone. (R6)
7. **The belt is in view.** A footer shows what the belt is doing and what waits for the person. (R7)
8. **The morning review is a queue.** The person works through what waits for them one card at
   a time, each with its reason and one proposed step. (R8)

## Scope

- A chat screen over Claude Code, with slash commands of its own.
- Read-only views of the tracker and the belt: the board, an item, a job.
- Every write goes through the agent and the conveyor skills.

## Not the goal

- An issue editor with forms, drag and drop or settings menus. The agent edits.
- Its own agent loop or its own model client. Claude Code is the agent.
- A second copy of conveyor's logic. It reads conveyor through the command line and JSON.
- Features that do not survive regular use.

## Taste

- Simple, lovable, complete. Master one feature before the next. Nothing ships half built.
- One calm look: the colours, borders and spacing live in one stylesheet and nowhere else.
- Code reads plainly to a stranger: clear names, small functions, no defensive clutter, as few
  lines as the job needs.
- Writing on screen is short sentences in plain words, one term for one idea.
- The AI edits, the person decides: a change is shown before it applies, unless auto mode is on.

## Invariants

- The screen knows no provider. It shows what conveyor prints and never names a tracker.
- The app never opens conveyor's database or imports its internals. The command line is the contract.
- Every tracker write goes through the agent. No screen writes to the tracker itself.
- No test touches the network, a real agent or a real tracker.
- A credential is never written to a file, a log or the screen.

## Open questions

- **Board layout.** A column board, a list grouped by status, or a map of blocking relations.
- **Session memory.** Whether reopening the app resumes the last conversation of the project.
- **Packaging.** How it is installed: as a uv tool from a release, or from the repository.
