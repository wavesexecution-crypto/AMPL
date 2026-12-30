/* Topbar glyph field — ported from the AMPL Benpose dashboard
   (shareholding-app/js/glyph-topbar.js), wrapped in an init function the
   SPA calls after it renders the topbar, with cleanup between logins. */
(function () {
  "use strict";
  window.initTopbarGlyph = function () {
    if (window.__glyphCleanup) { window.__glyphCleanup(); window.__glyphCleanup = null; }
    var canvas = document.getElementById("topbar-glyph-canvas");
    var bar = canvas && canvas.closest(".topbar");
    if (!canvas || !bar) return;
    var ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    var chars = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789";
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    var dpr = 1, width = 0, height = 0, raf = 0, start = performance.now();
    var waves = [];
    var pointer = null, trail = [];
    var cellW = 9, cellH = 14;

    function hash(n) {
      var x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
      return x - Math.floor(x);
    }

    function resize() {
      var rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = rect.width;
      height = rect.height;
      canvas.width = Math.max(1, Math.round(width * dpr));
      canvas.height = Math.max(1, Math.round(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw(performance.now());
    }

    function draw(now) {
      if (!width || !height) return;
      var seconds = reduce.matches ? 0 : (now - start) / 1000;
      trail = trail.filter(p => now - p.at < 520);
      var highlights = trail.map(p => ({x: p.x, y: p.y, power: (p.power ?? 1) * Math.pow(1 - (now - p.at) / 520, 2)}));
      if (pointer) highlights.push({x: pointer.x, y: pointer.y, power: pointer.power});
      ctx.clearRect(0, 0, width, height);
      if (!highlights.length && !waves.length) return;
      ctx.font = "10px ui-monospace, SFMono-Regular, Consolas, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      var cols = Math.ceil(width / cellW), rows = Math.ceil(height / cellH);

      for (var y = 0; y < rows; y++) {
        for (var x = 0; x < cols; x++) {
          var id = x + y * cols;
          var nx = x / Math.max(1, cols - 1), ny = y / Math.max(1, rows - 1);
          var cloudA = Math.sin(nx * 8.2 - seconds * 0.32 + Math.sin(ny * 4) * 0.9);
          var cloudB = Math.sin(nx * 4.1 + ny * 3.3 + seconds * 0.19);
          var cloud = Math.max(0, (cloudA * 0.55 + cloudB * 0.45 + 0.38) / 1.6);
          var alpha = 0;
          var px = x * cellW + cellW / 2, py = y * cellH + cellH / 2;
          var glow = 0;
          for (var p of highlights) {
            var dx = px - p.x, dy = py - p.y;
            if (Math.abs(dx) < 180) glow = Math.max(glow, p.power * Math.exp(-dx * dx / 6900 - dy * dy / 2100));
          }
          alpha += glow * (0.46 + cloud * 0.15 + 0.1 * Math.sin(seconds * 4 + px / 28));
          for (var w = waves.length - 1; w >= 0; w--) {
            var age = (now - waves[w].at) / 1000;
            if (age > 2.7) { waves.splice(w, 1); continue; }
            var distance = Math.hypot(px - waves[w].x, py - waves[w].y);
            var radius = age * 240;
            var ring = Math.exp(-Math.pow((distance - radius) / 10, 2)) * (1 - age / 2.7);
            alpha += ring * 0.46;
          }

          if (alpha < 0.045) continue;
          var tick = Math.floor(seconds * 0.42 + hash(id) * 7);
          if (glow > 0.18) tick = Math.floor(seconds * 5 + hash(id) * 7);
          var character = chars[Math.floor(hash(id * 1.73 + tick * 19.1) * chars.length)];
          ctx.fillStyle = "rgba(2,141,130," + Math.min(0.66, alpha) + ")";
          ctx.fillText(character, px, py);
        }
      }
    }

    function loop(now) {
      if (document.hidden || reduce.matches) { raf = 0; return; }
      draw(now);
      raf = pointer || trail.length || waves.length ? requestAnimationFrame(loop) : 0;
    }
    function play() {
      if (!raf && !document.hidden && !reduce.matches) raf = requestAnimationFrame(loop);
      else if (reduce.matches || document.hidden) draw(performance.now());
    }
    function onMotionPreference() { if (reduce.matches && raf) { cancelAnimationFrame(raf); raf = 0; } else play(); }

    var observer = new ResizeObserver(resize);
    observer.observe(bar);
    function hover(event) {
      if (event.target.closest?.("dialog:modal")) { if (pointer) leave(); return; }
      if (event.pointerType === "touch") return;
      canvas.classList.remove("leaving");
      var rect = canvas.getBoundingClientRect();
      var x = event.clientX - rect.left, y = event.clientY - rect.top;
      if (pointer && !reduce.matches) {
        trail.push({x: pointer.x, y: pointer.y, power: pointer.power, at: performance.now()});
        if (trail.length > 12) trail.shift();
      }
      var distance = Math.max(0, -y, y - height);
      pointer = distance < 90 && x >= 0 && x <= width ? {x: x, y: Math.max(0, Math.min(height, y)), power: distance < 90 ? Math.pow(1 - distance / 90, 2) : 0} : null;
      play();
    }
    function leave() {
      canvas.classList.add("leaving");
      waves.length = 0;
      if (pointer && !reduce.matches) trail.push({x: pointer.x, y: pointer.y, power: pointer.power, at: performance.now()});
      pointer = null;
      play();
    }
    function down(event) {
      canvas.classList.remove("leaving");
      if (reduce.matches) return;
      var rect = canvas.getBoundingClientRect();
      var x = event.clientX - rect.left, y = event.clientY - rect.top;
      if (x >= 0 && x <= width && y >= 0 && y <= height) waves.push({ x: x, y: y, at: performance.now() });
      if (waves.length > 8) waves.shift();
      play();
    }
    window.addEventListener("pointermove", hover, {passive: true});
    document.documentElement.addEventListener("pointerleave", leave);
    window.addEventListener("pointercancel", leave);
    window.addEventListener("blur", leave);
    bar.addEventListener("pointerdown", down, { passive: true });
    document.addEventListener("visibilitychange", play);
    if (reduce.addEventListener) reduce.addEventListener("change", onMotionPreference);
    else if (reduce.addListener) reduce.addListener(onMotionPreference);
    window.__glyphCleanup = function () {
      if (raf) cancelAnimationFrame(raf);
      observer.disconnect();
      window.removeEventListener("pointermove", hover);
      document.documentElement.removeEventListener("pointerleave", leave);
      window.removeEventListener("pointercancel", leave);
      window.removeEventListener("blur", leave);
      bar.removeEventListener("pointerdown", down);
      document.removeEventListener("visibilitychange", play);
      if (reduce.removeEventListener) reduce.removeEventListener("change", onMotionPreference);
      else if (reduce.removeListener) reduce.removeListener(onMotionPreference);
    };
    resize();
    play();
  };
})();
