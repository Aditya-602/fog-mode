/* The foggy platform. Everything is built in code: no models to download.

   Axes: x across the tracks, y up, z along them. Train 1 runs on x = -6 and
   arrives towards +z. Train 2 stands on x = +6 and leaves towards -z, so a
   missed connection is a pair of tail lamps sinking into the fog.

   The page sets targets (camera, fog, train positions, signal). Each frame
   eases the current values towards them, so nothing ever jumps. */
import * as THREE from "./vendor/three-0.187.0.js";

const { mergeGeometries } = THREE;
const FOG = new THREE.Color("#50677a");
const LAMP = { SAFE: "#18e05a", AT_RISK: "#ffb01f", MISSED: "#ff3b30" };
const ARRIVED_Z = -4;

/* ---------- small helpers ---------- */

let seed = 7;
const rnd = (a = 0, b = 1) => { seed = (seed * 16807) % 2147483647; return a + (b - a) * (seed / 2147483647); };
const lerp = (a, b, t) => a + (b - a) * t;
const smooth = t => t * t * (3 - 2 * t);
const ease = (current, target, dt, tau) => lerp(current, target, 1 - Math.exp(-dt / tau));

function canvasTexture(w, h, draw, { colour = true, repeat } = {}) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  draw(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  if (colour) t.colorSpace = THREE.SRGBColorSpace;
  if (repeat) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(...repeat); }
  t.anisotropy = 8;
  return t;
}
const std = (color, roughness = .7, metalness = 0, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness, metalness, ...extra });
const box = (w, h, d, x = 0, y = 0, z = 0) => new THREE.BoxGeometry(w, h, d).translate(x, y, z);
const add = (parent, geometry, material, x = 0, y = 0, z = 0) => {
  const m = new THREE.Mesh(geometry, material); m.position.set(x, y, z); parent.add(m); return m;
};

/* ---------- trains ---------- */

const HALF = 1.6, FLOOR = 1.1, EAVE = 3.35, ROOF = 4.12;

function carShape() {
  const s = new THREE.Shape();
  s.moveTo(-HALF, FLOOR); s.lineTo(-HALF, EAVE);
  s.bezierCurveTo(-HALF, 3.85, -.95, ROOF, 0, ROOF);
  s.bezierCurveTo(.95, ROOF, HALF, 3.85, HALF, EAVE);
  s.lineTo(HALF, FLOOR); s.closePath();
  return s;
}

function bogieGeometry(offsets) {
  const parts = [];
  for (const z of offsets) {
    parts.push(box(2.3, .34, 3.1, 0, .62, z), box(.18, .5, 2.6, -1.18, .6, z), box(.18, .5, 2.6, 1.18, .6, z));
    for (const a of [-1.1, 1.1]) for (const x of [-.82, .82])
      parts.push(new THREE.CylinderGeometry(.46, .46, .16, 20).rotateZ(Math.PI / 2).translate(x, .5, z + a));
  }
  parts.push(box(2.4, .5, 5.5, 0, .82, 0), box(.5, .3, 23.2, 0, .9, 0));
  return mergeGeometries(parts);
}

const COACH = 22, PITCH = 22.9;

/* One drawing gives both the painted side and its glowing windows. */
function coachSide({ body, band, trim, warm }) {
  const layout = (g, w, h, lit) => {
    if (!lit) {
      g.fillStyle = body; g.fillRect(0, 0, w, h);
      g.fillStyle = band; g.fillRect(0, h * .2, w, h * .47);
      g.fillStyle = trim; g.fillRect(0, h * .17, w, h * .03); g.fillRect(0, h * .67, w, h * .03);
      g.globalAlpha = .1; g.fillStyle = "#000";
      for (let y = h * .74; y < h; y += 9) g.fillRect(0, y, w, 2);
      const dirt = g.createLinearGradient(0, h * .6, 0, h); dirt.addColorStop(0, "#0000"); dirt.addColorStop(1, "#1c1611");
      g.globalAlpha = .55; g.fillStyle = dirt; g.fillRect(0, h * .6, w, h * .4); g.globalAlpha = 1;
    } else { g.fillStyle = "#000"; g.fillRect(0, 0, w, h); }
    const n = 11, x0 = w * .085, step = (w - 2 * x0) / n;
    for (let i = 0; i < n; i++) {
      const x = x0 + i * step + step * .12, ww = step * .76, y = h * .25, hh = h * .36;
      const on = (i * 7 + 3) % 11 > 1;
      if (!lit) { g.fillStyle = "#b9c2c6"; g.beginPath(); g.roundRect(x - 5, y - 5, ww + 10, hh + 10, 12); g.fill(); }
      g.fillStyle = lit ? (on ? warm : "#141a20") : "#10171d";
      g.beginPath(); g.roundRect(x, y, ww, hh, 8); g.fill();
      if (lit && on) {
        g.fillStyle = "#0009"; g.fillRect(x, y, ww * .13, hh);            // curtain
        if (i % 3) { const cx = x + ww * (i % 2 ? .4 : .68);              // passenger
          g.fillStyle = "#160d06"; g.beginPath(); g.arc(cx, y + hh * .56, hh * .17, 0, 7); g.fill();
          g.beginPath(); g.ellipse(cx, y + hh * 1.02, hh * .36, hh * .33, 0, 0, 7); g.fill(); }
      }
    }
    for (const x of [w * .022, w * .942]) {                              // doors
      if (!lit) { g.fillStyle = trim; g.fillRect(x, h * .17, w * .036, h * .78); g.fillStyle = body; g.fillRect(x + 4, h * .19, w * .036 - 8, h * .74); }
      g.fillStyle = lit ? warm : "#10171d"; g.fillRect(x + w * .009, h * .27, w * .018, h * .24);
    }
  };
  return new THREE.MeshStandardMaterial({
    map: canvasTexture(2048, 230, (g, w, h) => layout(g, w, h, false)),
    emissiveMap: canvasTexture(2048, 230, (g, w, h) => layout(g, w, h, true)),
    emissive: "#ffffff", emissiveIntensity: 1.25, roughness: .42, metalness: .25,
  });
}

