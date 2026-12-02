// 后处理管线：场景 → HDR 缓冲 → 高光提取 → 分离高斯模糊（bloom）→ 合成调色
//
// 为什么自己写而不是用 three 的 addons：主题只随包分发 three 的 min 构建（vendor 里没有
// examples/jsm）。整条链路只需要 4 个全屏 pass，代码可控、体积小（几 KB），也方便按
// 省流量档 / 移动端直接降级。
//
// 管线约定：
//   1. 打开后处理时，renderer.toneMapping 设为 NoToneMapping —— 场景以**线性 HDR** 渲染；
//   2. 高光/bloom 在线性空间做（阈值才有物理意义）；
//   3. 最后的合成 pass 里做 ACES 色调映射 → sRGB 编码 → 色彩分级 → 暗角 → 颗粒/抖动。
// 画面里所有"高级感"的调色都集中在 COMPOSITE_FRAG 里，改参数就能整体换气质。
import * as THREE from 'three';

const VERT = `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}`;

// 高光提取：线性空间里按亮度阈值取，柔一点（smoothstep）避免 bloom 边缘发硬
const BRIGHT_FRAG = `
uniform sampler2D tScene;
uniform float uThreshold;
varying vec2 vUv;
void main() {
  vec3 c = texture2D(tScene, vUv).rgb;
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  float k = smoothstep(uThreshold, uThreshold + 0.7, l);
  gl_FragColor = vec4(c * k, 1.0);
}`;

// 分离高斯（5 抽样）：一次水平、一次垂直
const BLUR_FRAG = `
uniform sampler2D tSrc;
uniform vec2 uDir;
varying vec2 vUv;
void main() {
  vec3 s = texture2D(tSrc, vUv).rgb * 0.2270270270;
  s += texture2D(tSrc, vUv + uDir * 1.3846153846).rgb * 0.3162162162;
  s += texture2D(tSrc, vUv - uDir * 1.3846153846).rgb * 0.3162162162;
  s += texture2D(tSrc, vUv + uDir * 3.2307692308).rgb * 0.0702702703;
  s += texture2D(tSrc, vUv - uDir * 3.2307692308).rgb * 0.0702702703;
  gl_FragColor = vec4(s, 1.0);
}`;

