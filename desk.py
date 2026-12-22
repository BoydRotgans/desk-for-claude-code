#!/usr/bin/env python3
"""Desk: a local springboard for your Claude Code threads.

    python3 desk.py        then open http://127.0.0.1:8124

Reads the thread files in ~/.claude/projects and never changes them. What is archived
and where blobs sit is kept in ~/.claude-desk/state.json, for the browser and the VS Code plugin alike.

Every project has its own settings in .claude-desk.json in its folder, which you can edit yourself:

    {"name": "My project", "color": "auto"}

With "auto" the desk picks a random colour that no other project on the desk has, and sticks to it. Or choose one: orange, red, blue, green,
purple, pink, yellow or cyan, which follow your VS Code theme, or your own, like "#12a5b8".
The desk makes this file when a project is on the desk for the first time. After that it only changes the colour,
when you pick one on the desk.
"""
import argparse
import html, colorsys, glob, json, os, random, re, shutil, subprocess, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode

VERSION = "0.18.0"  # the same as in desk-vscode/package.json: a newer plugin replaces an older server
HERE = os.path.dirname(os.path.abspath(__file__))
args = argparse.ArgumentParser(description="Local springboard for Claude Code threads")
args.add_argument("--port", type=int, default=8124)
args.add_argument("--claude-dir", default=os.path.expanduser("~/.claude"))
args.add_argument("--state", default=os.path.expanduser("~/.claude-desk/state.json"))
args.add_argument("--start-with", type=int, default=14, help="threads on the desk the first time")
args.add_argument("--stop-when-alone", action="store_true", help="stop when no VS Code window is open any more")
args.add_argument("--show-scratchpads", action="store_true", help="also show threads from Claude's own temporary folders")
ARGS = args.parse_args()

UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
LOCK = threading.RLock()
# The temporary folders Claude Code gives its sessions. They belong to another project and are not one themselves.
SCRATCHPAD = re.compile(r"^/(private/)?tmp/claude-\d+/(.*/)?scratchpad(/|$)")
CACHE = {}  # path -> ((mtime, size), thread)
INSIDES = {}  # path -> Inside
AGENTS = {}  # path -> ((mtime, size), what its transcript says)


# ---- Reading threads --------------------------------------------------------

def records(path, size, start=0, length=None):
    """JSON records from part of a file. Lines cut off at either end are skipped."""
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(length if length is not None else size - start)
    for line in data.split(b"\n"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record


def text_of(message):
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def token_count(message):
    """How many tokens the chat held at this reply: everything Claude read for it plus what it wrote."""
    usage = message.get("usage") if isinstance(message, dict) else None
    return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                                           "output_tokens")) if isinstance(usage, dict) else 0