function endFace(geometry) { // map the face's own coordinates to 0..1
  const p = geometry.attributes.position, uv = geometry.attributes.uv;
  for (let i = 0; i < p.count; i++) uv.setXY(i, (p.getX(i) + HALF) / (2 * HALF), (p.getY(i) - FLOOR) / (ROOF - FLOOR));
  return geometry;
}

function buildCoaches(livery, count) {
  const group = new THREE.Group(), shape = carShape();
  const body = new THREE.ExtrudeGeometry(shape, { depth: COACH, bevelEnabled: false, curveSegments: 10 }).translate(0, 0, -COACH / 2);
  const side = mergeGeometries([
    new THREE.PlaneGeometry(COACH, EAVE - FLOOR).rotateY(Math.PI / 2).translate(HALF + .012, (EAVE + FLOOR) / 2, 0),
    new THREE.PlaneGeometry(COACH, EAVE - FLOOR).rotateY(-Math.PI / 2).translate(-HALF - .012, (EAVE + FLOOR) / 2, 0),
  ]);
  const roofKit = mergeGeometries([-8, 8].map(z => box(1.9, .26, 3, 0, ROOF + .04, z))
    .concat([-4, -1.3, 1.3, 4].map(z => box(.5, .16, .5, 0, ROOF + .04, z))));
  const gangway = box(1.5, 2.3, PITCH - COACH + .1, 0, 2.35, PITCH / 2);
  const bogies = bogieGeometry([-7.4, 7.4]);
  const paint = std(livery.roof, .55, .3), dark = std("#14181b", .8, .3), sideMat = coachSide(livery);
  for (let i = 0; i < count; i++) {
    const car = new THREE.Group(); car.position.z = -i * PITCH;
    add(car, body, paint); add(car, side, sideMat); add(car, roofKit, dark); add(car, bogies, dark);
    if (i) add(car, gangway, dark);
    group.add(car);
  }
  return group;
}

function buildLocomotive() {
  const loco = new THREE.Group();
  // Side profile in (z, y), extruded across the width.
  const s = new THREE.Shape();
  s.moveTo(-9.6, 1.15); s.lineTo(-9.6, 3.95); s.lineTo(8.35, 3.95); s.quadraticCurveTo(8.9, 3.95, 9.1, 3.6);
  s.lineTo(9.72, 2.5); s.quadraticCurveTo(9.95, 2.3, 9.95, 2.05); s.lineTo(9.85, 1.15); s.closePath();
  const shell = new THREE.ExtrudeGeometry(s, { depth: 2.9, bevelSize: .13, bevelThickness: .13, bevelSegments: 4, curveSegments: 8 })
    .rotateY(-Math.PI / 2).translate(1.45, 0, 0);
  const white = std("#e3e2dc", .34, .25), red = std("#b3151b", .36, .3), dark = std("#12171a", .7, .4);
  add(loco, shell, white);
  const sideMap = canvasTexture(2048, 290, (g, w, h) => {
    g.fillStyle = "#e3e2dc"; g.fillRect(0, 0, w, h);
    g.fillStyle = "#b3151b"; g.fillRect(0, h * .47, w, h * .3); g.fillRect(0, h * .4, w, h * .03);
    g.fillStyle = "#4a5156";
    for (let i = 0; i < 6; i++) { const x = w * (.2 + i * .105); g.fillRect(x, h * .1, w * .08, h * .24);
      g.fillStyle = "#262c30"; for (let y = h * .12; y < h * .33; y += 9) g.fillRect(x + 4, y, w * .08 - 8, 4); g.fillStyle = "#4a5156"; }
    g.fillStyle = "#fff"; g.font = "700 64px Archivo, sans-serif"; g.textBaseline = "middle"; g.fillText("30277", w * .43, h * .63);
    g.fillStyle = "#151b20"; for (const x of [.045, .9]) { g.beginPath(); g.roundRect(w * x, h * .1, w * .05, h * .3, 8); g.fill(); }
  });
  const sideMat = new THREE.MeshStandardMaterial({ map: sideMap, roughness: .36, metalness: .25 });
  const L = 18.2;
  add(loco, mergeGeometries([
    new THREE.PlaneGeometry(L, 2.6).rotateY(Math.PI / 2).translate(1.592, 2.55, -.5),
    new THREE.PlaneGeometry(L, 2.6).rotateY(-Math.PI / 2).translate(-1.592, 2.55, -.5),
  ]), sideMat);

  const tilt = Math.atan2(.62, 1.1), glass = std("#0a1218", .06, .6);
  const front = new THREE.Group(); front.position.set(0, 3.05, 9.56); front.rotation.x = -tilt; loco.add(front);
  for (const x of [-.72, .72]) add(front, new THREE.RoundedBoxGeometry(1.26, .92, .08, 3, .04), glass, x, .04, .02);
  for (const x of [-.72, .72]) { const wiper = add(front, box(.03, .7, .03), dark, x, -.05, .08); wiper.rotation.z = .5; }
  add(loco, new THREE.RoundedBoxGeometry(3.0, .62, .12, 3, .05), red, 0, 1.95, 10.04);
  const label = canvasTexture(512, 100, (g, w, h) => { g.clearRect(0, 0, w, h); g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle";
    g.font = "800 62px Archivo, sans-serif"; g.fillText("30277", w / 2, h / 2); });
  add(loco, new THREE.PlaneGeometry(1.5, .3), new THREE.MeshStandardMaterial({ map: label, transparent: true }), 0, 1.95, 10.115);
  add(loco, new THREE.RoundedBoxGeometry(.95, .42, .5, 3, .08), white, 0, 3.98, 8.75);
  const lens = new THREE.MeshBasicMaterial({ color: new THREE.Color("#fff2d2").multiplyScalar(4), fog: false });
  const lampGeo = new THREE.CircleGeometry(.145, 24);
  for (const x of [-.22, .22]) add(loco, lampGeo, lens, x, 3.98, 9.01);
  for (const x of [-1.12, 1.12]) add(loco, lampGeo, lens, x, 1.98, 10.12);
  // Buffers, coupler and the rail guard.
  for (const x of [-.9, .9]) { const b = add(loco, new THREE.CylinderGeometry(.09, .09, .5, 14).rotateX(Math.PI / 2), dark, x, 1.22, 10.15);
    add(b, new THREE.CylinderGeometry(.24, .24, .07, 22).rotateX(Math.PI / 2), dark, 0, 0, .26); }
  add(loco, box(.3, .34, .6), dark, 0, 1.1, 10.15);
  const guard = add(loco, box(2.8, .6, .12), std("#d8a300", .6, .2), 0, .6, 9.95); guard.rotation.x = .25;
  add(loco, bogieGeometry([-6, 6]), dark);
  // Roof gear and a raised pantograph.
  add(loco, mergeGeometries([box(1.6, .3, 4, 0, 4.2, 3), box(1.4, .36, 3, 0, 4.22, -1.6)]), dark);
  const arm = (y, z, len, rot) => { const a = add(loco, box(.07, len, .07), dark, 0, y, z); a.rotation.x = rot; };
  arm(4.75, -6.6, 1.5, .8); arm(5.65, -6.6, 1.45, -.8); add(loco, box(1.7, .06, .16), dark, 0, 6.14, -7.1);
  return loco;
}

