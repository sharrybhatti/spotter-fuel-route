/* Fuel Route Planner - front end.
 *
 * three.js : a 3-D globe built from the real data - every point is one of the
 *            6,626 truck stops, coloured by diesel price. After planning, it
 *            shrinks into the side panel and shows the route.
 * GSAP     : page transitions, count-up stats, route drawing, staggered stops.
 * Leaflet  : the 2-D route map (OpenStreetMap tiles, dark-styled in CSS).
 *
 * All numbers shown come from the JSON API (GET /api/v1/route/).
 */
import * as THREE from "three";

const gsap = window.gsap;
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const money = (n) => "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/* Price -> colour: green (cheap) -> yellow -> red (expensive). */
const PRICE_LO = 2.8, PRICE_HI = 4.2;
const priceColor = (() => {
  const stops = [new THREE.Color("#39ff88"), new THREE.Color("#ffd166"), new THREE.Color("#ff4d6d")];
  return (price) => {
    const t = Math.min(Math.max((price - PRICE_LO) / (PRICE_HI - PRICE_LO), 0), 1) * 2;
    const i = Math.min(Math.floor(t), 1);
    return stops[i].clone().lerp(stops[i + 1], t - i);
  };
})();
const priceCss = (p) => "#" + priceColor(p).getHexString();

/* =========================================================================
 * Globe (three.js)
 * ========================================================================= */
