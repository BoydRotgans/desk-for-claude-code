// Archives a thread when you close its Claude tab, and puts it back when you open that tab again.
//
// A tab only tells its title, shortened to 24 characters. When that fits more than one thread, the process
// that ended tells which one it was: every thread in a window runs as a child process of that window.
// It also tells which thread you are looking at, for the ring on the desk.
const { execFile } = require('child_process');
const fs = require('fs');
const path = require('path');

const PS = fs.existsSync('/bin/ps') ? '/bin/ps' : 'ps'; // the process list, on macOS and Linux

// Every process as [pid, parent pid].
const processes = () => new Promise(done => {
  const pairs = (problem, out) => done((out || '').split('\n').map(line => line.trim().split(/\s+/).map(Number)).filter(([pid, parent]) => pid && parent >= 0));
  if (process.platform === 'win32') {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
      'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId) $($_.ParentProcessId)" }'], { windowsHide: true, timeout: 15000 }, pairs);
  } else execFile(PS, ['-A', '-o', 'pid=,ppid='], pairs);
});

// The processes this window started. On Windows a thread may run under a small launcher, so its children count too.
async function startedHere() {
  const all = await processes(), mine = new Set(all.filter(([, parent]) => parent === process.pid).map(([pid]) => pid));
  if (process.platform === 'win32') for (const [pid, parent] of all) if (mine.has(parent)) mine.add(pid);
  return mine;
}

const isClaude = tab => /claudeVSCodePanel$/.test(tab.input?.viewType || '');
const tidy = text => String(text).split(/\s+/).join(' ').trim();
function fits(label, title) {
  const a = tidy(label), b = tidy(title);
  return a === b || a.length > 10 && /(…|\.\.\.)$/.test(a) && b.startsWith(a.replace(/(…|\.\.\.)$/, '').trimEnd());
}

