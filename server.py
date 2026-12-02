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
    # Voice: language for speech recognition ("" = browser default).
    "speech_lang": "",
    # Voice: a command that turns a WAV file into text on stdout, as a list with
    # {wav} where the file goes, e.g. ["whisper-cli", "-m", "~/models/ggml-large-v3-turbo.bin",
    # "-l", "auto", "-nt", "-np", "-f", "{wav}"]. Empty = use the browser's recognition only.
    "transcribe_cmd": [],
    # Experimental, off by default: the desk is a place to read. Send hands your
    # reply (on stdin) to the session the response came from, in that session's
    # folder, e.g. ["claude", "-p", "--resume", "{session}"]. A headless run cannot
    # ask for permissions and the app or terminal showing that session will not
    # see the new turns.
    # The word that sends when spoken on its own, and the longest a run may take.
    "send_cmd": [],
    # New session, same caveats: e.g. ["claude", "-p", "--output-format", "json"],
    # and the folder it runs in.
    "new_cmd": [],
    "new_dir": "~",
    "send_word": "send",
    "send_timeout": 1800,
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
SENDING = {}  # session id -> time the prompt was sent
STATE_PATH = CONFIG_PATH.parent / "state.json"
try:
    CLOSED = json.loads(STATE_PATH.read_text(encoding="utf-8")).get("closed", {})
except (OSError, ValueError):
    CLOSED = {}  # session id -> time its tab was closed


def notify(msg):
    with LOCK:
        listeners = list(LISTENERS)
    for q in listeners:
        q.put(msg)


def close_tab(key):
    """Drop a session's responses; it comes back only if it answers again."""
    with LOCK:
        keep = [d for d in DOCS if (d["session"] or d["id"]) != key]
        DOCS.clear()
        DOCS.extend(keep)
        CLOSED[key] = time.time()
        for k in sorted(CLOSED, key=CLOSED.get)[:-200]:
            del CLOSED[k]
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            STATE_PATH.write_text(json.dumps({"closed": CLOSED}), encoding="utf-8")
        except OSError:
            pass
    notify("!")


def latest_id(session):
    with LOCK:
        return next((d["id"] for d in reversed(DOCS) if d["session"] == session), None)


def new_session(prompt):
    """Start a session from a prompt; its answer shows up as a new tab."""
    cwd = str(Path(CFG["new_dir"]).expanduser())
    session, text = "", ""
    try:
        out = subprocess.run([os.path.expanduser(a) for a in CFG["new_cmd"]], input=prompt.encode("utf-8"),
                             capture_output=True, cwd=cwd if os.path.isdir(cwd) else None,
                             timeout=float(CFG["send_timeout"]))
        text = out.stdout.decode("utf-8", "ignore").strip()
        try:
            d = json.loads(text)
            session, text = str(d.get("session_id") or ""), str(d.get("result") or "")
        except ValueError:
            pass
        if out.returncode != 0:
            text = "**Could not start a session** (exit %d)\n\n~~~text\n%s\n~~~" % (
                out.returncode, (out.stderr.decode("utf-8", "ignore").strip() or text)[-2000:])
    except (OSError, subprocess.SubprocessError) as e:
        text = "**Could not start a session**\n\n~~~text\n%s\n~~~" % e
    time.sleep(2)  # give the hook a moment to deliver the answer itself
    if not session or latest_id(session) is None:
        add_doc(text, "claude-code", cwd, session)


def send_prompt(doc, prompt):
    """Run the send command; the answer normally comes back through the hook."""
    session, cwd = doc["session"], doc["cwd"]
    before = latest_id(session)
    try:
        args = [os.path.expanduser(a).replace("{session}", session) for a in CFG["send_cmd"]]
        out = subprocess.run(args, input=prompt.encode("utf-8"), capture_output=True,
                             cwd=cwd if os.path.isdir(cwd) else None, timeout=float(CFG["send_timeout"]))
        text = out.stdout.decode("utf-8", "ignore").strip()
        if out.returncode != 0:
            text = "**Send failed** (exit %d)\n\n~~~text\n%s\n~~~" % (
                out.returncode, (out.stderr.decode("utf-8", "ignore").strip() or text)[-2000:])
    except (OSError, subprocess.SubprocessError) as e:
        text = "**Send failed**\n\n~~~text\n%s\n~~~" % e
    time.sleep(2)  # give the hook a moment to deliver the answer itself
    with LOCK:
        SENDING.pop(session, None)
    if latest_id(session) == before:
        add_doc(text, doc["source"], cwd, session, doc["title"])
    notify("!")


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
    with LOCK:
        SENDING.pop(session, None)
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
        if CLOSED.get(f.stem, 0) >= mtime:
            continue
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