// 合成：ACES → sRGB → 分级（高光暖 / 暗部冷）→ 对比/饱和 → 暗角 → 颗粒/抖动 → 极轻色差
const COMPOSITE_FRAG = `
uniform sampler2D tScene;
uniform sampler2D tBloom;
uniform sampler2D tDepth;
uniform vec2 uResolution;
uniform vec2 uTexel;
uniform float uNear;
uniform float uFar;
uniform float uAO;
uniform float uEdge;
uniform float uTime;
uniform float uBloom;
uniform float uExposure;
uniform float uSaturation;
uniform float uContrast;
uniform float uVignette;
uniform float uGrain;
uniform float uAberration;
varying vec2 vUv;

vec3 aces(vec3 x) {
  return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}
vec3 toSRGB(vec3 c) {
  return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}
float hash(vec2 p) {
  return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453);
}
// 深度纹理 → 线性视深
float linDepth(float d) {
  float z = d * 2.0 - 1.0;
  return (2.0 * uNear * uFar) / (uFar + uNear - z * (uFar - uNear));
}

void main() {
  vec2 d = vUv - 0.5;

  // 极轻色差：只在画面边缘一点点，让画面像"镜头"而不是"网页"（像素级，不糊）
  vec2 off = d * dot(d, d) * uAberration;
  vec3 c = vec3(
    texture2D(tScene, vUv + off).r,
    texture2D(tScene, vUv).g,
    texture2D(tScene, vUv - off).b
  );

  // ---- 深度派生的环境光遮蔽（轻量 SSAO）：邻域里有更近的像素就压暗 ----
  float ld = linDepth(texture2D(tDepth, vUv).x);
  float ao = 0.0;
  float ang = hash(vUv * uResolution) * 6.2831853;
  for (int i = 0; i < 6; i++) {
    float a = ang + float(i) * 1.0471976;
    vec2 off = vec2(cos(a), sin(a)) * uTexel * 6.0;
    float nd = linDepth(texture2D(tDepth, vUv + off).x);
    ao += clamp((ld - nd) / max(0.001, ld * 0.09), 0.0, 1.0);
  }
  ao = 1.0 - (ao / 6.0) * uAO;
  c *= ao;

  // ---- 风格化描边：深度梯度大的地方压一条细暗线（"绘本线描"）----
  float ddx = linDepth(texture2D(tDepth, vUv + vec2(uTexel.x, 0.0)).x);
  float ddy = linDepth(texture2D(tDepth, vUv + vec2(0.0, uTexel.y)).x);
  float edge = clamp((abs(ddx - ld) + abs(ddy - ld)) / max(0.001, ld * 0.12), 0.0, 1.0);
  edge *= uEdge;

  c += texture2D(tBloom, vUv).rgb * uBloom;

  c *= uExposure;
  c = aces(c);
  c = toSRGB(c);

  // 分级：暗部压一点冷青、高光提一点暖黄 —— 一眼看过去"有阳光"
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c += mix(vec3(-0.007, -0.001, 0.010), vec3(0.012, 0.005, -0.009), smoothstep(0.0, 1.0, l));

  c = (c - 0.5) * uContrast + 0.5;
  float lg = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = mix(vec3(lg), c, uSaturation);

  // 描边（在 sRGB 之后压暗，线条更"墨"）
  c *= 1.0 - edge;

  // 暗角：以画面中心为圆心，边缘压暗（比 CSS 渐变更贴画面比例）
  float v = 1.0 - smoothstep(0.32, 0.95, length(d) * 1.25);
  c *= mix(1.0, v, uVignette);

  // 颗粒 + 抖动：极轻的胶片颗粒，同时把 8bit 输出的色带打散
  float n = hash(vUv * uResolution + fract(uTime) * 97.0) - 0.5;
  c += n * (uGrain + 1.0 / 255.0);

  gl_FragColor = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

/**
 * @param {THREE.WebGLRenderer} renderer
 * @param {{tone?: {exposure?:number, saturation?:number, contrast?:number, vignette?:number, grain?:number, bloom?:number, aberration?:number}}} [opts]
 */
export function createPost(renderer, opts = {}) {
  const size = new THREE.Vector2();
  renderer.getDrawingBufferSize(size);
  const halfFloat = renderer.extensions.has('EXT_color_buffer_half_float')
    || renderer.extensions.has('EXT_color_buffer_float');
  const RT_TYPE = halfFloat ? THREE.HalfFloatType : THREE.UnsignedByteType;

  const rtScene = new THREE.WebGLRenderTarget(Math.max(1, size.x), Math.max(1, size.y), {
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    type: RT_TYPE,
    depthBuffer: true,
    stencilBuffer: false,
  });
  // 深度纹理：给合成 pass 做屏幕空间 AO 与风格化描边
  const depthTexture = new THREE.DepthTexture(Math.max(1, size.x), Math.max(1, size.y));
  rtScene.depthTexture = depthTexture;
  // 场景 RT 保持线性（不在这里做 sRGB 编码），合成 pass 里统一处理
  rtScene.texture.colorSpace = THREE.LinearSRGBColorSpace;

  const bw = Math.max(1, Math.round(size.x / 4));
  const bh = Math.max(1, Math.round(size.y / 4));
  const mkRT = () => new THREE.WebGLRenderTarget(bw, bh, {
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    type: RT_TYPE,
    depthBuffer: false,
    stencilBuffer: false,
  });
  const rtBright = mkRT();
  const rtBlurA = mkRT();
  const rtBlurB = mkRT();

  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), null);
  const quadScene = new THREE.Scene();
  quadScene.add(quad);
  const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);

  const brightMat = new THREE.ShaderMaterial({
    uniforms: { tScene: { value: null }, uThreshold: { value: 1.5 } },
    vertexShader: VERT,
    fragmentShader: BRIGHT_FRAG,
    depthTest: false,
    depthWrite: false,
  });
  const blurMat = new THREE.ShaderMaterial({
    uniforms: { tSrc: { value: null }, uDir: { value: new THREE.Vector2() } },
    vertexShader: VERT,
    fragmentShader: BLUR_FRAG,
    depthTest: false,
    depthWrite: false,
  });

  const tn = {
    exposure: 1.0,
    bloom: 0.22,
    saturation: 1.05,
    contrast: 1.06,
    vignette: 0.24,
    grain: 0.006,
    aberration: 0.0018,
    ao: 0.7,
    edge: 0.42,
    ...(opts.tone || {}),
  };
  const compositeMat = new THREE.ShaderMaterial({
    uniforms: {
      tScene: { value: null },
      tBloom: { value: null },
      uResolution: { value: new THREE.Vector2(size.x, size.y) },
      uTexel: { value: new THREE.Vector2(1 / Math.max(1, size.x), 1 / Math.max(1, size.y)) },
      tDepth: { value: null },
      uNear: { value: 0.1 },
      uFar: { value: 220 },
      uAO: { value: 0.7 },
      uEdge: { value: 0.42 },
      uTime: { value: 0 },
      uBloom: { value: tn.bloom },
      uExposure: { value: tn.exposure },
      uSaturation: { value: tn.saturation },
      uContrast: { value: tn.contrast },
      uVignette: { value: tn.vignette },
      uGrain: { value: tn.grain },
      uAberration: { value: tn.aberration },
    },
    vertexShader: VERT,
    fragmentShader: COMPOSITE_FRAG,
    depthTest: false,
    depthWrite: false,
  });

  const _pass = (mat, target) => {
    quad.material = mat;
    renderer.setRenderTarget(target || null);
    renderer.render(quadScene, quadCam);
  };

  let t = 0;
  let width = size.x;
  let height = size.y;

  return {
    /** 画面里所有"调色"的旋钮；改这里就能整体换气质 */
    setTone(next = {}) {
      Object.assign(tn, next);
      compositeMat.uniforms.uBloom.value = tn.bloom;
      compositeMat.uniforms.uExposure.value = tn.exposure;
      compositeMat.uniforms.uSaturation.value = tn.saturation;
      compositeMat.uniforms.uContrast.value = tn.contrast;
      compositeMat.uniforms.uVignette.value = tn.vignette;
      compositeMat.uniforms.uGrain.value = tn.grain;
      compositeMat.uniforms.uAberration.value = tn.aberration;
      compositeMat.uniforms.uAO.value = tn.ao;
      compositeMat.uniforms.uEdge.value = tn.edge;
    },
    render(scene, camera, dt = 0) {
      t += dt;
      renderer.setRenderTarget(rtScene);
      renderer.clear();
      renderer.render(scene, camera);

      // bloom：高光 → 水平模糊 → 垂直模糊（1/4 分辨率，移动端也扛得住）
      brightMat.uniforms.tScene.value = rtScene.texture;
      _pass(brightMat, rtBright);
      blurMat.uniforms.tSrc.value = rtBright.texture;
      blurMat.uniforms.uDir.value.set(1 / bw, 0);
      _pass(blurMat, rtBlurA);
      blurMat.uniforms.tSrc.value = rtBlurA.texture;
      blurMat.uniforms.uDir.value.set(0, 1 / bh);
      _pass(blurMat, rtBlurB);

      compositeMat.uniforms.tScene.value = rtScene.texture;
      compositeMat.uniforms.tBloom.value = rtBlurB.texture;
      compositeMat.uniforms.tDepth.value = depthTexture;
      compositeMat.uniforms.uNear.value = camera.near;
      compositeMat.uniforms.uFar.value = camera.far;
      compositeMat.uniforms.uTime.value = t;
      _pass(compositeMat, null);
    },
    resize(w, h) {
      width = Math.max(1, Math.round(w));
      height = Math.max(1, Math.round(h));
      rtScene.setSize(width, height);
      const nw = Math.max(1, Math.round(width / 4));
      const nh = Math.max(1, Math.round(height / 4));
      rtBright.setSize(nw, nh);
      rtBlurA.setSize(nw, nh);
      rtBlurB.setSize(nw, nh);
      compositeMat.uniforms.uResolution.value.set(width, height);
      compositeMat.uniforms.uTexel.value.set(1 / width, 1 / height);
    },
    dispose() {
      rtScene.dispose();
      rtBright.dispose();
      rtBlurA.dispose();
      rtBlurB.dispose();
      brightMat.dispose();
      blurMat.dispose();
      compositeMat.dispose();
      quad.geometry.dispose();
    },
  };
}
