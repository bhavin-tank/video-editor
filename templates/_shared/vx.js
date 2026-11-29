/* Shared by every vx template. The engine inlines this file and GSAP into the page it builds.
   window.VX_DATA = { data, preset, width, height, duration, fps } is written by the engine. */
(function () {
  var cfg = window.VX_DATA || { data: {}, preset: {}, width: 1080, height: 1920, duration: 5, fps: 30 };
  var p = cfg.preset || {};
  var root = document.getElementById("root");
  var set = function (k, v) { if (v) root.style.setProperty(k, v); };
  set("--u", Math.min(cfg.width, cfg.height) / 100 + "px"); // 1u = 1% of the short side
  set("--accent", p.accent || "#FFD400");
  set("--ink", p.text || "#FFFFFF");
  set("--bg", p.background || "#111418");
  set("--bg2", p.background2 || p.accent || "#2A3340");
  var fallback = '"Avenir Next", "Kohinoor Devanagari", "Kohinoor Gujarati", "Helvetica Neue", sans-serif'; // Latin first; Indic letters fall through to Kohinoor
  set("--font", (p.font ? '"' + p.font + '", ' : "") + fallback);
  set("--font-body", (p.font_body ? '"' + p.font_body + '", ' : "") + fallback);
  root.classList.add(cfg.width > cfg.height ? "wide" : cfg.width === cfg.height ? "square" : "tall");

  window.VX = {
    data: cfg.data || {}, preset: p, width: cfg.width, height: cfg.height, duration: cfg.duration,
    /** Fill elements that carry data-text="field"; an empty field removes the element. */
    fill: function () {
      root.querySelectorAll("[data-text]").forEach(function (el) {
        var v = cfg.data[el.getAttribute("data-text")];
        if (v === undefined || v === null || v === "") el.remove(); else el.textContent = String(v);
      });
      root.querySelectorAll("[data-image]").forEach(function (el) {
        var v = cfg.data[el.getAttribute("data-image")] || (el.getAttribute("data-image") === "logo" ? p.logo : "");
        if (!v) el.remove(); else el.setAttribute("src", v);
      });
    },
    /** White or near-black, whichever reads better on the given colour (a client's accent may be light or dark). */
    ink: function (colour) {
      var c = document.createElement("canvas").getContext("2d");
      c.fillStyle = String(colour || "#000").trim(); c.fillRect(0, 0, 1, 1);
      var p = c.getImageData(0, 0, 1, 1).data;
      return (0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]) > 150 ? "#0E1726" : "#FFFFFF";
    },
    /** Shrink text until it fits its box (long names, long Hindi lines). */
    fit: function (el, minScale) {
      if (!el) return;
      var size = parseFloat(getComputedStyle(el).fontSize), floor = size * (minScale || 0.5);
      // Indic fonts draw taller than their line box, so a small overflow in height is normal at every size
      while ((el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + size * 0.5) && size > floor) {
        size *= 0.95;
        el.style.fontSize = size + "px";
      }
    },
    /** Build the scene: fn(data, timeline, seconds). The timeline always lasts exactly the clip's duration. */
    scene: function (fn) {
      window.VX.fill();
      var tl = gsap.timeline({ paused: true });
      fn(cfg.data || {}, tl, cfg.duration);
      tl.set({}, {}, cfg.duration);
      window.__timelines = window.__timelines || {};
      window.__timelines.main = tl;
      if (cfg.preview) { // shown in the UI, not drawn by the renderer: fit the frame and play on a loop
        document.documentElement.classList.add("preview");
        root.style.transformOrigin = "0 0";
        var size = function () { // the frame may have no size yet when this runs
          var k = Math.min(innerWidth / cfg.width, innerHeight / cfg.height);
          if (k > 0) root.style.transform = "scale(" + k + ")";
        };
        size();
        addEventListener("resize", size);
        addEventListener("load", size);
        document.body.style.cssText = "margin:0;overflow:hidden;background:#000 repeating-conic-gradient(#2a2a2a 0% 25%, #1c1c1c 0% 50%) 0 0/24px 24px";
        tl.repeat(-1).repeatDelay(0.6).play();
      }
    },
  };
})();