const Globe = (() => {
  const HERO_LAT = 36, HERO_LON = -97, HERO_Z = 4.0; // landing view: US centred
  const host = $("#globe");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
  camera.position.set(0, 0, HERO_Z);

  const world = new THREE.Group(); // position / offset
  const orient = new THREE.Group(); // which part of Earth faces the camera
  const spinner = new THREE.Group(); // idle motion
  scene.add(world);
  world.add(orient);
  orient.add(spinner);

  const R = 1;
  const toVec = (lat, lon, r = R) => {
    const phi = THREE.MathUtils.degToRad(90 - lat);
    const theta = THREE.MathUtils.degToRad(lon + 180);
    return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
  };
  // Rotation that brings (lat, lon) to face the camera with north kept up:
  // first spin around Y to bring the longitude round, then tip around X by the latitude.
  const faceQuat = (lat, lon) => {
    const v = toVec(0, lon);
    const yaw = -Math.atan2(v.x, v.z);
    return new THREE.Quaternion().setFromEuler(new THREE.Euler(THREE.MathUtils.degToRad(lat), yaw, 0, "XYZ"));
  };

  // Ocean sphere + atmosphere glow + graticule.
  spinner.add(new THREE.Mesh(new THREE.SphereGeometry(R * 0.995, 64, 64), new THREE.MeshBasicMaterial({ color: 0x07102a, transparent: true, opacity: 0.92 })));
  scene.add(
    Object.assign(
      new THREE.Mesh(
        new THREE.SphereGeometry(R * 1.12, 64, 64),
        new THREE.ShaderMaterial({
          side: THREE.BackSide, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
          vertexShader: "varying vec3 vN; void main(){ vN = normalize(normalMatrix * normal); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }",
          fragmentShader: "varying vec3 vN; void main(){ float i = pow(0.66 - dot(vN, vec3(0,0,1.0)), 3.0); gl_FragColor = vec4(0.25,0.55,1.0,1.0) * i * 0.75; }",
        }),
      ),
      { name: "atmosphere" },
    ),
  );
  const atmosphere = scene.getObjectByName("atmosphere");
  world.add(atmosphere);

  const grat = [];
  for (let lat = -75; lat <= 75; lat += 15) for (let lon = -180; lon < 180; lon += 3) grat.push(toVec(lat, lon, R * 1.001), toVec(lat, lon + 3, R * 1.001));
  for (let lon = -180; lon < 180; lon += 15) for (let lat = -87; lat < 87; lat += 3) grat.push(toVec(lat, lon, R * 1.001), toVec(lat + 3, lon, R * 1.001));
  spinner.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(grat), new THREE.LineBasicMaterial({ color: 0x3b5bdb, transparent: true, opacity: 0.12 })));

  // Soft round sprite for points.
  const sprite = (() => {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const g = c.getContext("2d");
    const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grd.addColorStop(0, "rgba(255,255,255,1)");
    grd.addColorStop(0.35, "rgba(255,255,255,.85)");
    grd.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grd;
    g.fillRect(0, 0, 64, 64);
    return new THREE.CanvasTexture(c);
  })();

  let stationPoints = null;
  async function loadStations() {
    const res = await fetch("/api/v1/stations/points/");
    const { points } = await res.json();
    const pos = new Float32Array(points.length * 3);
    const col = new Float32Array(points.length * 3);
    let lo = Infinity, hi = -Infinity;
    points.forEach(([lat, lon, price], i) => {
      toVec(lat, lon, R * 1.004).toArray(pos, i * 3);
      priceColor(price).toArray(col, i * 3);
      lo = Math.min(lo, price);
      hi = Math.max(hi, price);
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const mat = new THREE.PointsMaterial({ size: 0.022, map: sprite, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0 });
    stationPoints = new THREE.Points(geo, mat);
    spinner.add(stationPoints);
    gsap.to(mat, { opacity: 0.95, duration: 1.6, ease: "power2.out" });
    $("#legend-range").textContent = `$${lo.toFixed(2)} – $${hi.toFixed(2)}`;
    return points.length;
  }

  // Decorative "trips" arcing between big cities while idle.
  const CITIES = [[34.05, -118.24], [40.71, -74.0], [41.88, -87.63], [32.78, -96.8], [47.61, -122.33], [25.76, -80.19], [39.74, -104.99], [33.75, -84.39], [29.76, -95.37], [36.17, -115.14], [44.98, -93.27], [42.36, -71.06]];
  const arcs = new THREE.Group();
  spinner.add(arcs);
  function arcGeometry(a, b, lift = 0.18, n = 80) {
    const va = toVec(...a), vb = toVec(...b);
    const pts = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      pts.push(va.clone().lerp(vb, t).normalize().multiplyScalar(R * (1.005 + Math.sin(Math.PI * t) * lift * va.distanceTo(vb))));
    }
    return new THREE.BufferGeometry().setFromPoints(pts);
  }
  function spawnArc() {
    if (reduceMotion || !arcs.visible) return;
    const a = CITIES[Math.floor(Math.random() * CITIES.length)];
    let b = a;
    while (b === a) b = CITIES[Math.floor(Math.random() * CITIES.length)];
    const geo = arcGeometry(a, b);
    const line = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0xffb347, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending }));
    arcs.add(line);
    const total = geo.attributes.position.count, s = { head: 0, tail: 0 };
    gsap.timeline({ onComplete: () => { arcs.remove(line); geo.dispose(); } })
      .to(s, { head: total, duration: 1.6, ease: "power2.inOut", onUpdate: () => geo.setDrawRange(s.tail, s.head - s.tail) })
      .to(s, { tail: total, duration: 1.0, ease: "power2.in", onUpdate: () => geo.setDrawRange(s.tail, s.head - s.tail) }, "-=0.4");
  }
  setInterval(spawnArc, 900);

  // Route drawn on the globe after a plan.
  let routeGroup = null;
  function showRoute(coords, stops) {
    if (routeGroup) spinner.remove(routeGroup);
    routeGroup = new THREE.Group();
    const step = Math.max(1, Math.floor(coords.length / 300));
    const pts = coords.filter((_, i) => i % step === 0).map(([lon, lat]) => toVec(lat, lon, R * 1.012));
    const curve = new THREE.CatmullRomCurve3(pts);
    const segments = pts.length * 2;
    const geo = new THREE.TubeGeometry(curve, segments, 0.006, 6, false);
    routeGroup.add(new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x5ce1e6, transparent: true, opacity: 0.95, blending: THREE.AdditiveBlending, depthWrite: false })));
    const sp = new Float32Array(stops.length * 3);
    stops.forEach((s, i) => toVec(s.lat, s.lon, R * 1.016).toArray(sp, i * 3));
    const sg = new THREE.BufferGeometry();
    sg.setAttribute("position", new THREE.BufferAttribute(sp, 3));
    routeGroup.add(new THREE.Points(sg, new THREE.PointsMaterial({ size: 0.07, map: sprite, color: 0xffb347, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })));
    spinner.add(routeGroup);
    const total = geo.index.count, s = { n: 0 };
    gsap.to(s, { n: total, duration: reduceMotion ? 0 : 1.6, ease: "power2.inOut", onUpdate: () => geo.setDrawRange(0, Math.floor(s.n / 3) * 3) });

    // Turn the globe so the middle of the route faces the camera.
    const [mlon, mlat] = coords[Math.floor(coords.length / 2)];
    const target = faceQuat(mlat, mlon);
    const from = orient.quaternion.clone(), p = { t: 0 };
    gsap.to(p, { t: 1, duration: reduceMotion ? 0 : 1.2, ease: "power3.inOut", onUpdate: () => orient.quaternion.slerpQuaternions(from, target, p.t) });
    gsap.to(spinner.rotation, { y: 0, duration: 1.2, ease: "power3.inOut" });
  }

  // Layout modes: large hero globe vs. small card in the side panel.
  let mode = "hero";
  function resize() {
    const w = renderer.domElement.parentElement.clientWidth || innerWidth;
    const h = renderer.domElement.parentElement.clientHeight || innerHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    applyShift();
  }
  // Shift the image sideways with a lens offset (not by moving the globe), so the
  // sphere stays perfectly round instead of being stretched by perspective.
  const view = { shift: innerWidth > 900 ? 0.24 : 0 };
  function applyShift() {
    const w = renderer.domElement.width, h = renderer.domElement.height;
    if (view.shift) camera.setViewOffset(w, h, -w * view.shift, 0, w, h);
    else camera.clearViewOffset();
    camera.updateProjectionMatrix();
  }
  addEventListener("resize", resize);

  function heroPose(animate = true) {
    mode = "hero";
    arcs.visible = true;
    const d = animate && !reduceMotion ? 1.2 : 0;
    gsap.to(view, { shift: innerWidth > 900 ? 0.24 : 0, duration: d, ease: "power3.inOut", onUpdate: applyShift });
    gsap.to(camera.position, { x: 0, y: 0, z: HERO_Z, duration: d, ease: "power3.inOut" });
    const from = orient.quaternion.clone(), target = faceQuat(HERO_LAT, HERO_LON), p = { t: 0 };
    gsap.to(p, { t: 1, duration: d, onUpdate: () => orient.quaternion.slerpQuaternions(from, target, p.t) });
    if (routeGroup) { spinner.remove(routeGroup); routeGroup = null; }
  }

  function miniPose() {
    mode = "mini";
    arcs.visible = false;
    gsap.to(view, { shift: 0, duration: 1, ease: "power3.inOut", onUpdate: applyShift });
    gsap.to(camera.position, { x: 0, y: 0, z: 2.05, duration: 1, ease: "power3.inOut" });
  }

  // Idle motion + loading spin.
  let spinSpeed = 0.008, swayT = 0, mouseX = 0, mouseY = 0;
  addEventListener("pointermove", (e) => { mouseX = e.clientX / innerWidth - 0.5; mouseY = e.clientY / innerHeight - 0.5; });
  const clock = new THREE.Clock();
  function frame() {
    const t = clock.getElapsedTime();
    if (mode === "hero") {
      spinner.rotation.y = Math.sin(t * 0.18) * 0.35 + mouseX * 0.25;
      spinner.rotation.x = mouseY * 0.12;
    } else {
      swayT += spinSpeed;
      spinner.rotation.y = Math.sin(swayT) * 0.12;
    }
    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }

  orient.quaternion.copy(faceQuat(HERO_LAT, HERO_LON));
  resize();
  frame();

  return {
    loadStations, showRoute, heroPose, miniPose, resize,
    canvas: renderer.domElement,
    setLoading(on) { spinSpeed = on ? 0.06 : 0.008; },
  };
})();

