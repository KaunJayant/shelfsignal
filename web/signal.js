// A sampled ribbon around a figure-eight curve, displaced locally by the pointer.
(() => {
  const canvas = document.querySelector("#signal"),
    ctx = canvas.getContext("2d", { alpha: false });
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  let w,
    h,
    r,
    frame,
    prev = 0,
    time = 0,
    pointer = null,
    morph = 0,
    helixCenters = [0, 0],
    helixRadius = 0,
    trail = [],
    points = [];
  function size() {
    const scale = Math.min(devicePixelRatio, 1.5);
    w = document.documentElement.clientWidth;
    h = canvas.clientHeight;
    canvas.width = w * scale;
    canvas.height = h * scale;
    ctx.scale(scale, scale);
    const previousRadius =
      w < 720
        ? Math.min(w * 0.42, h * 0.47)
        : Math.min(w * 0.29, h * 0.52, 500);
    const headerBottom = document.querySelector("header")?.getBoundingClientRect().bottom || 0;
    r = Math.min(previousRadius * 1.42, (w / 2 - 8) / 1.14, Math.max(0, h / 2 - headerBottom - 8) / 0.64);
    points = [];
    release();
    const count = Math.round(r * 1.14);
    for (let i = 0; i < count; i++) {
      const a = (i * Math.PI * 2) / count,
        x = Math.sin(a),
        y = 0.51 * Math.sin(2 * a);
      const dx = Math.cos(a),
        dy = 1.02 * Math.cos(2 * a),
        len = Math.hypot(dx, dy);
      for (let j = 0; j < 34; j++) {
        const k = j / 16.5 - 1;
        points.push([
          x,
          y,
          dy / len,
          -dx / len,
          a * 5 + k * 4,
          k,
          Math.random() - 0.5,
          Math.random() - 0.5,
          Math.random() * 0.36 + 0.39,
          { x: 0, y: 0, vx: 0, vy: 0, rate: 11 + Math.random() * 4 },
        ]);
      }
    }
    draw(0);
  }
  function geometry() {
    const column = document.querySelector(".seller-flow");
    const card = column?.querySelector(".flow-card");
    const target = card || column;
    if (!target) {
      helixRadius = 0;
      return;
    }
    const rect = target.getBoundingClientRect();
    const pageWidth = document.documentElement.clientWidth;
    helixCenters = [rect.left / 2, (rect.right + pageWidth) / 2];
    const available = Math.min(rect.left, pageWidth - rect.right) / 2 - 30;
    helixRadius =
      available >= 50 ? Math.min((130 * pageWidth) / 1920, available) : 0;
  }
  function draw(dt) {
    const seconds = dt / 1000;
    const radius = Math.min(150, Math.max(65, r * 0.34));
    const strokes = trail;
    trail = [];
    time += dt * 0.00065;
    const goal = document.body.dataset.view === "home" ? 0 : 1;
    morph = reduce.matches
      ? goal
      : morph + (goal - morph) * Math.min(1, dt / 360);
    if (Math.abs(goal - morph) < 0.001) morph = goal;
    const blend = morph * morph * (3 - 2 * morph);
    ctx.fillStyle = "black";
    ctx.fillRect(0, 0, w, h);
    if (blend && helixRadius) {
      ctx.lineWidth = 0.7;
      ctx.strokeStyle = `rgba(255,255,255,${0.12 * blend})`;
      for (const center of helixCenters) {
        for (let step = 1; step < 26; step++) {
          const v = step / 26;
          const turn = v * Math.PI * 4 + time * 0.32;
          const half = Math.cos(turn) * helixRadius * 0.85;
          ctx.beginPath();
          ctx.moveTo(center - half, v * h);
          ctx.lineTo(center + half, v * h);
          ctx.stroke();
        }
      }
    }
    ctx.fillStyle = "white";
    for (const [x, y, nx, ny, a, k, jx, jy, b, motion] of points) {
      const d =
        (k * 0.112 +
          0.009 * Math.sin(a + time * 2) +
          0.006 * Math.cos(a * 3 - time)) *
        r;
      let px = w / 2 + x * r + nx * d + jx * 4.2,
        py = h / 2 + y * r + ny * d + jy * 4.2;
      const v = (a % Math.PI) / Math.PI;
      const strand = k < 0 ? -1 : 1;
      const turn = v * Math.PI * 4 + time * 0.32;
      const depth = strand * Math.sin(turn);
      if (blend) {
        const center = helixCenters[x < 0 ? 0 : 1];
        const helixX =
          center +
          strand * Math.cos(turn) * helixRadius * 0.85 +
          (Math.abs(k) - 0.5) * helixRadius * 0.25 +
          jx * 3;
        const helixY = v * h + jy * 3;
        px += (helixX - px) * blend;
        py += (helixY - py) * blend;
      }
      // Sample the whole stroke so fast movement cannot skip a patch of dots.
      for (const stroke of strokes) {
        const { x: sx, y: sy, dx, dy, length } = stroke;
        const u = Math.max(
          0,
          Math.min(
            1,
            ((px + motion.x - sx) * dx + (py + motion.y - sy) * dy) /
              (length * length),
          ),
        );
        const rx = px + motion.x - sx - u * dx,
          ry = py + motion.y - sy - u * dy;
        const q = (rx * rx + ry * ry) / (radius * radius);
        if (q >= 1) continue;
        const force = (1 - q) ** 3 * Math.min(length, radius * 0.65) * 32;
        const inv = 1 / Math.sqrt(rx * rx + ry * ry + 100);
        motion.vx += force * (rx * inv + (0.34 * dx) / length);
        motion.vy += force * (ry * inv + (0.34 * dy) / length);
      }
      if (motion.vx || motion.vy || motion.x || motion.y) {
        const speed = Math.hypot(motion.vx, motion.vy);
        const cap = radius * 24;
        if (speed > cap) {
          motion.vx *= cap / speed;
          motion.vy *= cap / speed;
        }
        // Exact critically damped spring step relative to the moving ribbon.
        const rate = motion.rate,
          decay = Math.exp(-rate * seconds);
        const bx = motion.vx + rate * motion.x,
          by = motion.vy + rate * motion.y;
        motion.x = (motion.x + seconds * bx) * decay;
        motion.y = (motion.y + seconds * by) * decay;
        motion.vx = (motion.vx - seconds * rate * bx) * decay;
        motion.vy = (motion.vy - seconds * rate * by) * decay;
        if (
          Math.abs(motion.x) + Math.abs(motion.y) < 0.025 &&
          Math.abs(motion.vx) + Math.abs(motion.vy) < 0.5
        ) {
          motion.x = motion.y = motion.vx = motion.vy = 0;
        }
        px += motion.x;
        py += motion.y;
      }
      const homeAlpha = b * (0.66 + 0.31 * Math.sin(a * 0.24 + time + k));
      const helixAlpha = b * (0.42 + (0.58 * (depth + 1)) / 2);
      const dotSize = 1.15 + blend * (0.25 + (0.55 * (depth + 1)) / 2);
      ctx.globalAlpha =
        homeAlpha * (1 - blend) + helixAlpha * blend * (helixRadius ? 1 : 0);
      ctx.fillRect(px, py, dotSize, dotSize);
    }
    ctx.globalAlpha = 1;
  }
  function run(now) {
    const dt = now - prev;
    if (dt >= 1000 / 52) {
      prev = now;
      draw(Math.min(dt, 100));
    }
    frame = requestAnimationFrame(run);
  }
  function start() {
    cancelAnimationFrame(frame);
    frame = 0;
    if (
      document.hidden ||
      (innerWidth < 1160 && document.body.dataset.view !== "home")
    )
      return;
    if (
      !points.length ||
      w !== document.documentElement.clientWidth ||
      h !== canvas.clientHeight
    )
      size();
    geometry();
    prev = performance.now();
    if (reduce.matches) draw(0);
    else frame = requestAnimationFrame(run);
  }
  function release() {
    pointer = null;
    trail = [];
  }
  function move(e) {
    if (!frame || !e.isPrimary) return;
    const x = e.clientX,
      y = e.clientY;
    if (pointer) {
      const dx = x - pointer.x,
        dy = y - pointer.y,
        length = Math.hypot(dx, dy);
      if (length < 0.5) return;
      // Bound work on high polling-rate mice, preserving the last endpoint.
      const first = trail.length >= 6 ? trail.pop() : pointer;
      const distance = Math.hypot(x - first.x, y - first.y);
      if (distance > 0.5)
        trail.push({
          x: first.x,
          y: first.y,
          dx: x - first.x,
          dy: y - first.y,
          length: distance,
        });
    }
    pointer = { x, y };
  }
  addEventListener("pointermove", move, { passive: true });
  addEventListener("pointerdown", move, { passive: true });
  addEventListener("pointerup", (e) => {
    if (e.pointerType !== "mouse") pointer = null;
  });
  document.documentElement.addEventListener(
    "pointerleave",
    () => (pointer = null),
  );
  addEventListener("pointercancel", release);
  addEventListener("blur", release);
  addEventListener("resize", start);
  document.addEventListener("visibilitychange", start);
  reduce.addEventListener("change", start);
  new MutationObserver(start).observe(document.body, {
    attributes: true,
    attributeFilter: ["data-view"],
  });
  new MutationObserver(() => {
    geometry();
    if (reduce.matches) draw(0);
  }).observe(document.querySelector("#main"), {
    childList: true,
    subtree: true,
  });
  start();
})();