/* ---------- station ---------- */

function buildStation(scene) {
  const steel = std("#2a353d", .6, .55), dark = std("#1a2227", .8, .3);
  const gravel = canvasTexture(512, 512, (g, w, h) => {
    g.fillStyle = "#4c5051"; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 9000; i++) { const v = rnd(38, 130) | 0; g.fillStyle = `rgb(${v},${v + 2},${v + 5})`; g.fillRect(rnd(0, w), rnd(0, h), rnd(2, 7), rnd(2, 6)); }
  }, { repeat: [140, 160] });
  const ground = add(scene, new THREE.PlaneGeometry(420, 480).rotateX(-Math.PI / 2), new THREE.MeshLambertMaterial({ color: "#aeb7ba", map: gravel }), 0, 0, -190);
  ground.renderOrder = -1;

  // Tracks
  const railMat = std("#a7b4bb", .28, .9), rails = [], sleepers = [];
  for (const t of [-6, 6, -13.5]) {
    for (const x of [-.84, .84]) rails.push(box(.08, .16, 480, t + x, .3, -190));
    for (let z = 40; z > -200; z -= .68) sleepers.push([t, z]);
  }
  add(scene, mergeGeometries(rails), railMat);
  const ties = new THREE.InstancedMesh(box(2.7, .2, .26), std("#6d7275", .95), sleepers.length), m = new THREE.Matrix4();
  sleepers.forEach(([x, z], i) => ties.setMatrixAt(i, m.makeTranslation(x, .12, z)));
  scene.add(ties);

  // Platform: damp paving that catches the lamps, with a yellow safety line.
  const paving = canvasTexture(512, 512, (g, w, h) => {
    for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) { const v = rnd(98, 128) | 0; g.fillStyle = `rgb(${v},${v},${v - 3})`; g.fillRect(x * 64, y * 64, 63, 63); }
  }, { repeat: [1.6, 36] });
  const wet = canvasTexture(256, 256, (g, w, h) => {
    g.fillStyle = "#b0b0b0"; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 40; i++) { const r = rnd(12, 46), x = rnd(0, w), y = rnd(0, h), k = g.createRadialGradient(x, y, 0, x, y, r);
      k.addColorStop(0, "#2a2a2a"); k.addColorStop(1, "#2a2a2a00"); g.fillStyle = k; g.fillRect(0, 0, w, h); }
  }, { colour: false, repeat: [1, 22] });
  add(scene, box(8.2, 1, 190, 0, .5, -85), std("#70777a", .9));
  add(scene, new THREE.PlaneGeometry(8.2, 190).rotateX(-Math.PI / 2), std("#b9c0c2", 1, .05, { map: paving, roughnessMap: wet }), 0, 1.004, -85);
  add(scene, mergeGeometries([-3.3, 3.3].map(x => box(.34, .012, 190, x, 1.012, -85))), std("#e2ac12", .7));

  // Canopy with tube lights and a festive garland
  const posts = [], roof = [], tubes = [], bulbs = [];
  for (let z = -17; z > -150; z -= 11) {
    posts.push(box(.26, 4.1, .26, 0, 3.05, z));
    for (const s of [-1, 1]) { posts.push(box(4, .14, .16).rotateZ(s * .12).translate(s * 2, 5.28, z)); tubes.push(box(.1, .07, 2.6, s * 1.75, 4.98, z - 5.5)); }
    for (const s of [-1, 1]) for (let i = 0; i < 24; i++) { const u = i / 24; bulbs.push([s * 3.9, 5.36 - Math.sin(u * Math.PI) * .55, z - u * 11]); }
  }
  for (const s of [-1, 1]) roof.push(box(4.3, .1, 138).rotateZ(s * .12).translate(s * 2.1, 5.42, -83));
  add(scene, mergeGeometries(posts), steel); add(scene, mergeGeometries(roof), std("#47555d", .75, .2));
  add(scene, mergeGeometries(tubes), new THREE.MeshBasicMaterial({ color: new THREE.Color("#ffd9a0").multiplyScalar(2.6) }));
  const garland = new THREE.InstancedMesh(new THREE.SphereGeometry(.05, 8, 6), new THREE.MeshBasicMaterial({ color: new THREE.Color("#ffc46b").multiplyScalar(2.6) }), bulbs.length);
  bulbs.forEach((p, i) => garland.setMatrixAt(i, m.makeTranslation(...p))); scene.add(garland);

  // Benches
  const bench = [];
  for (const z of [-22, -33, -44, -55]) for (const x of [-1.1, 1.1]) bench.push(box(.5, .08, 2.2, x, 1.48, z), box(.08, .5, 2.2, x - Math.sign(x) * .25, 1.78, z), box(.4, .46, .08, x, 1.24, z - .8), box(.4, .46, .08, x, 1.24, z + .8));
  add(scene, mergeGeometries(bench), std("#7d2f25", .6, .2));

  // Footbridge: the change itself
  const bridge = [box(34, .3, 3, 0, 7.5, -62), box(34, .16, 3.4, 0, 10.4, -62)];
  for (const z of [-60.5, -63.5]) {
    bridge.push(box(34, .12, .1, 0, 8.7, z));
    for (let x = -17; x <= 17; x += 2) { bridge.push(box(.1, 2.9, .1, x, 8.95, z)); bridge.push(box(.06, 2.3, .06).rotateZ(x % 4 ? .95 : -.95).translate(x + 1, 8.1, z)); }
    for (const x of [-16.5, -9.6, 9.6, 16.5]) bridge.push(box(.36, 7.5, .36, x, 3.75, z));
  }
  bridge.push(box(2.4, .25, 14).rotateX(.5).translate(0, 4.25, -69.5));
  add(scene, mergeGeometries(bridge), steel);

  // Overhead line
  const wires = [];
  for (let z = -8; z > -220; z -= 36) for (const s of [-1, 1]) {
    wires.push(box(.26, 8, .26, s * 10.1, 4, z), box(4.6, .1, .1, s * 7.9, 7.2, z), box(3.8, .07, .07).rotateZ(s * -.32).translate(s * 8.2, 6.6, z));
  }
  for (const x of [-6, 6]) wires.push(box(.03, .03, 300, x, 6.18, -110), box(.03, .03, 300, x, 6.95, -110));
  add(scene, mergeGeometries(wires), dark);

  // Bare winter trees, a soft edge to the world
  const limbs = [];
  const grow = (x, y, z, len, ax, az, d) => {
    const g = new THREE.CylinderGeometry(.035 * d, .055 * d, len, 5).translate(0, len / 2, 0).rotateX(ax).rotateZ(az).translate(x, y, z);
    limbs.push(g); if (d <= 1) return;
    const up = new THREE.Vector3(0, len, 0).applyEuler(new THREE.Euler(ax, 0, 0)).applyAxisAngle(new THREE.Vector3(0, 0, 1), az);
    for (let i = 0; i < 3; i++) grow(x + up.x, y + up.y, z + up.z, len * rnd(.62, .78), ax + rnd(-.65, .65), az + rnd(-.65, .65), d - 1);
  };
  for (const [x, z] of [[-19, -13], [-23, -34], [-18, -52], [20, -24], [18, -48], [-26, -8]]) grow(x, 0, z, rnd(2.6, 3.6), 0, rnd(-.08, .08), 5);
  add(scene, mergeGeometries(limbs), std("#222b30", 1));
}

