# reading-desk

A local page for reading an LLM's response and answering it properly.

Chat makes you read a long answer and write your reply at the same time. This
splits the two. The response fills a second screen as pages you turn, you
answer by typing or by voice, and the reply goes straight back to the session
it came from. Every round is also saved as a Markdown file, so the exchange
leaves a record you can reread.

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

The hook covers every Claude Code session on the machine. When the server
starts, it also loads the last answer of each session active in the past 12
hours (`recent_hours`, `recent_max` in the config; 0 turns it off), so the list
at the top has one row per session right away.

## Use

The response fills the screen in columns, and you turn pages instead of
scrolling. Your reply goes in the one box at the bottom.

| Key | Action |
|---|---|
| `→` / `space` / `j` | Next page |
| `←` / `k` | Previous page |
| `o` or `Enter` | Write the reply |
| `v` | Voice on / off |
| `⌘Enter` | Send the reply to the session the response came from |
| `⇧⌘Enter` | Copy the reply instead (to paste into another app) |
| `[` / `]` | Previous / next session tab |
| `n` | Open the newest unread session |
| `t` | New session |
| `w` | Close the tab |
| `Esc` | Leave the reply box |

**Send.** The reply is handed to `claude -p --resume <session>` in that
session's folder, and the answer comes back to the same tab. Headless runs
cannot ask for permissions, so tools you have not already allowed are refused.
If the same session is also open in a terminal or the desktop app, that window
will not show the new turns. Responses that were pasted in have no session, so
they can only be copied.

**New session.** The `+` tab starts a session from your first prompt, in the
folder set by `new_dir`.

**Voice.** Press `v` and talk; what you say is added to the reply. Say the send
word (`send_word`) on its own to send. It uses the browser's speech recognition
(Safari and Chrome), in the language set by `speech_lang`.

**Better transcription (optional).** The browser's recognition is instant but
rough, and weak when languages mix. If you set `transcribe_cmd` to a command
that prints the text of a WAV file, each phrase (cut at a pause of about a
second) is recorded and transcribed by it, and that text is what gets written;
the browser's text is then only the live preview. With
[whisper.cpp](https://github.com/ggerganov/whisper.cpp):

```json
"transcribe_cmd": ["whisper-cli", "-m", "~/models/ggml-large-v3-turbo.bin",
                   "-l", "auto", "-nt", "-np", "-f", "{wav}"]
```

The audio goes only to that command on your machine and is deleted after.

**Sessions.** Each session is a tab, named by the session's title. Responses
from the same session follow one another until you reply; the next response
then starts fresh ("Show earlier response" brings the previous one back). A
response from another session never replaces what you are reading: its tab gets
a ●. A closed tab comes back only if that session answers again.

Text size: use the browser's zoom (`⌘+` / `⌘-`). Each reply and the response it
answers are saved as Markdown in `data_dir/inbox/`.

## Your settings stay out of the repo

Copy `config.example.json` to `~/.config/reading-desk/config.json` and edit it:
the notes folder, the speech language, the send word, and the commands used to
send, start a session, and transcribe.

## Scope

The server listens on 127.0.0.1 only and rejects requests from other origins.
Nothing leaves your machine except what the send command itself sends. Recent responses are held in memory and are gone when
the server stops; saved records are the files in `data_dir`.

Not built yet: showing what changed between two responses. An earlier version
had per-block marks; they were dropped because they took space away from the
text.

## Credit

The loop (open the last response outside the chat, answer it there, send the
answer back) comes from [Plannotator](https://github.com/backnotprop/plannotator). This is a
much smaller take on it, for reading and study instead of plan and code review.

MIT License.
