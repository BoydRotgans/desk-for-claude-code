// Runs the extension in a real VS Code on this computer, with a made-up thread in a made-up home folder.
//
//     npm install --prefix test @vscode/test-electron@3
//     node test/run.js                 (on Linux: xvfb-run -a node test/run.js)
//
// The checks run inside VS Code (suite.js). Results and a screenshot land in test/out; a failed check fails the run.
const { runTests } = require('@vscode/test-electron');
const fs = require('fs'), http = require('http'), os = require('os'), path = require('path');
const { spawn } = require('child_process');

const ROOT = path.resolve(__dirname, '..'), OUT = path.join(__dirname, 'out');
const SKIP = new Set(['build.py', 'art', 'images', 'dist', '.DS_Store', '__pycache__']); // as build.py packs it
const THREAD = '0b6f5c1e-1111-4222-8333-944455556666';
const wait = ms => new Promise(done => setTimeout(done, ms));
const version = () => new Promise((resolve, reject) => http.get({ host: '127.0.0.1', port: 8124, path: '/api/version' }, answer => {
  let text = ''; answer.on('data', part => { text += part; }); answer.on('end', () => { try { resolve(JSON.parse(text)); } catch (e) { reject(e); } });
}).on('error', reject));

// If VS Code hangs (a system dialog on a CI Mac, say), stop after 8 minutes with whatever is known, so the log says where.
setTimeout(() => {
  const file = path.join(OUT, 'result.json');
  console.error('Timed out after 8 minutes.', fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : 'No results were written: VS Code did not get to run the checks.');
  process.exit(1);
}, 8 * 60000).unref();

async function main() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const base = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), 'desk-test-')));
  const home = path.join(base, 'home'), work = path.join(base, 'Projects', 'tidepool'), ext = path.join(base, 'ext');

  // The extension, as build.py puts it together.
  fs.cpSync(path.join(ROOT, 'desk-vscode'), ext, { recursive: true, filter: src => !SKIP.has(path.basename(src)) && !src.endsWith('.vsix') });
  for (const name of ['desk.py', 'desk.html']) fs.copyFileSync(path.join(ROOT, name), path.join(ext, name));

  // One thread, the way Claude Code writes it.
  fs.mkdirSync(work, { recursive: true });
  const projects = path.join(home, '.claude', 'projects', work.replace(/[^A-Za-z0-9]/g, '-'));
  fs.mkdirSync(projects, { recursive: true });
  fs.mkdirSync(path.join(home, '.claude', 'sessions'), { recursive: true });
  const at = new Date(Date.now() - 7 * 60000).toISOString();
  fs.writeFileSync(path.join(projects, `${THREAD}.jsonl`), [
    { type: 'user', cwd: work, timestamp: at, entrypoint: 'claude-vscode', message: { role: 'user', content: 'Make the radar map zoom faster' } },
    { type: 'assistant', cwd: work, timestamp: at, entrypoint: 'claude-vscode', message: { role: 'assistant', content: [{ type: 'text', text: 'The zoom now eases in over 120 ms.' }] } },
    { type: 'ai-title', aiTitle: 'Radar map zoom feels slow' },
  ].map(line => JSON.stringify(line)).join('\n') + '\n');

  // An older desk server is already running: the extension should put its own in its place.
  const env = { ...process.env, HOME: home, USERPROFILE: home };
  const old = path.join(base, 'old');
  fs.mkdirSync(old);
  fs.writeFileSync(path.join(old, 'desk.py'), fs.readFileSync(path.join(ext, 'desk.py'), 'utf8').replace(/^VERSION = "[^"]*"/m, 'VERSION = "0.0.1"'));
  fs.copyFileSync(path.join(ext, 'desk.html'), path.join(old, 'desk.html'));
  const server = spawn(process.platform === 'win32' ? 'python' : 'python3', ['-B', path.join(old, 'desk.py'), '--port', '8124'], { env, stdio: 'ignore', detached: true });
  server.unref();
  for (let i = 0; i < 50; i++) { try { await version(); break; } catch { await wait(200); } }

  fs.writeFileSync(path.join(OUT, 'context.json'), JSON.stringify({ oldPid: server.pid, work, home, thread: THREAD }));
  Object.assign(process.env, { HOME: home, USERPROFILE: home, DESK_TEST_OUT: OUT });
  const done = path.join(OUT, 'result.json');
  const finished = (async () => { // a system dialog (macOS in CI) can keep VS Code from quitting after the checks: don't wait for it forever
    while (!fs.existsSync(done)) await wait(1000);
    await wait(30000);
  })();
  console.log('Starting VS Code with the extension.');
  await Promise.race([finished, runTests({
    extensionDevelopmentPath: ext,
    extensionTestsPath: path.join(__dirname, 'suite.js'),
    launchArgs: [work, '--disable-extensions', '--disable-workspace-trust', '--skip-welcome', '--skip-release-notes', '--disable-gpu', '--use-inmemory-secretstorage'],
  })]);

  const result = JSON.parse(fs.readFileSync(path.join(OUT, 'result.json'), 'utf8'));
  try { process.kill(result.serverAfter?.pid); } catch { /* already gone */ }
  console.log(JSON.stringify(result, null, 2));
  const failed = Object.entries(result.checks || {}).filter(([, ok]) => !ok).map(([name]) => name);
  if (result.error) failed.push(result.error);
  if (failed.length) { console.error('Failed:', failed.join('; ')); process.exit(1); }
  console.log(`All ${Object.keys(result.checks).length} checks passed on ${result.platform}-${result.arch}.`);
  process.exit(0); // VS Code may still be open
}

main().catch(problem => { console.error(problem); process.exit(1); });
