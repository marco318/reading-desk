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

The hook covers every Claude Code session on the machine. When the server
starts, it also loads the last answer of each session active in the past 12
hours (`recent_hours`, `recent_max` in the config; 0 turns it off), so the list
at the top has one row per session right away.

## Use

| Key | Action |
|---|---|
| `j` / `k` or arrows | Move between blocks |
| `d` `q` `a` `e` | Mark the block: Disagree, Question, Agree, Explain more |
| `Enter` | Edit the note on the current block |
| `u` | Remove the mark |
| `c` | Mark as a plain comment |
| `o` | Overall comment |
| `v` | Voice on / off |
| `[` / `]` | Previous / next session tab |
| `n` | Open the newest unread session |
| `Esc` | Leave a text field |
| `⌘Enter` | Copy the prompt and save the record |

Clicking works too.

**Voice.** Press `v` or the Voice button and speak: a block number, a mark name,
then your note, for example "block 3 disagree, floating-rate bonds behave
differently". The page jumps to the block, marks it, and writes the note as you
talk. Leave out the number to keep adding to the current block; start with the
overall word to add to the overall comment. You can also skip the number and
just talk about a passage using a couple of its own words ("the part about
floating-rate bonds..."): the matching block gets a dashed outline while you
speak and takes the note when the phrase ends (`voice_find`, on by default). It uses the browser's speech
recognition (Safari and Chrome), in the language set by `speech_lang`. Mark
names are whatever labels your config gives them, so they can be in any language.

**Better transcription (optional).** The browser's recognition is instant but
rough, and weak when languages mix. If you set `transcribe_cmd` to a command
that prints the text of a WAV file, each phrase (cut at a pause of about a
second) is recorded and transcribed by it, and that text is what gets written;
the browser's text is then only the live preview and outline. With
[whisper.cpp](https://github.com/ggerganov/whisper.cpp):

```json
"transcribe_cmd": ["whisper-cli", "-m", "~/models/ggml-large-v3-turbo.bin",
                   "-l", "auto", "-nt", "-np", "-f", "{wav}"]
```

The audio goes only to that command on your machine and is deleted after.

Text size: use the browser's zoom (`⌘+` / `⌘-`).

Responses from the same session stack on one page, oldest first, until you
send feedback; the next response then starts a fresh page ("Show earlier
response" brings the previous one back). A turn that wrote several pieces of
text arrives as one response. Each session is a tab at the top, named by the
session's title. A response from another session never replaces
what you are reading: its tab gets a ● (`n` opens the newest one).
Marks are kept per response, so switching away loses nothing.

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
(any language). Records are written to `data_dir/inbox/`.

## Scope

The server listens on 127.0.0.1 only and rejects requests from other origins.
Nothing is sent anywhere. Recent responses are held in memory and are gone when
the server stops; saved records are the files in `data_dir`.

Not built yet: sending the prompt straight back to a Claude Code session,
sending by voice, showing what changed between two responses.

## Credit

The loop (open the last response, mark it, send the marks back as one message)
comes from [Plannotator](https://github.com/backnotprop/plannotator). This is a
much smaller take on it, for reading and study instead of plan and code review.

MIT License.
