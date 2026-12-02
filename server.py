#!/usr/bin/env python3
"""reading-desk: a local reading surface for LLM responses.

Receives each finished response (Claude Code Stop hook, or a paste), shows it
as numbered blocks you can mark, and turns the marks into one prompt.
Standard library only. Binds to 127.0.0.1.
"""
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(
    os.environ.get("READING_DESK_CONFIG", "~/.config/reading-desk/config.json")
).expanduser()

DEFAULTS = {
    "port": 4747,
    "data_dir": "~/Documents/reading-desk-notes",
    "keep": 30,
    "prompt_header": (
        "Feedback on your previous response. "
        "Each item quotes the start of the passage it refers to."
    ),
    "overall_label": "Overall",
    "marks": [
        {"key": "d", "id": "disagree", "label": "Disagree"},
        {"key": "q", "id": "question", "label": "Question"},
        {"key": "a", "id": "agree", "label": "Agree"},
        {"key": "e", "id": "expand", "label": "Explain more"},
        {"key": "c", "id": "comment", "label": "Comment"},
    ],
    # Voice: language for speech recognition ("" = browser default), the mark
    # used when you speak a note without naming a mark, and the word that
    # switches dictation to the overall comment.
    "speech_lang": "",
    "default_mark": "comment",
    "overall_word": "overall",
    # Voice: when no number is spoken, find the block being talked about by
    # the words it shares with what you say, and highlight it as you speak.
    "voice_find": True,
    # Voice: a command that turns a WAV file into text on stdout, as a list with
    # {wav} where the file goes, e.g. ["whisper-cli", "-m", "~/models/ggml-large-v3-turbo.bin",
    # "-l", "auto", "-nt", "-np", "-f", "{wav}"]. Empty = use the browser's recognition only.
    "transcribe_cmd": [],
    # Extra folders a hook's transcript_path may point into (besides ~/.claude).
    "transcript_roots": [],
    # On start, load the last answer of sessions active in the past N hours
    # (0 = off), so the list is not empty after a restart.
    "recent_hours": 12,
    "recent_max": 10,
}


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.is_file():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print("config ignored (%s): %s" % (CONFIG_PATH, e))
    cfg["data_dir"] = str(Path(cfg["data_dir"]).expanduser())
    return cfg


CFG = load_config()
DOCS = deque(maxlen=int(CFG["keep"]))
SESS = {}  # session id -> {"last": (uuid, block index), "final": text, "title": str}
LOCK = threading.Lock()
TRANSCRIBE_LOCK = threading.Lock()
LISTENERS = []
COUNTER = [0]


def add_doc(text, source, cwd="", session="", title="", ts=None):
    text = (text or "").strip()
    if not text:
        return None
    with LOCK:
        if DOCS and DOCS[-1]["text"] == text:
            return DOCS[-1]
        COUNTER[0] += 1
        doc = {
            "id": "%d-%d" % (int(time.time()), COUNTER[0]),
            "ts": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)),
            "source": source,
            "cwd": cwd,
            "session": session,
            "title": title,
            "text": text,
        }
        DOCS.append(doc)
        listeners = list(LISTENERS)
    for q in listeners:
        q.put(doc["id"])
    return doc


def read_rows(path, tail=3000000):
    """Parsed lines from the end of a transcript, or None if it may not be read."""
    try:
        p = Path(path).expanduser().resolve()
        roots = [Path("~/.claude").expanduser().resolve()]
        roots += [Path(r).expanduser().resolve() for r in CFG.get("transcript_roots") or []]
        if not any(r in p.parents for r in roots):
            return None
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return None
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def assistant_texts(rows):
    out = []
    for d in rows:
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        content = (d.get("message") or {}).get("content") or []
        if not isinstance(content, list):
            continue
        for k, b in enumerate(content):
            if b.get("type") == "text" and (b.get("text") or "").strip():
                out.append(((d.get("uuid"), k), b["text"].strip()))
    return out


