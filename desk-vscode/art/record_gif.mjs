#!/usr/bin/env node
// Records the demo: clicks through the live demo window in headless Chrome as a person would, and keeps every frame.
//
//   node record_gif.mjs <folder with page.html, desk.html and recent.html> <out.gif | out.mp4>
//
// Run it through make_shots.py gif (or mp4), which writes those pages. Needs Google Chrome and ffmpeg.
// The GIF is for the README; the MP4 is sharper and smaller, for posts: full colour, 1920 wide, 30 frames a second.
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const [folder, out] = process.argv.slice(2);
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W = 1200, H = 760, PORT = 9339, FPS = 15;
const wait = ms => new Promise(done => setTimeout(done, ms));

// ---- Chrome, through its DevTools protocol -------------------------------------------------------------------------

const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${path.join(folder, 'profile')}`,
  '--hide-scrollbars', '--no-first-run', '--allow-file-access-from-files', 'about:blank'], { stdio: 'ignore' });
let target;
for (let i = 0; i < 75 && !target; i++) {
  await wait(200);
  try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json()).find(t => t.type === 'page'); } catch { /* not up yet */ }
}
if (!target) { chrome.kill(); throw new Error('Chrome did not start.'); }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(done => ws.addEventListener('open', done, { once: true }));

let calls = 0;
const waiting = new Map(), contexts = new Map(), frames = [], framesDir = path.join(folder, 'frames');
fs.mkdirSync(framesDir);
const send = (method, params = {}) => new Promise((resolve, reject) => {
  waiting.set(++calls, { resolve, reject });
  ws.send(JSON.stringify({ id: calls, method, params }));
});
ws.addEventListener('message', ({ data }) => {
  const m = JSON.parse(data);
  if (m.id && waiting.has(m.id)) {
    const { resolve, reject } = waiting.get(m.id);
    waiting.delete(m.id);
    return m.error ? reject(new Error(`${m.error.message}`)) : resolve(m.result);
  }
  if (m.method === 'Runtime.executionContextCreated' && m.params.context.auxData?.isDefault) contexts.set(m.params.context.auxData.frameId, m.params.context.id);
  if (m.method === 'Page.screencastFrame') {
    const file = path.join(framesDir, String(frames.length).padStart(5, '0') + '.png');
    fs.writeFileSync(file, Buffer.from(m.params.data, 'base64'));
    frames.push({ file, at: m.params.metadata.timestamp });
    send('Page.screencastFrameAck', { sessionId: m.params.sessionId });
  }
});

await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: 2, mobile: false });
await send('Page.navigate', { url: 'file://' + path.join(folder, 'page.html') });
await wait(3500); // the desk finds its places

const evaluate = async (expression, contextId) => {
  const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, contextId, returnByValue: true, awaitPromise: true });
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
  return result.value;
};
const { frameTree } = await send('Page.getFrameTree');
const deskContext = contexts.get(frameTree.childFrames.find(f => f.frame.url.endsWith('desk.html')).frame.id);
const deskBox = await evaluate(`(() => { const r = document.querySelector('iframe.desk').getBoundingClientRect(); return { x: r.left, y: r.top }; })()`);

// Where something is on the desk, in the window: a thread by its title, the archive corner, or empty background.
const onDesk = async what => {
  const p = await evaluate(`(() => {
    const box = canvas.getBoundingClientRect(), what = ${JSON.stringify(what)};
    if (what === 'corner') return { x: box.left + cornerBlob.x, y: box.top + cornerBlob.y };
    if (what === 'background') { // the empty spot nearest the middle of the lower half, where a click opens a new window
      let best = null;
      for (let y = 30; y < H - 30; y += 6) for (let x = 30; x < W - 30; x += 6) {
        const p = { x, y };
        if (!canAdd(under(p), p)?.window) continue;
        const score = Math.hypot(x - W * 0.6, y - H * 0.62);
        if (!best || score < best.score) best = { x, y, score };
      }
      return { x: box.left + best.x, y: box.top + best.y };
    }
    const n = projects.flatMap(p => p.children).find(n => n.data.title === what);
    return { x: box.left + n.x, y: box.top + n.y };
  })()`, deskContext);
  return { x: deskBox.x + p.x, y: deskBox.y + p.y };
};
const onPage = async selector => evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);

// ---- A pointer you can see -----------------------------------------------------------------------------------------

let mx = W * 0.72, my = H * 0.55, down = false;
const mouse = (type, extra = {}) => send('Input.dispatchMouseEvent', { type, x: mx, y: my, button: down || type !== 'mouseMoved' ? 'left' : 'none', buttons: down ? 1 : 0, ...extra });
async function moveTo({ x, y }, ms = 800) {
  const sx = mx, sy = my, steps = Math.max(1, Math.round(ms / 20));
  for (let i = 1; i <= steps; i++) {
    const t = i / steps, e = t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
    mx = sx + (x - sx) * e; my = sy + (y - sy) * e;
    await mouse('mouseMoved');
    await evaluate(`moveCursor(${mx}, ${my})`);
    await wait(14);
  }
}
async function press() { down = true; await mouse('mousePressed', { clickCount: 1 }); await evaluate(`ripple(${mx}, ${my})`); }
async function release() { down = false; await mouse('mouseReleased', { clickCount: 1 }); }
async function click() { await press(); await wait(90); await release(); }

// ---- What it shows -------------------------------------------------------------------------------------------------

await evaluate(`moveCursor(${mx}, ${my})`);
await send('Page.startScreencast', { format: 'png', everyNthFrame: 1 });
await wait(2800);                                                   // the dots run around the threads at work

await moveTo(await onPage('.tab[data-id="demo-tidepool-1"]'), 900); // switch tabs: the ring on the desk follows
await wait(150); await click(); await wait(1900);

await moveTo(await onDesk('Radar map zoom feels slow'), 1000);      // click a thread that is done: its tab opens, and Done goes
await wait(700); await click(); await wait(1900);

await moveTo(await onDesk('Release notes for 2.4'), 900);           // drag a thread into the archive
await wait(250); await press();
await moveTo(await onDesk('corner'), 1400);
await wait(300); await release(); await wait(2300);

await moveTo(await onDesk('background'), 1000);                     // the background: a new window, with your recent projects
await wait(1100); await click(); await wait(3600);

await send('Page.stopScreencast');
await wait(300);
ws.close();
chrome.kill();

// ---- The GIF or the video ------------------------------------------------------------------------------------------

const video = out.endsWith('.mp4'), HOLD = video ? 1.2 : 0; // the video rests on the last frame a moment, then fades, so its loop is calm
const list = frames.map((f, i) => `file '${f.file}'\nduration ${Math.max(0.001, (frames[i + 1]?.at ?? f.at + 1 / FPS + HOLD) - f.at).toFixed(4)}`);
fs.writeFileSync(path.join(folder, 'frames.txt'), list.join('\n') + `\nfile '${frames.at(-1).file}'\n`);
const seconds = frames.at(-1).at - frames[0].at;
if (video) {
  const length = seconds + 1 / FPS + HOLD;
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(folder, 'frames.txt'),
    '-vf', `fps=30,scale=1920:-2:flags=lanczos,fade=t=in:st=0:d=0.4,fade=t=out:st=${(length - 0.6).toFixed(2)}:d=0.6,format=yuv420p`,
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '16', '-tune', 'animation', '-profile:v', 'high', '-movflags', '+faststart', '-an', out]);
} else {
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(folder, 'frames.txt'),
    '-vf', `fps=${FPS},scale=${W}:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff:max_colors=192[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`,
    '-loop', '0', out]);
}
console.log(`Wrote ${out}: ${frames.length} frames over ${seconds.toFixed(1)} s, ${(fs.statSync(out).size / 1e6).toFixed(1)} MB`);