function buildSignal(scene) {
  const g = new THREE.Group(); g.position.set(3.35, 1, 1.2); scene.add(g);
  const dark = std("#10161a", .6, .4);
  add(g, new THREE.CylinderGeometry(.075, .09, 3.6, 16), std("#c9d0d3", .5, .4), 0, 1.8, 0);
  add(g, new THREE.RoundedBoxGeometry(.66, 1.86, .26, 4, .12), dark, 0, 3.5, 0);
  const lamps = {};
  for (const [state, at] of [["SAFE", 4.05], ["AT_RISK", 3.5], ["MISSED", 2.95]]) {
    const mat = new THREE.MeshBasicMaterial({ color: "#000", fog: false });
    add(g, new THREE.CircleGeometry(.185, 32), mat, 0, at, .136);
    const hood = add(g, new THREE.CylinderGeometry(.215, .215, .3, 28, 1, true, Math.PI / 2, Math.PI), dark, 0, at, .26);
    hood.rotation.x = Math.PI / 2; hood.material = std("#10161a", .6, .4, { side: THREE.DoubleSide });
    lamps[state] = { mat, colour: new THREE.Color(LAMP[state]), level: state === "SAFE" ? 1 : 0, y: at };
  }
  const light = new THREE.PointLight("#fff", 0, 16, 1.6); light.position.set(0, 3.5, 1); g.add(light);
  return { group: g, lamps, light };
}

