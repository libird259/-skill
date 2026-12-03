# Hybrid WebGL2 Shaders, Device Geometry & Motion Math Reference

Optimized building blocks upgrading standard 8-bit 2.5D compositing and Three.js device rendering to artifact-free 60fps cinema quality.

---

## 1. Upgraded 16-Bit Silhouette-Guarded 2.5D Plate + Homography Shader

**Why this upgrades 8-bit depth plates**:
- Packing normalized inverse depth into `R` (high byte) + `G` (low byte) yields **65,536 depth steps** instead of 256, eliminating subtle banding shimmer on slow macro slides across brushed metal lids.
- Sampling a 5-tap cross neighborhood and clamping to the nearest foreground depth (`max` inverse depth) prevents background pixels from smearing over foreground button collars or motor shafts during lateral parallax.

```javascript
// Decode 16-bit inverse depth packed into R (high 8 bits) and G (low 8 bits) of _depth16.png
const PLATE_FRAG_16 = /* glsl */ `
varying vec2 st;
uniform sampler2D plate, pressed, zmap, pixels;
uniform float press, zoom, focusInv, displayOn;
uniform vec2 travel, texelSize;
uniform mat3 screenFromUv;

float sampleInvZ(vec2 uv) {
  vec4 enc = texture2D(zmap, clamp(uv, 0.001, 0.999));
  return (enc.r * 255.0 * 256.0 + enc.g * 255.0) / 65535.0;
}

void main() {
  vec2 uv = (st - 0.5) / zoom + 0.5;

  // Foreground-aware 5-tap depth guard to prevent silhouette edge tearing
  float d0 = sampleInvZ(uv);
  float dMax = max(d0, max(
    max(sampleInvZ(uv + vec2(texelSize.x * 2.0, 0.0)), sampleInvZ(uv - vec2(texelSize.x * 2.0, 0.0))),
    max(sampleInvZ(uv + vec2(0.0, texelSize.y * 2.0)), sampleInvZ(uv - vec2(0.0, texelSize.y * 2.0)))
  ));
  float d = mix(d0, dMax, 0.65);

  vec2 move = travel * (0.22 + (d - focusInv) * 1.55);
  float dRefined = sampleInvZ(uv + move);
  vec2 source = clamp(uv + travel * (0.22 + (dRefined - focusInv) * 1.55), 0.001, 0.999);

  vec3 col = texture2D(plate, source).rgb;
  if (press > 0.0001) {
    col = mix(col, texture2D(pressed, source).rgb, press);
  }

  // Exact projective homography for embedded OLED / LCD window
  if (displayOn > 0.5) {
    vec3 h = screenFromUv * vec3(source.x, 1.0 - source.y, 1.0);
    vec2 q = (h.xy / h.z - vec2(0.50, 0.475)) / vec2(0.975, 0.93) + 0.5;
    float m = min(min(q.x, 1.0 - q.x), min(q.y, 1.0 - q.y));
    if (m > 0.0) {
      vec3 leds = texture2D(pixels, vec2(q.x, 1.0 - q.y)).rgb;
      float aa = max(fwidth(q.x), fwidth(q.y)) * 1.15;
      float edge = smoothstep(0.0, aa, m);
      // Preserve 7.5% studio glass reflection over recessed emissive pixels
      vec3 panel = vec3(0.009, 0.017, 0.022) + col * 0.075 + pow(leds, vec3(0.46)) * 0.88;
      col = mix(col, panel, edge);
    }
  }
  gl_FragColor = vec4(col, 1.0);
}
`;

// Compute inverse projective homography mapping normalized plate UV -> [0,1]^2 display UV
export function retinaHomography(corners, [W, H]) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = corners.map(p => [p[0] / W, p[1] / H]);
  const a = x1 - x2, b = x3 - x2, c = y1 - y2, d = y3 - y2;
  const ex = x0 - x1 + x2 - x3, ey = y0 - y1 + y2 - y3;
  const det = a * d - b * c;
  const g = (ex * d - b * ey) / det;
  const h = (a * ey - ex * c) / det;
  return new THREE.Matrix3().set(
    x1 - x0 + g * x1, x3 - x0 + h * x3, x0,
    y1 - y0 + g * y1, y3 - y0 + h * y3, y0,
    g, h, 1
  ).invert();
}
```

---

## 2. Artifact-Free Rounded Bezel & Screen Shader (Fixes Corner Triangulation Glitches)

Never cut sharp inner screen holes with low-segment `ExtrudeGeometry` booleans (which cause dark corner triangle artifacts on Studio Displays or iPhones). Instead:
1. Extrude a solid outer rounded chassis with `curveSegments: 32`, `bevelEnabled: true`, `bevelSegments: 5`.
2. Place a single flat `PlaneGeometry` at `z = frontFaceZ + 0.003` (`polygonOffset: true, polygonOffsetFactor: -1`) and clip both the black bezel margin and rounded active display cleanly in the fragment shader using an **exact 2D Rounded Box SDF**:

