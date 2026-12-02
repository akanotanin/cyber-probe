// 季节粒子：冬天飘雪 / 春天花瓣 / 秋天落叶（空中飘的那一层，地上那层在 world.js 的 buildLeaves）。
//
// 纯装饰：prefers-reduced-motion（calm）或省流量档（lite）时整个不建 —— 连贴图都不生成。
// 用一个 THREE.Points（1 次 draw call）：位置在 BufferAttribute 里就地更新，不分配新对象。
// 粒子铺满整个场地（±30 m、0~15 m 高），落到地面就回到顶部换一个位置重新下。
import * as THREE from 'three';

// 每季的粒子配置：数量 [桌面, 手机]、颜色、大小、下落速度、横向漂移、摆动、透明度、形状
const CONF = {
  winter: { n: [900, 380], color: 0xffffff, size: 0.11, fall: 1.15, drift: 0.55, sway: 0.5, opacity: 0.92, kind: 'dot' },
  spring: { n: [340, 160], color: 0xffc9d8, size: 0.08, fall: 0.55, drift: 0.8, sway: 1.1, opacity: 0.8, kind: 'petal' },
  autumn: { n: [240, 110], color: 0xc98a4a, size: 0.062, fall: 0.8, drift: 0.9, sway: 1.2, opacity: 0.8, kind: 'petal' },
};
const SPAN = 30;     // 粒子铺开的半宽（覆盖整个场地）
const TOP = 15;      // 生成高度

/** 粒子贴图：雪花是柔边圆点，花瓣/落叶是一片歪着的椭圆 */
function particleTexture(kind) {
  const c = document.createElement('canvas');
  c.width = c.height = 32;
  const g = c.getContext('2d');
  if (kind === 'dot') {
    const grd = g.createRadialGradient(16, 16, 1, 16, 16, 15);
    grd.addColorStop(0, 'rgba(255,255,255,1)');
    grd.addColorStop(0.55, 'rgba(255,255,255,0.85)');
    grd.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = grd;
    g.beginPath(); g.arc(16, 16, 15, 0, 6.29); g.fill();
  } else {
    g.translate(16, 16);
    g.rotate(0.6);
    g.fillStyle = 'rgba(255,255,255,0.95)';
    g.beginPath(); g.ellipse(0, 0, 12, 6, 0, 0, 6.29); g.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * @param {THREE.Scene} scene
 * @param {{season?: string, calm?: boolean, lite?: boolean}} opts
 * @returns {{update:(dt:number)=>void, dispose:()=>void}|null}
 */
export function createWeather(scene, { season, calm = false, lite = false } = {}) {
  if (calm || lite) return null;
  const cfg = CONF[season];
  if (!cfg) return null;

  const count = innerWidth < 760 ? cfg.n[1] : cfg.n[0];
  const pos = new Float32Array(count * 3);
  const spd = new Float32Array(count);       // 每颗自己的下落速度倍率（别整片一起落）
  const ph = new Float32Array(count);        // 横向摆动的相位
  const rnd = (a, b) => a + Math.random() * (b - a);
  for (let i = 0; i < count; i++) {
    pos[i * 3] = rnd(-SPAN, SPAN);
    pos[i * 3 + 1] = rnd(0, TOP);
    pos[i * 3 + 2] = rnd(-SPAN, SPAN);
    spd[i] = rnd(0.7, 1.35);
    ph[i] = rnd(0, 6.28);
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const mat = new THREE.PointsMaterial({
    size: cfg.size, color: cfg.color, map: particleTexture(cfg.kind),
    transparent: true, opacity: cfg.opacity, depthWrite: false,
    sizeAttenuation: true, alphaTest: 0.02,
  });
  mat.toneMapped = false;                    // 别让整体调色把雪压暗/偏色
  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false;              // 粒子铺满全场，剔除反而容易整片消失
  scene.add(points);

  let t = 0;
  return {
    points,
    update(dt) {
      t += dt;
      const arr = geo.attributes.position.array;
      for (let i = 0; i < count; i++) {
        const j = i * 3;
        arr[j + 1] -= cfg.fall * spd[i] * dt;
        arr[j] += Math.sin(t * 0.7 + ph[i]) * cfg.drift * dt;
        arr[j + 2] += Math.cos(t * 0.5 + ph[i] * 1.7) * cfg.sway * 0.3 * dt;
        if (arr[j + 1] < 0.02) {             // 落地 → 回顶部换个位置再下（看不出循环）
          arr[j + 1] = TOP;
          arr[j] = (Math.random() * 2 - 1) * SPAN;
          arr[j + 2] = (Math.random() * 2 - 1) * SPAN;
        }
        // 横向飘出场地就绕回来（雪花/花瓣不需要"消失"）
        if (arr[j] > SPAN) arr[j] = -SPAN; else if (arr[j] < -SPAN) arr[j] = SPAN;
        if (arr[j + 2] > SPAN) arr[j + 2] = -SPAN; else if (arr[j + 2] < -SPAN) arr[j + 2] = SPAN;
      }
      geo.attributes.position.needsUpdate = true;
    },
    dispose() {
      scene.remove(points);
      geo.dispose();
      mat.map?.dispose();
      mat.dispose();
    },
  };
}