def from_hook(body):
    """Turn one Stop hook call into a document.

    A turn can hold several pieces of text (a note before a tool call, the
    final answer). The hook only hands over the last one, so everything written
    since the previous hook call is collected from the transcript.
    """
    session = body.get("session_id") or ""
    final = body.get("last_assistant_message")
    final = final.strip() if isinstance(final, str) else ""
    path = body.get("transcript_path") or ""
    texts, rows = [], None
    deadline = time.time() + 1.5
    while path:
        rows = read_rows(path)
        if rows is None:
            break
        texts = assistant_texts(rows)
        if not final or (texts and texts[-1][1] == final) or time.time() > deadline:
            break
        time.sleep(0.25)  # the file can lag behind the turn that just ended
    with LOCK:
        st = SESS.setdefault(session, {})
        keys = [k for k, _ in texts]
        parts = [t for _, t in texts[keys.index(st["last"]) + 1:]] if st.get("last") in keys else []
        if parts and parts[0] == st.get("final"):
            parts = parts[1:]
        if final and (not parts or parts[-1] != final):
            parts.append(final)
        if not parts and texts and not final:
            parts = [texts[-1][1]]
        if texts:
            st["last"] = texts[-1][0]
        if parts:
            st["final"] = parts[-1]
        for d in rows or []:
            if d.get("type") == "custom-title" and d.get("customTitle"):
                st["title"] = d["customTitle"]
        title = st.get("title", "")
    add_doc("\n\n---\n\n".join(parts), "claude-code", body.get("cwd") or "", session, title)


def real_prompt(d):
    if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta"):
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    return isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in c)


def load_recent():
    """Show the last answer of each recently active Claude Code session."""
    hours, root = float(CFG.get("recent_hours") or 0), Path("~/.claude/projects").expanduser()
    if hours <= 0 or not root.is_dir():
        return
    cutoff = time.time() - hours * 3600
    files = [(f.stat().st_mtime, f) for f in root.glob("*/*.jsonl")]
    files = sorted(x for x in files if x[0] >= cutoff)[-int(CFG.get("recent_max") or 10):]
    for mtime, f in files:
        rows = read_rows(f) or []
        starts = [i for i, d in enumerate(rows) if real_prompt(d)]
        texts, end = [], len(rows)
        for i in reversed(starts or [0]):  # a turn still in progress may have no text yet
            texts = assistant_texts(rows[i:end])
            if texts:
                break
            end = i
        if not texts:
            continue
        title = next((d["customTitle"] for d in reversed(rows)
                      if d.get("type") == "custom-title" and d.get("customTitle")), "")
        cwd = next((d["cwd"] for d in reversed(rows) if d.get("cwd")), "")
        SESS[f.stem] = {"last": texts[-1][0], "final": texts[-1][1], "title": title}
        add_doc("\n\n---\n\n".join(t for _, t in texts), "claude-code", cwd, f.stem, title, mtime)


def transcribe(wav):
    """Run the configured command on one recorded phrase; '' if it fails."""
    cmd = CFG.get("transcribe_cmd") or []
    if not cmd or not wav.startswith(b"RIFF"):
        return ""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav)
    try:
        args = [os.path.expanduser(a).replace("{wav}", f.name) for a in cmd]
        with TRANSCRIBE_LOCK:  # one at a time: each run loads the model
            out = subprocess.run(args, capture_output=True, timeout=60)
        return out.stdout.decode("utf-8", "ignore").strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError) as e:
        print("transcribe failed:", e)
        return ""
    finally:
        os.unlink(f.name)


def safe_name(s, fallback):
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", s or "").strip(" .")
    s = re.sub(r"\s+", " ", s)[:60]
    return s or fallback


def topics():
    d = Path(CFG["data_dir"])
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith("."))


