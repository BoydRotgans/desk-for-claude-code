// Desk for Claude Code: shows desk.html in VS Code and takes you to a thread when you click it.
// The threads come from desk.py, a small server that only this computer can reach.
const vscode = require('vscode');
const { execFile, spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { watchStatus } = require('./status');
const { watchTabs } = require('./tabs');
const { watchWindows } = require('./windows');

const HOME = path.join(os.homedir(), '.claude-desk');
const NEXT = path.join(HOME, 'open-next.json'); // a thread that another window should open
const RECENT = path.join(HOME, 'recent.json'); // the recent projects as they were last time
const ALLOWED = { '/api/threads': 'GET', '/api/archive': 'POST', '/api/homes': 'POST', '/api/colour': 'POST' };
const MINE = require('./package.json').version;
const pages = new Set(); // the desks that are showing in this window
let windows = null, tabs = null, starting = null, replacing = null, checked = 0;

const port = () => vscode.workspace.getConfiguration('claudeDesk').get('port', 8124);
// The Look panel's numbers, kept to what the page can use.
const LOOK_RANGE = { organic: [0, 2], sparkStart: [0, 3], sparkEnd: [0, 3] };
const cleanLook = look => Object.fromEntries(Object.entries(LOOK_RANGE).filter(([key]) => Number.isFinite(Number(look?.[key])))
  .map(([key, [low, high]]) => [key, Math.min(high, Math.max(low, Number(look[key])))]));
const look = () => cleanLook(vscode.workspace.getConfiguration('claudeDesk').get('look', {}));
const wait = ms => new Promise(done => setTimeout(done, ms));

// ---- The desk server -------------------------------------------------------

function request(route, body) {
  return new Promise((resolve, reject) => {
    const call = http.request({ host: '127.0.0.1', port: port(), path: route, method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' }, timeout: 20000 }, answer => {
      let text = '';
      answer.setEncoding('utf8');
      answer.on('data', part => { text += part; });
      answer.on('end', () => resolve({ status: answer.statusCode, text }));
    });
    call.on('timeout', () => call.destroy(new Error('The desk server took too long.')));
    call.on('error', reject);
    call.end(body);
  });
}

// Where Python 3 may be, on each system: [program, arguments before the script].
const PYTHONS = {
  darwin: [['python3'], ['/usr/bin/python3'], ['/opt/homebrew/bin/python3'], ['/usr/local/bin/python3']],
  linux: [['python3'], ['/usr/bin/python3'], ['/usr/local/bin/python3']],
  win32: [['pyw', ['-3']], ['pythonw'], ['py', ['-3']], ['python']], // pythonw runs without a console window
}[process.platform] || [['python3']];

async function startServer(folder) {
  for (const [python, first = []] of PYTHONS) {
    const child = spawn(python, [...first, '-B', path.join(folder, 'desk.py'), '--port', String(port()), '--stop-when-alone'],
      { stdio: 'ignore', detached: true, windowsHide: true });
    child.unref(); // it stays when this window closes, because the other windows use it too
    let ended = false;
    child.on('error', () => { ended = true; });
    child.on('exit', () => { ended = true; });
    for (let i = 0; i < 50 && !ended; i++) {
      await wait(100);
      try { await request('/desk.html'); return; } catch { /* not up yet */ }
    }
    child.kill();
    try { await request('/desk.html'); return; } catch { /* another window may have been first; otherwise try the next one */ }
  }
  throw new Error(process.platform === 'win32'
    ? 'Desk for Claude Code needs Python 3, and could not start it. Install it from python.org or the Microsoft Store, then reload the window.'
    : 'Desk for Claude Code needs Python 3, and could not start it.');
}

const run = (program, args) => new Promise(done => execFile(program, args, (problem, out) => done(problem ? '' : out.trim())));
const isOlder = (a, b) => { // '0.5.2' is older than '0.5.10'
  const [x, y] = [a, b].map(v => String(v).split('.').map(Number));
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0);
  return false;
};

