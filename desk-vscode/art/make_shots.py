#!/usr/bin/env python3
"""Takes the store screenshots of the desk and of Recent Projects, with made-up projects, so none of your own work shows.

    python3 desk-vscode/art/make_shots.py      writes desk-vscode/images/desk.png and recent.png

It renders the real desk.html in headless Chrome, with a VS Code dark theme and demo data in place of the server.
"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(os.path.dirname(HERE), "images")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTH, HEIGHT, SCALE = 1000, 640, 2
NOW = time.time()

# VS Code's Dark Modern theme, as the page would get it inside VS Code.
THEME = {
    "foreground": "#cccccc", "descriptionForeground": "#9d9d9d", "focusBorder": "#0078d4",
    "sideBar-background": "#181818", "editor-background": "#1f1f1f",
    "button-background": "#0078d4", "badge-background": "#616161", "badge-foreground": "#f8f8f8",
    "charts-orange": "#d18616", "charts-red": "#f14c4c", "charts-blue": "#3794ff", "charts-green": "#89d185",
    "charts-purple": "#b180d7", "terminal-ansiMagenta": "#bc3fbc", "charts-yellow": "#cca700", "terminal-ansiCyan": "#11a8cd",
    "editorHoverWidget-background": "#202020", "editorHoverWidget-foreground": "#cccccc", "editorHoverWidget-border": "#454545",
    "notifications-background": "#1f1f1f", "notifications-foreground": "#cccccc",
    "input-background": "#313131", "input-foreground": "#cccccc", "input-border": "#3c3c3c",
    "font-family": "-apple-system, BlinkMacSystemFont, sans-serif",
}

# Made-up projects and threads: (key, name, colour, [(title, status, unseen, minutes ago, last question)])
PROJECTS = [
    ("tidepool", "Tidepool", 2, [
        ("Offline cache for forecasts", "busy", False, 1, "Can you cache the last forecast so the app works offline?"),
        ("Fix flaky sign-in test", "waiting", False, 4, "Why does the sign-in test fail one run in five?"),
        ("Radar map zoom feels slow", "idle", True, 12, "Make zooming the radar map smooth on older phones."),
        ("Release notes for 2.4", "idle", False, 95, "Write release notes for 2.4 from the merged pull requests."),
    ]),
    ("larkspur-api", "Larkspur API", 3, [
        ("Rate limits per API key", "busy", False, 2, "Add rate limits per API key, with a clear error message."),
        ("Migrate to Postgres 17", "idle", False, 40, "What breaks when we move to Postgres 17?"),
        ("Webhook retries", "idle", True, 7, "Retry failed webhooks with backoff, at most five times."),
    ]),
    ("orbit-notes", "Orbit Notes", 4, [
        ("Markdown tables in the editor", "waiting", False, 3, "Support pasting tables from a spreadsheet as Markdown."),
        ("Dark mode contrast", "idle", False, 180, "Check every colour in dark mode for contrast."),
    ]),
    ("fernway-site", "Fernway", 0, [
        ("New case study page", "busy", False, 1, "Build the case study page from the Figma design."),
        ("Image sizes for mobile", "idle", False, 300, "Serve smaller images to phones."),
        ("Contact form spam", "idle", False, 1440, "Stop the spam coming through the contact form."),
    ]),
]
# Made-up threads in the archive: (project key, title, hours ago)
ARCHIVED = [
    ("tidepool", "Push notifications for storm warnings", 20), ("tidepool", "Switch charts to the new library", 50),
    ("tidepool", "Onboarding screens copy", 120), ("tidepool", "Crash on Android 12 when rotating", 200),
    ("pebble-cli", "Shell completions for zsh and fish", 9), ("pebble-cli", "Config file in TOML", 30),
    ("harbor-dashboard", "Sort the shipments table by delay", 22), ("harbor-dashboard", "Export to CSV", 70),
    ("harbor-dashboard", "Fix timezone in arrival times", 160),
    ("quill-docs", "Search across all pages", 28), ("sundial", "Reminders that repeat on weekdays", 44),
    ("sundial", "Widget for the lock screen", 90), ("moss-garden-game", "Watering animation", 52),
    ("moss-garden-game", "Save the garden between sessions", 75), ("atlas-maps", "Offline map tiles", 60),
    ("larkspur-api", "OpenAPI spec from the routes", 100),
]
# More made-up projects that only show in Recent Projects, newest first after the ones above.
MORE = [("pebble-cli", "Pebble CLI", 6), ("harbor-dashboard", "Harbor Dashboard", 7), ("quill-docs", "Quill Docs", 5),
        ("sundial", "Sundial", 1), ("moss-garden-game", "Moss Garden", 3), ("atlas-maps", "Atlas Maps", 2)]


def thread(key, name, colour, n, title, status, unseen, ago, prompt):
    return {"id": f"demo-{key}-{n}", "title": title, "project": key, "cwd": f"/Users/demo/code/{key}", "updated": NOW - ago * 60,
            "prompt": prompt, "reply": "", "size": 40000 + 9000 * n, "status": status, "archived": False, "home": None, "spot": None,
            "colour": colour, "name": name, "auto": False, "problem": None, "settings": True, "agents": [], "placeholder": False,
            "draft": False, "was": None, "unseen": unseen, "atWork": status == "busy", "tokens": status == "busy"}


def desk_data():
    threads = [thread(key, name, colour, n, *t) for key, name, colour, items in PROJECTS for n, t in enumerate(items)]
    # the busy Tidepool thread has two subagents at work
    threads[0]["agents"] = [{"id": f"agent-{i}", "title": title, "reply": "", "when": NOW - 30 * i, "status": "working", "tokens": True, "size": 12000}
                            for i, title in enumerate(["Find where forecasts are fetched", "Write tests for the cache"])]
    names = {key: (name, colour) for key, name, colour, _ in PROJECTS} | {key: (name, colour) for key, name, colour in MORE}
    for n, (key, title, hours) in enumerate(ARCHIVED):
        old = thread(key, *names[key], 100 + n, title, "closed", False, hours * 60, title)
        old["archived"] = True
        threads.append(old)
    return {"threads": threads, "projects": {key: None for key in names}, "thread": None, "shape": 0.7}


def recent_data():
    places = [(key, name, colour, len(items), items[0][3]) for key, name, colour, items in PROJECTS]
    places += [(key, name, colour, (i * 2) % 4, 600 * (i + 1)) for i, (key, name, colour) in enumerate(MORE)]
    threads = []
    for rank, (key, name, colour, count, ago) in enumerate(places):
        place = f"/Users/demo/code/{key}"
        threads.append({"id": place, "project": place, "name": name, "title": name, "cwd": place, "rank": rank, "updated": NOW - ago * 60,
                        "colour": colour, "note": f"{count} thread{'' if count == 1 else 's'}" if count else "", "status": "closed",
                        "archived": False, "home": None, "agents": [], "tokens": False, "size": 0, "prompt": "", "reply": "", "settings": False})
    return {"projects": {}, "threads": threads}


LIVE_DESK = """
const tell = message => parent.postMessage(message, '*');
function report() { // what the status bar shows: the chat you are in does not count
  const open = DEMO.threads.filter(t => !t.archived && t.id !== DEMO.thread);
  tell({ status: { asks: open.filter(t => t.status === 'waiting').length, done: open.filter(t => t.unseen).length } });
}
function look(id) { DEMO.thread = id; const t = DEMO.threads.find(t => t.id === id); if (t) t.unseen = false; }
window.fetch = async (route, options = {}) => {
  const body = options.body ? JSON.parse(options.body) : {};
  if (route === '/api/archive') {
    DEMO.threads.forEach(t => { if (body.ids.includes(t.id)) t.archived = body.archived; });
    if (body.archived) tell({ closeTabs: body.ids }); // as the plugin does: an archived thread's Claude tab closes
  }
  if (route === '/api/open') { look(body.id); tell({ open: body.id }); }
  if (route === '/api/window') tell({ newWindow: true });
  if (route === '/api/homes') { // as desk.py keeps them: where projects are, and places you picked for threads
    Object.assign(DEMO.projects, body.homes || {});
    for (const [id, spot] of Object.entries(body.spots || {})) { const t = DEMO.threads.find(t => t.id === id); if (t && (!t.spot || spot[2])) t.spot = spot; }
    if (body.shape) DEMO.shape = body.shape;
  }
  if (route === '/api/threads') report();
  return { ok: true, status: 200, json: async () => route === '/api/threads' ? JSON.parse(JSON.stringify(DEMO)) : { ok: true, tabs: [] } };
};
addEventListener('message', ({ data }) => { if (data.thread) { look(data.thread); load(); } });
"""


def page(data, background, picker, then="", live=False):
    with open(os.environ.get("DESK_HTML") or os.path.join(ROOT, "desk.html"), encoding="utf-8") as f:  # DESK_HTML: record another copy
        html = f.read()
    colours = "".join(f"--vscode-{name}: {value}; " for name, value in THEME.items())
    style = f"  :root {{ {colours}--desk-background: {background}; }}\n  body {{ padding: 0 !important; }}\n"
    # in place of the plugin: answers the page's calls with the demo data
    fake = (f"{'window.DESK_MODE = \"picker\";' if picker else ''}\nconst DEMO = {json.dumps(data)};\n"
            + (LIVE_DESK if live else
               "window.fetch = async route => ({ ok: true, status: 200, json: async () => route === '/api/threads' ? DEMO : { ok: true } });\n"))
    html = html.replace("</style>", style + "</style>", 1).replace("<script>", f"<script>{fake}</script>\n<script>", 1)
    if then:  # something to do once the page has its threads, like opening the archive
        html = html.replace("</body>", f"<script>setTimeout(() => {{ {then} }}, 1500);</script>\n</body>", 1)
    return html.replace("<body", '<body class="vscode-dark"', 1)


def shoot(html, name, width=WIDTH, height=HEIGHT, extra=None):
    with tempfile.TemporaryDirectory() as folder:
        for other, text in (extra or {}).items():  # pages the main one shows in a frame
            with open(os.path.join(folder, other), "w") as f:
                f.write(text)
        source = os.path.join(folder, "page.html")
        with open(source, "w") as f:
            f.write(html)
        target = os.path.join(OUT, name)
        subprocess.run([CHROME, "--headless=new", "--hide-scrollbars", "--disable-gpu", f"--window-size={width},{height}",
                        f"--force-device-scale-factor={SCALE}", "--virtual-time-budget=8000", f"--screenshot={target}",
                        "file://" + source], check=True, capture_output=True)
        print("Wrote", target)

# ---- A whole VS Code window around the desk -----------------------------------------------------------------------

ICONS = {  # simple line icons for the activity bar, 24 by 24
    "files": '<path d="M14 3H7a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7z"/><path d="M14 3v4h4"/><path d="M3 7v13a1 1 0 0 0 1 1h10"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5.5 5.5"/>',
    "git": '<circle cx="7" cy="5" r="2"/><circle cx="7" cy="19" r="2"/><circle cx="17" cy="9" r="2"/><path d="M7 7v10M17 11c0 4-10 2-10 6"/>',
    "run": '<path d="M8 5l11 7-11 7z"/>',
    "extensions": '<rect x="4" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/><rect x="14" y="3" width="7" height="7" transform="rotate(10 17 6)"/>',
    "account": '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/>',
}
TREE = [  # (depth, name, folder?, open?, git colour)
    (0, "TIDEPOOL", True, True, None), (1, "app", True, False, None), (1, "src", True, True, "#e2c08d"),
    (2, "forecast", True, True, "#e2c08d"), (3, "cache.ts", False, False, "#e2c08d"), (3, "fetch.ts", False, False, None),
    (3, "cache.test.ts", False, False, "#73c991"), (2, "radar", True, False, None), (2, "auth", True, False, None),
    (1, "package.json", False, False, None), (1, "README.md", False, False, None),
]


CHATS = {  # the chats of the open tabs: id: (title, what it shows)
    "demo-tidepool-0": ("Offline cache for forecasts", """
      <div class="you">Can you cache the last forecast so the app works offline?</div>
      <div class="step"><i></i><span><b>Read</b> <code>src/forecast/fetch.ts</code></span></div>
      <div class="text">The forecast is fetched fresh on every screen. I'll keep the last good answer on the device and show it, with its age, whenever the network is gone.</div>
      <div class="step"><i></i><span><b>Edit</b> <code>src/forecast/cache.ts</code> <span class="add">+42</span> <span class="del">−3</span></span></div>
      <pre><span class="k">export async function</span> <span class="f">forecastFor</span>(place: Place) {
  <span class="k">try</span> {
    <span class="k">const</span> fresh = <span class="k">await</span> <span class="f">fetchForecast</span>(place);
<span class="plus">+   await</span> <span class="f">saveLastForecast</span>(place, fresh);
    <span class="k">return</span> fresh;
  } <span class="k">catch</span> {
<span class="plus">+   return</span> <span class="f">lastForecast</span>(place) <span class="c">// shown with "Updated 2 h ago"</span>
  }
}</pre>
      <div class="step"><i></i><span><b>Agent</b> Write tests for the cache</span></div>
      <div class="step"><i></i><span><b>Agent</b> Find where forecasts are fetched</span></div>
      <div class="busy"><span></span>Working…</div>"""),
    "demo-tidepool-1": ("Fix flaky sign-in test", """
      <div class="you">Why does the sign-in test fail one run in five?</div>
      <div class="step"><i></i><span><b>Read</b> <code>src/auth/signin.test.ts</code></span></div>
      <div class="step"><i></i><span><b>Run</b> <code>npm test -- signin --repeat 20</code> <span class="del">4 failed</span></span></div>
      <div class="text">The test signs in before the mock server is listening. When the server is slow to start, the first request fails.</div>
      <div class="ask"><b>Can I make the test wait until the mock server is ready, instead of a fixed 200 ms?</b>
        <div class="choices"><span class="choice on">Yes, change it</span><span class="choice">No, leave it</span></div></div>"""),
    "demo-tidepool-2": ("Radar map zoom feels slow", """
      <div class="you">Make zooming the radar map smooth on older phones.</div>
      <div class="step"><i></i><span><b>Read</b> <code>src/radar/map.ts</code></span></div>
      <div class="step"><i></i><span><b>Edit</b> <code>src/radar/map.ts</code> <span class="add">+18</span> <span class="del">−9</span></span></div>
      <div class="step"><i></i><span><b>Run</b> <code>npm run bench:radar</code></span></div>
      <div class="text">Zooming now redraws only the tiles that changed, and skips drawing while you pinch. On the oldest test phone it went from 22 to 58 frames a second.</div>
      <div class="donechip">✓ Done</div>"""),
    "demo-tidepool-3": ("Release notes for 2.4", """
      <div class="you">Write release notes for 2.4 from the merged pull requests.</div>
      <div class="step"><i></i><span><b>Run</b> <code>gh pr list --state merged --base release/2.4</code></span></div>
      <div class="step"><i></i><span><b>Edit</b> <code>CHANGELOG.md</code> <span class="add">+31</span></span></div>
      <div class="text">Release notes for 2.4 are in the changelog: offline forecasts, a faster radar map, and eleven smaller fixes, each with a link to its pull request.</div>"""),
}

LIVE_CSS = """
  .ask { border: 1px solid #3c3c3c; border-radius: 10px; padding: 12px 14px; background: #252526; }
  .ask b { font-weight: 600; color: #e0e0e0; }
  .choices { display: flex; gap: 8px; margin-top: 10px; }
  .choice { border: 1px solid #454545; border-radius: 6px; padding: 4px 10px; color: #cccccc; }
  .choice.on { background: #0078d4; border-color: #0078d4; color: #fff; }
  .donechip { align-self: flex-start; background: #2d4a2d; color: #89d185; border-radius: 99px; padding: 2px 10px; font-size: 12px; }
  .status .warn.calm { background: transparent; }
  .cursor { position: fixed; left: 0; top: 0; z-index: 10; pointer-events: none; transform: translate(-100px, -100px); }
  .cursor svg { display: block; margin: -3px 0 0 -5px; filter: drop-shadow(0 1px 2px rgba(0,0,0,.5)); }
  .ripple { position: fixed; width: 30px; height: 30px; margin: -15px 0 0 -15px; border-radius: 50%; border: 2px solid rgba(255,255,255,.85);
            pointer-events: none; z-index: 9; animation: ripple .5s ease-out forwards; }
  @keyframes ripple { from { transform: scale(.3); opacity: 1; } to { transform: scale(1.5); opacity: 0; } }
  .window2 { position: fixed; left: 50%; top: 50%; width: 64vw; height: 68vh; display: flex; flex-direction: column; background: #1f1f1f;
             border: 1px solid #3a3a3a; border-radius: 12px; overflow: hidden; box-shadow: 0 30px 90px rgba(0,0,0,.75);
             transform: translate(-44%, -46%) scale(.92); opacity: 0; transition: transform .4s cubic-bezier(.2,.8,.2,1), opacity .3s; z-index: 5; }
  .window2.shown { transform: translate(-44%, -46%) scale(1); opacity: 1; }
  .window2[hidden] { display: none; }
  .window2 .title { flex: none; height: 36px; }
  .window2 iframe { flex: 1; border: 0; width: 100%; display: block; }
"""

LIVE_JS = """
const desk = document.querySelector('iframe.desk');
function openTab(id, tell) {
  if (!CHATS[id]) return;
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('on', t.dataset.id === id));
  document.getElementById('column').innerHTML = CHATS[id][1];
  document.querySelector('.window > .title b').textContent = CHATS[id][0] + ' — tidepool';
  if (tell) desk.contentWindow.postMessage({ thread: id }, '*');  // the ring on the desk moves to the chat you are in
}
document.querySelectorAll('.tab').forEach(t => t.addEventListener('mousedown', () => openTab(t.dataset.id, true)));
addEventListener('message', ({ data }) => {
  if (data.open) openTab(data.open, false);
  for (const id of data.closeTabs || []) { // the tab of an archived thread folds away
    const tab = document.querySelector(`.tab[data-id="${id}"]`);
    if (!tab) continue;
    tab.classList.add('closing');
    setTimeout(() => tab.remove(), 350);
  }
  if (data.status) {
    const { asks, done } = data.status, warn = document.getElementById('warn');
    warn.innerHTML = [asks && `<span>🔔 ${asks} need${asks === 1 ? 's' : ''} you</span>`, done && `<span>✓ ${done} done</span>`].filter(Boolean).join('');
    warn.classList.toggle('calm', !asks);
    warn.style.visibility = asks || done ? '' : 'hidden';
  }
  if (data.newWindow) {
    const w = document.getElementById('window2');
    w.querySelector('iframe').src = 'recent.html';
    w.hidden = false;
    requestAnimationFrame(() => requestAnimationFrame(() => w.classList.add('shown')));
  }
});
const cursor = document.getElementById('cursor');
window.moveCursor = (x, y) => { cursor.style.transform = `translate(${x}px, ${y}px)`; };
window.ripple = (x, y) => {
  const r = Object.assign(document.createElement('div'), { className: 'ripple' });
  r.style.left = x + 'px'; r.style.top = y + 'px';
  document.body.append(r);
  setTimeout(() => r.remove(), 600);
};
"""


def vscode_page(live=False):
    """The demo VS Code window. With live, it can be clicked through: for the GIF."""
    def icon(name, size=24, on=False):
        return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
                f'stroke-linecap="round" stroke-linejoin="round" class="{"on" if on else ""}">{ICONS[name]}</svg>')
    rows = []
    for depth, name, folder, opened, git in TREE[:1] if live else TREE:  # the GIF folds the files away, to give the desk more room
        opened = opened and not live
        mark = ("⌄" if opened else "›") if folder else ""
        colour = f' style="color:{git}"' if git else ""
        dot = '<i class="dot"></i>' if git and folder else ('<i class="letter">M</i>' if git == "#e2c08d" else '<i class="letter">U</i>' if git else "")
        rows.append(f'<div class="row{" bold" if depth == 0 else ""}" style="padding-left:{8 + depth * 12}px"><span class="twist">{mark}</span>'
                    f'<span{colour}>{name}</span>{dot}</div>')
    tabs = "".join(f'<div class="tab{" on" if i == 0 else ""}" data-id="{key}"><span class="blob"></span><span class="name">{title}</span></div>'
                   for i, (key, (title, _)) in enumerate(CHATS.items()))
    first = CHATS["demo-tidepool-0"]
    margin = 24 if live else 96
    backdrop = "#101114" if live else "radial-gradient(120% 90% at 20% 0%, #2c3550 0%, #15171c 60%)"
    side = 440 if live else 400
    extra = ""
    if live:
        lights = '<div class="lights"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div>'
        extra = (f'<div class="window2" id="window2" hidden><div class="title">{lights}<b>New Window</b></div>'
                 f'<div class="tabs"><div class="tab on">Recent Projects</div></div><iframe></iframe></div>'
                 '<div class="cursor" id="cursor"><svg width="22" height="22" viewBox="0 0 24 24"><path d="M5 3l14 8-6.5 1.6L9.8 19z" '
                 'fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg></div>'
                 f'<script>const CHATS = {json.dumps(CHATS)};{LIVE_JS}</script>')
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; height: 100vh; display: grid; place-items: center; font: 13px/1.45 -apple-system, BlinkMacSystemFont, sans-serif; color: #cccccc;
         background: {backdrop}; overflow: hidden; }}
  .window {{ width: calc(100vw - {margin}px); height: calc(100vh - {margin}px); background: #181818; border: 1px solid #333; border-radius: 12px; overflow: hidden;
            display: grid; grid-template: 36px 1fr 24px / 48px {side}px 1fr; box-shadow: 0 30px 80px rgba(0,0,0,.55); }}
  .title {{ grid-column: 1 / 4; display: flex; align-items: center; border-bottom: 1px solid #2b2b2b; position: relative; color: #9d9d9d; font-size: 12.5px; }}
  .lights {{ display: flex; gap: 8px; padding-left: 14px; }} .lights i {{ width: 12px; height: 12px; border-radius: 50%; }}
  .title b {{ position: absolute; left: 0; right: 0; text-align: center; font-weight: 400; }}
  .activity {{ border-right: 1px solid #2b2b2b; display: flex; flex-direction: column; align-items: center; gap: 22px; padding-top: 12px; color: #868686; }}
  .activity .on {{ color: #e7e7e7; }} .activity .spacer {{ flex: 1; }}
  .side {{ border-right: 1px solid #2b2b2b; display: flex; flex-direction: column; min-height: 0; }}
  .head {{ padding: 10px 20px 6px; font-size: 11px; letter-spacing: .04em; color: #bbbbbb; }}
  .section {{ height: 24px; display: flex; align-items: center; padding-left: 6px; font-size: 11px; font-weight: 700; letter-spacing: .03em; border-top: 1px solid #2b2b2b; }}
  .section .twist {{ width: 16px; text-align: center; font-weight: 400; }}
  .row {{ height: 22px; display: flex; align-items: center; font-size: 13px; padding-right: 14px; }}
  .row.bold {{ font-weight: 700; font-size: 11px; letter-spacing: .03em; }}
  .twist {{ width: 16px; color: #c5c5c5; text-align: center; }}
  .dot {{ margin-left: auto; width: 6px; height: 6px; border-radius: 50%; background: #e2c08d; }}
  .letter {{ margin-left: auto; font-style: normal; font-size: 12px; color: inherit; opacity: .9; }}
  .desk {{ flex: 1; border: 0; width: 100%; min-height: 0; display: block; }}
  .editor {{ display: flex; flex-direction: column; background: #1f1f1f; min-width: 0; }}
  .tabs {{ display: flex; height: 36px; flex: none; background: #181818; border-bottom: 1px solid #2b2b2b; }}
  .tab {{ padding: 0 16px; display: flex; align-items: center; gap: 8px; color: #9d9d9d; border-right: 1px solid #2b2b2b; white-space: nowrap;
          flex: 0 1 auto; min-width: 0; max-width: 320px; overflow: hidden; transition: max-width .3s ease, padding .3s ease, opacity .2s ease; }}
  .tab .name {{ overflow: hidden; text-overflow: ellipsis; }}
  .tab.closing {{ max-width: 0; padding: 0; opacity: 0; border-right-width: 0; }}
  .tab.on {{ background: #1f1f1f; color: #ffffff; border-top: 1px solid #0078d4; margin-bottom: -1px; }}
  .tab .blob {{ flex: none; width: 10px; height: 10px; border-radius: 45% 55% 50% 50%; background: #3794ff; opacity: .85; }}
  .chat {{ flex: 1; overflow: hidden; display: flex; flex-direction: column; align-items: center; padding: 22px 40px 0; }}
  .column {{ width: 100%; max-width: 760px; display: flex; flex-direction: column; gap: 14px; flex: 1; }}
  .you {{ background: #2a2a2a; border: 1px solid #343434; border-radius: 10px; padding: 10px 14px; }}
  .step {{ display: flex; gap: 10px; align-items: baseline; color: #bdbdbd; }}
  .step i {{ width: 7px; height: 7px; border-radius: 50%; background: #89d185; flex: none; transform: translateY(-1px); }}
  .step b {{ color: #e0e0e0; font-weight: 600; }} .step code {{ color: #4daafc; font: 12.5px Menlo, monospace; }}
  .add {{ color: #89d185; }} .del {{ color: #f48771; }}
  pre {{ margin: 0 0 0 17px; background: #181818; border: 1px solid #2f2f2f; border-radius: 8px; padding: 10px 14px; font: 12px/1.6 Menlo, monospace; color: #d4d4d4; }}
  pre .k {{ color: #569cd6; }} pre .s {{ color: #ce9178; }} pre .f {{ color: #dcdcaa; }} pre .c {{ color: #6a9955; }} pre .plus {{ color: #89d185; }}
  .text {{ color: #d0d0d0; }}
  .busy {{ color: #9d9d9d; display: flex; gap: 8px; align-items: center; }}
  .busy span {{ width: 6px; height: 6px; border-radius: 50%; background: #3794ff; }}
  .input {{ width: 100%; max-width: 760px; margin: 14px 0 20px; border: 1px solid #3c3c3c; border-radius: 10px; background: #252526; padding: 12px 14px; color: #7f7f7f; }}
  .status {{ grid-column: 1 / 4; display: flex; align-items: center; gap: 16px; padding: 0 10px; font-size: 12px; color: #cccccc; border-top: 1px solid #2b2b2b; }}
  .status .warn {{ background: #7a5a00; color: #fff; padding: 0 8px; height: 100%; display: flex; align-items: center; gap: 12px; }}
  .status .right {{ margin-left: auto; color: #9d9d9d; }}
{LIVE_CSS if live else ""}</style></head><body><div class="window">
  <div class="title"><div class="lights"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div><b>{first[0]} — tidepool</b></div>
  <div class="activity">{icon("files", on=True)}{icon("search")}{icon("git")}{icon("run")}{icon("extensions")}<div class="spacer"></div>{icon("account")}{icon("gear")}<div></div></div>
  <div class="side">
    <div class="head">EXPLORER</div>
    {"".join(rows)}
    <div style="height:8px"></div>
    <div class="section"><span class="twist">›</span>OUTLINE</div>
    <div class="section"><span class="twist">›</span>TIMELINE</div>
    <div class="section"><span class="twist">⌄</span>DESK</div>
    <iframe class="desk" src="desk.html"></iframe>
  </div>
  <div class="editor">
    <div class="tabs">{tabs}</div>
    <div class="chat"><div class="column" id="column">{first[1]}</div>
    <div class="input">Reply…</div></div>
  </div>
  <div class="status"><span>⑂ main</span><span>⊘ 0 ⚠ 0</span><span class="warn" id="warn"><span>🔔 2 need you</span><span>✓ 2 done</span></span><span class="right">TypeScript</span></div>
</div>{extra}</body></html>"""


def window_desk_data():
    data = desk_data()
    data["thread"] = "demo-tidepool-0"  # the chat open in this window gets the ring
    for t in data["threads"]:  # in a desk this small, subagents take the place of a thread's title: desk.png shows them
        t["agents"] = []
    return data


def record_gif(result="demo.gif"):
    """Clicks through the live demo window in headless Chrome (see record_gif.mjs) and makes images/demo.gif (or demo.mp4) of it."""
    with tempfile.TemporaryDirectory() as folder:
        files = {"page.html": vscode_page(live=True),
                 "desk.html": page(window_desk_data(), THEME["sideBar-background"], False, live=True),
                 "recent.html": page(recent_data(), THEME["editor-background"], True)}
        for name, text in files.items():
            with open(os.path.join(folder, name), "w") as f:
                f.write(text)
        subprocess.run(["node", os.path.join(HERE, "record_gif.mjs"), folder, os.path.join(OUT, result)], check=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    if sys.argv[1:] in (["gif"], ["mp4"]):
        record_gif("demo." + sys.argv[1])
        sys.exit()
    shoot(vscode_page(), "vscode.png", 1600, 1000, {"desk.html": page(window_desk_data(), THEME["sideBar-background"], False)})
    shoot(page(desk_data(), THEME["sideBar-background"], False), "desk.png")
    shoot(page(desk_data(), THEME["sideBar-background"], False,
               "show('archive'); unfolded.add('tidepool'); renderArchive(); document.activeElement.blur();"), "archive.png", 520, HEIGHT)
    shoot(page(recent_data(), THEME["editor-background"], True), "recent.png")