def save_record(body):
    topic = safe_name(body.get("topic"), "inbox")
    folder = Path(CFG["data_dir"]) / topic
    folder.mkdir(parents=True, exist_ok=True)
    blocks = body.get("blocks") or []
    title = safe_name(re.sub(r"^[#>\-*\s]+", "", (blocks[0] if blocks else "")), "response")
    path = folder / ("%s %s.md" % (time.strftime("%Y-%m-%d_%H%M%S"), title[:40]))
    out = ["# " + title, ""]
    out += ["- date: " + time.strftime("%Y-%m-%d %H:%M"), "- topic: " + topic]
    if body.get("source"):
        out.append("- source: " + str(body["source"]))
    out += ["", "## My feedback", ""]
    for m in body.get("marks") or []:
        out.append("- **[%s] %s**: %s" % (m.get("n"), m.get("label", ""), (m.get("note") or "").strip()))
    if (body.get("overall") or "").strip():
        out.append("- **%s**: %s" % (CFG["overall_label"], body["overall"].strip()))
    out += ["", "## Prompt", "", "~~~text", body.get("prompt", ""), "~~~", "", "## Response", ""]
    for i, b in enumerate(blocks, 1):
        out += ["`[%d]`" % i, "", b, ""]
    path.write_text("\n".join(out), encoding="utf-8")
    return str(path)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def allowed(self):
        port = self.server.server_address[1]
        hosts = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        if self.headers.get("Host") not in hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in tuple("http://" + h for h in hosts)

    def send(self, code, body=b"", ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5000000:
            return None
        try:
            return json.loads(self.rfile.read(n).decode("utf-8", "ignore") or "{}")
        except ValueError:
            return None

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if u.path == "/":
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html")
        if u.path == "/api/config":
            return self.send(200, {
                "marks": CFG["marks"],
                "prompt_header": CFG["prompt_header"],
                "overall_label": CFG["overall_label"],
                "speech_lang": CFG["speech_lang"],
                "default_mark": CFG["default_mark"],
                "overall_word": CFG["overall_word"],
                "voice_find": CFG["voice_find"],
                "transcribe": bool(CFG.get("transcribe_cmd")),
                "topics": topics(),
            })
        if u.path == "/api/docs":
            with LOCK:
                items = [
                    {"id": d["id"], "ts": d["ts"], "source": d["source"], "session": d["session"],
                     "title": d["title"], "cwd": os.path.basename(d["cwd"]), "preview": d["text"][:70]}
                    for d in reversed(DOCS)
                ]
            return self.send(200, items)
        if u.path == "/api/doc":
            want = (parse_qs(u.query).get("id") or [""])[0]
            with LOCK:
                doc = next((d for d in DOCS if d["id"] == want), None) if want else (DOCS[-1] if DOCS else None)
            return self.send(200 if doc else 404, doc or {"error": "not found"})
        if u.path == "/events":
            return self.events()
        self.send(404, {"error": "not found"})

    def events(self):
        q = queue.Queue()
        with LOCK:
            LISTENERS.append(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            while True:
                try:
                    msg = "data: %s\n\n" % q.get(timeout=20)
                except queue.Empty:
                    msg = ": keepalive\n\n"
                self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with LOCK:
                if q in LISTENERS:
                    LISTENERS.remove(q)

    def do_POST(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        path = urlparse(self.path).path
        if path == "/api/transcribe":
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= 20000000:
                return self.send(400, {"error": "bad size"})
            return self.send(200, {"text": transcribe(self.rfile.read(n))})
        body = self.read_json()
        if body is None:
            return self.send(400, {"error": "bad json"})
        if path == "/hook":
            threading.Thread(target=from_hook, args=(body,), daemon=True).start()
            return self.send(200, b"")
        if path == "/api/paste":
            doc = add_doc(body.get("text"), "paste")
            return self.send(200 if doc else 400, doc or {"error": "empty"})
        if path == "/api/save":
            try:
                return self.send(200, {"path": save_record(body)})
            except OSError as e:
                return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})


def main():
    port = int(os.environ.get("READING_DESK_PORT") or os.environ.get("PORT") or CFG["port"])
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    load_recent()
    print("reading-desk on http://127.0.0.1:%d  (notes: %s)" % (port, CFG["data_dir"]))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