/* =========================================================================
 * Map (Leaflet)
 * ========================================================================= */
const MapView = (() => {
  let map, layer, markers = [];
  function ensure() {
    if (map) return;
    map = L.map("map", { zoomControl: true, attributionControl: true, zoomSnap: 0.25 }).setView([39.5, -98.35], 4);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      referrerPolicy: "strict-origin-when-cross-origin", // OSM tile policy requires a Referer
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map);
    layer = L.layerGroup().addTo(map);
  }

  const icon = (label, cls = "") =>
    L.divIcon({ className: "", html: `<div class="pin-wrap"><div class="pin ${cls}">${esc(label)}</div></div>`, iconSize: [30, 30], iconAnchor: [15, 15] });

  function draw(d) {
    ensure();
    map.invalidateSize();
    layer.clearLayers();
    markers = [];
    const latlngs = d.route.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
    L.polyline(latlngs, { color: "#5ce1e6", weight: 10, opacity: 0.18 }).addTo(layer);
    const line = L.polyline(latlngs, { color: "#5ce1e6", weight: 3.5, opacity: 1, className: "route-glow" }).addTo(layer);
    map.fitBounds(line.getBounds(), { padding: [50, 50], animate: !reduceMotion });

    const add = (lat, lon, label, cls, html) => {
      const m = L.marker([lat, lon], { icon: icon(label, cls) }).bindPopup(html).addTo(layer);
      return m;
    };
    add(d.start.lat, d.start.lon, "A", "endpoint", `<b>Start</b><br>${esc(d.start.resolved)}`);
    add(d.finish.lat, d.finish.lon, "B", "endpoint", `<b>Finish</b><br>${esc(d.finish.resolved)}`);
    markers = d.fuel_stops.map((s) =>
      add(s.lat, s.lon, s.stop, "", `<b>${esc(s.name)}</b><br>${esc(s.address)}<br>${esc(s.city)}, ${esc(s.state)}<br>
        <span style="color:${priceCss(s.price_per_gallon)}">$${s.price_per_gallon}/gal</span> · ${s.gallons} gal · <b style="color:#ffb347">${money(s.cost)}</b><br>Mile ${s.mile_marker}`),
    );

    // Animate: draw the route line, then pop the pins in.
    const path = line.getElement();
    if (path && !reduceMotion) {
      const len = path.getTotalLength();
      gsap.fromTo(path, { strokeDasharray: len, strokeDashoffset: len }, {
        strokeDashoffset: 0, duration: 1.6, ease: "power2.inOut", delay: 0.2,
        onComplete: () => path.style.removeProperty("stroke-dasharray"),
      });
    }
    const pins = [...document.querySelectorAll("#map .pin")];
    if (!reduceMotion) gsap.fromTo(pins, { scale: 0 }, { scale: 1, duration: 0.5, ease: "back.out(2.4)", stagger: 0.12, delay: 0.9 });
  }

  function focus(i) {
    const m = markers[i];
    if (!m) return;
    map.flyTo(m.getLatLng(), 11, { duration: reduceMotion ? 0 : 1.1 });
    m.openPopup();
  }
  return { draw, focus, init: () => { ensure(); map.invalidateSize(); }, invalidate: () => map && map.invalidateSize() };
})();

