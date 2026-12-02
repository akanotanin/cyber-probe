// 访问偏好的统一判定：省流量（lite）与减弱动态效果（calm）。
//
// 为什么单独一个模块：models.js 在**模块求值时**就开始下载 GLB，比 main.js 的顶层代码更早，
// 所以「要不要下装饰模型」必须在那之前就有答案；两处各写一份判定迟早会分叉。
//
// 只读浏览器的公开能力，不写任何东西：
//   · ?lite=1 强制省流量；?lite=0 强制关掉（即使浏览器开了 Save-Data）；
//   · Save-Data（Android Chrome 的数据节省模式）与 prefers-reduced-data 都算用户明确要求；
//   · 不去猜 deviceMemory / hardwareConcurrency —— 4 GB 的手机很常见，静默砍画质比
//     省下的那几百 KB 更得罪人。低端机要省流量，用户可以自己开数据节省模式或带 ?lite=1。

const QS = typeof location !== 'undefined' ? new URLSearchParams(location.search) : null;
const q = QS ? QS.get('lite') : null;

const saveData = typeof navigator !== 'undefined'
  && !!(navigator.connection && navigator.connection.saveData);
const reducedData = typeof matchMedia === 'function'
  && matchMedia('(prefers-reduced-data: reduce)').matches;

/** 省流量档：跳过装饰模型、DPR 锁 1、关阴影。 */
export const LITE = q === '1' || (q !== '0' && (saveData || reducedData));

/** 减弱动态效果：停掉羽毛/扬尘/鸭子/蝴蝶/鸟/云/风车这些装饰动效（玩家与鸡的动作照旧）。 */
export const CALM = typeof matchMedia === 'function'
  && matchMedia('(prefers-reduced-motion: reduce)').matches;