// A window that was not reloaded after an update can have started the server of the old version. Put ours in its place.
async function replaceOldServer(folder) {
  for (let attempt = 0; attempt < 5; attempt++) {
    let version = '0', pid = 0;
    try {
      const { status, text } = await request('/api/version');
      if (status === 200) ({ version, pid = 0 } = JSON.parse(text));
    } catch { return; } // nothing is running, so ask() starts ours
    if (!isOlder(version, MINE)) return;
    if (!pid && process.platform === 'darwin') { // servers before 0.16 do not say who they are
      pid = Number((await run('/usr/sbin/lsof', ['-nP', '-t', `-iTCP:${port()}`, '-sTCP:LISTEN'])).split('\n')[0]);
      if (pid && !/desk\.py/.test(await run('/bin/ps', ['-o', 'command=', '-p', String(pid)]))) pid = 0; // something else uses this port
    }
    if (!pid) return;
    try { process.kill(pid); } catch { /* it has just stopped */ }
    for (let i = 0; i < 20; i++) { try { process.kill(pid, 0); await wait(25); } catch { break; } }
    await startServer(folder).catch(() => {});
  }
}

// Several windows share one server. Whoever finds it missing starts it again.
async function ask(folder, route, body) {
  if (Date.now() - checked > 10000) {
    checked = Date.now();
    replacing = replaceOldServer(folder).finally(() => { replacing = null; });
  }
  if (replacing) await replacing;
  try { return await request(route, body); } catch (problem) {
    if (problem.code !== 'ECONNREFUSED') throw problem;
    starting ||= startServer(folder).finally(() => { starting = null; });
    await starting;
    return request(route, body);
  }
}

// ---- Going to a thread -----------------------------------------------------

// Folders can be reached through a shortcut, so compare where they really are.
// On Windows the system's own answer also settles c:\ against C:\ and other differences in case.
const realpath = process.platform === 'win32' ? fs.realpathSync.native : fs.realpathSync;
const real = folder => { try { return realpath(folder); } catch { return folder; } };
const same = process.platform === 'win32' ? place => place.toLowerCase() : place => place; // folder names ignore case on Windows
const isOpenHere = folder => (vscode.workspace.workspaceFolders || []).some(f => f.uri.scheme === 'file' && real(f.uri.fsPath) === real(folder));

// Opens the thread as a tab in the main editor, or jumps to its tab if it is already open.
// These commands belong to the Claude extension and may change, so its public link is the last resort.
const showThread = session => tabs ? tabs.open(session, () => openClaude(session)) : openClaude(session);
async function openClaude(session) {
  for (const command of ['claude-vscode.primaryEditor.open', 'claude-vscode.editor.open']) {
    try { return await vscode.commands.executeCommand(command, session); } catch { /* try the next one */ }
  }
  await vscode.env.openExternal(vscode.Uri.parse(`${vscode.env.uriScheme}://anthropic.claude-code/open${session ? `?session=${session}` : ''}`));
}

// A chat that has not started yet has an id with the process number of its window in it.
const windowOf = id => Number(/^new:(\d+):\d+$/.exec(id)?.[1]);
async function cancelChat(id) {
  if (!windowOf(id)) throw new Error('That chat no longer exists.');
  if (windowOf(id) === process.pid) await tabs.close(id);
  else windows.tell(windowOf(id), { close: id });
}

async function goTo(folder, { id, project, fresh }) {
  const { threads } = JSON.parse((await ask(folder, '/api/threads')).text);
  const thread = fresh ? threads.find(t => t.project === fresh && !t.archived) || threads.find(t => t.project === fresh) : threads.find(t => t.id === id);
  if (thread && windowOf(id)) {
    if (windowOf(id) === process.pid) return tabs.show(id);
    windows.tell(windowOf(id), { show: id });
    project = true; // only bring its window to the front
  }
  if (!thread) throw new Error('That thread no longer exists.');
  if (thread.app && !project) { // it runs in the Claude app, so it opens there
    if (!/^local_[A-Za-z0-9-]{1,64}$/.test(thread.app)) throw new Error('The Claude app could not open that.');
    return vscode.env.openExternal(vscode.Uri.parse(`claude://code/continue?session=${thread.app}&source=url_external`));
  }
  const session = thread.placeholder || fresh ? undefined : id; // an open project without threads: start a new chat
  if (isOpenHere(thread.cwd)) return project ? undefined : showThread(session);
  if (!fs.existsSync(thread.cwd)) throw new Error(`The folder of that thread no longer exists: ${thread.cwd}`);
  if (!project) { // leave a note for the other window, so it goes to the thread
    fs.mkdirSync(HOME, { recursive: true });
    fs.writeFileSync(NEXT, JSON.stringify({ folder: thread.cwd, session: session || null, at: Date.now() }));
  }
  // VS Code reuses the window if the folder is already open.
  await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(thread.cwd), { forceNewWindow: true });
}

