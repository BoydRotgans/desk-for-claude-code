// Archives a project's threads when its window closes, and puts them back when the project is opened again.
//
// Every window leaves a file with its process number and folders. When that process is gone and no other
// window has the folder, the project was closed. After a reload or a restart of VS Code the folder is soon
// open again, and then whatever was archived for it comes straight back.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const PATIENCE = 600; // how long a window may be gone before it counts as closed
const AT_START = 3000; // the same for windows that were gone before this one: VS Code may still be opening them again
const BUSY = 10000; // how long its threads get to stop
const EVERY = 300;

function watchWindows({ home, folders, real, ask, enabled, isFocused = () => false, onChange = () => {}, onTell = () => {} }) {
  const windows = path.join(home, 'windows'), closed = path.join(home, 'closed');
  const mine = path.join(windows, `${process.pid}.json`), goneSince = new Map();
  const closedFile = folder => path.join(closed, crypto.createHash('sha1').update(folder).digest('hex') + '.json');
  const read = file => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; } };
  const isAlive = pid => { try { process.kill(pid, 0); return true; } catch (problem) { return problem.code === 'EPERM'; } };

  const since = Date.now();
  let focused = isFocused() ? since : 0, tabs = {}; // what is in the Claude tabs here, from tabs.js
  let looking = isFocused(); // whether you are in this window now, or in another one or another program
  let leaving; // when this window started to close
  function register() {
    fs.mkdirSync(windows, { recursive: true });
    fs.writeFileSync(mine + '.tmp', JSON.stringify({ pid: process.pid, folders: folders().map(real), since, focused, looking, ...tabs, leaving }));
    fs.renameSync(mine + '.tmp', mine);
  }
  const others = () => fs.readdirSync(windows).filter(name => name.endsWith('.json')).map(name => path.join(windows, name))
    .map(file => ({ file, ...read(file) })).filter(w => w.pid && Array.isArray(w.folders));
  const isThere = w => !w.leaving && isAlive(w.pid);
  const isOpen = folder => others().some(w => w.folders.includes(folder) && isThere(w));

  async function setArchived(ids, archived) {
    const { status } = await ask('/api/archive', JSON.stringify({ ids, archived }));
    if (status !== 200) throw new Error('The desk could not be changed.');
  }
  const threads = async () => JSON.parse((await ask('/api/threads')).text).threads;

  async function projectClosed(folder, until = Date.now() + BUSY) {
    // Leave threads alone that are still running somewhere else, such as in a terminal. The ones of this window stop in a moment.
    const left = (await threads()).filter(t => !t.archived && !t.placeholder && real(t.cwd) === folder), ids = left.filter(t => !['busy', 'waiting'].includes(t.status)).map(t => t.id);
    if (ids.length < left.length && Date.now() < until) setTimeout(() => { if (!isOpen(folder)) quietly(() => projectClosed(folder, until)); }, 500);
    if (!ids.length) return;
    fs.mkdirSync(closed, { recursive: true });
    const before = read(closedFile(folder))?.ids || [];
    fs.writeFileSync(closedFile(folder), JSON.stringify({ folder, ids: [...new Set([...before, ...ids])] }));
    await setArchived(ids, true);
    onChange();
    if (isOpen(folder)) await projectOpened(folder); // it came back in the meantime
  }

  async function projectOpened(folder) {
    const note = read(closedFile(folder));
    if (!note) return;
    const known = new Set((await threads()).filter(t => t.archived).map(t => t.id)), ids = note.ids.filter(id => known.has(id));
    if (ids.length) { await setArchived(ids, false); onChange(); }
    fs.rmSync(closedFile(folder), { force: true });
  }

  const messages = path.join(home, 'tell');
  function tell(pid, message) {
    fs.mkdirSync(messages, { recursive: true });
    const name = path.join(messages, `${pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`); // each its own file, so none gets lost
    fs.writeFileSync(`${name}.tmp`, JSON.stringify(message));
    fs.renameSync(`${name}.tmp`, `${name}.json`);
  }
  function listen() {
    let names = [];
    try { names = fs.readdirSync(messages).filter(name => name.startsWith(`${process.pid}-`) && name.endsWith('.json')).sort(); } catch { return; } // nothing was ever sent
    for (const name of names) {
      const file = path.join(messages, name), message = read(file);
      fs.rmSync(file, { force: true });
      if (message) onTell(message);
    }
  }

  let known; // the windows as they were at the last check
  async function check() {
    listen();
    const all = others(), now = JSON.stringify(all), atStart = known === undefined;
    if (now !== known && !atStart) onChange(); // another window opened, closed, or shows another thread
    known = now;
    for (const w of all) {
      if (w.pid === process.pid || isThere(w)) { goneSince.delete(w.file); continue; }
      if (!goneSince.has(w.file)) goneSince.set(w.file, Date.now() + (atStart ? AT_START : PATIENCE));
      if (Date.now() < goneSince.get(w.file)) continue;
      goneSince.delete(w.file);
      try { fs.unlinkSync(w.file); } catch { continue; } // another window is already handling this one
      for (const folder of w.folders) if (enabled() && !isOpen(folder)) await projectClosed(folder);
    }
  }

  let busy = false;
  const quietly = async work => { try { await work(); } catch (problem) { console.error('Claude Desk:', problem.message); } };
  quietly(async () => { register(); for (const folder of folders()) await projectOpened(real(folder)); });
  const timer = setInterval(async () => {
    if (busy) return;
    busy = true;
    await quietly(check);
    busy = false;
  }, EVERY);
  return { foldersChanged: () => quietly(async () => { register(); for (const folder of folders()) await projectOpened(real(folder)); }),
           cameToFront: () => quietly(() => { focused = Date.now(); looking = true; register(); }),
           wentAway: () => quietly(() => { looking = false; register(); }),
           report: now => quietly(() => { tabs = now; register(); }),
           tell, // leaves a message for another window
           leave: () => { leaving = Date.now(); clearInterval(timer); quietly(register); }, // the other windows see this before the process is gone
           dispose: () => clearInterval(timer) };
}

module.exports = { watchWindows };