def shorten(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def typed_by_you(record):
    """Whether this record is a message you sent, rather than a tool result or a notice."""
    if record.get("type") == "attachment":  # sent while Claude was working
        extra = record.get("attachment") or {}
        return extra.get("type") == "queued_command" and (extra.get("origin") or {}).get("kind") == "human"
    if record.get("type") != "user" or any(record.get(k) for k in ("isMeta", "isCompactSummary", "isSidechain")):
        return False
    text = text_of(record.get("message")).lstrip()
    return (record.get("origin") or {}).get("kind", "human") == "human" and bool(text) and not text.startswith(
        ("<task-notification>", "<local-command", "[Request interrupted"))


# A note another Claude session passed on: not something you typed.
RELAYED = re.compile(r"<relay\b[^>]*>.*?</relay>", re.S)
ADDED = re.compile(r"<(ide_[a-z_]+|system-reminder|local-command-[a-z]+|command-message)\b[^>]*>.*?</\1[^>]*>", re.S)


def question_in(record):
    """What you typed yourself in a message: without what VS Code and Claude Code add to it."""
    if record.get("type") == "attachment":
        prompt = record["attachment"].get("prompt")
        text = prompt if isinstance(prompt, str) else text_of({"content": prompt})
    else:
        text = text_of(record.get("message"))
    text = ADDED.sub(" ", text)
    text = RELAYED.sub(" ", text)
    said = re.findall(r'<message\b[^>]*\bfrom="human"[^>]*>(.*?)</message>', text, re.S)
    if said or "<wake" in text:  # woken in a project of the Claude app: only what you wrote counts
        text = html.unescape(" ".join(said))
    command = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if command:  # a slash command with what came after it
        after = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        text = f"{command[1].strip()} {after[1].strip() if after else ''}"
    return text.strip()


def is_scratchpad(folder):
    return bool(SCRATCHPAD.match(folder)) and not ARGS.show_scratchpads


def read_thread(path, stat):
    title = custom = prompt = reply = when = entry = question = None
    folders, size, asked = [], 0, 0
    # Titles and the last messages are near the end, so big files need not be read whole.
    for length in (256 * 1024, 4 * 1024 * 1024):
        for r in records(path, stat.st_size, max(0, stat.st_size - length)):
            kind = r.get("type")
            if typed_by_you(r):
                sent = seconds(r.get("timestamp"))
                if sent >= asked:
                    asked, question = sent, question_in(r) or question
            if kind == "ai-title":
                title = r.get("aiTitle") or title
            elif kind == "custom-title":
                custom = r.get("customTitle") or custom
            elif kind == "last-prompt":
                prompt = r.get("lastPrompt") or prompt
            elif kind in ("user", "assistant") and not r.get("isSidechain"):
                when = r.get("timestamp") or when
                entry = r.get("entrypoint") or entry
                if r.get("cwd"):
                    folders.append(r["cwd"])
                if kind == "assistant":
                    reply = text_of(r.get("message")) or reply
                    size = token_count(r.get("message")) or size
        if (title or custom) and when and asked or stat.st_size <= length:
            break
    first = start = None  # the first thing you asked names a thread that has no title
    for r in records(path, stat.st_size, 0, 256 * 1024):
        start = start or r.get("cwd")
        if not first and typed_by_you(r):
            first = question_in(r)
        if start and first:
            break
    if start:
        folders.insert(0, start)
    if not when or not folders or entry == "sdk-cli":
        return None  # empty, or run by a script rather than by you
    # A thread belongs to the folder its project directory is named after.
    home = os.path.basename(os.path.dirname(path))
    cwd = next((c for c in folders if re.sub(r"[^A-Za-z0-9]", "-", c) == home), folders[0])
    if is_scratchpad(cwd):
        return None
    project = os.path.basename(cwd.rstrip("/\\")) or cwd
    if "/Claude/scratch-workspaces/" in cwd.replace("\\", "/"):
        project = "Claude app"
    return {
        "id": os.path.basename(path)[:-6],
        "_path": path,
        "_asked": asked,
        "title": shorten(custom or title or prompt or first or question or "Untitled", 120),
        "_named": bool(custom),
        "_app": entry == "claude-desktop",
        "project": project,
        "cwd": cwd,
        "updated": datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp(),
        "prompt": shorten(question or prompt, 700),
        "reply": shorten(reply, 280),
        "size": size,
    }


def alive(pid):
    """Whether a process is running. On Windows os.kill(pid, 0) would stop it, so ask the system there."""
    pid = int(pid)
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x1000, False, pid)  # only to ask about it
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it is there, but belongs to someone else
        code = ctypes.c_ulong()
        asked = kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return bool(asked) and code.value == 259  # still running
    try:
        os.kill(pid, 0)  # signal 0 only checks that the process exists
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def live_status():
    """Threads that are open right now: id -> (busy, waiting or idle; when that session started)."""
    live = {}
    for path in glob.glob(os.path.join(ARGS.claude_dir, "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                session = json.load(f)
            if not alive(session["pid"]):
                continue
            live[session["sessionId"]] = (session.get("status") or "idle", session.get("startedAt", 0) / 1000)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return live


GONE = {}  # window file -> when its window was first found to be gone


def open_windows():
    """The VS Code windows that are open now. The plugin keeps a file per window."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(os.path.dirname(os.path.abspath(ARGS.state))), "windows", "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                window = json.load(f)
            if alive(window["pid"]):
                GONE.pop(path, None)
            elif time.time() - GONE.setdefault(path, time.time()) > 2:  # a window that reloads is back in a moment
                continue
            found.append({"folders": [f for f in window["folders"] if not is_scratchpad(f)], "since": float(window.get("since", 0)) / 1000,
                          "focused": float(window.get("focused", 0)) / 1000, "thread": window.get("thread"), "looking": bool(window.get("looking", True)), "drafts": list(window.get("drafts") or []), "open": list(window.get("open") or []),
                          "was": dict(window.get("was") or {}), "pid": int(window["pid"])})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def open_projects():
    """Folders that are open in a VS Code window now, and when they were opened."""
    found = {}
    for window in open_windows():
        for folder in window["folders"]:
            found[folder] = max(found.get(folder, 0), window["since"])
    return found


def placeholders(newest, state):
    """One stand-in for every open project that has no threads on the desk, so you see it there as well."""
    shown = {t["project"] for t in newest if t["id"] not in state["archived"]}
    known = {t["project"] for t in newest}
    made = []
    blank = {"placeholder": True, "prompt": "", "reply": "", "size": 0, "status": "idle", "_path": None, "_asked": 0, "_since": 0}
    for window in open_windows():  # Claude tabs where nothing was asked yet
        for draft in window["drafts"] if window["folders"] else []:
            folder = window["folders"][0]
            project = os.path.basename(folder.rstrip("/\\")) or folder
            shown.add(project)
            made.append({**blank, "id": draft, "draft": True, "project": project, "cwd": folder, "updated": window["since"], "title": "New chat"})
    for folder, since in open_projects().items():
        project = os.path.basename(folder.rstrip("/\\")) or folder
        if project not in shown:
            shown.add(project)
            made.append({**blank, "id": "open:" + folder, "project": project, "cwd": folder, "updated": since,
                         "title": "No open threads" if project in known else "No threads yet"})
    return made


def front_thread(now=False):
    """The thread in the Claude tab you are in, in the VS Code window you used last. With now: only if you are in that window now."""
    windows = [w for w in open_windows() if w["folders"] and w["focused"]]
    front = max(windows, key=lambda w: w["focused"]) if windows else None
    return front["thread"] if front and (front["looking"] or not now) else None


def follow_work(newest, state):
    """Remembers which threads finished their work while you were not looking at them, until you do."""
    status = {t["id"]: t["status"] for t in newest if t["id"] not in state["archived"] and not t.get("placeholder")}
    working = {i for i, s in status.items() if s in ("busy", "waiting")}
    before, unseen = set(state.get("working", [])), set(state.get("unseen", []))
    done = {i for i in before - working if status.get(i) == "idle"}
    unseen = {i for i in unseen | done if i in status} - working - {front_thread(now=True)}
    if working != before or unseen != set(state.get("unseen", [])):
        state["working"], state["unseen"] = sorted(working), sorted(unseen)
        save_state(state)
    return unseen


def app_folder():
    """Where the Claude app keeps its things."""
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Claude")
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Claude")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "Claude")


APP_ID = re.compile(r"^local_[A-Za-z0-9-]{1,64}$")  # what the Claude app calls its sessions, and all its links take
APP_RECORDS = {}  # path -> (mtime, what the app keeps about one session)


def app_sessions():
    """The Claude Code sessions of the Claude app: thread id -> the app's own id, title and how its last turn ended."""
    found = {}
    for path in glob.glob(os.path.join(glob.escape(app_folder()), "claude-code-sessions", "*", "*", "local_*.json")):
        try:
            mtime = os.stat(path).st_mtime
            if APP_RECORDS.get(path, (None,))[0] != mtime:
                with open(path, encoding="utf-8") as f:
                    record = json.load(f)
                title = (record.get("title") or "").strip()
                if re.match(r"(Local session|New session|Untitled)\b", title):  # what the app shows until it has a name
                    title = ""
                ending = record.get("postTurnSummary") if isinstance(record.get("postTurnSummary"), dict) else {}
                APP_RECORDS[path] = (mtime, {"id": record["sessionId"], "title": title, "archived": bool(record.get("isArchived")),
                                             "summary": ending.get("needs_action") or ending.get("status_detail") or "",
                                             "threads": [record.get(k) for k in ("cliSessionId", "lastAssistantCliSessionId") if record.get(k)]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        session = APP_RECORDS[path][1]
        if APP_ID.match(session["id"]):
            for thread in session["threads"]:
                found[thread] = session
    return found


def threads():
    found = {}
    with LOCK:
        for path in glob.glob(os.path.join(glob.escape(ARGS.claude_dir), "projects", "*", "*.jsonl")):
            if not UUID.match(os.path.basename(path)[:-6]):
                continue
            try:
                stat = os.stat(path)
                stamp = (stat.st_mtime, stat.st_size)
                if CACHE.get(path, (None,))[0] != stamp:
                    before = (CACHE.get(path) or (None, None))[1]
                    CACHE[path] = (stamp, read_thread(path, stat))
                    if before and CACHE[path][1]:  # a long reply can push your last message out of the part that is read
                        CACHE[path][1]["_asked"] = max(CACHE[path][1]["_asked"], before["_asked"])
            except (OSError, ValueError):
                continue
            thread = CACHE[path][1]
            if thread and thread["updated"] > found.get(thread["id"], {"updated": 0})["updated"]:
                found[thread["id"]] = thread
    live, app = live_status(), app_sessions()
    for i, t in found.items():
        session = app.get(i) if t["_app"] else None
        if session:  # it runs in the Claude app: open it there, and use the name the app gave it
            title = t["title"] if t["_named"] or not session["title"] else shorten(session["title"], 120)
            found[i] = {**t, "title": title, "app": session["id"], "summary": shorten(session["summary"], 280)}
    return {i: {**t, "status": live.get(i, ("closed", 0))[0], "_since": live.get(i, ("closed", 0))[1]}
            for i, t in found.items()}


# ---- Looking inside one thread ----------------------------------------------

def seconds(stamp):
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0


def using_tokens(before, record):
    """Whether Claude is reading or writing after this record. A logged model request means it has started;
    a tool call (a command to wait for) or the end of a turn means it has stopped."""
    if record.get("type") == "api-request":
        return True
    if record.get("type") == "assistant":
        content = record["message"].get("content")
        if record["message"].get("stop_reason") not in (None, "tool_use") or any(
                isinstance(c, dict) and c.get("type") == "tool_use" for c in content if isinstance(content, list)):
            return False
    return before


class Inside:
    """How the subagents of one thread ended, and whether it is using tokens. Reads only what was added since last time."""

    def __init__(self):
        self.offset = 0
        self.notices = {}  # subagent id -> how it ended
        self.tokens = False

    def update(self, path):
        with open(path, "rb") as f:
            f.seek(self.offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break  # still being written
                self.offset += len(line)
                if line.startswith(b'{"type":"api-request",'):
                    self.tokens = True
                elif b'"type":"user"' in line or b'"type":"assistant"' in line or b'"queued_command"' in line:
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict) and not record.get("isSidechain"):
                            self.tokens = using_tokens(self.tokens, record)
                            self.feed(record)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue

    def notice(self, text):
        for block in re.findall(r"<task-notification>(.*?)</task-notification>", text, re.S):
            found = {k: re.search(rf"<{k}>(.*?)</{k}>", block, re.S) for k in ("task-id", "status")}
            if found["task-id"] and found["status"]:
                self.notices[found["task-id"][1].strip()] = found["status"][1].strip()

    def feed(self, record):
        kind = record.get("type")
        if kind == "attachment":  # notices that arrived while Claude was working
            extra = record["attachment"]
            if extra.get("type") == "queued_command" and (extra.get("origin") or {}).get("kind") == "task-notification":
                self.notice(text_of({"content": extra.get("prompt")}))
        elif kind == "user":
            result = record.get("toolUseResult")
            if isinstance(result, dict) and result.get("task_id") and result.get("task_type"):
                self.notices[result["task_id"]] = "stopped"
            text = text_of(record["message"])
            if "<task-notification>" in text and (record.get("origin") or {}).get("kind") != "human":
                self.notice(text)


def read_agent(path):
    """The last thing an agent said, and whether it is using tokens."""
    stat = os.stat(path)
    stamp = (stat.st_mtime, stat.st_size)
    if AGENTS.get(path, (None,))[0] != stamp:
        reply, ended, tokens, size = "", False, False, 0
        for r in records(path, stat.st_size, max(0, stat.st_size - 256 * 1024)):
            tokens = using_tokens(tokens, r)
            if r.get("type") == "assistant":
                reply = text_of(r.get("message")) or reply
                size = token_count(r.get("message")) or size
                ended = r["message"].get("stop_reason") == "end_turn"
        AGENTS[path] = (stamp, {"reply": reply, "ended": ended, "tokens": tokens, "size": size, "when": stat.st_mtime})
    return AGENTS[path][1]


def subagents(thread, limit=6):
    """The subagents of a thread that are at work now, oldest first. When one is done it leaves the desk."""
    path, live, since = thread["_path"], thread["status"] != "closed", thread["_since"]
    inside = INSIDES.get(path)
    if inside is None or os.path.getsize(path) < inside.offset:
        inside = INSIDES[path] = Inside()
    inside.update(path)
    outcome = {"completed": "done", "failed": "failed", "stopped": "stopped", "killed": "stopped"}
    items = []
    for meta_path in glob.glob(os.path.join(glob.escape(path[:-6]), "subagents", "**", "agent-*.meta.json"), recursive=True):
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            agent = read_agent(meta_path[:-10] + ".jsonl")
            started = os.stat(meta_path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        name = os.path.basename(meta_path)[len("agent-"):-len(".meta.json")]
        started = getattr(started, "st_birthtime", started.st_mtime)
        if name in inside.notices:
            status = outcome.get(inside.notices[name], "done")
        elif meta.get("finished"):
            status = "done"
        elif meta.get("inWorkflowRun"):
            status = "working" if live and time.time() - agent["when"] < 120 else "done"
        elif live and started >= since:
            status = "working"
        else:
            status = "done" if agent["ended"] else "stopped"
        items.append({"id": f"agent-{name}", "title": shorten(meta.get("description") or "Subagent", 120),
                      "reply": shorten(agent["reply"], 280), "when": agent["when"], "status": status,
                      "tokens": status == "working" and agent["tokens"], "size": agent["size"]})
    items = sorted((i for i in items if i["status"] == "working"), key=lambda i: -i["when"])[:limit]
    return sorted(items, key=lambda i: i["when"])


# ---- Project settings -------------------------------------------------------

SETTINGS_FILE = ".claude-desk.json"
COLOURS = ("orange", "red", "blue", "green", "purple", "pink", "yellow", "cyan")  # in the order desk.html has them
HUES = (38, 358, 221, 156, 262, 329, 56, 185)  # roughly where those are on the colour wheel
SETTINGS = {}  # path -> ((mtime, size), settings)


def has_folder(thread):
    return thread["project"] != "Claude app" and os.path.isdir(thread["cwd"])


def check_settings(raw):
    """The usable part of a settings file, and what is wrong with the rest."""
    found, problems = {}, []
    name, colour = raw.get("name"), raw.get("color", raw.get("colour"))
    if isinstance(name, str) and name.strip():
        found["name"] = shorten(name, 80)
    elif name not in (None, ""):
        problems.append("The name should be text between quotes.")
    if isinstance(colour, str) and colour.strip():
        colour = colour.strip().lower()
        if colour == "auto":
            pass  # the desk picks one
        elif colour in COLOURS:
            found["colour"] = COLOURS.index(colour)
        elif re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", colour):
            found["colour"] = colour if len(colour) == 7 else "#" + "".join(c * 2 for c in colour[1:])
        else:
            problems.append(f"The color should be auto, {', '.join(COLOURS)}, or a code like #12a5b8.")
    elif colour not in (None, ""):
        problems.append("The color should be text between quotes.")
    return found, " ".join(problems) or None


def read_settings(folder):
    """The settings of a project, or None without a file. A file with a typo keeps the settings it had before."""
    path = os.path.join(folder, SETTINGS_FILE)
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
        before = SETTINGS.get(path)
        if not before or before[0] != stamp:
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if not isinstance(raw, dict):
                    raise ValueError
                found, problem = check_settings(raw)
            except ValueError:
                found, problem = dict(before[1]) if before else {}, "The settings file is not valid JSON."
            SETTINGS[path] = (stamp, {**found, "problem": problem})
        return SETTINGS[path][1]
    except OSError:
        SETTINGS.pop(path, None)
        return None


def make_settings(folder, name):
    """Write a settings file to start from. One that is already there is left alone."""
    try:
        with open(os.path.join(folder, SETTINGS_FILE), "x", encoding="utf-8") as f:
            f.write(json.dumps({"name": name, "color": "auto"}, indent=2, ensure_ascii=False) + "\n")
    except FileExistsError:
        pass


def settings_folder(project, newest):
    """Where the settings of a project are: its most recently used folder that has them, or else its most recent one."""
    folders = list(dict.fromkeys(t["cwd"] for t in newest if t["project"] == project and has_folder(t)))
    return next((f for f in folders if os.path.lexists(os.path.join(f, SETTINGS_FILE))), folders[0] if folders else None)


def project_settings(newest, state):
    """The settings of every project. Projects on the desk get a file the first time; if you delete it, it stays away."""
    made, found = state.setdefault("configured", []), {}
    on_desk = {t["project"] for t in newest if t["id"] not in state["archived"] and not t.get("placeholder")}
    changed = False
    for project in {t["project"] for t in newest}:
        folder = settings_folder(project, newest)
        if folder and project in on_desk and folder not in made:
            try:
                make_settings(folder, project)
            except OSError:
                pass  # a folder that cannot be written to does without
            made.append(folder)
            changed = True
        found[project] = {**((folder and read_settings(folder)) or {}), "settings": bool(folder)}
    if changed:
        save_state(state)
    return found


def random_colour(used):
    """A random colour that is not used yet. When all the named ones are, a new one that looks different from the rest."""
    free = [c for c in range(len(COLOURS)) if c not in used]
    if free:
        return random.choice(free)
    taken = [HUES[c] if isinstance(c, int) else 360 * colorsys.rgb_to_hls(*(int(c[k:k + 2], 16) / 255 for k in (1, 3, 5)))[0]
             for c in used]
    distance = lambda hue: min(min(abs(hue - t), 360 - abs(hue - t)) for t in taken)
    hue = max((random.uniform(0, 360) for _ in range(60)), key=distance)
    return "#" + "".join(f"{round(255 * v):02x}" for v in colorsys.hls_to_rgb(hue / 360, 0.6, 0.7))


def pick_colours(newest, state, settings):
    """Give every project on the desk a colour of its own. Ones you chose yourself are left alone and not handed out again."""
    on_desk = {t["project"] for t in newest if t["id"] not in state["archived"]}
    before = [p for p in state.get("on_desk", []) if p in on_desk]
    order = before + [p for p in state["colours"] if p in on_desk and p not in before]  # who was there first keeps its colour
    used = [settings[p]["colour"] for p in order if "colour" in settings[p]]
    changed = order != state.get("on_desk")
    state["on_desk"] = order
    for project in order:
        if "colour" in settings[project]:
            continue
        if state["colours"][project] in used:
            state["colours"][project] = random_colour(used)
            changed = True
        used.append(state["colours"][project])
    if changed:
        save_state(state)


class Refused(Exception):
    """Something the person can fix, with a message for them."""


def set_colour(project, colour):
    """Write a colour picked on the desk to the project's settings file. "auto" also picks a new random one."""
    colour = str(colour).strip().lower()
    if colour != "auto" and "colour" not in check_settings({"color": colour})[0]:
        raise Refused("That is not a colour the desk knows.")
    with LOCK:
        path = settings_path(project)
        if not path:
            raise Refused("That project has no folder to keep settings in.")
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError
        except ValueError:
            raise Refused("The settings file has a mistake in it. Right-click the project to fix it first.") from None
        raw["colour" if "colour" in raw and "color" not in raw else "color"] = colour
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
        os.replace(path + ".tmp", path)
        if colour == "auto":
            newest, state = current()
            shown = {t["project"]: t["cwd"] for t in newest if t["id"] not in state["archived"]}
            own = {p: (read_settings(settings_folder(p, newest) or folder) or {}) for p, folder in shown.items()}
            used = [own[p].get("colour", state["colours"][p]) for p in shown if p != project]
            state["colours"][project] = random_colour(used + [state["colours"][project]])
            save_state(state)


def settings_path(project):
    """The settings file of a project, made first if it is not there yet."""
    with LOCK:
        folder = settings_folder(project, current()[0])
        if not folder:
            return None
        make_settings(folder, project)
        return os.path.join(folder, SETTINGS_FILE)


# ---- Desk state -------------------------------------------------------------

def load_state():
    try:
        with open(ARGS.state, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save_state(state):
    os.makedirs(os.path.dirname(os.path.abspath(ARGS.state)), exist_ok=True)
    temp = ARGS.state + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(temp, ARGS.state)


def current():
    """All threads, newest first, and the desk state that goes with them."""
    found = threads()
    newest = sorted(found.values(), key=lambda t: -t["updated"])
    state = load_state()
    changed = state is None
    if changed:  # first run: keep the most recent on the desk and file the rest
        state = {"archived": {t["id"]: t["updated"] for t in newest[ARGS.start_with:]}, "homes": {}, "colours": {}}
    if not state.get("random"):  # colours used to be given out in a fixed order; keep only the ones you see now
        on_desk = {t["project"] for t in newest if t["id"] not in state["archived"]}
        state["colours"] = {p: c if p in on_desk else random_colour([]) for p, c in state["colours"].items()}
        state["random"] = changed = True
    for t in newest:
        if t["_asked"] > state["archived"].get(t["id"], float("inf")):  # you used it again after archiving it
            del state["archived"][t["id"]]
            changed = True
    newest = sorted(newest + placeholders(newest, state), key=lambda t: -t["updated"])
    for t in newest:
        if t["project"] not in state["colours"]:
            state["colours"][t["project"]] = random_colour([])
            changed = True
    if changed:
        save_state(state)
    return newest, state


def overview():
    with LOCK:
        newest, state = current()
        settings = project_settings(newest, state)
        pick_colours(newest, state, settings)
        unseen = follow_work(newest, state)
        listed, was = [], {thread: draft for window in open_windows() for thread, draft in window["was"].items()}
        places = state.get("spots", {})
        started = [(thread, draft) for thread, draft in was.items() if draft in places]
        for thread, draft in started:  # a new chat that became a thread keeps its place
            places[thread] = places.pop(draft)
        if started:
            save_state(state)
        for t in newest:
            archived = t["id"] in state["archived"]
            live, own = not t.get("placeholder") and t["status"] != "closed", settings[t["project"]]
            agents = [] if t.get("placeholder") or archived and not live else subagents(t)
            at_work = live and (t["status"] in ("busy", "waiting") or any(a["status"] == "working" for a in agents))
            agents = [] if archived else agents
            listed.append({**{k: v for k, v in t.items() if k[0] != "_"}, "archived": archived,
                           "home": state["homes"].get(t["id"]), "spot": places.get(t["id"]), "colour": own.get("colour", state["colours"][t["project"]]),
                           "name": own.get("name") or t["project"], "auto": "colour" not in own, "problem": own.get("problem"), "settings": own["settings"],
                           "agents": agents,
                           "placeholder": bool(t.get("placeholder")), "draft": bool(t.get("draft")), "was": was.get(t["id"]), "unseen": t["id"] in unseen, "atWork": at_work,
                           "tokens": not archived and t["status"] == "busy" and INSIDES[t["_path"]].tokens})
        return {"threads": listed, "projects": {name: state["homes"].get("project:" + name) for name in state["colours"]},
                "thread": front_thread(), "shape": state.get("shape", 1)}


# ---- Actions ----------------------------------------------------------------

def set_archived(thread_ids, archived):
    with LOCK:
        state = current()[1]
        for thread_id in thread_ids:
            if archived:
                state["archived"][thread_id] = time.time()
            else:
                state["archived"].pop(thread_id, None)
        save_state(state)


def set_homes(homes, spots, shape):
    """Where projects are on the desk, where threads are in their project, and the shape of the window you did that in."""
    with LOCK:
        newest, state = current()
        known = {t["id"] for t in newest}
        places, windows = state.setdefault("spots", {}), open_windows()
        here = {d for w in windows for d in [*w["drafts"], *w["was"].values()]}
        for old in [i for i in places if i.startswith("new:") and i not in here]:
            del places[old]  # a new chat that was cancelled
        for thread_id, spot in spots.items():
            own = len(spot) > 2 and bool(spot[2])
            if thread_id in places and not own:
                continue  # it has a place, and only you can change that
            if thread_id in known or re.fullmatch(r"new:\d+:\d+", thread_id):
                x, y = (min(1.0, max(-1.0, float(v))) for v in spot[:2])
                places[thread_id] = [round(x, 4), round(y, 4)] + ([1] if own else [])  # 1: you picked it
        if shape is not None:
            state["shape"] = round(min(4.0, max(0.25, float(shape))), 3)
        for project, spot in homes.items():
            x, y = (min(1.0, max(0.0, float(v))) for v in spot)
            if project in state["colours"]:
                state["homes"]["project:" + project] = [round(x, 4), round(y, 4)]
        save_state(state)


def open_folders():
    """Folders that are open in a VS Code window where Claude is ready."""
    folders = set()
    for path in glob.glob(os.path.join(ARGS.claude_dir, "ide", "*.lock")):
        try:
            with open(path, encoding="utf-8") as f:
                window = json.load(f)
            if not alive(window["pid"]):
                continue
            if window.get("ideName") == "Visual Studio Code":
                folders.update(window.get("workspaceFolders") or [])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return folders


def tell_window(draft, what):
    """Ask the window that has this new chat to show or close it. The plugin there looks for messages all the time."""
    pid = next((w["pid"] for w in open_windows() if draft in w["drafts"]), None)
    if pid is None:
        return False
    tell(pid, {what: draft})
    return True


def tell(pid, message):
    """Leave a message for the plugin in one window, in a file of its own so that none gets lost."""
    folder = os.path.join(os.path.dirname(os.path.abspath(ARGS.state)), "tell")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, f"{pid}-{time.time_ns() // 1_000_000}-{os.urandom(3).hex()}")
    with open(name + ".tmp", "w", encoding="utf-8") as f:
        json.dump(message, f)
    os.replace(name + ".tmp", name + ".json")


def close_tabs(thread_ids):
    """Close the Claude tabs of threads you archived. Returns where they were, so that it can be undone."""
    where = []
    for window in open_windows():
        ids = [i for i in window["open"] if i in thread_ids]
        if ids:
            tell(window["pid"], {"closeThreads": ids})
            where.append({"window": window["pid"], "ids": ids})
    return where


def reopen_tabs(where):
    windows = {w["pid"] for w in open_windows()}
    for place in where:
        if place["window"] in windows and all(UUID.match(i) for i in place["ids"]):
            tell(place["window"], {"openThreads": place["ids"]})


def in_app(session):
    """The link that opens a session in the Claude app."""
    if not APP_ID.match(session):
        raise ValueError(session)
    return "claude://code/continue?" + urlencode({"session": session, "source": "url_external"})


def open_in_vscode(path):
    """Open a folder or file in VS Code. Only the browser desk needs this: in VS Code the plugin does it itself."""
    if sys.platform == "darwin":
        subprocess.run(["open", "-a", "Visual Studio Code", path], check=True, timeout=15)
    else:
        subprocess.run([code_command(), path], check=True, timeout=15)


def new_vscode_window():
    mac = "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
    subprocess.run([mac if sys.platform == "darwin" and os.path.exists(mac) else code_command(), "--new-window"], check=True, timeout=15)


def code_command():
    found = shutil.which("code")
    if not found:
        raise OSError("The code command is not on your path.")
    return found


def open_link(link):
    if sys.platform == "darwin":
        subprocess.run(["open", link], check=True, timeout=15)
    elif sys.platform == "win32":
        os.startfile(link)
    else:
        subprocess.run(["xdg-open", link], check=True, timeout=15)


def show_in_vscode(folder, session=None):
    """Bring the window of a folder to the front, then go to the thread in it if one is given."""
    if os.path.isabs(folder) and os.path.isdir(folder):
        ready = folder in open_folders() or not session
        open_in_vscode(folder)
        if ready:
            time.sleep(0.4)  # let the window come to the front
        else:
            patience = time.time() + 20
            while folder not in open_folders() and time.time() < patience:
                time.sleep(0.2)
            time.sleep(0.6)
    elif not session:
        raise OSError("The folder no longer exists.")
    if not session:
        return
    link = "vscode://anthropic.claude-code/open?" + urlencode({"session": session})
    open_link(link)


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def is_local(self):
        """Refuse requests that other websites could trigger from your browser."""
        hosts = {f"127.0.0.1:{ARGS.port}", f"localhost:{ARGS.port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts})

    def do_GET(self):
        if not self.is_local():
            return self.reply(403, {"error": "Only available on this computer."})
        if self.path in ("/", "/desk.html"):
            with open(os.path.join(HERE, "desk.html"), "rb") as f:
                return self.reply(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/version":
            return self.reply(200, {"version": VERSION, "pid": os.getpid()})
        if self.path == "/api/threads":
            return self.reply(200, overview())
        self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if not self.is_local() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "Only available on this computer."})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1_000_000)))
            if self.path == "/api/homes":
                set_homes(body.get("homes") or {}, body.get("spots") or {}, body.get("shape"))
                return self.reply(200, {"ok": True})
            if self.path == "/api/colour":
                set_colour(body["project"], body["colour"])
                return self.reply(200, {"ok": True})
            if self.path == "/api/settings":
                try:
                    path = settings_path(body["project"])
                except OSError:
                    return self.reply(500, {"error": "The settings file could not be made in that folder."})
                if not path:
                    return self.reply(404, {"error": "That project has no folder to keep settings in."})
                if body.get("show", True):
                    open_in_vscode(path)
                return self.reply(200, {"ok": True, "path": path})
            if self.path == "/api/window":
                new_vscode_window()
                return self.reply(200, {"ok": True})
            if self.path == "/api/cancel":
                if not tell_window(body["id"], "close"):
                    return self.reply(404, {"error": "That chat no longer exists."})
                return self.reply(200, {"ok": True})
            if self.path == "/api/new":
                place = next((t["cwd"] for t in current()[0] if t["project"] == body["project"]), None)
                if not place:
                    return self.reply(404, {"error": "That project no longer exists."})
                show_in_vscode(place)
                open_link("vscode://anthropic.claude-code/open")
                return self.reply(200, {"ok": True})
            known = threads()
            if self.path == "/api/archive":
                if not body["ids"] or any(i not in known for i in body["ids"]):
                    return self.reply(404, {"error": "That thread no longer exists."})
                set_archived(body["ids"], bool(body["archived"]))
                tabs = body.get("tabs")  # only from the desk itself: true to close them, or the answer to that to undo it
                if body["archived"] and tabs is True:
                    return self.reply(200, {"ok": True, "tabs": close_tabs(set(body["ids"]))})
                if not body["archived"] and isinstance(tabs, list):
                    reopen_tabs(tabs)
            elif self.path == "/api/open":
                thread = next((t for t in current()[0] if t["id"] == body["id"]), None)
                if not thread:
                    return self.reply(404, {"error": "That thread no longer exists."})
                if thread.get("draft"):
                    tell_window(thread["id"], "show")
                if thread.get("app") and not body.get("project"):
                    open_link(in_app(thread["app"]))
                    return self.reply(200, {"ok": True})
                show_in_vscode(thread["cwd"], None if body.get("project") or thread.get("placeholder") else body["id"])
            else:
                return self.reply(404, {"error": "Not found."})
            self.reply(200, {"ok": True})
        except Refused as problem:
            self.reply(409, {"error": str(problem)})
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply(400, {"error": "That request was not understood."})
        except (OSError, subprocess.SubprocessError):
            self.reply(500, {"error": "VS Code could not open that."})

    def log_message(self, *_):
        pass


def stop_when_alone():
    """The plugin leaves the server running when a window closes, so the others need not wait for a new one.
    It stops by itself when no VS Code window has been open for a while."""
    seen = time.time()
    while time.time() - seen < 120:
        time.sleep(10)
        if open_windows():
            seen = time.time()
    os._exit(0)


if __name__ == "__main__":
    if ARGS.stop_when_alone:
        threading.Thread(target=stop_when_alone, daemon=True).start()
    print(f"Desk is running at http://127.0.0.1:{ARGS.port}  (Ctrl+C to stop)", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", ARGS.port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