```glsl
float sdRoundBox(vec2 p, vec2 b, float r) {
  vec2 q = abs(p) - b + r;
  return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}

// Inside display fragment shader (vUv in [0,1]^2, aspect = width/height):
vec2 p = (vUv - 0.5) * vec2(uAspect, 1.0);
float dOuter = sdRoundBox(p, vec2(uAspect * 0.5, 0.5), uOuterRadius);
float dActive = sdRoundBox(p, vec2(uAspect * 0.5 - uBezel, 0.5 - uBezel), max(0.004, uOuterRadius - uBezel));
if (dOuter > 0.0) discard;
float screenMask = 1.0 - smoothstep(-fwidth(dActive), fwidth(dActive), dActive);
vec3 uiColor = texture2D(uScreenTex, vUv).rgb;
// Diagonal subtle glass sheen sweep
float sheen = exp(-18.0 * pow((vUv.x * 0.65 + vUv.y * 0.35) - uSheenPos, 2.0)) * uSheenStrength;
vec3 finalRgb = mix(vec3(0.006, 0.007, 0.009), uiColor, screenMask) + sheen;
```

---

## 3. Apple Spring Solver & Angular-Velocity Shutter Blur

### Critically-Damped Spring (`WWDC23 Animate with Springs`)
Use critically-damped springs (`zeta = 1.0`, `response = 0.42–0.58s`) for UI landings and multi-phone fanning, and quintic smootherstep (`x^3 * (x * (6x - 15) + 10)`) for camera tracks:

```javascript
export function appleSpring(t, duration = 0.52, bounce = 0.0) {
  if (t <= 0) return 0;
  const omega = (2 * Math.PI) / duration;
  const zeta = 1 - bounce; // bounce = 0 -> critically damped (no overshoot)
  if (zeta >= 0.999) {
    return 1 - (1 + omega * t) * Math.exp(-omega * t);
  }
  const wd = omega * Math.sqrt(1 - zeta * zeta);
  return 1 - Math.exp(-zeta * omega * t) * (Math.cos(wd * t) + ((zeta * omega) / wd) * Math.sin(wd * t));
}

// Central-difference angular velocity (rad/s) at 60fps for clean directional shutter blur:
export function angularSpeed(rotFn, t) {
  return (rotFn(t + 1 / 120) - rotFn(t - 1 / 120)) * 60;
}
```

### Reusable Linear Dolly / Slider Solver (Vertical Screen Track / Hardware Glide / Linear Push-In)
For consecutive controls on the **same fixed 3D device** (or lateral/diagonal detail sweeps), translate the **real 3D camera** along a single straight vector with **fixed FOV** and **fixed orientation** (`C2` ease-in → exact constant-speed mid-cruise → `C2` ease-out). Never simulate a slider by shifting a 2D screenshot texture, scaling a crop, or replaying a device entrance animation:

```javascript
// C2-smooth ease-in -> exact constant-velocity linear cruise -> C2 ease-out in [0, 1]
export function evalLinearDolly(u, ramp = 0.22) {
  const x = Math.max(0, Math.min(1, u));
  const r = Math.max(0.01, Math.min(0.49, ramp));
  const norm = 1 - r;
  if (x < r) return (0.5 * (x - (r / Math.PI) * Math.sin((Math.PI * x) / r))) / norm;
  if (x <= 1 - r) return (0.5 * r + (x - r)) / norm;
  const v = 1 - x;
  return 1 - (0.5 * (v - (r / Math.PI) * Math.sin((Math.PI * v) / r))) / norm;
}

// Keep 3D phone/device FIXED; slide the camera parallel to the screen plane (fixed FOV & rotation)
export function applyLinearDollyCamera(camera, p0, p1, fixedLookDir, u, ramp = 0.22) {
  const s = evalLinearDolly(u, ramp);
  const pos = p0.clone().lerp(p1, s);
  camera.position.copy(pos);
  camera.lookAt(pos.clone().add(fixedLookDir)); // Constant orientation across the entire track!
}
```

### Clean 9-Tap Shutter Blur (Zero Chromatic Fringe Overload)
Keep chromatic aberration at **`0.0` (off)** or `<= 0.00025` during spins! Real high-speed cinema lenses produce smooth Gaussian-weighted directional blur proportional to angular velocity (`min(0.0014, abs(omega) * 0.00007)`), NOT neon green/magenta separation.

---

## 4. Crisp Apple-Style Typography Helper (Canvas2D Overlay)

```javascript
export function drawAppleType(ctx, text, x, y, {
  size = 64,
  weight = 700,
  color = '#f5f5f7',
  align = 'left',
  tracking = size >= 96 ? '-0.035em' : '-0.018em'
} = {}) {
  ctx.save();
  ctx.textAlign = align;
  ctx.textBaseline = 'alphabetic';
  if ('letterSpacing' in ctx) ctx.letterSpacing = tracking;
  if ('fontVariantNumeric' in ctx) ctx.fontVariantNumeric = 'tabular-nums';
  ctx.font = `${weight} ${size}px -apple-system, "SF Pro Display", "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Segoe UI Variable Display", sans-serif`;
  ctx.fillStyle = color;
  ctx.fillText(text, x, y);
  ctx.restore();
}
```