async function checkNote() {
  let note;
  try { note = JSON.parse(fs.readFileSync(NEXT, 'utf8')); } catch { return; }
  if (!isOpenHere(note.folder)) return;
  try { fs.unlinkSync(NEXT); } catch { return; } // already taken
  if (Date.now() - note.at < 60000 && (note.session === null || /^[0-9a-f-]{36}$/.test(note.session))) await showThread(note.session || undefined);
}

// The settings file of a project, with its name and colour, as a tab in this window.
async function showSettings(folder, project) {
  const { status, text } = await ask(folder, '/api/settings', JSON.stringify({ project, show: false }));
  const answer = JSON.parse(text);
  if (status !== 200) throw new Error(answer.error);
  await vscode.window.showTextDocument(vscode.Uri.file(answer.path), { preview: false });
}

async function showSettingsHere(folder) {
  try {
    const thread = JSON.parse((await ask(folder, '/api/threads')).text).threads.find(t => isOpenHere(t.cwd));
    if (!thread) throw new Error('This folder has no Claude Code threads yet.');
    await showSettings(folder, thread.project);
  } catch (problem) { vscode.window.showErrorMessage(`Desk for Claude Code: ${problem.message}`); }
}

// ---- Recent projects ---------------------------------------------------------

// The folders VS Code opened last, followed by other projects you used Claude in. In the form desk.html expects.
const isScratchpad = place => /^\/(private\/)?tmp\/claude-\d+\/(.*\/)?scratchpad(\/|$)/.test(place); // a temporary folder of Claude, not a project
async function findRecent(folder) {
  const threads = JSON.parse((await ask(folder, '/api/threads')).text).threads.filter(t => !t.placeholder); // newest first
  let opened = [];
  try { opened = (await vscode.commands.executeCommand('_workbench.getRecentlyOpened')).workspaces; } catch { /* only the Claude projects, then */ }
  const paths = opened.map(w => w.folderUri || w.workspace?.configPath).filter(uri => uri?.scheme === 'file').map(uri => uri.fsPath);
  const claude = threads.filter(t => t.project !== 'Claude app' && !/^\/(private\/)?(tmp|var)\//.test(t.cwd)).map(t => t.cwd);
  const seen = new Set(), all = [...paths, ...claude].map(p => p.replace(/([^:])[\\/]$/, '$1'))
    .filter(p => !seen.has(same(p)) && seen.add(same(p)) && !isScratchpad(p) && fs.existsSync(p));
  // Projects without Claude threads have no colour of their own yet: give them the ones that are used least.
  const used = Array(8).fill(0), colours = new Map();
  for (const place of all) {
    const own = threads.find(t => same(t.cwd) === same(place));
    if (own) { colours.set(place, own.colour); if (own.colour in used) used[own.colour]++; }
  }
  for (const place of all) {
    if (colours.has(place)) continue;
    const colour = used.indexOf(Math.min(...used));
    used[colour]++;
    colours.set(place, colour);
  }
  return {
    projects: {},
    threads: all.map((place, rank) => {
      const own = threads.filter(t => t.cwd === place), name = own[0]?.name || path.basename(place).replace(/\.code-workspace$/, '');
      return { id: place, project: place, name, title: name, cwd: place, rank, updated: own[0]?.updated || 0, colour: colours.get(place),
               note: own.length ? `${own.length} thread${own.length === 1 ? '' : 's'}` : '', status: 'closed', archived: false, home: null,
               agents: [], tokens: false, size: 0, prompt: '', reply: '', settings: false };
    }),
  };
}

async function recentProjects(folder) {
  const found = await findRecent(folder);
  try { // kept for the next empty window, which shows it before anything else has started
    fs.mkdirSync(HOME, { recursive: true });
    fs.writeFileSync(RECENT + process.pid, JSON.stringify(found));
    fs.renameSync(RECENT + process.pid, RECENT);
  } catch { /* then the next one takes a moment longer */ }
  return found;
}
function recentBefore() {
  try {
    const found = JSON.parse(fs.readFileSync(RECENT, 'utf8'));
    found.threads = found.threads.filter(t => !isScratchpad(t.cwd) && fs.existsSync(t.cwd));
    return found.threads.length ? JSON.stringify(found).replace(/</g, '\\u003c') : 'undefined';
  } catch { return 'undefined'; }
}

async function answerPicker(folder, route, body) {
  if (route === '/api/threads') return JSON.stringify(await recentProjects(folder));
  if (route === '/api/pick-folder') await vscode.commands.executeCommand('vscode.openFolder', undefined, { forceReuseWindow: true });
  else if (route === '/api/open') {
    const place = JSON.parse(body).id;
    if (!fs.existsSync(place)) throw new Error('That folder no longer exists.');
    await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(place), { forceReuseWindow: true });
  } else throw new Error('Not found.');
  return '{"ok": true}';
}

