/**
 * ThinkCode Animation Player
 * - Progress animation: parallax WebP layers, hero anticipation/overshoot, particle burst & Lottie
 * - Concept animation: 60fps requestAnimationFrame Canvas renderers for index, boundary/condition,
 *   loop, scope, and variable/type state transitions from sys.settrace JSON
 * - Strict mutual exclusion: only one animation active at a time
 * - Focus mode & prefers-reduced-motion support
 */
(function () {
  var state = {
    themeId: "cars",
    assetPackId: "cars",
    accent: "#38bdf8",
    accentSecondary: "#f59e0b",
    focusMode: false,
    plainBg: false,
    reducedMotion:
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    traceSteps: [],
    traceIndex: 0,
    prevTraceIndex: 0,
    concept: "indexing",
    realTerm: "IndexError",
    passed: false,
    skinLabel: "Parking Spots",
    playingTimer: null,
    rafId: null,
    fxRafId: null
  };

  function el(id) {
    return document.getElementById(id);
  }

  function easeOutCubic(t) {
    return 1 - Math.pow(1 - Math.max(0, Math.min(1, t)), 3);
  }

  function triggerHeroReaction(evt) {
    var hero = el("anim-hero");
    if (!hero || state.reducedMotion) return;
    hero.classList.remove("hero-react-closer", "hero-react-solved", "hero-react-stuck");
    void hero.offsetWidth;
    if (evt === "solved") hero.classList.add("hero-react-solved");
    else if (evt === "stuck") hero.classList.add("hero-react-stuck");
    else if (evt === "closer") hero.classList.add("hero-react-closer");
  }

  function playProgressParticles(evt) {
    var canvas = el("progress-fx-canvas");
    if (!canvas || state.focusMode || state.reducedMotion) return;
    if (evt === "neutral") return;
    var ctx = canvas.getContext("2d");
    if (!ctx) return;

    if (state.fxRafId) cancelAnimationFrame(state.fxRafId);
    var particles = [];
    var count = evt === "solved" ? 36 : evt === "closer" ? 20 : 10;
    var palette =
      evt === "solved"
        ? ["#22c55e", "#38bdf8", "#facc15", "#f472b6"]
        : evt === "stuck"
        ? ["#f59e0b", "#fb7185"]
        : [state.accent, "#f8fafc", state.accentSecondary];

    for (var i = 0; i < count; i++) {
      particles.push({
        x: evt === "closer" ? 90 + Math.random() * 180 : 120 + Math.random() * 380,
        y: evt === "solved" ? 40 + Math.random() * 60 : 80 + Math.random() * 75,
        vx: evt === "closer" ? -3.5 - Math.random() * 3 : (Math.random() - 0.5) * 4,
        vy: evt === "solved" ? -2.2 + Math.random() * 3.5 : (Math.random() - 0.5) * 1.4,
        r: evt === "closer" ? 2 : 3 + Math.random() * 3,
        len: evt === "closer" ? 18 + Math.random() * 24 : 0,
        color: palette[i % palette.length]
      });
    }

    var start = performance.now();
    var duration = 1400;

    function tick(now) {
      var elapsed = now - start;
      var p = Math.min(1, elapsed / duration);
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      for (var j = 0; j < particles.length; j++) {
        var pt = particles[j];
        pt.x += pt.vx;
        pt.y += pt.vy;
        if (evt === "solved") pt.vy += 0.08;
        ctx.globalAlpha = Math.max(0, 1 - p);
        ctx.strokeStyle = pt.color;
        ctx.fillStyle = pt.color;
        if (pt.len > 0) {
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.moveTo(pt.x, pt.y);
          ctx.lineTo(pt.x + pt.len, pt.y);
          ctx.stroke();
        } else {
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, pt.r, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.globalAlpha = 1;
      if (p < 1) {
        state.fxRafId = requestAnimationFrame(tick);
      } else {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        state.fxRafId = null;
      }
    }
    state.fxRafId = requestAnimationFrame(tick);
  }

  function setProgress(payload) {
    var val = Math.max(0, Math.min(100, Number(payload.value || 0)));
    var evt = payload.event || "neutral";
    var reason = payload.reason || "";

    var bar = el("progress-bar-fill");
    var label = el("progress-status-label");
    if (bar) bar.style.width = val + "%";
    if (label) label.textContent = val + "% (" + evt + ") — " + reason;

    var stage = el("progress-anim-stage");
    var hero = el("anim-hero");
    var mid = el("anim-bg-mid");
    var fg = el("anim-bg-fg");
    if (!stage || state.focusMode) return;

    var shiftPct = Math.round((val / 100) * 62);
    if (hero) {
      var scale = evt === "solved" ? " scale(1.1)" : evt === "stuck" ? " scale(0.95)" : "";
      hero.style.transform = "translateX(" + shiftPct * 3.2 + "px)" + scale;
    }
    if (!state.reducedMotion) {
      if (mid) mid.style.transform = "translateX(-" + Math.round(shiftPct * 0.25) + "px)";
      if (fg) fg.style.transform = "translateX(-" + Math.round(shiftPct * 0.5) + "px)";
    }

    triggerHeroReaction(evt);
    playProgressParticles(evt);
    playLottieEffect(evt);
  }

  function playLottieEffect(evt) {
    var box = el("anim-lottie-box");
    if (!box || state.focusMode || state.reducedMotion) return;
    if (typeof window.lottie === "undefined") return;
    var effectName = evt === "solved" ? "solved" : evt === "stuck" ? "stuck" : "closer";
    var url =
      "/theme-assets/" +
      encodeURIComponent(state.assetPackId) +
      "/effects/" +
      effectName +
      ".json";
    box.innerHTML = "";
    try {
      window.lottie.loadAnimation({
        container: box,
        renderer: "svg",
        loop: false,
        autoplay: true,
        path: url
      });
    } catch (_err) {
      box.innerHTML = "";
    }
  }

  function applyThemePack(themeCfg, customAnalogyText) {
    if (!themeCfg) return;
    state.themeId = themeCfg.id || "cars";
    state.assetPackId = themeCfg.asset_pack_id || themeCfg.id || "cars";
    if (themeCfg.colors) {
      var root = document.documentElement;
      if (themeCfg.colors.accent) {
        state.accent = themeCfg.colors.accent;
        root.style.setProperty("--accent", themeCfg.colors.accent);
      }
      if (themeCfg.colors.accent_secondary) {
        state.accentSecondary = themeCfg.colors.accent_secondary;
        root.style.setProperty("--accent-secondary", themeCfg.colors.accent_secondary);
      }
    }
    var sky = el("anim-bg-sky");
    var mid = el("anim-bg-mid");
    var fg = el("anim-bg-fg");
    var hero = el("anim-hero");
    var base = "/theme-assets/" + encodeURIComponent(state.assetPackId) + "/layers/";
    if (sky && !state.plainBg) sky.src = base + "bg_sky.webp";
    if (mid && !state.plainBg) mid.src = base + "bg_mid.webp";
    if (fg && !state.plainBg) fg.src = base + "bg_fg.webp";
    if (hero) hero.src = base + "hero.webp";

    var badge = el("active-theme-badge");
    if (badge) badge.textContent = themeCfg.name || state.themeId;

    var analogyEl = el("active-analogy-text");
    if (analogyEl) {
      if (customAnalogyText) {
        analogyEl.textContent = customAnalogyText;
      } else if (themeCfg.analogy_map) {
        var concept = analogyEl.getAttribute("data-concept") || "indexing";
        var key = concept === "boundary" || concept === "logic" || concept === "syntax" ? "condition" : concept;
        analogyEl.textContent = themeCfg.analogy_map[key] || themeCfg.analogy_map.indexing || "";
      }
    }
  }

  function showProgressMode() {
    stopConceptPlayback();
    var pPanel = el("progress-anim-panel");
    var cPanel = el("concept-anim-panel");
    if (pPanel) pPanel.classList.remove("hidden");
    if (cPanel) cPanel.classList.add("hidden");
  }

  function showConceptMode(traceData) {
    var pPanel = el("progress-anim-panel");
    var cPanel = el("concept-anim-panel");
    if (pPanel) pPanel.classList.add("hidden");
    if (cPanel) cPanel.classList.remove("hidden");

    state.traceSteps = Array.isArray(traceData.steps) ? traceData.steps : [];
    state.traceIndex = 0;
    state.prevTraceIndex = 0;
    state.concept = traceData.concept || "indexing";
    state.realTerm = traceData.real_term || state.concept;
    state.passed = Boolean(traceData.passed);
    var skins = traceData.theme_skins || {};
    state.skinLabel = skins[state.concept] || skins.condition || skins.index || "Steps";

    var termEl = el("concept-real-term");
    if (termEl) termEl.textContent = state.realTerm + " (" + state.skinLabel + ")";
    var exBox = el("concept-example-box");
    if (exBox) {
      if (traceData.example_pattern) {
        exBox.textContent = traceData.example_pattern;
        exBox.classList.remove("hidden");
      } else {
        exBox.classList.add("hidden");
      }
    }
    if (traceData.analogy_text && el("active-analogy-text")) {
      el("active-analogy-text").textContent = traceData.analogy_text;
      el("active-analogy-text").setAttribute("data-concept", state.concept);
    }

    var slider = el("concept-step-slider");
    if (slider) {
      slider.max = String(Math.max(0, state.traceSteps.length - 1));
      slider.value = "0";
    }
    animateConceptStep();
  }

  function drawRoundedBox(ctx, x, y, w, h, r, fill, stroke, lineW) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.lineWidth = lineW || 2;
      ctx.strokeStyle = stroke;
      ctx.stroke();
    }
  }

  function drawBoundaryVisualizer(ctx, w, step, prevStep, t) {
    var vars = step.vars || {};
    var isExc = step.event === "exception";
    var keys = Object.keys(vars);
    var numLabel = keys[0] || "numerator";
    var divLabel = keys[1] || keys[0] || "divisor";
    var numVal = keys[0] ? String(vars[keys[0]]) : "?";
    var divVal = keys[1] ? String(vars[keys[1]]) : keys[0] ? String(vars[keys[0]]) : "?";
    var isZero = divVal === "0" || divVal === "0.0" || isExc;

    // Animated flow pipe
    var pipeY = 148;
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 10;
    ctx.beginPath();
    ctx.moveTo(90, pipeY);
    ctx.lineTo(540, pipeY);
    ctx.stroke();

    // Animated pulse dot along pipe
    var pulseX = isZero ? 90 + easeOutCubic(t) * 195 : 90 + easeOutCubic(t) * 430;
    ctx.fillStyle = isZero ? "#ef4444" : state.accent;
    ctx.beginPath();
    ctx.arc(pulseX, pipeY, 7, 0, Math.PI * 2);
    ctx.fill();

    // Left: Numerator node
    drawRoundedBox(ctx, 28, 124, 130, 48, 8, "#1e293b", state.accent, 2);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px monospace";
    ctx.fillText(numLabel, 40, 142);
    ctx.fillStyle = "#f8fafc";
    ctx.font = "bold 14px monospace";
    ctx.fillText(numVal.slice(0, 12), 40, 162);

    // Center: Divisor Gate / Traffic Light
    var shake = isExc && t < 0.8 ? Math.sin(t * Math.PI * 6) * 4 : 0;
    drawRoundedBox(
      ctx,
      250 + shake,
      114,
      146,
      68,
      10,
      isZero ? "#450a0a" : "#052e16",
      isZero ? "#ef4444" : "#22c55e",
      2.5
    );
    ctx.fillStyle = isZero ? "#fecaca" : "#bbf7d0";
    ctx.font = "bold 12px sans-serif";
    ctx.fillText("DIVISOR GATE: " + divLabel, 260 + shake, 134);
    ctx.font = "bold 15px monospace";
    ctx.fillText(divVal + (isZero ? "  [BLOCKED ÷ 0]" : "  [SAFE]"), 260 + shake, 160);

    // Right: Result node
    drawRoundedBox(
      ctx,
      482,
      124,
      130,
      48,
      8,
      "#1e293b",
      isZero ? "#7f1d1d" : "#22c55e",
      2
    );
    ctx.fillStyle = isZero ? "#fca5a5" : "#bbf7d0";
    ctx.font = "bold 12px sans-serif";
    ctx.fillText(isZero ? "ZeroDivisionError" : "Valid Division", 494, 152);
  }

  function drawIndexingVisualizer(ctx, w, step, prevStep, t) {
    var vars = step.vars || {};
    var isExc = step.event === "exception";
    var idxVal = vars.i !== undefined ? Number(vars.i) : 0;
    var prevIdx = prevStep && prevStep.vars && prevStep.vars.i !== undefined ? Number(prevStep.vars.i) : idxVal;
    if (isNaN(idxVal)) idxVal = 0;
    if (isNaN(prevIdx)) prevIdx = idxVal;

    var slotCount = 4;
    var slotW = 92;
    var gap = 12;
    var startX = 28;
    var y = 136;

    for (var s = 0; s < slotCount; s++) {
      var x = startX + s * (slotW + gap);
      var active = s === idxVal && !isExc;
      drawRoundedBox(
        ctx,
        x,
        y,
        slotW,
        52,
        8,
        active ? "#172554" : "#1e293b",
        active ? state.accent : "#475569",
        active ? 2.5 : 1.5
      );
      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px monospace";
      ctx.fillText("index [" + s + "]", x + 10, y + 18);
      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 13px monospace";
      ctx.fillText("item " + s, x + 10, y + 38);
    }

    // Ghost out-of-bounds slot [4]
    var ghostX = startX + slotCount * (slotW + gap);
    ctx.save();
    ctx.setLineDash([5, 4]);
    drawRoundedBox(
      ctx,
      ghostX,
      y,
      118,
      52,
      8,
      isExc ? "#450a0a" : "#0f172a",
      isExc ? "#ef4444" : "#475569",
      2
    );
    ctx.restore();
    ctx.fillStyle = isExc ? "#fecaca" : "#64748b";
    ctx.font = "bold 11px monospace";
    ctx.fillText("OUT OF BOUNDS", ghostX + 10, y + 22);
    ctx.fillText("index [" + slotCount + "]", ghostX + 10, y + 40);

    // Animated pointer gliding smoothly
    var targetSlot = isExc ? slotCount : Math.max(0, Math.min(slotCount - 1, idxVal));
    var interpSlot = prevIdx + (targetSlot - prevIdx) * easeOutCubic(t);
    var ptrX = startX + interpSlot * (slotW + gap) + slotW / 2;
    ctx.fillStyle = isExc ? "#ef4444" : state.accentSecondary;
    ctx.beginPath();
    ctx.moveTo(ptrX, y - 6);
    ctx.lineTo(ptrX - 8, y - 20);
    ctx.lineTo(ptrX + 8, y - 20);
    ctx.closePath();
    ctx.fill();
  }

  function updateWhyExplanation(step, isExc) {
    var whyEl = el("concept-why-box");
    if (!whyEl) return;
    var vars = step.vars || {};
    var varList = Object.keys(vars)
      .map(function (k) {
        return k + " = " + vars[k];
      })
      .join(", ");

    if (isExc) {
      whyEl.textContent =
        "Line " +
        (step.line || "?") +
        " raised " +
        (step.type || state.realTerm) +
        (step.message ? " (" + step.message + ")" : "") +
        (varList ? " while holding " + varList : "") +
        " — edit that line and click Run & Check Attempt to animate your fix.";
    } else if (state.passed && state.traceIndex === state.traceSteps.length - 1) {
      whyEl.textContent =
        "Fix verified! Line " +
        (step.line || "?") +
        (varList ? " finished cleanly with " + varList : " completed cleanly with no errors") +
        ".";
    } else {
      whyEl.textContent =
        "Executing line " +
        (step.line || "?") +
        (varList ? " with " + varList : " (initializing)") +
        (state.passed
          ? " — trace confirms your updated code runs cleanly."
          : " — watch how values change before the failure.");
    }
  }

  function drawConceptFrame(t) {
    var canvas = el("concept-canvas");
    var caption = el("concept-step-caption");
    if (!canvas) return;
    var ctx = canvas.getContext("2d");
    if (!ctx) return;

    var w = canvas.width;
    var h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, w, h);

    if (!state.traceSteps.length) {
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "14px sans-serif";
      ctx.fillText("No trace steps captured for this run.", 18, 45);
      if (caption) caption.textContent = "No trace steps available.";
      return;
    }

    var step = state.traceSteps[state.traceIndex] || state.traceSteps[0];
    var prevStep = state.traceIndex > 0 ? state.traceSteps[state.traceIndex - 1] : null;
    var isExc = step.event === "exception";
    var prevVars = prevStep && prevStep.vars ? prevStep.vars : {};
    var stepVars = step.vars && Object.keys(step.vars).length ? step.vars : null;
    var vars = stepVars || (isExc ? prevVars : {});
    var resolvedStep = Object.assign({}, step, { vars: vars });

    // Top bar: theme skin + real programming term + chosen theme motif badge
    ctx.fillStyle = isExc ? "#fecaca" : state.accent;
    ctx.font = "bold 14px sans-serif";
    ctx.fillText(
      state.skinLabel + " — Python: " + state.realTerm + " (Line " + (step.line || "?") + ")",
      16,
      24
    );
    drawRoundedBox(ctx, w - 156, 7, 140, 22, 11, "#1e293b", state.accentSecondary, 1.5);
    ctx.fillStyle = state.accentSecondary;
    ctx.font = "bold 11px sans-serif";
    ctx.fillText("Theme: " + String(state.themeId || "cars").toUpperCase(), w - 144, 22);

    // Variable cards row (top half) with animated pulse when changed
    var keys = Object.keys(vars);
    var boxCount = Math.max(3, Math.min(5, keys.length));
    var boxW = Math.min(130, Math.floor((w - 36) / boxCount));
    for (var i = 0; i < boxCount; i++) {
      var x = 18 + i * (boxW + 8);
      var y = 38;
      var k = keys[i];
      var changed = k && prevVars[k] !== vars[k];
      var pulseAlpha = changed ? 0.35 + 0.65 * Math.sin(t * Math.PI) : 0;

      drawRoundedBox(
        ctx,
        x,
        y,
        boxW,
        58,
        8,
        changed ? "#172554" : "#1e293b",
        isExc ? "#ef4444" : changed ? state.accentSecondary : "#475569",
        changed ? 2.5 : 1.5
      );
      if (changed && pulseAlpha > 0) {
        ctx.fillStyle = "rgba(245, 158, 11, " + (0.14 * pulseAlpha).toFixed(2) + ")";
        ctx.fillRect(x, y, boxW, 58);
      }

      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px monospace";
      ctx.fillText((k || "slot " + i).slice(0, 14), x + 8, y + 18);

      ctx.fillStyle = isExc ? "#fca5a5" : "#f8fafc";
      ctx.font = "bold 13px monospace";
      ctx.fillText((k ? String(vars[k]) : "—").slice(0, 14), x + 8, y + 40);
    }

    // Sync editor line highlight directly with current animated execution step
    if (window.highlightThinkCodeLine && step.line) {
      window.highlightThinkCodeLine(step.line, isExc ? "error" : "trace");
    }

    // Concept-specific visual explanation in bottom half
    var termLower = (state.realTerm + " " + state.concept).toLowerCase();
    var atLastClean = state.passed && !isExc && state.traceIndex === state.traceSteps.length - 1;
    if (atLastClean) {
      var doneW = Math.max(120, Math.round((w - 40) * easeOutCubic(t)));
      drawRoundedBox(ctx, 18, 126, w - 36, 62, 8, "#052e16", "#22c55e", 2.5);
      ctx.fillStyle = "rgba(34, 197, 94, 0.25)";
      ctx.fillRect(20, 128, Math.min(w - 40, doneW), 58);
      ctx.fillStyle = "#bbf7d0";
      ctx.font = "bold 13px sans-serif";
      ctx.fillText(
        "Fix Verified! Code completed through line " + (step.line || "?") + " cleanly.",
        30,
        162
      );
    } else if (termLower.indexOf("zerodivision") !== -1 || state.concept === "boundary" || state.concept === "condition") {
      drawBoundaryVisualizer(ctx, w, resolvedStep, prevStep, t);
    } else if (termLower.indexOf("index") !== -1 || state.concept === "indexing") {
      drawIndexingVisualizer(ctx, w, resolvedStep, prevStep, t);
    } else {
      // Animated execution highlight bar for loop / scope / type / logic
      var barW = Math.max(80, Math.round((w - 40) * ((state.traceIndex + 1) / state.traceSteps.length) * easeOutCubic(t)));
      drawRoundedBox(ctx, 18, 126, w - 36, 62, 8, "#1e293b", isExc ? "#ef4444" : state.accent, 2);
      ctx.fillStyle = isExc ? "rgba(239,68,68,0.28)" : "rgba(56,189,248,0.22)";
      ctx.fillRect(20, 128, Math.min(w - 40, barW), 58);
      ctx.fillStyle = isExc ? "#fecaca" : "#f8fafc";
      ctx.font = "bold 13px sans-serif";
      ctx.fillText(
        isExc
          ? "Exception on line " + (step.line || "?") + ": " + (step.type || "") + " — " + (step.message || "")
          : "Active step on line " + (step.line || "?") + " (" + state.skinLabel + ")",
        30,
        162
      );
    }

    updateWhyExplanation(resolvedStep, isExc);
    if (caption) {
      caption.textContent =
        "Step " +
        (state.traceIndex + 1) +
        "/" +
        state.traceSteps.length +
        " • Line " +
        (step.line || "?") +
        (isExc ? " • " + step.type : "");
    }
    var slider = el("concept-step-slider");
    if (slider) slider.value = String(state.traceIndex);
  }

  function animateConceptStep() {
    if (state.rafId) cancelAnimationFrame(state.rafId);
    if (state.reducedMotion) {
      drawConceptFrame(1);
      return;
    }
    var start = performance.now();
    var duration = 420;
    function frame(now) {
      var t = Math.min(1, (now - start) / duration);
      drawConceptFrame(t);
      if (t < 1) {
        state.rafId = requestAnimationFrame(frame);
      } else {
        state.rafId = null;
      }
    }
    state.rafId = requestAnimationFrame(frame);
  }

  function stopConceptPlayback() {
    if (state.playingTimer) {
      clearInterval(state.playingTimer);
      state.playingTimer = null;
    }
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  window.ThinkCodeAnim = {
    init: function (opts) {
      state.themeId = opts.themeId || "cars";
      state.assetPackId = opts.assetPackId || opts.themeId || "cars";
      state.focusMode = Boolean(opts.focusMode);
      document.documentElement.setAttribute("data-focus-mode", state.focusMode ? "true" : "false");
      state.plainBg = Boolean(opts.plainBg);
      applyThemePack(opts.themeConfig);
      setProgress(opts.initialProgress || { value: 25, event: "neutral", reason: "Session ready" });
      showProgressMode();
    },
    setProgress: setProgress,
    applyThemePack: applyThemePack,
    onCodeEdited: function () {
      var syncBadge = el("anim-code-sync-badge");
      if (syncBadge) {
        syncBadge.textContent = "Code edited — click Run & Check Attempt to animate fix";
        syncBadge.className = "badge badge-sample";
      }
    },
    onCodeAttemptResult: function (data) {
      if (!data) return;
      if (data.progress) setProgress(data.progress);
      if (window.highlightThinkCodeLine) {
        if (data.passed) {
          window.highlightThinkCodeLine(null, "clear");
          if (window.pulseThinkCodeSuccess) window.pulseThinkCodeSuccess();
        } else if (data.error_line && data.concept !== "none") {
          window.highlightThinkCodeLine(data.error_line, "error");
        } else {
          window.highlightThinkCodeLine(null, "clear");
        }
      }
      var syncBadge = el("anim-code-sync-badge");
      if (syncBadge) {
        if (data.passed) {
          syncBadge.textContent = "Solved! Code verified in sandbox";
          syncBadge.className = "badge badge-ok";
        } else if (data.error_line && data.concept !== "none") {
          syncBadge.textContent =
            "Synced to Line " + data.error_line + " (" + (data.error_type || "error") + ")";
          syncBadge.className = "badge badge-blocked";
        } else if (data.concept === "none") {
          syncBadge.textContent = "Clean run — no errors detected";
          syncBadge.className = "badge badge-ok";
        } else {
          syncBadge.textContent = "Run checked — review output & hints";
          syncBadge.className = "badge badge-sample";
        }
      }
      var analogyEl = el("active-analogy-text");
      if (analogyEl && data.analogy_text) {
        analogyEl.textContent = data.analogy_text;
        if (data.concept) analogyEl.setAttribute("data-concept", data.concept);
      }
      var confEl = el("confidence-badge");
      if (confEl && typeof data.confidence === "number") {
        confEl.textContent = "Confidence: " + Math.round(data.confidence * 100) + "%";
      }
      var cPanel = el("concept-anim-panel");
      if (cPanel && !cPanel.classList.contains("hidden") && Array.isArray(data.steps) && data.steps.length) {
        showConceptMode(data);
      }
    },
    setFocusMode: function (enabled) {
      state.focusMode = Boolean(enabled);
      document.documentElement.setAttribute("data-focus-mode", state.focusMode ? "true" : "false");
      var stage = el("progress-anim-stage");
      if (stage) stage.classList.toggle("hidden", state.focusMode);
    },
    setPlainBg: function (plain) {
      state.plainBg = Boolean(plain);
      var layers = document.querySelectorAll(".anim-layer");
      layers.forEach(function (img) {
        img.classList.toggle("hidden", state.plainBg);
      });
    },
    openConcept: showConceptMode,
    closeConcept: showProgressMode,
    stepNext: function () {
      if (!state.traceSteps.length) return;
      state.prevTraceIndex = state.traceIndex;
      state.traceIndex = Math.min(state.traceSteps.length - 1, state.traceIndex + 1);
      animateConceptStep();
    },
    stepPrev: function () {
      if (!state.traceSteps.length) return;
      state.prevTraceIndex = state.traceIndex;
      state.traceIndex = Math.max(0, state.traceIndex - 1);
      animateConceptStep();
    },
    scrubTo: function (idx) {
      if (!state.traceSteps.length) return;
      state.prevTraceIndex = state.traceIndex;
      state.traceIndex = Math.max(0, Math.min(state.traceSteps.length - 1, Number(idx)));
      animateConceptStep();
    },
    togglePlay: function () {
      if (state.playingTimer) {
        stopConceptPlayback();
        return false;
      }
      state.playingTimer = setInterval(function () {
        if (state.traceIndex >= state.traceSteps.length - 1) {
          stopConceptPlayback();
          return;
        }
        state.prevTraceIndex = state.traceIndex;
        state.traceIndex += 1;
        animateConceptStep();
      }, 850);
      return true;
    }
  };
})();
