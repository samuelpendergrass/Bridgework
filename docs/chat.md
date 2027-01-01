# Chat (being tried on the `chat` branch)

Whether Bridgework gets a chat isn't decided. All of it stays on the `chat` branch until the owner says to merge it:
branch from `chat`, open pull requests into `chat`, and bring `main` into `chat` with merge commits. Fixes that are useful
without chat go to `main` as usual.

Already on `main`, and staying there: `bridgework/actions.py` and the Claude desktop add-on (`connect/claude/`).

## To decide before merging to main
- Is a local model good enough at picking the right action, and fast enough beside Ableton on a 16 GB M4 or M5 Mac? No API
  account. If it isn't good enough, the Claude add-on may be all that's needed.
- Is asking for a change better than clicking for it, often enough to be worth having?

## The design the owner has seen
**One conversation, two places:**
- **Full chat.** Clicking the Bridgework logo opens it where the Song and Service editors go; the service order stays on the
  left. Pointing at the logo highlights it with a "Chat" label, and it stays highlighted while the chat is open. There is no
  Chat tab and no Ask button.
- **The strip.** Always along the bottom of the Song and Service editors, beside the sidebar and not under it. One line to
  type in; ⌘K puts the cursor there. "Open in Chat" goes to the full chat. The Library has no strip.

**A change is shown before it's saved:**
- The strip grows by a row: what it is, "Not saved yet", Listen, Service / Song (where to look at it), Cancel, Apply. The page
  itself shows the change, outlined. After Apply, the row has Undo.
- In the full chat it's a card: the song's sections now and after, what else moves (when the message starts), and the same
  buttons. "Show in service" goes to the page with the strip showing the change.
- While it works, it says what it's doing and for how long, with Stop, and the page can still be used.

**Section shorthand** (shown to the owner, not yet answered): typing "ch2" opens a list of the song's real sections.
- One clear match is highlighted, and typing on uses it. An unclear one ("down chorus") has to be picked; the best guess is
  first and says why ("Quietest, drums drop out"). That needs the song's tracks; without them it only lists the choruses.
- A picked section becomes a label in its section color, and the model is given that exact section, not the shorthand.
- The song is the one named, or else the one selected.

## To work out when building
- `actions.py` refuses to change a song that's open in the Song editor. The strip lives in that editor, so it needs a way through.
- Showing a change on the page before it's saved: today `try_arrangement` only works it out.