/* =========================================================================
 * Page flow
 * ========================================================================= */
const body = document.body;
const heroForm = $("#hero-form");
const appForm = $("#app-form");
const slot = $("#globe-slot");
const globeHost = $("#globe");

function setForms(params) {
  for (const form of [heroForm, appForm]) {
    for (const [k, v] of params) if (form.elements[k]) form.elements[k].value = v;
  }
  $("#h-pen-out").value = "$" + heroForm.elements.stop_penalty.value;
}

function toApp() {
  if (body.classList.contains("state-app")) return Promise.resolve();
  body.classList.add("state-app");
  body.classList.remove("state-hero");
  const r = slot.getBoundingClientRect();
  Globe.miniPose();
  const d = reduceMotion ? 0 : 1.1;
  return new Promise((done) => {
    const tl = gsap.timeline({ onComplete: () => { slot.appendChild(Globe.canvas); globeHost.style.cssText = ""; Globe.resize(); MapView.init(); done(); } });
    // Browsers pause requestAnimationFrame in hidden windows; never let the page wait on it.
    setTimeout(() => tl.progress(1), d * 1000 + 500);
    tl
      .to("#hero", { autoAlpha: 0, y: -30, duration: d * 0.5, ease: "power2.in" }, 0)
      .fromTo(globeHost, { left: 0, top: 0, width: innerWidth, height: innerHeight },
        { left: r.left, top: r.top, width: r.width, height: r.height, duration: d, ease: "power3.inOut", onUpdate: Globe.resize }, 0)
      .fromTo("#panel", { x: -40, autoAlpha: 0 }, { x: 0, autoAlpha: 1, duration: d * 0.7, ease: "power3.out" }, d * 0.3)
      .fromTo("#map", { autoAlpha: 0 }, { autoAlpha: 1, duration: d * 0.8 }, d * 0.4);
  });
}