def save_record(body):
    folder = Path(CFG["data_dir"]) / "inbox"
    folder.mkdir(parents=True, exist_ok=True)
    text = str(body.get("text") or "")
    first = next((l for l in text.splitlines() if l.strip()), "")
    title = safe_name(re.sub(r"^[#>\-*\s]+", "", first), "response")
    path = folder / ("%s %s.md" % (time.strftime("%Y-%m-%d_%H%M%S"), title[:40]))
    out = ["# " + title, "", "- date: " + time.strftime("%Y-%m-%d %H:%M")]
    if body.get("source"):
        out.append("- source: " + str(body["source"]))
    out += ["", "## My reply", "", str(body.get("prompt") or "").strip(), "", "## Response", "", text, ""]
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
                "speech_lang": CFG["speech_lang"],
                "transcribe": bool(CFG.get("transcribe_cmd")),
                "send": bool(CFG.get("send_cmd")),
                "send_word": CFG["send_word"],
                "new": bool(CFG.get("new_cmd")),
                "new_dir": os.path.basename(str(Path(CFG["new_dir"]).expanduser())),
            })
        if u.path == "/api/docs":
            with LOCK:
                items = [
                    {"id": d["id"], "ts": d["ts"], "source": d["source"], "session": d["session"],
                     "title": d["title"], "cwd": os.path.basename(d["cwd"]), "preview": d["text"][:70],
                     "busy": time.time() - SENDING.get(d["session"], 0) < 1800}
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
        if path == "/hook" and body.get("hook_event_name") == "UserPromptSubmit":
            session = str(body.get("session_id") or "")
            with LOCK:
                SENDING[session] = time.time()
                title = SESS.get(session, {}).get("title", "")
            notify("focus:" + json.dumps({"session": session, "prompt": str(body.get("prompt") or "")[:2000],
                                          "cwd": os.path.basename(str(body.get("cwd") or "")), "title": title}))
            return self.send(200, b"")
        if path == "/hook":
            threading.Thread(target=from_hook, args=(body,), daemon=True).start()
            return self.send(200, b"")
        if path == "/api/paste":
            doc = add_doc(body.get("text"), "paste")
            return self.send(200 if doc else 400, doc or {"error": "empty"})
        if path == "/api/close":
            close_tab(str(body.get("key") or ""))
            return self.send(200, {"ok": True})
        if path == "/api/new":
            prompt = (body.get("prompt") or "").strip()
            if not prompt or not CFG.get("new_cmd"):
                return self.send(409, {"error": "cannot start"})
            threading.Thread(target=new_session, args=(prompt,), daemon=True).start()
            return self.send(200, {"ok": True})
        if path == "/api/send":
            prompt = (body.get("prompt") or "").strip()
            with LOCK:
                doc = next((d for d in DOCS if d["id"] == body.get("id")), None)
                ok = bool(doc and doc["session"] and prompt and CFG.get("send_cmd") and doc["session"] not in SENDING)
                if ok:
                    SENDING[doc["session"]] = time.time()
            if not ok:
                return self.send(409, {"error": "cannot send"})
            threading.Thread(target=send_prompt, args=(doc, prompt), daemon=True).start()
            notify("!")
            return self.send(200, {"ok": True})
        if path == "/api/save":
            try:
                return self.send(200, {"path": save_record(body)})
            except OSError as e:
                return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return  # the browser closed the connection (a reload, a closed tab): nothing to report
        super().handle_error(request, client_address)


def main():
    port = int(os.environ.get("READING_DESK_PORT") or os.environ.get("PORT") or CFG["port"])
    try:
        srv = Server(("127.0.0.1", port), Handler)
    except OSError:
        raise SystemExit("Port %d is in use: reading-desk is probably already running in another "
                         "terminal. Stop that one first (Ctrl+C there)." % port)
    srv.daemon_threads = True
    load_recent()
    print("reading-desk on http://127.0.0.1:%d  (notes: %s)" % (port, CFG["data_dir"]))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
