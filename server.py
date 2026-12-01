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
LOCK = threading.Lock()
LISTENERS = []
COUNTER = [0]


def add_doc(text, source, cwd="", session=""):
    text = (text or "").strip()
    if not text:
        return None
    with LOCK:
        if DOCS and DOCS[-1]["text"] == text:
            return DOCS[-1]
        COUNTER[0] += 1
        doc = {
            "id": "%d-%d" % (int(time.time()), COUNTER[0]),
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "source": source,
            "cwd": cwd,
            "session": session,
            "text": text,
        }
        DOCS.append(doc)
        listeners = list(LISTENERS)
    for q in listeners:
        q.put(doc["id"])
    return doc


def last_text_from_transcript(path):
    """Fallback when the hook input has no last_assistant_message."""
    try:
        p = Path(path).expanduser().resolve()
        if Path("~/.claude").expanduser().resolve() not in p.parents:
            return ""
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 400000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        content = (d.get("message") or {}).get("content") or []
        if isinstance(content, list):
            text = "\n\n".join(
                b.get("text", "") for b in content if b.get("type") == "text"
            ).strip()
            if text:
                return text
    return ""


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
                "topics": topics(),
            })
        if u.path == "/api/docs":
            with LOCK:
                items = [
                    {"id": d["id"], "ts": d["ts"], "source": d["source"],
                     "cwd": os.path.basename(d["cwd"]), "preview": d["text"][:70]}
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
        body = self.read_json()
        if body is None:
            return self.send(400, {"error": "bad json"})
        path = urlparse(self.path).path
        if path == "/hook":
            text = body.get("last_assistant_message") or ""
            if not isinstance(text, str) or not text.strip():
                text = last_text_from_transcript(body.get("transcript_path") or "")
            add_doc(text, "claude-code", body.get("cwd") or "", body.get("session_id") or "")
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
    print("reading-desk on http://127.0.0.1:%d  (notes: %s)" % (port, CFG["data_dir"]))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
