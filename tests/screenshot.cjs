// Takes docs/screenshot.png (an outside app firing the brain through the proxy) with headless Chrome against a fake backend (no extra packages).
// Usage: node tests/screenshot.cjs <chrome path> <server url> <out.png>
const { spawn } = require('child_process'), fs = require('fs'), os = require('os'), path = require('path');
const [chrome, url, out] = process.argv.slice(2), zz = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'brain-shot-'));
  const p = spawn(chrome, ['--headless=new', '--remote-debugging-port=9384', '--no-first-run', '--user-data-dir=' + dir, 'about:blank'], { stdio: 'ignore' });
  const quit = () => { try { p.kill() } catch { } setTimeout(() => process.exit(), 300) }; setTimeout(quit, 60000);
  let t; for (let i = 0; i < 40 && !t; i++) { await zz(250); try { t = (await (await fetch('http://127.0.0.1:9384/json')).json()).find(x => x.type === 'page') } catch { } }
  if (!t) { console.log('no browser'); return quit() }
  const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r); let n = 0; const wait = {};
  ws.onmessage = m => { const d = JSON.parse(m.data); if (wait[d.id]) wait[d.id](d.result) };
  const c = (method, params = {}) => new Promise(r => { wait[++n] = r; ws.send(JSON.stringify({ id: n, method, params })) });
  await c('Emulation.setDeviceMetricsOverride', { width: 1600, height: 960, deviceScaleFactor: 1, mobile: false });
  await c('Page.navigate', { url }); await zz(2500);
  // An outside app (not the chat box) asks the model through the proxy: the brain should fire anyway.
  fetch(url + 'v1/chat/completions', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stream: true, messages: [{ role: 'user', content: 'Write a python function that merges two sorted lists' }] }) }).then(r => r.text());
  await zz(2600);   // mid-answer: the brain is lit
  fs.writeFileSync(out, Buffer.from((await c('Page.captureScreenshot', { format: 'png' })).data, 'base64'));
  console.log('saved', out); quit();
})();