/* The yellow name board every Indian station has. */
function buildBoard(scene) {
  const g = new THREE.Group(); g.position.set(-1.5, 1, -8.5); g.rotation.y = .1; scene.add(g);
  const post = std("#30383c", .6, .4);
  for (const x of [-2, 2]) add(g, box(.14, 2.9, .14), post, x, 1.45, -.08);
  add(g, box(4.9, 1.75, .1), post, 0, 2.1, -.07);
  const canvas = document.createElement("canvas"); canvas.width = 1024; canvas.height = 350;
  const map = new THREE.CanvasTexture(canvas); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 8;
  add(g, new THREE.PlaneGeometry(4.8, 1.65), new THREE.MeshStandardMaterial({ map, roughness: .5, emissive: "#fff", emissiveMap: map, emissiveIntensity: .2 }), 0, 2.1, 0);
  return (hindi, english) => {
    const c = canvas.getContext("2d");
    c.fillStyle = "#f6c015"; c.fillRect(0, 0, 1024, 350); c.strokeStyle = "#14110a"; c.lineWidth = 8; c.strokeRect(14, 14, 996, 322);
    c.fillStyle = "#14110a"; c.textAlign = "center"; c.textBaseline = "middle";
    const fit = (text, weight, size, y, family) => { do { c.font = `${weight} ${size}px ${family}`; size -= 4; } while (c.measureText(text).width > 920 && size > 20); c.fillText(text, 512, y); };
    if (hindi) fit(hindi, 700, 124, 124, "'Kohinoor Devanagari', 'Noto Sans Devanagari', 'Nirmala UI', sans-serif");
    fit(english.toUpperCase(), 750, hindi ? 92 : 130, hindi ? 252 : 178, "Archivo, sans-serif");
    map.needsUpdate = true;
  };
}

/* ---------- light in fog ---------- */

const glowMap = () => canvasTexture(256, 256, (g, w) => {
  const r = g.createRadialGradient(128, 128, 0, 128, 128, 128);
  r.addColorStop(0, "#ffffff"); r.addColorStop(.12, "#ffffffb0"); r.addColorStop(.4, "#ffffff2e"); r.addColorStop(1, "#ffffff00");
  g.fillStyle = r; g.fillRect(0, 0, w, w);
});

function beam() { // a headlight cone that fades with distance and at its edges
  const len = 34, geo = new THREE.CylinderGeometry(.16, 3.4, len, 40, 1, true).translate(0, -len / 2, 0).rotateX(-Math.PI / 2);
  return new THREE.Mesh(geo, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    uniforms: { power: { value: .2 } },
    vertexShader: `varying float d; varying vec3 n, v; void main(){ d = uv.y; vec4 p = modelViewMatrix * vec4(position,1.); v = normalize(-p.xyz); n = normalize(normalMatrix * normal); gl_Position = projectionMatrix * p; }`,
    fragmentShader: `uniform float power; varying float d; varying vec3 n, v; void main(){ float edge = pow(clamp(abs(dot(normalize(n + 1e-5), normalize(v + 1e-5))), 0., 1.), 2.2); gl_FragColor = vec4(vec3(1.,.9,.7) * edge * pow(clamp(d, 0., 1.), 2.4) * power, 1.); }`,
  }));
}

function buildFogBanks(scene, count) {
  const map = canvasTexture(256, 256, (g, w) => {
    for (let i = 0; i < 46; i++) { const a = rnd(0, 6.28), d = rnd(0, 62), x = 128 + Math.cos(a) * d * 1.1, y = 128 + Math.sin(a) * d * .62, r = rnd(24, 62), k = g.createRadialGradient(x, y, 0, x, y, r);
      k.addColorStop(0, "rgba(255,255,255,.13)"); k.addColorStop(1, "rgba(255,255,255,0)"); g.fillStyle = k; g.fillRect(0, 0, w, w); }
  });
  const banks = [];
  for (let i = 0; i < count; i++) {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map, color: "#a9bac6", transparent: true, depthWrite: false, opacity: 0, fog: false }));
    const size = rnd(16, 34); s.scale.set(size * 1.7, size * .62, 1);
    s.position.set(rnd(-26, 26), rnd(.8, 4.6), lerp(-3, -105, i / count)); s.material.rotation = rnd(-.1, .1);
    scene.add(s); banks.push({ s, speed: rnd(.25, .8) * (i % 2 ? 1 : -1), base: rnd(.35, .8) });
  }
  return banks;
}