function watchTabs({ vscode, home, sessions, folders, real, ask, enabled, onFront = () => {}, onChange = () => {}, openThread = () => {}, closeOnArchive = () => true, pause = 400, start = 3000 }) {
  const listFile = path.join(home, 'closed-tabs.json'); // the threads that were archived by closing their tab
  const read = file => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; } };
  const remember = change => {
    const ids = change(new Set(read(listFile) || []));
    fs.mkdirSync(home, { recursive: true });
    fs.writeFileSync(listFile, JSON.stringify([...ids]));
  };
  const wait = ms => new Promise(done => setTimeout(done, ms));
  const openLabels = () => vscode.window.tabGroups.all.flatMap(g => g.tabs).filter(isClaude).map(t => t.label); // exact: the extension adds spaces to tell equal titles apart
  const here = () => new Set(folders().map(real));
  const threads = async () => {
    const places = here();
    return JSON.parse((await ask('/api/threads')).text).threads.filter(t => !t.placeholder && places.has(real(t.cwd)));
  };
  const setArchived = (ids, archived) => ask('/api/archive', JSON.stringify({ ids, archived }));

  // The threads running in this window: process number -> thread id.
  async function running() {
    const children = await startedHere();
    const found = new Map();
    try {
      for (const name of fs.readdirSync(sessions)) {
        const session = name.endsWith('.json') && read(path.join(sessions, name));
        if (session && children.has(session.pid)) found.set(session.pid, session.sessionId);
      }
    } catch { /* no sessions folder */ }
    return found;
  }

  async function closed(gone) { // [{ label, id }], the id when it is known which thread was in the tab
    const before = await running();
    await wait(pause); // a tab that is dragged to another group closes and opens again
    const open = openLabels();
    for (const { label, id } of gone) {
      if (open.includes(label) || untitled(label) && !id) continue; // an empty chat has no thread
      let found = (await threads()).filter(t => !t.archived && (id ? t.id === id : fits(label, t.title)));
      if (found.length > 1) {
        for (let i = 0; i < 10; i++) { // which of these has stopped since the tab closed?
          const now = new Set((await running()).values()), ended = new Set([...before.values()].filter(id => !now.has(id)));
          const gone = found.filter(t => ended.has(t.id));
          if (gone.length) { found = gone; break; }
          await wait(500);
        }
      }
      if (found.length !== 1) continue; // not sure which one, so leave the desk alone
      const thread = found[0].id;
      collect();
      if (hasTab(found[0])) continue; // it is still open in another tab
      for (let i = 0; i < 20; i++) { // still running, for example in a terminal: then it stays
        const now = (await threads()).find(t => t.id === thread);
        if (!now || now.archived || hasTab(now)) break;
        if (!['busy', 'waiting'].includes(now.status)) {
          remember(ids => ids.add(thread));
          await setArchived([thread], true);
          onChange();
          break;
        }
        await wait(1000);
      }
    }
  }

  // Only brings back what closing a tab put away. What you archived yourself stays archived.
  async function opened(labels) {
    const ours = new Set(read(listFile) || []);
    if (!ours.size) return;
    const all = await threads(), back = [];
    for (const t of all.filter(t => ours.has(t.id))) {
      const mine = labels.filter(label => fits(label, t.title));
      // When the title also fits another thread, it has to be running in this window to know it is this one.
      const sure = () => mine.some(label => all.filter(other => fits(label, other.title)).length === 1);
      if (!t.archived || mine.length && (sure() || [...(await running()).values()].includes(t.id))) back.push(t);
    }
    if (!back.length) return;
    const ids = back.filter(t => t.archived).map(t => t.id);
    if (ids.length) { await setArchived(ids, false); onChange(); }
    remember(list => { back.forEach(t => list.delete(t.id)); return list; });
  }

  // Every Claude tab in this window, and which thread is in it. A tab without a title is a chat that has not started
  // yet: the desk shows it as a new chat. When its thread starts, `was` tells the desk that it is the same one.
  let seen = [], made = 0, used = null, turn = 0, told = '', expected = null;
  const untitled = label => tidy(label) === 'Claude Code';
  const hasTab = thread => seen.some(e => e.id === thread.id || !e.id && !untitled(e.label) && fits(e.label, thread.title));
  const newDraft = () => `new:${process.pid}:${++made}`;
  function names() { // what the running threads are called by Claude itself
    const found = new Map();
    try { for (const name of fs.readdirSync(sessions)) { const s = name.endsWith('.json') && read(path.join(sessions, name)); if (s?.sessionId && s.name) found.set(s.sessionId, s.name); } } catch { /* no sessions folder */ }
    return found;
  }
  function collect(known) {
    const tabs = vscode.window.tabGroups.all.flatMap(g => g.tabs).filter(isClaude), gone = seen.filter(e => !tabs.includes(e.tab));
    seen = tabs.map(tab => {
      let e = seen.find(e => e.tab === tab);
      if (!e) { // VS Code sometimes makes new objects for the same tabs
        const i = gone.findIndex(e => e.label === tab.label);
        if (i >= 0) { e = gone.splice(i, 1)[0]; e.tab = tab; }
      }
      const starts = untitled(tab.label) && (!e || !untitled(e.label)); // also when a chat is cleared
      e ||= { tab, id: null, draft: null, before: null };
      if (starts) {
        const opening = expected && !seen.some(other => other !== e && other.id === expected) ? expected : null;
        Object.assign(e, { id: opening, draft: opening ? null : newDraft(), before: null });
        expected = null;
      }
      e.label = tab.label;
      if (known && !e.before) e.before = known;
      return e;
    });
  }
  // The tab you are in. When you are in another file, it is still the Claude tab you were in last, until you close it.
  function front() {
    const { all, activeTabGroup } = vscode.window.tabGroups, of = tab => seen.find(e => e.tab === tab);
    const active = of(activeTabGroup?.activeTab), showing = all.map(g => of(g.activeTab)).filter(Boolean);
    if (active) used = active;
    else if (!showing.includes(used) && showing.length) used = showing[0];
    else if (!seen.includes(used)) used = null;
    return used;
  }
  function tell() {
    const e = front(), report = {
      thread: e ? e.id || e.draft : null,
      open: seen.filter(e => e.id).map(e => e.id),
      drafts: seen.filter(e => !e.id && e.draft && untitled(e.label)).map(e => e.draft),
      was: Object.fromEntries(seen.filter(e => e.id && e.draft).map(e => [e.id, e.draft])),
    };
    if (JSON.stringify(report) === told) return;
    told = JSON.stringify(report);
    onFront(report);
  }
  async function look() {
    const mine = ++turn;
    collect();
    if (!seen.length || front()?.id || front()?.draft) tell(); // known already, so there is no need to wait
    if (!seen.length) return;
    try {
      const list = await threads();
      if (mine !== turn) return; // you have moved on
      collect(new Set(list.map(t => t.id)));
      const called = names(), fitting = (e, t) => fits(e.label, t.title) || called.has(t.id) && fits(e.label, called.get(t.id));
      for (const e of seen) if (e.id && !untitled(e.label) && !list.some(t => t.id === e.id && fitting(e, t))) e.id = null;
      const free = t => !seen.some(e => e.id === t.id);
      let here = null; // the threads running in this window, looked up only when it matters
      for (let again = true; again;) { // every tab that is settled leaves fewer threads for the others
        again = false;
        for (const e of seen.filter(e => !e.id && !untitled(e.label))) {
          let found = list.filter(t => free(t) && fitting(e, t));
          if (found.some(t => !t.archived)) found = found.filter(t => !t.archived);
          if (found.length > 1) { here ||= new Set((await running()).values()); found = found.filter(t => here.has(t.id)); }
          if (mine !== turn) return;
          if (found.length === 1) { e.id = found[0].id; again = true; }
        }
      }
      for (const e of seen.filter(e => !e.id && untitled(e.label)).sort((a, b) => (b === used) - (a === used))) {
        const started = list.filter(t => free(t) && !t.archived && !e.before.has(t.id));
        if (!started.length) continue;
        here ||= new Set((await running()).values());
        if (mine !== turn) return;
        e.id = started.find(t => here.has(t.id))?.id || null;
      }
      const came = seen.filter(e => e.id && e.placed !== e.id); // a thread you open in a tab is on the desk
      came.forEach(e => { e.placed = e.id; });
      const back = list.filter(t => t.archived && !closing.has(t.id) && came.some(e => e.id === t.id)).map(t => t.id);
      if (back.length && closeOnArchive()) {
        await setArchived(back, false);
        remember(ids => { back.forEach(id => ids.delete(id)); return ids; });
        onChange();
      }
      const ours = new Set(read(listFile) || []); // put away because its tab was closed, but there it is
      if (list.some(t => t.archived && ours.has(t.id) && seen.some(e => e.id === t.id))) inTurn(() => opened(openLabels()));
    } catch (problem) { console.error('Claude Desk:', problem.message); }
    if (mine === turn) tell();
  }
  let line = Promise.resolve();
  const inTurn = work => { line = line.then(work).catch(problem => console.error('Claude Desk:', problem.message)); };
  look();
  const again = setInterval(() => { if (seen.some(e => !e.id)) look(); }, 700); // a new chat gets its thread when you ask something
  const groups = vscode.window.tabGroups.onDidChangeTabGroups(look);

  // From the desk: go to a new chat, or close it.
  const draftTab = id => seen.find(e => e.draft === id && !e.id)?.tab;
  async function show(id) {
    const tab = draftTab(id), group = tab && vscode.window.tabGroups.all.find(g => g.tabs.includes(tab));
    if (!group) throw new Error('That chat is not open any more.');
    const order = ['First', 'Second', 'Third', 'Fourth', 'Fifth', 'Sixth', 'Seventh', 'Eighth'][group.viewColumn - 1];
    if (order) await vscode.commands.executeCommand(`workbench.action.focus${order}EditorGroup`);
    await vscode.commands.executeCommand('workbench.action.openEditorAtIndex', group.tabs.indexOf(tab));
  }
  // Opens a thread, or a new chat without one. While that runs, a tab without a title is this thread on its way.
  async function open(id, command) {
    collect();
    expected = id && !seen.some(e => e.id === id) ? id : null;
    const before = new Set(seen.map(e => e.draft));
    try { await command(); } finally {
      for (let i = 0; i < 20; i++) { // the tab can be there a moment later
        collect();
        if (id ? !expected || seen.some(e => e.id === id) : seen.some(e => e.draft && !e.id && !before.has(e.draft))) break;
        await wait(50);
      }
      expected = null;
    }
    look();
    const e = front();
    return id || !e || e.id ? null : e.draft; // the new chat, or the empty one that was open already
  }
  async function close(id) {
    const tab = draftTab(id);
    if (tab) await vscode.window.tabGroups.close(tab);
  }

  inTurn(() => opened(openLabels()));
  const tabs = vscode.window.tabGroups.onDidChangeTabs(change => {
    const ids = new Map(change.closed.map(tab => [tab, seen.find(e => e.tab === tab)?.id]));
    look();
    const labels = list => list.filter(isClaude).map(t => t.label);
    const gone = change.closed.filter(isClaude).map(tab => ({ label: tab.label, id: ids.get(tab) })), came = labels([...change.opened, ...change.changed]);
    if (gone.length && enabled()) closed(gone).catch(problem => console.error('Claude Desk:', problem.message));
    if (came.length) inTurn(() => opened(came));
    if (change.opened.some(isClaude)) setTimeout(() => inTurn(() => opened(openLabels())), start); // its thread may need a moment to start
  });
  // Threads you archived on the desk: their tabs close. One that is still at work keeps its tab until it is done.
  const closing = new Set();
  let looking = false;
  async function closeArchived() {
    if (looking || !closing.size) return;
    looking = true;
    try {
      const list = await threads();
      for (const id of [...closing]) {
        const t = list.find(t => t.id === id), tab = seen.find(e => e.id === id)?.tab;
        if (t?.atWork && t.archived && tab) continue;
        closing.delete(id);
        if (!t?.archived || !tab) continue; // you took it back, or closed it yourself
        remember(ids => { ids.delete(id); return ids; }); // archived by you, so opening it again does not undo that
        await vscode.window.tabGroups.close(tab);
      }
    } catch (problem) { console.error('Claude Desk:', problem.message); }
    looking = false;
  }
  const waiting = setInterval(closeArchived, 1000);
  function closeThreads(ids) {
    if (!closeOnArchive()) return;
    ids.forEach(id => closing.add(id));
    return closeArchived();
  }
  async function openThreads(ids) { // the archiving was undone
    const missing = ids.filter(id => !closing.delete(id) && !seen.some(e => e.id === id));
    for (const id of missing) await openThread(id);
  }

  return { show, close, open, closeThreads, openThreads, dispose: () => { clearInterval(again); clearInterval(waiting); groups.dispose(); tabs.dispose(); } };
}

module.exports = { watchTabs, startedHere };
