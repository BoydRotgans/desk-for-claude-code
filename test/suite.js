// The checks, run inside VS Code's extension host by run.js.
const vscode = require('vscode');
const fs = require('fs'), http = require('http'), path = require('path');
const { spawn, execFile } = require('child_process');

const wait = ms => new Promise(done => setTimeout(done, ms));
const get = route => new Promise((resolve, reject) => http.get({ host: '127.0.0.1', port: 8124, path: route, timeout: 15000 }, answer => {
  let text = ''; answer.on('data', part => { text += part; }); answer.on('end', () => { try { resolve(JSON.parse(text)); } catch (e) { reject(e); } });
}).on('error', reject).on('timeout', function () { this.destroy(new Error(`${route} took too long`)); }));
const alive = pid => { try { process.kill(pid, 0); return true; } catch (problem) { return problem.code === 'EPERM'; } };

function screenshot(file) {
  const [program, args] = {
    win32: ['powershell.exe', ['-NoProfile', '-Command', `Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $i=New-Object System.Drawing.Bitmap $b.Width,$b.Height; [System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); $i.Save('${file}')`]],
    darwin: ['screencapture', ['-x', file]],
    linux: ['import', ['-window', 'root', file]],
  }[process.platform];
  return new Promise(done => execFile(program, args, { timeout: 20000 }, () => done())); // a screenshot may need a permission nobody can give here
}

exports.run = async () => {
  const OUT = process.env.DESK_TEST_OUT;
  const context = JSON.parse(fs.readFileSync(path.join(OUT, 'context.json'), 'utf8'));
  const out = { platform: process.platform, arch: process.arch, vscode: vscode.version, checks: {} };
  const check = (name, ok) => { out.checks[name] = !!ok; };
  let sleeper;
  try {
    out.serverBefore = await get('/api/version').catch(problem => String(problem));
    const ext = vscode.extensions.getExtension('BoydRotgans.desk-for-claude-code');
    check('extension is installed', ext);
    await ext.activate();
    check('extension activates', ext.isActive);
    const mine = ext.packageJSON.version;

    // It replaces the older server with its own.
    let server;
    for (let i = 0; i < 60; i++) { try { server = await get('/api/version'); if (server.version === mine) break; } catch { /* starting */ } await wait(500); }
    out.serverAfter = server;
    check('its own desk server runs', server?.version === mine);
    check('the old server was stopped', !alive(context.oldPid));
    if (process.platform === 'win32') { // the server must not show a console window
      const name = await new Promise(done => execFile('powershell.exe', ['-NoProfile', '-Command', `(Get-Process -Id ${server?.pid}).ProcessName`], (p, o) => done((o || '').trim())));
      out.serverProcess = name;
      check('the server runs without a console window', /^pythonw$/i.test(name));
    }

    // A Claude session that is at work: a process this window started, with a session file, as Claude Code leaves it.
    sleeper = process.platform === 'win32' ? spawn('cmd.exe', ['/c', 'ping -n 120 127.0.0.1 >NUL'], { windowsHide: true }) : spawn('sleep', ['120']);
    await wait(500);
    fs.writeFileSync(path.join(context.home, '.claude', 'sessions', `${sleeper.pid}.json`),
      JSON.stringify({ pid: sleeper.pid, sessionId: context.thread, status: 'busy', startedAt: Date.now() }));
    let thread;
    for (let i = 0; i < 3; i++) { thread = (await get('/api/threads')).threads.find(t => t.id === context.thread); await wait(300); }
    out.thread = thread && { project: thread.project, title: thread.title, cwd: thread.cwd, status: thread.status };
    check('the thread is read', thread?.title === 'Radar map zoom feels slow' && thread?.project === 'tidepool');
    check('the running session shows as busy', thread?.status === 'busy');
    check('asking whether a session runs leaves it running', alive(sleeper.pid));

    const { startedHere } = require(path.join(ext.extensionPath, 'tabs.js'));
    const started = await startedHere();
    check('it finds the processes this window started', started.has(sleeper.pid));

    check('the window is registered', fs.existsSync(path.join(context.home, '.claude-desk', 'windows', `${process.pid}.json`)));
    for (const command of ['claudeDesk.show', 'claudeDesk.openTab']) {
      try { await vscode.commands.executeCommand(command); check(`${command} runs`, true); } catch (problem) { out[command] = String(problem); check(`${command} runs`, false); }
    }
    await wait(6000);
    await screenshot(path.join(OUT, `screen-${process.platform}.png`));
  } catch (problem) {
    out.error = String(problem.stack || problem);
  } finally {
    try { sleeper?.kill(); } catch { /* gone */ }
  }
  fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify(out, null, 2));
};