function buildFrost(scene, count) {
  const p = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) p.set([rnd(-16, 16), rnd(0, 7), rnd(-34, 14)], i * 3);
  const geo = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(p, 3));
  const mat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, uniforms: { t: { value: 0 }, px: { value: 1 } },
    vertexShader: `uniform float t, px; varying float a; void main(){ vec3 p = position; float k = fract(sin(dot(position.xz, vec2(12.9, 78.2))) * 43758.5);
      p.y = mod(p.y - t * (.16 + k * .24), 7.); p.x += sin(t * .35 + k * 40.) * .8; vec4 m = modelViewMatrix * vec4(p, 1.);
      a = smoothstep(0., 2.5, -m.z) * smoothstep(34., 8., -m.z) * (.25 + k * .5); gl_PointSize = px * (16. + k * 22.) / max(1., -m.z); gl_Position = projectionMatrix * m; }`,
    fragmentShader: `varying float a; void main(){ float d = length(gl_PointCoord - .5); gl_FragColor = vec4(.93, .97, 1., a * smoothstep(.5, .1, d)); }`,
  });
  const points = new THREE.Points(geo, mat); points.frustumCulled = false; scene.add(points);
  return mat.uniforms;
}

const FINISH = { // vignette, film grain and a little lift, in one pass
  uniforms: { tDiffuse: { value: null }, t: { value: 0 } },
  vertexShader: `varying vec2 u; void main(){ u = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
  fragmentShader: `uniform sampler2D tDiffuse; uniform float t; varying vec2 u; void main(){ vec4 c = texture2D(tDiffuse, u); vec2 q = u - .5;
    c.rgb *= 1. - dot(q, q) * .85; float n = fract(sin(dot(gl_FragCoord.xy + t * 61., vec2(12.9898, 78.233))) * 43758.5453); c.rgb += (n - .5) * .028; gl_FragColor = c; }`,
};

/* ---------- camera positions ---------- */

// cam, look: [x, y, z]. *N variants are for tall, narrow screens.
const SHOTS = [
  { cam: [-11.6, 1.75, 11.5], look: [-9.2, 3.3, -8], camN: [-9.6, 1.8, 14], lookN: [-6.6, 4.2, -6], fog: .0155, t1: -1, t2: 0, lamp: "SAFE" },
  { cam: [-1.5, 13.5, 25], look: [-1, 1.5, -16], camN: [0, 17, 33], lookN: [0, 3.4, -14], fog: .0125, t1: -8, t2: 0, lamp: "SAFE" },
  { cam: [-3.6, 2.75, 3], look: [-9.5, 3.1, -30], camN: [-3.6, 2.9, 4], lookN: [-6, 1.6, -30], fog: .031, t1: -50, t2: 0, lamp: "AT_RISK" },
  { cam: [1.9, 3, 10.5], look: [3.2, 3.4, -24], camN: [2.6, 3, 13], lookN: [4.8, 4.6, -24], fog: .0185, t1: -60, t2: -34, lamp: "MISSED" },
  { cam: [.9, 2.7, .6], look: [1.2, 2.9, -14], camN: [-1.1, 2.9, 6], lookN: [-1.5, 2.2, -14], fog: .019, t1: -120, t2: 0, lamp: "SAFE" },
];
const LIVE = { cam: [.1, 3.1, 13.4], look: [.5, 4.1, -14], camN: [1.35, 3.1, 14.5], lookN: [1.2, 3.1, -14] };
const FOG_FOR = { HIGH: .013, MEDIUM: .0185, LOW: .029 };

/* ---------- engine ---------- */

export function createScene(canvas, { calm = false } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, powerPreference: "high-performance" });
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.12;
  const scene = new THREE.Scene(); scene.background = FOG.clone(); scene.fog = new THREE.FogExp2(FOG, .016);
  const camera = new THREE.PerspectiveCamera(40, 1, .1, 420);
  const narrowNow = () => innerWidth / innerHeight < .85;

  // Reflections: a tiny sky with two warm strips.
  const sky = new THREE.Scene();
  add(sky, new THREE.SphereGeometry(40, 24, 16), new THREE.MeshBasicMaterial({ side: THREE.BackSide, color: "#5c7486" }));
  add(sky, box(60, 1, 60, 0, -14, 0), new THREE.MeshBasicMaterial({ color: "#20282d" }));
  add(sky, box(40, 4, 40, 0, 30, 0), new THREE.MeshBasicMaterial({ color: "#cfdde6" }));
  for (const x of [-14, 14]) add(sky, box(1, 1, 34, x, 10, 0), new THREE.MeshBasicMaterial({ color: new THREE.Color("#ffd6a0").multiplyScalar(5) }));
  const pmrem = new THREE.PMREMGenerator(renderer); scene.environment = pmrem.fromScene(sky, .04).texture; scene.environmentIntensity = .75; pmrem.dispose();

  scene.add(new THREE.HemisphereLight("#b9cfdf", "#2d3236", .9));
  const dawn = new THREE.DirectionalLight("#dbe8f2", .8); dawn.position.set(-20, 26, 18); scene.add(dawn);
  for (const z of [-14, -30]) { const l = new THREE.PointLight("#ffcf90", 60, 26, 1.8); l.position.set(0, 4.9, z); scene.add(l); }

  buildStation(scene);
  const signal = buildSignal(scene), setBoard = buildBoard(scene);

  const train1 = new THREE.Group(); train1.position.x = -6; scene.add(train1);
  const loco = buildLocomotive(); loco.position.z = -10.2; train1.add(loco);
  const rake1 = buildCoaches({ body: "#9d1f22", band: "#c9ccca", trim: "#5d1214", roof: "#8b9194", warm: "#ffd08a" }, 8);
  rake1.position.z = -32.4; train1.add(rake1);

  const train2 = new THREE.Group(); train2.position.x = 6; scene.add(train2);
  const rake2 = buildCoaches({ body: "#17406b", band: "#1f5a94", trim: "#d8dcdc", roof: "#59656c", warm: "#ffd79b" }, 8);
  rake2.position.z = -11.4; train2.add(rake2);
  // The big yellow X that marks the last vehicle of an Indian train.
  const rear = canvasTexture(512, 484, (g, w, h) => {
    g.fillStyle = "#17406b"; g.fillRect(0, 0, w, h); g.fillStyle = "#0e2744"; g.fillRect(w * .35, h * .2, w * .3, h * .8);
    g.strokeStyle = "#f6c015"; g.lineWidth = 34; g.lineCap = "round"; g.beginPath(); g.moveTo(w * .2, h * .3); g.lineTo(w * .8, h * .84); g.moveTo(w * .8, h * .3); g.lineTo(w * .2, h * .84); g.stroke();
  });
  add(train2, endFace(new THREE.ShapeGeometry(carShape(), 10)), std("#fff", .5, .2, { map: rear, emissive: "#fff", emissiveMap: rear, emissiveIntensity: .12 }), 0, 0, -.37);
  const tailMat = new THREE.MeshBasicMaterial({ color: new THREE.Color("#ff2a1c").multiplyScalar(4), fog: false });
  const glow = glowMap(), flare = (parent, colour, size, x, y, z) => {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: glow, color: colour, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, fog: false }));
    s.scale.setScalar(size); s.position.set(x, y, z); parent.add(s); return s;
  };
  for (const x of [-1.25, 1.25]) add(train2, new THREE.CircleGeometry(.12, 20), tailMat, x, 1.55, -.34);
  const tails = [-1.25, 1.25].map(x => flare(train2, "#ff3a24", 2.6, x, 1.55, -.1));

  const heads = [flare(train1, "#ffe9bd", 8, 0, 3.98, -.9), flare(train1, "#ffe9bd", 4.4, -1.12, 1.98, .15), flare(train1, "#ffe9bd", 4.4, 1.12, 1.98, .15)];
  const beams = [-1.12, 1.12].map(x => { const b = beam(); b.position.set(x, 2, 0); b.rotation.x = .02; train1.add(b); return b; });
  const spot = new THREE.SpotLight("#ffe6b8", 420, 60, .42, .8, 1.6); spot.position.set(0, 3.9, 0); spot.target.position.set(1.5, 0, 26); train1.add(spot, spot.target);
  const signalFlare = flare(signal.group, "#fff", 4.4, 0, 4.05, .4);

  const banks = buildFogBanks(scene, 15), frost = buildFrost(scene, calm ? 0 : 900);

  const composer = new THREE.EffectComposer(renderer, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: 2 }));
  const bloom = new THREE.UnrealBloomPass(new THREE.Vector2(256, 256), .42, .75, .95), finish = new THREE.ShaderPass(FINISH);
  composer.addPass(new THREE.RenderPass(scene, camera)); composer.addPass(bloom); composer.addPass(new THREE.OutputPass()); composer.addPass(finish);

  let ratio = Math.min(devicePixelRatio, 1.5), narrow = narrowNow();
  function resize() {
    narrow = narrowNow(); camera.aspect = innerWidth / innerHeight; camera.fov = narrow ? 56 : 40; camera.updateProjectionMatrix();
    renderer.setPixelRatio(ratio); renderer.setSize(innerWidth, innerHeight, false); composer.setPixelRatio(ratio); composer.setSize(innerWidth, innerHeight);
    bloom.setSize(innerWidth * ratio / 2, innerHeight * ratio / 2); // soft by nature, so half size is plenty
    frost.px.value = ratio;
  }

  const v = a => new THREE.Vector3(...a);
  const cur = { cam: v([-13, 1.5, 17]), look: v(SHOTS[0].look), fog: .05, t1: calm ? -1 : -75, t2: 0, scroll: 0 };
  const mouse = { x: 0, y: 0, sx: 0, sy: 0 };
  let mode = "home", scroll = 0, sheet = 0, live = null, departing = 0, onFrame = null, clock = performance.now(), time = 0, slow = 0, frames = 0, running = true;

  function targets(dt) {
    if (mode === "home") {
      const p = calm ? Math.round(scroll) : scroll, i = Math.min(SHOTS.length - 2, Math.floor(p)), k = smooth(Math.min(1, Math.max(0, p - i)));
      const a = SHOTS[i], b = SHOTS[i + 1], mix = key => v(a[narrow ? key + "N" : key]).lerp(v(b[narrow ? key + "N" : key]), k);
      departing = 0;
      return { cam: mix("cam"), look: mix("look"), fog: lerp(a.fog, b.fog, k), t1: lerp(a.t1, b.t1, k), t2: lerp(a.t2, b.t2, k), lamp: (k < .5 ? a : b).lamp, tau: .32 };
    }
    const cam = v(narrow ? LIVE.camN : LIVE.cam), look = v(narrow ? LIVE.lookN : LIVE.look);
    cam.y += sheet * 3.2; cam.z += sheet * 2; look.y += sheet * .6;
    if (!live) return { cam, look, fog: .02, t1: -120, t2: 0, lamp: "SAFE", tau: .9 };
    const t = live(); // { minutes, departed, state, confidence }
    departing = t.departed ? departing + dt : 0;
    return { cam, look, fog: FOG_FOR[t.confidence], lamp: t.state, tau: .9,
      t1: ARRIVED_Z - 165 * (1 - Math.exp(-Math.max(0, t.minutes) / 24)),
      t2: -Math.min(320, 1.1 * departing * departing) };
  }

  function frame(now) {
    if (!running) return;
    requestAnimationFrame(frame);
    const dt = Math.min(.05, (now - clock) / 1000), real = now - clock; clock = now; time += calm ? 0 : dt;

    // Drop resolution, then bloom, if this device can't keep up.
    if (real < 400 && ++frames > 90) { slow = lerp(slow, real, .04); if (frames > 150 && slow > 24) { frames = 60; slow = 16;
      if (ratio > .75) { ratio = Math.max(.7, ratio * .78); resize(); } else bloom.enabled = false; } }

    const t = targets(dt);
    cur.cam.lerp(t.cam, 1 - Math.exp(-dt / t.tau)); cur.look.lerp(t.look, 1 - Math.exp(-dt / t.tau));
    cur.fog = ease(cur.fog, t.fog, dt, 1.1);
    cur.t1 = ease(cur.t1, t.t1, dt, time < 6 && mode === "home" && scroll < .3 ? 1.25 : mode === "home" ? .5 : 2.4);
    cur.t2 = mode === "trip" && departing ? t.t2 : ease(cur.t2, t.t2, dt, .5);
    mouse.sx = ease(mouse.sx, mouse.x, dt, .6); mouse.sy = ease(mouse.sy, mouse.y, dt, .6);

    scene.fog.density = cur.fog;
    const sway = Math.sin(time * 1.7) * .006;
    train1.position.z = cur.t1; train1.rotation.z = sway; train2.position.z = cur.t2;
    camera.position.copy(cur.cam); camera.position.x += mouse.sx * .55 + Math.sin(time * .23) * .07; camera.position.y += -mouse.sy * .28 + Math.sin(time * .31) * .04;
    camera.lookAt(cur.look);

    // Lamps shine through the fog well past the point where the train is hidden.
    const through = (z, k) => Math.exp(-Math.pow(cur.fog * Math.abs(camera.position.z - z), 1.15) * k);
    const h = through(cur.t1, .62), tail = through(cur.t2, .8), ahead = camera.position.z > cur.t1 + .5 ? 1 : 0, haze = cur.fog / .016;
    heads.forEach((s, i) => { s.material.opacity = h * ahead * (i ? .55 : .8); s.scale.setScalar((i ? 3.6 : 6.2) * (.75 + haze * .42)); });
    tails.forEach(s => { s.material.opacity = tail; });
    beams.forEach(b => { b.material.uniforms.power.value = .13 * h * Math.min(1.8, haze); });

    let lit = null;
    for (const [state, lamp] of Object.entries(signal.lamps)) {
      lamp.level = ease(lamp.level, state === t.lamp ? 1 : 0, dt, .22);
      lamp.mat.color.copy(lamp.colour).multiplyScalar(.05 + lamp.level * 3.4);
      if (!lit || lamp.level > lit.level) lit = lamp;
    }
    signalFlare.position.y = lit.y; signalFlare.material.color.copy(lit.colour); signalFlare.material.opacity = lit.level * .8;
    signalFlare.scale.setScalar(2.6 + haze * 1.3 + Math.sin(time * 2) * .08); signal.light.color.copy(lit.colour); signal.light.intensity = lit.level * 26;

    for (const b of banks) { if (!calm) b.s.position.x += b.speed * dt; if (Math.abs(b.s.position.x) > 34) b.s.position.x *= -.98;
      const near = Math.min(1, Math.max(0, (camera.position.z - b.s.position.z - 4) / 14)); b.s.material.opacity = b.base * near * Math.min(1, cur.fog * 24); }
    frost.t.value = time; finish.uniforms.t.value = time % 10;

    if (mode === "trip" && onFrame) onFrame(project(-6, 4.9, cur.t1 - 1.5), project(6, 4.75, cur.t2 - 2));
    composer.render(dt);
  }
  const point = new THREE.Vector3();
  function project(x, y, z) {
    point.set(x, y, Math.max(z, -46)).project(camera);
    return { x: (point.x + 1) / 2 * innerWidth, y: (1 - point.y) / 2 * innerHeight, far: z < -60 };
  }

  addEventListener("resize", resize);
  addEventListener("pointermove", e => { if (!calm && e.pointerType === "mouse") { mouse.x = e.clientX / innerWidth * 2 - 1; mouse.y = e.clientY / innerHeight * 2 - 1; } }, { passive: true });
  canvas.addEventListener("webglcontextlost", () => { running = false; canvas.style.opacity = 0; });
  resize(); requestAnimationFrame(frame);

  return {
    setBoard,
    home(p) { mode = "home"; scroll = Math.max(0, Math.min(SHOTS.length - 1, p)); live = null; },
    trip(getLive) { if (mode !== "trip") { departing = getLive().departed ? 60 : 0; } mode = "trip"; live = getLive; },
    sheet(p) { sheet = calm ? 0 : p; },
    onFrame(f) { onFrame = f; },
    stats: () => ({ frameMs: +slow.toFixed(1), ratio: +ratio.toFixed(2), bloom: bloom.enabled, calls: renderer.info.render.calls }),
  };
}
