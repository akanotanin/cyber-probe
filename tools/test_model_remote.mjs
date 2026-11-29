// 模型远端回退默认关闭（2026-11-30 复审）：
// 本地模型缺失时不能自动 import 第三方 CDN —— 农场与监控后台同源。
// 只有 site-options 显式 allowRemoteModels: true 才追加远端 URL。
import assert from 'node:assert';

globalThis.window = {
  CP_OPTIONS: { modelFallback: 'https://cdn.example/models/' },
};
const { modelUrls } = await import('../js/model-base.js');

const localOnly = modelUrls('farm-test');
assert.equal(localOnly.length, 1, '默认只能尝试本地模型：' + JSON.stringify(localOnly));
assert.ok(localOnly[0].includes('/vendor/models/farm-test.js'), localOnly[0]);
assert.ok(!localOnly.some((u) => u.includes('cdn.example')), '默认不应出现远端 URL');

window.CP_OPTIONS.allowRemoteModels = true;
const withRemote = modelUrls('farm-test');
assert.equal(withRemote.length, 2, '显式允许后才追加远端：' + JSON.stringify(withRemote));
assert.ok(withRemote[1].startsWith('https://cdn.example/models/farm-test.mjs'), withRemote[1]);

console.log('PASS  modelUrls：默认只本地；allowRemoteModels=true 才追加远端');