// A window without a project, where nothing else is open yet.
const isEmptyWindow = () => !vscode.workspace.workspaceFolders?.length && !vscode.workspace.workspaceFile && vscode.window.tabGroups.all.every(g => !g.tabs.length);

// ---- The page --------------------------------------------------------------

// The page talks to the server with fetch. Inside VS Code those calls go through the plugin instead.
const BRIDGE = `
const vscodeApi = acquireVsCodeApi(), waiting = new Map();
let calls = 0;
addEventListener('message', ({ data }) => {
  if (data.refresh) { refresh(); setTimeout(refresh, 250); return; } // a settings file was saved
  if (data.look) { setLook(data.look); return; } // the Look panel was used in some window
  if (data.tune) { showTune(true); return; }
  const done = waiting.get(data.call);
  if (!done) return;
  waiting.delete(data.call);
  done({ ok: data.status === 200, status: data.status, json: async () => JSON.parse(data.text) });
});
window.fetch = (route, options = {}) => new Promise(done => {
  waiting.set(++calls, done);
  vscodeApi.postMessage({ call: calls, route, body: options.body });
});`;

function fillPage(webview, folder, picker = false) {
  const nonce = crypto.randomBytes(16).toString('hex');
  webview.options = { enableScripts: true, localResourceRoots: [] };
  webview.onDidReceiveMessage(async ({ call, route, body }) => {
    let answer;
    try {
      if (route === '/api/look') {
        await vscode.workspace.getConfiguration('claudeDesk').update('look', cleanLook(JSON.parse(body)), vscode.ConfigurationTarget.Global);
        answer = { status: 200, text: '{"ok": true}' };
      } else if (picker) answer = { status: 200, text: await answerPicker(folder, route, body) };
      else if (route === '/api/open') {
        await goTo(folder, JSON.parse(body));
        answer = { status: 200, text: '{"ok": true}' };
      } else if (route === '/api/window') {
        await vscode.commands.executeCommand('workbench.action.newWindow');
        answer = { status: 200, text: '{"ok": true}' };
      } else if (route === '/api/new') {
        const chat = await goTo(folder, { fresh: JSON.parse(body).project }); // known at once when it is in this window
        answer = { status: 200, text: JSON.stringify({ ok: true, chat: chat || null }) };
      } else if (route === '/api/cancel') {
        await cancelChat(JSON.parse(body).id);
        answer = { status: 200, text: '{"ok": true}' };
      } else if (route === '/api/settings') {
        await showSettings(folder, JSON.parse(body).project);
        answer = { status: 200, text: '{"ok": true}' };
      } else if (ALLOWED[route] === (body === undefined ? 'GET' : 'POST')) answer = await ask(folder, route, body);
      else answer = { status: 404, text: '{"error": "Not found."}' };
    } catch (problem) { answer = { status: 500, text: JSON.stringify({ error: problem.message }) }; }
    webview.postMessage({ call, ...answer });
  });
  pages.add(webview);
  const policy = `default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}'`;
  webview.html = fs.readFileSync(path.join(folder, 'desk.html'), 'utf8')
    .replace('<head>', () => `<head>\n<meta http-equiv="Content-Security-Policy" content="${policy}">`)
    .replace('</style>', () => '  :root { --desk-background: transparent; }\n  body { padding: 0 !important; }\n</style>')
    .replace('<script>', () => `<script nonce="${nonce}">window.DESK_LOOK = ${JSON.stringify(look()).replace(/</g, '\\u003c')};${picker ? `window.DESK_MODE = 'picker'; window.DESK_FIRST = ${recentBefore()};` : ''}${BRIDGE}\n</script>\n<script nonce="${nonce}">`);
}

