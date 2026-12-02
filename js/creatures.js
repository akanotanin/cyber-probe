// NPC 与玩家共用的数值表（大白鹅 / 看门狗）。
//
// 为什么单独一个文件、而不是留在 goose.js / dog.js 里：
//   hud.js 只用这些数字拼详情卡片的说明文字，却要 import 整个 goose.js / dog.js ——
//   那两个模块要 `import * as THREE from 'three'` 才能建模型。于是只要打开 HUD，
//   哪怕 3D 根本没起来（无 WebGL / ?lite），浏览器也得先解析 671 KB 的 three。
//   把「数字」和「模型」拆开之后：HUD 与无 3D 的列表降级只引这一份纯数据，零依赖。
//
// ⚠ 这些值与 server/farm_server.py 的 GOOSE_* / DOG_* 必须一致（服务端裁定，客户端只展示）。

// 与联机服（server/farm_server.py）的 GOOSE_* 必须一致
export const GOOSE = {
  name: 'NPC·大白鹅',
  maxHp: 60,
  chaseR: 2.5,     // 领地半径：走进这个圈才会被追
  leash: 6.5,      // 追出这么远就放弃
  peckR: 1.15,     // 追到这么近就啄
  dmg: 6,          // 每口伤害
  cd: 1.2,         // 啄击冷却
  fleeT: 2.2,      // 被啄之后跑多久
  baseScale: 1.25, // 源站大白鹅的 group.scale（鸡是 1.18）
};

// 与联机服（server/farm_server.py）的 DOG_* 必须一致
export const DOG = {
  name: '🐕 看门狗',
  sense: 8.0,      // 发现暴躁鸡 / 大白鹅的距离（它只守鸡舍门口这一片）
  biteR: 1.35,     // 咬的距离
  dmg: 9,          // 每口伤害
  cd: 1.1,         // 咬的冷却
  run: 4.2,        // 追的速度
};
