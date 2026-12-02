# reading-desk

A local page for reading an LLM's response and answering it properly.

Chat makes you read a long answer and write your reply at the same time. This
splits the two. You keep talking in the app or terminal you already use; each
finished response fills a second screen in columns, as pages you turn, so far
more of it is visible at once.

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

Add the same command under `UserPromptSubmit` as well and the desk also knows
which session you just wrote to: it switches to that tab and shows that Claude
is working.

The hook covers every Claude Code session on the machine. When the server
starts, it also loads the last answer of each session active in the past 12
hours (`recent_hours`, `recent_max` in the config; 0 turns it off), so the list
at the top has one row per session right away.

## Use

The response fills the screen in columns, and you turn pages instead of
scrolling. The desk is read-only: you reply in the app or terminal.

| Key | Action |
|---|---|
| `→` / `space` / `j` | Next page |
| `←` / `k` | Previous page |
| `[` / `]` | Previous / next session tab |
| `n` | Open the newest unread session |
| `f` | Follow on / off |
| `w` | Close the tab |

**Sessions.** Each session is a tab, named by the session's title. With Follow
on, the desk shows whichever session is active: the one you just wrote to, or
the one that just answered. If you touched the desk in the last 45 seconds it
leaves you where you are and marks the other tab with a ● instead. A closed
tab comes back only if that session answers again. "Show earlier response"
brings back the previous answer of the same session.

Text size: use the browser's zoom (`⌘+` / `⌘-`).

### Experimental: replying from the desk

Off by default. Setting `send_cmd` and `new_cmd` (see `server.py`) adds a reply
box with voice input, a Send button and a `+` tab that starts a session. It
works, but it turns the desk into a second client: a headless run cannot ask
for permissions, and the app or terminal showing that session does not see the
turns sent from here. `transcribe_cmd` (for example whisper.cpp) improves the
voice input of that reply box.

## Your settings stay out of the repo

Copy `config.example.json` to `~/.config/reading-desk/config.json` and edit it:
the port, how many recent sessions to load on start, and the experimental
commands.

## Scope

The server listens on 127.0.0.1 only and rejects requests from other origins.
Nothing leaves your machine except what the send command itself sends. Recent responses are held in memory and are gone when
the server stops; saved records are the files in `data_dir`.

Earlier versions had per-block marks and replying from the desk. Marks took
space away from the text; replying meant rebuilding the client the response
came from. Both taught the same thing: this is a screen for reading.

## Credit

The loop (open the last response outside the chat, answer it there, send the
answer back) comes from [Plannotator](https://github.com/backnotprop/plannotator). This is a
much smaller take on it, for reading and study instead of plan and code review.

MIT License.
