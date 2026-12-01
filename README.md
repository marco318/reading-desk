# reading-desk

A local page for reading an LLM's response and answering it properly.

Chat makes you read a long answer and write your reply at the same time. This
splits the two. The response opens as numbered blocks. You mark the blocks you
disagree with, have a question about, or want explained, add a note to each,
and get one prompt that carries all of it. Every round is also saved as a
Markdown file, so the exchange leaves a record you can reread.

It sits outside any one tool: text comes in, text goes out.

## Run

Python 3.9+, no dependencies.

```bash
python3 server.py
```

Open http://127.0.0.1:4747. Put the window on a second (portrait) monitor if you have one.

## Get responses in

**Paste.** Copy a response from any chat app and press ⌘V on the page.

**Claude Code, automatically.** Add a `Stop` hook to `~/.claude/settings.json`.
It posts each finished response to the local server and does nothing if the
server is not running.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "curl -s -o /dev/null --max-time 2 -X POST -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:4747/hook || true"
          }
        ]
      }
    ]
  }
}
```

## Use

| Key | Action |
|---|---|
| `j` / `k` or arrows | Move between blocks |
| `d` `q` `a` `e` | Mark the block: Disagree, Question, Agree, Explain more |
| `Enter` | Edit the note on the current block |
| `u` | Remove the mark |
| `o` | Overall comment |
| `Esc` | Leave a text field |
| `⌘Enter` | Copy the prompt and save the record |

Clicking works too. Notes are plain text fields, so system dictation works in them.
If a new response arrives while you have unsent marks, the page keeps your
place and shows a button to load it.

The prompt looks like this:

```text
Feedback on your previous response. Each item quotes the start of the passage it refers to.

[3] Disagree — "Price and yield move in opposite directions."
Not always. What about floating-rate bonds?

Overall: Shorter next time.
```

## Your settings stay out of the repo

Copy `config.example.json` to `~/.config/reading-desk/config.json` and edit it:
the notes folder, the mark types and their keys, and the wording of the prompt
(any language). Records are written to `data_dir/<topic>/`, where the topic is
the box at the top of the page.

## Scope

The server listens on 127.0.0.1 only and rejects requests from other origins.
Nothing is sent anywhere. Recent responses are held in memory and are gone when
the server stops; saved records are the files in `data_dir`.

Not built yet: sending the prompt straight back to a Claude Code session,
marking by voice, showing what changed between two responses.

## Credit

The loop (open the last response, mark it, send the marks back as one message)
comes from [Plannotator](https://github.com/backnotprop/plannotator). This is a
much smaller take on it, for reading and study instead of plan and code review.

MIT License.