function toHero() {
  history.replaceState(null, "", location.pathname);
  const r = slot.getBoundingClientRect();
  globeHost.appendChild(Globe.canvas);
  Object.assign(globeHost.style, { left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px" });
  Globe.heroPose();
  body.classList.remove("state-app");
  body.classList.add("state-hero");
  gsap.timeline({ onComplete: () => { globeHost.style.cssText = ""; Globe.resize(); } })
    .to(globeHost, { left: 0, top: 0, width: innerWidth, height: innerHeight, duration: reduceMotion ? 0 : 1, ease: "power3.inOut", onUpdate: Globe.resize })
    .fromTo("#hero", { autoAlpha: 0, y: 30 }, { autoAlpha: 1, y: 0, duration: 0.6, ease: "power3.out" }, 0.4);
}

/* Loading steps: advance while the request is in flight, finish when it returns. */
function loadingSteps() {
  const box = $("#loading"), items = [...box.querySelectorAll("li")];
  box.hidden = false;
  items.forEach((li) => (li.className = ""));
  let i = 0;
  items[0].className = "active";
  const timer = setInterval(() => {
    if (i < items.length - 1) { items[i].className = "done"; items[++i].className = "active"; }
  }, 420);
  return () => { clearInterval(timer); items.forEach((li) => (li.className = "done")); setTimeout(() => (box.hidden = true), 250); };
}

async function plan(params) {
  setForms(params);
  history.replaceState(null, "", "?" + params.toString());
  // Start the request immediately so the routing call overlaps the page transition.
  const request = fetch("/api/v1/route/?" + params.toString()).then(async (res) => ({ res, data: await res.json() }));
  request.catch(() => {});
  $("#error").hidden = true;
  $("#results").hidden = true;
  for (const b of document.querySelectorAll(".cta")) b.disabled = true;
  Globe.setLoading(true);
  const finish = loadingSteps();
  try {
    await toApp();
    const { res, data } = await request;
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : Object.entries(data.detail || {}).map(([k, v]) => `${k}: ${v}`).join(" · "));
    finish();
    render(data, params);
  } catch (e) {
    finish();
    $("#loading").hidden = true;
    const box = $("#error");
    box.textContent = e.message || "Something went wrong.";
    box.hidden = false;
    gsap.fromTo(box, { y: 8, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.4 });
  } finally {
    Globe.setLoading(false);
    for (const b of document.querySelectorAll(".cta")) b.disabled = false;
  }
}

function countUp(el, value, fmt) {
  if (reduceMotion) { el.textContent = fmt(value); return; }
  const o = { v: 0 };
  gsap.to(o, { v: value, duration: 1.4, ease: "power3.out", onUpdate: () => (el.textContent = fmt(o.v)) });
}

function render(d, params) {
  const s = d.summary;
  $("#results").hidden = false;
  $("#trip").textContent = `${d.start.resolved}  →  ${d.finish.resolved}  ·  ${s.drive_time_hours} h driving`;
  countUp($("#s-cost"), s.total_fuel_cost, money);
  countUp($("#s-stops"), s.fuel_stops, (v) => Math.round(v));
  countUp($("#s-miles"), s.distance_miles, (v) => Math.round(v).toLocaleString() + " mi");
  countUp($("#s-gal"), s.fuel_purchased_gallons, (v) => v.toFixed(1));
  $("#s-avg").textContent = s.average_price_paid ? "$" + s.average_price_paid.toFixed(3) : "–";

  // Timeline: start, stops, finish.
  const list = $("#stops");
  list.innerHTML =
    `<li class="stop endpoint" data-n="A"><div class="name">${esc(d.start.resolved)}</div><div class="where">Start · mile 0</div></li>` +
    d.fuel_stops.map((x, i) => `
      <li class="stop" data-n="${x.stop}" data-i="${i}">
        <div class="name">${esc(x.name)}</div>
        <div class="where">${esc(x.address)} · ${esc(x.city)}, ${esc(x.state)} · mile ${x.mile_marker.toLocaleString()}</div>
        <div class="row">
          <span class="price" style="color:${priceCss(x.price_per_gallon)};background:${priceCss(x.price_per_gallon)}1f">$${x.price_per_gallon.toFixed(3)}/gal</span>
          <span>${x.gallons.toFixed(1)} gal</span>
          <span class="cost">${money(x.cost)}</span>
        </div>
      </li>`).join("") +
    `<li class="stop endpoint" data-n="B"><div class="name">${esc(d.finish.resolved)}</div><div class="where">Finish · mile ${s.distance_miles.toLocaleString()}</div></li>`;
  list.querySelectorAll(".stop[data-i]").forEach((el) => (el.onclick = () => MapView.focus(+el.dataset.i)));
  if (!reduceMotion) gsap.fromTo(list.children, { x: -16, autoAlpha: 0 }, { x: 0, autoAlpha: 1, duration: 0.45, ease: "power3.out", stagger: 0.07, delay: 0.3 });
  if (!reduceMotion) gsap.fromTo(".stat", { y: 12, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.5, stagger: 0.06, ease: "power3.out" });

  drawTank(d);
  $("#meta").innerHTML =
    `${s.routing_calls} routing API call · ${s.served_from_cache ? "served from cache · " : ""}${s.computed_in_ms} ms server time<br>` +
    `${s.stations_considered} truck stops within ${s.search_radius_miles} mi of the route · stop penalty $${s.stop_penalty}` +
    (s.fuel_from_starting_tank_gallons > 0.5 ? `<br>${s.fuel_from_starting_tank_gallons} gal used from the starting tank` : "");
  $("#json-link").href = "/api/v1/route/?" + params.toString();

  MapView.draw(d);
  Globe.showRoute(d.route.geometry.coordinates, d.fuel_stops);
}

/* Tank level (miles of range) along the trip: drains while driving, jumps at each stop. */
function drawTank(d) {
  const s = d.summary, mpg = s.vehicle.mpg, cap = s.vehicle.range_miles, total = s.distance_miles;
  let level = s.start_tank === "full" ? cap : s.fuel_from_starting_tank_gallons * mpg;
  let at = 0;
  const pts = [[0, level]];
  for (const st of d.fuel_stops) {
    level -= st.mile_marker - at;
    at = st.mile_marker;
    pts.push([at, level]);
    level += st.gallons * mpg;
    pts.push([at, level]);
  }
  pts.push([total, level - (total - at)]);
  const X = (m) => (m / total) * 400, Y = (l) => 86 - (Math.max(l, 0) / cap) * 80;
  const line = pts.map(([m, l], i) => `${i ? "L" : "M"}${X(m).toFixed(1)},${Y(l).toFixed(1)}`).join(" ");
  const svg = $("#tank-svg");
  svg.innerHTML = `
    <defs><linearGradient id="tg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffb347" stop-opacity=".45"/><stop offset="1" stop-color="#ffb347" stop-opacity="0"/></linearGradient></defs>
    <line x1="0" y1="6" x2="400" y2="6" stroke="rgba(160,180,220,.18)" stroke-dasharray="3 4"/>
    <line x1="0" y1="86" x2="400" y2="86" stroke="rgba(160,180,220,.18)"/>
    <path d="${line} L400,86 L0,86 Z" fill="url(#tg)" opacity="0"/>
    <path id="tank-line" d="${line}" fill="none" stroke="#ffb347" stroke-width="2" vector-effect="non-scaling-stroke"/>
    ${d.fuel_stops.map((st) => `<circle cx="${X(st.mile_marker).toFixed(1)}" cy="${Y(0) - 1}" r="2.6" fill="#5ce1e6"/>`).join("")}`;
  $("#tank-note").textContent = `500-mi tank · ${d.fuel_stops.length} refuel${d.fuel_stops.length === 1 ? "" : "s"}`;
  const path = $("#tank-line");
  if (!reduceMotion) {
    const len = path.getTotalLength();
    gsap.fromTo(path, { strokeDasharray: len, strokeDashoffset: len }, { strokeDashoffset: 0, duration: 1.6, ease: "power2.inOut" });
  }
  gsap.to(svg.querySelector("path"), { opacity: 1, duration: 1, delay: reduceMotion ? 0 : 0.8 });
}

/* =========================================================================
 * Wiring
 * ========================================================================= */
const submit = (form) => (e) => { e.preventDefault(); plan(new URLSearchParams(new FormData(form))); };
heroForm.addEventListener("submit", submit(heroForm));
appForm.addEventListener("submit", submit(appForm));
heroForm.elements.stop_penalty.addEventListener("input", (e) => ($("#h-pen-out").value = "$" + e.target.value));
heroForm.elements.start_tank.addEventListener("change", (e) => (appForm.elements.start_tank.value = e.target.value));
heroForm.elements.stop_penalty.addEventListener("change", (e) => (appForm.elements.stop_penalty.value = e.target.value));
$(".swap").addEventListener("click", () => {
  const a = heroForm.elements.start, b = heroForm.elements.finish;
  [a.value, b.value] = [b.value, a.value];
});
$("#chips").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  heroForm.elements.start.value = b.dataset.s;
  heroForm.elements.finish.value = b.dataset.f;
  heroForm.requestSubmit();
});
$("#home").addEventListener("click", toHero);

// Intro animation.
if (!reduceMotion) {
  gsap.timeline({ defaults: { ease: "power3.out" } })
    .fromTo(".eyebrow", { y: 14, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.6 })
    .fromTo(".hero-title .line > span", { yPercent: 110 }, { yPercent: 0, duration: 0.9, stagger: 0.12 }, "-=0.3")
    .fromTo(".hero-sub", { y: 14, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.6 }, "-=0.5")
    .fromTo("#hero-form", { y: 20, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.7 }, "-=0.4")
    .fromTo(".chips button, .legend", { y: 10, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.4, stagger: 0.05 }, "-=0.4");
}

Globe.loadStations().catch(() => {});

// Deep link: /map/?start=...&finish=... plans immediately.
const q = new URLSearchParams(location.search);
if (q.get("start") && q.get("finish")) plan(q);
