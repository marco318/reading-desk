# reading-desk

I read long Claude answers on a second monitor with this. It shows each
finished response across the whole screen, so I don't scroll.

![The same answer in a chat app and on reading-desk](docs/compare.png)

I use Claude several hours a day, mostly to study. I made this for myself in one day, and I'm sharing it as an example. I don't
expect anyone to use it as is. If it gives you an idea for your own screen,
that's what I was hoping for.

## What bothered me about chat

- A long answer shows a few paragraphs at a time. By the time I scroll to the
  end I've lost the beginning.
- My monitor is wide and the chat column is narrow. Most of the screen is
  empty.
- After an hour I can't say what I learned. The conversation just went by.

## What I tried

I started out wanting to replace the chat window. This is how the day went.

| Tried | Result |
|---|---|
| Mark paragraphs (disagree, question) and turn the marks into one prompt | The numbers and buttons ate the space I wanted for text. Removed. |
| Mark paragraphs by voice, with Whisper running locally | It worked. But with the marks gone there was nothing to use it for. Removed. |
| Reply from this screen, straight into the session | It worked too, until I asked it to check my email. A session started this way can't show a permission prompt, so it was refused. The Claude app also didn't know about the turns I sent from here. Removed. |
| Show the finished response in columns, full screen | This is what's left. |

The sending part cost me the most time. Showing a response somewhere else
takes one hook. Sending from somewhere else means handling history,
permissions and tools, which is most of what the Claude app already does. I
stopped there.

## The rules I gave Claude helped more

Partway through I asked Claude why books and lecture slides are easy to read
and chat answers aren't. I had assumed it was the layout. Its answer was that
the author has already done some work for you:

- Each slide or section has one idea.
- The heading tells you the conclusion, so you can skim.
- You can see how much there is and where you are.
- A comparison is a table. Steps are numbered.

No screen can add that to an answer that was written as one long stream. So I
added this to my `CLAUDE.md`:

```text
For any answer longer than a couple of paragraphs:
- First line: the conclusion, in one or two sentences.
- One idea per section. Each heading is a full sentence that states the claim.
- Keep each section short enough to fit on one screen.
- Match form to content: a table for comparisons, a numbered list for steps.
```

I noticed the difference in the normal chat window right away, before I
touched the screen again. The answer in the screenshots is written with these
rules. If you only want one thing from this repo, copy the rules and skip the
code.

## How it works

1. Claude Code can run a command when a response finishes (`Stop` hook) and
   when you send a prompt (`UserPromptSubmit` hook). Mine posts the event to a
   local address with `curl`.
2. `server.py` receives it. Python standard library only. Recent responses
   stay in memory.
3. `index.html` draws the response in columns that fill the screen. Each
   session gets a tab, and the page switches to whichever session I'm talking
   to.

I still type in the Claude app. This screen is only for reading.

![Chat app and reading-desk side by side](docs/side-by-side.png)

## If you want to make your own

Start with the hook. Once responses arrive at a local address you can draw
them any way you like. Some things I haven't built and would like to see:

- one slide per section, with an outline on the side
- what changed since the previous answer
- a running summary of the session (my "what did I learn" problem)
- the same answer in two languages, side by side

In the code, a response arrives in `from_hook` in `server.py` and is drawn in
`render` in `index.html`. Both files are short.

## Run it

Python 3.9 or later. Nothing to install.

```bash
python3 server.py
```

Open http://127.0.0.1:4747 on the second screen and add the hooks to
`~/.claude/settings.json`:

```json
{
  "hooks": {
    "Stop": [{"hooks": [{"type": "command", "command": "curl -s -o /dev/null --max-time 2 -X POST -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:4747/hook || true"}]}],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "curl -s -o /dev/null --max-time 2 -X POST -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:4747/hook || true"}]}]
  }
}
```

If the server isn't running the hooks do nothing. Without Claude Code you can
copy an answer from any chat app and press `⌘V` on the page.

You can also push a document on purpose. `POST /api/paste` with
`{"summon": true, "title": "...", "text": "<English>", "ko": "<Korean>"}`
opens it right away. When `ko` is there, an EN / 한국어 button switches between
the two versions. I have Claude do this from a skill when I want to read
something in both languages.

| Key | Action |
|---|---|
| `→` / `space` | Next page |
| `←` | Previous page |
| `[` / `]` | Previous / next session |
| `n` | Newest unread session |
| `f` | Follow the active session, on / off |
| `l` | English / Korean, when the document has both |
| `w` | Close the tab |

Change the text size with the browser's zoom. Settings go in
`~/.config/reading-desk/config.json` (copy `config.example.json`).

The code for the things I removed is in the history if you want to look:
paragraph marks and voice marking at commit `e72f536`, replying from the
screen at `c9181aa`.

## Privacy

The server only listens on 127.0.0.1 and refuses requests from other origins.
Responses are kept in memory and disappear when you stop it. Nothing is sent
anywhere.

## Credit

I got the idea of opening the last response outside the chat from
[Plannotator](https://github.com/backnotprop/plannotator), which does it for
reviewing plans and code. I used Claude Code to write the code.

MIT License.
