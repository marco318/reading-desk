# reading-desk

A second screen that shows each finished LLM response whole, so you read it
instead of scrolling through it.

![The same answer in a chat app and on reading-desk](docs/compare.png)

This is a personal tool, published as an example. You are welcome to run it,
but the better use is to take the idea and build the screen that fits how you
read.

## Why I built it

I use Claude for hours a day, mostly to study. Three things about chat kept
getting in the way:

- A long answer shows a few paragraphs at a time. I scroll, and lose the shape
  of the whole.
- The answer and my reply share one narrow column, however large the screen.
- The conversation flows past. Little of it stays in my head.

So I tried to build a replacement for the chat window. In one day I built and
removed most of it.

## What I built, and what I took out

| Built | What happened |
|---|---|
| Mark each paragraph (disagree, question) and compile the marks into one prompt | The numbers and buttons took space from the text. Removed. |
| Mark paragraphs by voice, with local Whisper transcription | Worked, but had no purpose once the marks were gone. Switched off. |
| Reply from this screen straight into the session | Worked, but the original app never saw those turns, and a headless run cannot ask for permissions. Fixing that meant rebuilding the app. Switched off. |
| Show each finished response across the whole screen, in columns | Kept. This is the tool now. |

Two things I learned:

1. **Receiving output is cheap; sending input is not.** One hook is enough to
   show every response somewhere else. The moment you also send from there, you
   own history, permissions and tools: you are writing a second client.
2. **The discomfort was in the writing more than in the screen.** Books and
   slides are easy to read because of work the author did: one idea per unit, a
   title that states the point, structure visible before detail. Four lines of
   instructions to the model did more than the interface:

   ```text
   For any answer longer than a couple of paragraphs:
   - First line: the conclusion, in one or two sentences.
   - One idea per section. Each heading is a full sentence that states the claim.
   - Keep each section short enough to fit on one screen.
   - Match form to content: a table for comparisons, a numbered list for steps.
   ```

## How it works

Three small parts, all on your machine:

1. **A hook.** Claude Code runs a command when a response finishes (`Stop`) and
   when you send a prompt (`UserPromptSubmit`). The command posts that event to
   a local address.
2. **A server.** One Python file, standard library only. It keeps the recent
   responses in memory and pushes new ones to the page.
3. **A page.** One HTML file. It lays the response out in columns that fill
   the screen, with one tab per session, and follows whichever session is
   active.

You keep talking in the app or terminal you already use. This screen only
reads.

![Chat app and reading-desk side by side](docs/side-by-side.png)

## Build your own

The part worth copying is the hook, not my layout. Once every response arrives
at a local address, the screen is yours to design:

- a slide per section, with an outline on the side
- a diff against the previous answer
- a running summary of the session, for the "nothing stays in my head" problem
- the same answer in two languages, side by side

Start from `server.py` (`from_hook` is where a response arrives) and
`index.html` (`render` is where it is drawn). Both are short enough to read in
one sitting.

## Run it

Python 3.9+, no dependencies.

```bash
python3 server.py
```

Open http://127.0.0.1:4747 on your second screen. Then add the hook to
`~/.claude/settings.json`:

```json
{
  "hooks": {
    "Stop": [{"hooks": [{"type": "command", "command": "curl -s -o /dev/null --max-time 2 -X POST -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:4747/hook || true"}]}],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "curl -s -o /dev/null --max-time 2 -X POST -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:4747/hook || true"}]}]
  }
}
```

The hook does nothing when the server is not running. Without Claude Code, copy
a response from any chat app and press `⌘V` on the page.

| Key | Action |
|---|---|
| `→` / `space` | Next page |
| `←` | Previous page |
| `[` / `]` | Previous / next session |
| `n` | Newest unread session |
| `f` | Follow the active session, on / off |
| `w` | Close the tab |

Text size is the browser's zoom (`⌘+` / `⌘-`). Settings live outside the repo:
copy `config.example.json` to `~/.config/reading-desk/config.json`. The
switched-off features (reply, voice, new session) are still in the code and
documented in the comments at the top of `server.py`.

## Privacy

The server listens on 127.0.0.1 only and rejects requests from other origins.
Responses are held in memory and are gone when the server stops. Nothing is
sent anywhere.

## Credit

The idea of opening the last response outside the chat comes from
[Plannotator](https://github.com/backnotprop/plannotator), which does this for
plan and code review.

MIT License.
