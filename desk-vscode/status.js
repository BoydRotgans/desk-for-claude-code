// A count in the status bar: which threads need you and which are done. Click it to go to the first one.

function watchStatus({ vscode, ask, goTo, enabled, every = 2000 }) {
  const item = vscode.window.createStatusBarItem('claudeDesk.status', vscode.StatusBarAlignment.Left, 50);
  item.name = 'Desk for Claude Code';
  item.command = 'claudeDesk.next';
  let list = [], busy = false;

  // The ones that need you first, then the ones that are done, each with the longest waiting first.
  // The chat you are looking at does not count: you know about that one.
  async function look() {
    const { threads, thread } = JSON.parse((await ask('/api/threads')).text), here = vscode.window.state.focused && thread;
    const open = threads.filter(t => !t.archived && !t.placeholder && t.id !== here).sort((a, b) => a.updated - b.updated);
    const asks = open.filter(t => t.status === 'waiting'), done = open.filter(t => t.unseen);
    list = [...asks, ...done];
    return { asks, done };
  }
  function show({ asks, done }) {
    if (!list.length || !enabled()) return item.hide();
    item.text = [asks.length && `$(bell-dot) ${asks.length} need${asks.length === 1 ? 's' : ''} you`, done.length && `$(check) ${done.length} done`].filter(Boolean).join('  ');
    item.backgroundColor = asks.length ? new vscode.ThemeColor('statusBarItem.warningBackground') : undefined;
    item.tooltip = [...asks.map(t => `Needs you: ${t.title} (${t.name})`), ...done.map(t => `Done: ${t.title} (${t.name})`), '', 'Click to go to the first one'].join('\n');
    item.show();
  }
  async function refresh() {
    if (busy) return;
    busy = true;
    try { show(await look()); } catch { item.hide(); } // no server: nothing to say
    busy = false;
  }
  async function next() {
    await look();
    if (list.length) await goTo(list[0].id);
    await refresh();
  }
  const timer = setInterval(refresh, every);
  refresh();
  return { next, refresh, dispose: () => { clearInterval(timer); item.dispose(); } };
}

module.exports = { watchStatus };