function activate(context) {
  const folder = context.extensionPath;
  let tab = null, recent = null, watch = null, status = null;
  const showRecent = () => {
    if (recent) return recent.reveal();
    recent = vscode.window.createWebviewPanel('claudeDesk.recent', 'Recent Projects', vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
    recent.iconPath = vscode.Uri.file(path.join(folder, 'icon.svg'));
    const page = recent.webview;
    recent.onDidDispose(() => { recent = null; pages.delete(page); });
    fillPage(page, folder, true);
  };
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider('claudeDesk.view', { resolveWebviewView: view => { fillPage(view.webview, folder); view.onDidDispose(() => pages.delete(view.webview)); } },
      { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.commands.registerCommand('claudeDesk.next', async () => {
      try { await status?.next(); } catch (problem) { vscode.window.showErrorMessage(`Desk for Claude Code: ${problem.message}`); }
    }),
    vscode.commands.registerCommand('claudeDesk.show', () => vscode.commands.executeCommand('claudeDesk.view.focus')),
    vscode.commands.registerCommand('claudeDesk.projectSettings', () => showSettingsHere(folder)),
    vscode.commands.registerCommand('claudeDesk.tuneLook', async () => {
      if (!pages.size) await vscode.commands.executeCommand('claudeDesk.view.focus');
      setTimeout(() => pages.forEach(page => page.postMessage({ tune: true })), pages.size ? 0 : 600);
    }),
    vscode.workspace.onDidChangeConfiguration(change => {
      if (change.affectsConfiguration('claudeDesk.look')) pages.forEach(page => page.postMessage({ look: look() }));
    }),
    vscode.commands.registerCommand('claudeDesk.recent', showRecent),
    vscode.commands.registerCommand('claudeDesk.openTab', () => {
      if (tab) return tab.reveal();
      tab = vscode.window.createWebviewPanel('claudeDesk.tab', 'Desk', vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
      tab.iconPath = vscode.Uri.file(path.join(folder, 'icon.svg'));
      const page = tab.webview;
      tab.onDidDispose(() => { tab = null; pages.delete(page); });
      fillPage(tab.webview, folder);
    }),
    vscode.workspace.onDidSaveTextDocument(file => { // show a new name or colour at once
      if (path.basename(file.fileName) === '.claude-desk.json') pages.forEach(page => page.postMessage({ refresh: true }));
    }),
    vscode.window.onDidChangeWindowState(async state => {
      if (!state.focused) return watch?.wentAway();
      checkNote();
      await watch?.cameToFront(); // the ring moves to the thread you are in here
      pages.forEach(page => page.postMessage({ refresh: true }));
    }),
  );
  checkNote();
  if (isEmptyWindow() && vscode.workspace.getConfiguration('claudeDesk').get('recentInEmptyWindow', true)) {
    showRecent();
    // This runs so early that a file VS Code was opened with may not be there yet. Then make room for it.
    const others = vscode.window.tabGroups.onDidChangeTabs(({ opened }) => { if (opened.some(t => !/claudeDesk\.recent$/.test(t.input?.viewType || ''))) recent?.dispose(); });
    setTimeout(() => others.dispose(), 3000);
  } else setTimeout(() => recentProjects(folder).catch(() => {}), 5000); // ready for the next empty window
  const shared = {
    home: HOME, real, ask: (route, body) => ask(folder, route, body),
    folders: () => (vscode.workspace.workspaceFolders || []).filter(f => f.uri.scheme === 'file').map(f => f.uri.fsPath),
    onChange: () => pages.forEach(page => page.postMessage({ refresh: true })),
  };
  let latest = {};
  context.subscriptions.push(tabs = watchTabs({
    ...shared, vscode, sessions: path.join(os.homedir(), '.claude', 'sessions'),
    enabled: () => vscode.workspace.getConfiguration('claudeDesk').get('archiveOnTabClose', true),
    closeOnArchive: () => vscode.workspace.getConfiguration('claudeDesk').get('closeTabOnArchive', true),
    openThread: id => showThread(id),
    onFront: async report => { // the ring on the desk follows you
      latest = report;
      await watch?.report(report);
      pages.forEach(page => page.postMessage({ refresh: true }));
    },
  }));
  windows = watch = watchWindows({
    onTell: async message => {
      for (const what of ['show', 'close', 'closeThreads', 'openThreads']) {
        if (!message[what]) continue;
        try { await tabs[what](message[what]); } catch (problem) { console.error('Claude Desk:', problem.message); }
      }
    },
    ...shared, isFocused: () => !!vscode.window.state?.focused, enabled: () => vscode.workspace.getConfiguration('claudeDesk').get('archiveOnClose', true),
  });
  watch.report(latest);
  status = watchStatus({
    vscode, ask: route => ask(folder, route), goTo: id => goTo(folder, { id }),
    enabled: () => vscode.workspace.getConfiguration('claudeDesk').get('statusBar', true),
  });
  context.subscriptions.push(status, watch, vscode.workspace.onDidChangeWorkspaceFolders(watch.foldersChanged));
}

function deactivate() { windows?.leave(); }

module.exports = { activate, deactivate };
