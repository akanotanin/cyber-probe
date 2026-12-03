// 自包含浏览器冒烟：用 mock/fixtures（MOCK_API=1）+ 本地游戏服，验证页面能起、数据能绑、WS 能连。
// 用法: node tools/cdp_smoke.mjs [url]
// 与 cdp_test.mjs 的区别：不依赖站长真实 hub 的 7 节点/9 任务，只断言基础设施。
import { spawn } from 'node:child_process';
import { mkdirSync, existsSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';

const URL_ = process.argv[2] || 'http://127.0.0.1:8899/chicken/?debug&cc=JP&ws=ws://127.0.0.1:28910&nomodels';
const PORT = 9412;
const CHROME = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
].find(existsSync);
if (!CHROME) { console.error('no chrome found'); process.exit(1); }
mkdirSync('shots', { recursive: true });
const profile = `${process.env.LOCALAPPDATA || process.env.TMPDIR || '/tmp'}/cdp-smoke-${Date.now()}`;
// root 跑（容器/CI/验证机）时 Chromium 拒绝启动沙箱：CHROME_EXTRA='["--no-sandbox"]' 传进来即可，
// 与 cdp_test.mjs 同一套约定。
const EXTRA = (() => {
  const raw = process.env.CHROME_EXTRA || '';
  if (!raw.trim()) return [];
  if (raw.trim().startsWith('[')) {
    try { return JSON.parse(raw); } catch { console.error('CHROME_EXTRA 不是合法 JSON，按空格切'); }
  }
  return raw.split(/\s+/).filter(Boolean);
})();
const proc = spawn(CHROME, [
  '--headless=new', '--remote-debugging-port=' + PORT, '--remote-allow-origins=*',
  `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check',
  '--enable-unsafe-swiftshader', '--use-angle=swiftshader', '--hide-scrollbars',
  '--window-size=1280,800', '--disable-background-timer-throttling',
  '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
  ...EXTRA,
], { stdio: 'ignore' });

let wsUrl = null;
for (let i = 0; i < 80 && !wsUrl; i++) {
  await sleep(300);
  try { wsUrl = (await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json()).webSocketDebuggerUrl; } catch { }
}
if (!wsUrl) { console.error('chrome 调试端口没起来'); proc.kill(); process.exit(1); }
const ws = new WebSocket(wsUrl);
await new Promise((res) => ws.addEventListener('open', res));
let id = 0, sessionId = null;
const pending = new Map(), errors = [];
ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); return; }
  if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text);
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
    errors.push(m.params.args.map((a) => a.value ?? a.description ?? a.type).join(' '));
  }
});
function send(method, params = {}, useSession = true) {
  const msg = { id: ++id, method, params };
  if (useSession && sessionId) msg.sessionId = sessionId;
  ws.send(JSON.stringify(msg));
  return new Promise((res) => pending.set(msg.id, res));
}
const target = await send('Target.createTarget', { url: 'about:blank' }, false);
sessionId = (await send('Target.attachToTarget', { targetId: target.result.targetId, flatten: true }, false)).result.sessionId;
await send('Runtime.enable'); await send('Page.enable');
async function evalJS(expr, awaitPromise = false) {
  const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise });
  if (r.result?.exceptionDetails) return { error: r.result.exceptionDetails.text };
  return r.result?.result?.value;
}

const fails = [];
const check = (name, ok, detail = '') => {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : '  ' + detail}`);
  if (!ok) fails.push(name);
};

await send('Page.navigate', { url: URL_ });
let state = null;
for (let i = 0; i < 80; i++) {
  await sleep(300);
  state = await evalJS(`(() => {
    const a = window.__farm;
    if (!a) return null;
    return {
      nodes: a.farm.nodes.length,
      npcs: a.npcs.size,
      mode: a.net && a.net.mode,
      err: a.farm.error || null,
      canvas: !!document.querySelector('#app canvas'),
      title: document.title,
    };
  })()`);
  if (state && state.nodes > 0 && state.npcs > 0 && state.mode === 'online') break;
}
check('页面加载出 __farm 且读出节点数据', !!state && state.nodes > 0, JSON.stringify(state));
check('页面已连上联机服', !!state && state.mode === 'online', JSON.stringify(state));
check('3D 画布已创建', !!state && state.canvas, JSON.stringify(state));
check('NPC 数量不少于节点数（探针鸡/网站鸡已建）', !!state && state.npcs >= state.nodes, JSON.stringify(state));
check('没有数据错误条', !!state && !state.err, JSON.stringify(state && state.err));
check('没有未捕获异常/console.error', errors.length === 0, errors.slice(0, 4).join(' | '));

const shot = await send('Page.captureScreenshot', { format: 'png' });
if (shot.result?.data) {
  const { writeFileSync } = await import('node:fs');
  writeFileSync('shots/smoke.png', Buffer.from(shot.result.data, 'base64'));
  console.log('screenshot -> shots/smoke.png');
}
ws.close();
proc.kill();
if (fails.length) { console.log(`\n失败 ${fails.length} 项：` + fails.join('，')); process.exit(1); }
console.log('\n全部通过');
