// Records demo/index.html playing end to end (media/demo.mp4 + media/demo.gif), and screenshots key steps.
// node tools/record_demo.cjs
// Needs Chrome, playwright-core (PLAYWRIGHT_CORE to override the path) and ffmpeg (FFMPEG to override).
// Frames come from Chrome's screencast at 2x device pixels (--force-device-scale-factor; Playwright's deviceScaleFactor doesn't reach the screencast), so text stays sharp; the GIF is cropped to the app + caption.
const path = require('path'), fs = require('fs'), os = require('os'), {spawnSync} = require('child_process');
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'C:/Program Files/nodejs/node_modules/@playwright/cli/node_modules/playwright-core');
const FF = process.env.FFMPEG || 'ffmpeg';
const root = path.resolve(__dirname, '..'), url = p => 'file:///' + path.join(root, p).replace(/\\/g, '/');
const out = path.join(root, 'media'), W = 1280, H = 800, DSF = 2;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'togi-frames-'));
const ff = args => { const r = spawnSync(FF, ['-y', '-loglevel', 'error', ...args], {stdio: 'inherit'}); if (r.status) throw new Error('ffmpeg failed'); };

(async () => {
  const b = await chromium.launch({channel: 'chrome', args: [`--force-device-scale-factor=${DSF}`]});
  const p = await b.newPage({viewport: {width: W, height: H}});
  await p.goto(url('demo/index.html'));
  const box = await p.evaluate(() => {           // app + caption + controls, in CSS px
    const r = ['#stage', '#cap', '#prev', '#dots'].map(s => document.querySelector(s).getBoundingClientRect());
    const x = Math.min(...r.map(a => a.left)) - 16, y = Math.min(...r.map(a => a.top)) - 4;
    return {x, y, w: Math.max(...r.map(a => a.right)) + 16 - x, h: Math.max(...r.map(a => a.bottom)) + 16 - y};
  });
  await p.reload();                               // restart so the first frame is step 1
  const cdp = await p.context().newCDPSession(p), frames = [];
  cdp.on('Page.screencastFrame', f => {
    const file = path.join(tmp, `f${String(frames.length).padStart(5, '0')}.png`);
    fs.writeFileSync(file, Buffer.from(f.data, 'base64'));
    frames.push({file, t: f.metadata.timestamp});
    cdp.send('Page.screencastFrameAck', {sessionId: f.sessionId}).catch(() => {});
  });
  await cdp.send('Page.startScreencast', {format: 'png', maxWidth: W * DSF, maxHeight: H * DSF, everyNthFrame: 1});
  await p.waitForSelector('.stage.ended', {timeout: 180000});
  await p.waitForTimeout(3500);
  await cdp.send('Page.stopScreencast');
  frames.push({file: frames[frames.length - 1].file, t: frames[frames.length - 1].t + 0.1});
  console.log(`${frames.length} frames over ${(frames.at(-1).t - frames[0].t).toFixed(1)}s`);

  // concat list with real frame durations (the screencast only emits when the page changes)
  const list = frames.slice(0, -1).map((f, i) => `file '${f.file.replace(/\\/g, '/')}'\nduration ${(frames[i + 1].t - f.t).toFixed(4)}`);
  fs.writeFileSync(path.join(tmp, 'list.txt'), list.join('\n') + `\nfile '${frames.at(-1).file.replace(/\\/g, '/')}'\n`);
  const src = ['-f', 'concat', '-safe', '0', '-i', path.join(tmp, 'list.txt')];
  const c = ['w', 'h', 'x', 'y'].map(k => Math.round(box[k] * DSF / 2) * 2);   // even numbers for yuv420
  ff([...src, '-vf', 'fps=30,scale=1920:-2:flags=lanczos', '-c:v', 'libx264', '-preset', 'slow', '-crf', '18',
      '-pix_fmt', 'yuv420p', '-movflags', '+faststart', path.join(out, 'demo.mp4')]);
  ff([...src, '-vf', `crop=${c.join(':')},setpts=PTS/1.25,fps=10,scale=1200:-1:flags=lanczos,split[a][b];` +
      '[a]palettegen=max_colors=192:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle',
      path.join(out, 'demo.gif')]);
  fs.rmSync(tmp, {recursive: true, force: true});

  await b.close();
  const b2 = await chromium.launch({channel: 'chrome'});   // stills: plain 2x screenshots
  const q = await b2.newPage({viewport: {width: W, height: H}, deviceScaleFactor: 2});
  for (const n of [1, 4, 6, 9]) {
    await q.goto(url('demo/index.html') + '?still=' + n); await q.waitForTimeout(1200);
    await q.locator('#stage').screenshot({path: path.join(out, `step-${n}.png`)});
  }
  await q.goto(url('index.html')); await q.waitForTimeout(2500);
  await q.screenshot({path: path.join(out, 'home-hero.png'), clip: {x: 0, y: 0, width: W, height: H}});
  await b2.close();
})();
