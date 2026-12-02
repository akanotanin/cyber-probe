// 站点玩法选项（本文件由一键安装器写入；本地开发时没有这个文件也行 —— 代码里都有同样的默认值）
// 改完不用重新打包：installer 的 `config` 模式会重写这个文件并刷新缓存戳。
window.CP_OPTIONS = {
  showWeb: true,   // 是否出现「网站鸡」（false = 只留探针鸡）
  hotCpu: 55,      // CPU% 超过它 → 暴躁鸡
  hotMem: 85,      // 内存% 超过它 → 暴躁鸡
  hotMax: 0,       // 最多几只暴躁鸡（0 = 不限；>0 时按 CPU/内存压力取前 N 只）
  // 观感季节：autumn（默认，画面最亮）/ auto（按访客本地月份）/ spring / summer / winter。
  // 也可用网址 ?season=spring|summer|autumn|winter 临时覆盖。
  season: 'autumn',
  // 模型源（可选）：本地 vendor/models/ 里缺的模型用它临时顶着，安装/更新时会把缺的补到本地。
  // 空串 = 只用本地文件（缺了就退回内置的自建道具）。由安装器/部署按需写入。
  modelFallback: '',
  // 是否允许运行时从上面的模型源 import 第三方 JS。默认 false：
  // 农场与监控后台同源，第三方模块一旦被投毒就能读到同源接口。
  allowRemoteModels: false,
};
