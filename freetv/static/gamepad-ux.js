/* Virtual gamepad UX with Xbox / Nintendo Switch / PlayStation layouts. */
(function (root) {
  const $ = id => document.getElementById(id);

  const STORAGE_KEY = "freetv.gamepad.layout";
  const KEY_STORAGE = "freetv.gamepad.keyboard";
  const DEADZONE = 0.35;

  /* Standard Gamepad API index order (0..3 = south, east, west, north) per layout. */
  const PHYSICAL_FACE_MAP = {
    xbox: ["a", "b", "x", "y"],
    switch: ["b", "a", "y", "x"],
    playstation: ["a", "b", "x", "y"]
  };

  /* W3C Standard Gamepad button indices shared by every controller layout. */
  const STANDARD_BUTTON_MAP = {
    4: "l", 5: "r", 6: "l2", 7: "r2", 8: "select", 9: "start",
    10: "l3", 11: "r3", 12: "up", 13: "down", 14: "left", 15: "right", 16: "home"
  };

  function applyDeadzone(x, y, deadzone) {
    const threshold = typeof deadzone === "number" ? deadzone : DEADZONE;
    const dx = Number(x) || 0;
    const dy = Number(y) || 0;
    const magnitude = Math.hypot(dx, dy);
    let direction = "";
    if (magnitude >= threshold) {
      if (Math.abs(dx) >= Math.abs(dy)) direction = dx > 0 ? "right" : "left";
      else direction = dy > 0 ? "down" : "up";
    }
    return { x: dx, y: dy, magnitude: magnitude, direction: direction };
  }

  function mapStandardGamepad(pad, layout, deadzone) {
    const mapping = {};
    if (!pad) return mapping;
    const faceMap = PHYSICAL_FACE_MAP[layout] || PHYSICAL_FACE_MAP.xbox;
    const buttons = pad.buttons || [];
    [0, 1, 2, 3].forEach(index => {
      if (buttons[index] && buttons[index].pressed) mapping[faceMap[index]] = true;
    });
    Object.keys(STANDARD_BUTTON_MAP).forEach(index => {
      const item = buttons[Number(index)];
      if (item && item.pressed) mapping[STANDARD_BUTTON_MAP[index]] = true;
    });
    const axes = pad.axes || [];
    const stick = applyDeadzone(axes[0], axes[1], deadzone);
    if (stick.direction) mapping[stick.direction] = true;
    return mapping;
  }

  function detectLayoutFromId(id) {
    const text = String(id || "").toLowerCase();
    if (text.includes("nintendo") || text.includes("switch") || text.includes("pro controller") || text.includes("joy-con")) return "switch";
    if (text.includes("playstation") || text.includes("dualshock") || text.includes("dualsense") || text.includes("sony") || text.includes("ps4") || text.includes("ps5")) return "playstation";
    if (text.includes("xbox") || text.includes("xinput")) return "xbox";
    return null;
  }

  const gamepadCore = {
    DEADZONE, PHYSICAL_FACE_MAP, STANDARD_BUTTON_MAP,
    applyDeadzone, mapStandardGamepad, detectLayoutFromId
  };
  if (typeof module !== "undefined" && module.exports) module.exports = gamepadCore;
  if (root) root.FreeTVGamepadCore = gamepadCore;
  if (!root || !root.FreeTV) return;

  const PAD_LAYOUTS = {
    xbox: {
      name: "Xbox",
      shoulders: [
        { action: "l2", label: "LT", trigger: true },
        { action: "l", label: "LB" },
        { action: "r", label: "RB" },
        { action: "r2", label: "RT", trigger: true }
      ],
      faces: [
        { action: "a", label: "A", pos: "south", color: "green" },
        { action: "b", label: "B", pos: "east", color: "red" },
        { action: "x", label: "X", pos: "west", color: "blue" },
        { action: "y", label: "Y", pos: "north", color: "yellow" }
      ],
      center: [
        { action: "select", label: "View", glyph: "▣" },
        { action: "home", label: "Home", glyph: "✕", home: true },
        { action: "start", label: "Menu", glyph: "☰" }
      ],
      stickOrder: "leftTop"
    },
    switch: {
      name: "Nintendo Switch",
      shoulders: [
        { action: "zl", label: "ZL", trigger: true },
        { action: "l", label: "L" },
        { action: "r", label: "R" },
        { action: "zr", label: "ZR", trigger: true }
      ],
      faces: [
        { action: "b", label: "B", pos: "south", color: "green" },
        { action: "a", label: "A", pos: "east", color: "red" },
        { action: "y", label: "Y", pos: "west", color: "yellow" },
        { action: "x", label: "X", pos: "north", color: "blue" }
      ],
      center: [
        { action: "select", label: "Select", glyph: "−" },
        { action: "screenshot", label: "Capture", glyph: "◎" },
        { action: "home", label: "Home", glyph: "⌂", home: true },
        { action: "start", label: "Start", glyph: "+" }
      ],
      stickOrder: "leftTop"
    },
    playstation: {
      name: "PlayStation",
      shoulders: [
        { action: "l2", label: "L2", trigger: true },
        { action: "l1", label: "L1" },
        { action: "r1", label: "R1" },
        { action: "r2", label: "R2", trigger: true }
      ],
      faces: [
        { action: "a", label: "✕", pos: "south", color: "blue" },
        { action: "b", label: "○", pos: "east", color: "red" },
        { action: "x", label: "□", pos: "west", color: "pink" },
        { action: "y", label: "△", pos: "north", color: "green" }
      ],
      center: [
        { action: "select", label: "Create", glyph: "▢" },
        { action: "select", label: "Touchpad", glyph: "▭", touchpad: true },
        { action: "home", label: "PS Home", glyph: "⌂", home: true },
        { action: "start", label: "Options", glyph: "☰" }
      ],
      stickOrder: "symmetricLow"
    }
  };

  const UTILITIES = [
    { action: "pause", label: "暂停/继续" },
    { action: "menu", label: "菜单" },
    { action: "save_state", label: "存档" },
    { action: "load_state", label: "读档" },
    { action: "fast_forward", label: "快进" },
    { action: "rewind", label: "倒带" },
    { action: "reset", label: "重置" },
    { action: "screenshot", label: "截图" }
  ];

  const KEY_BINDINGS = {
    ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
    w: "up", s: "down", a: "left", d: "right",
    W: "up", S: "down", A: "left", D: "right",
    j: "a", k: "b", u: "x", i: "y",
    J: "a", K: "b", U: "x", I: "y",
    q: "l", e: "r", z: "l2", c: "r2",
    Q: "l", E: "r", Z: "l2", C: "r2",
    Enter: "start", Backspace: "select",
    m: "home", M: "home", p: "pause", P: "pause",
    f: "fast_forward", F: "fast_forward", r: "rewind", R: "rewind",
    "5": "save_state", "9": "load_state", t: "screenshot", T: "screenshot"
  };

  let currentLayout = "xbox";
  let gamepadIndex = null;
  let lastPadButtons = {};
  const pressedKeys = new Set();

  function setLastAction(action) {
    const chip = $("gamepadLastAction");
    if (!chip) return;
    chip.textContent = "最近输入 · " + (window.FreeTV.gamingLabels[action] || action);
  }

  async function sendAction(action, options) {
    setLastAction(action);
    return window.FreeTV.sendGameInput(action, { quiet: true, holdMs: options && options.holdMs });
  }

  function attachPress(button) {
    const action = button.dataset.action;
    if (!action) return;
    button.addEventListener("pointerdown", event => {
      event.preventDefault();
      button.classList.add("pressed");
      sendAction(action);
    });
    const clear = () => button.classList.remove("pressed");
    button.addEventListener("pointerup", clear);
    button.addEventListener("pointercancel", clear);
    button.addEventListener("pointerleave", clear);
    button.addEventListener("click", event => event.preventDefault());
  }

  function renderShoulders(layout) {
    const container = $("padShoulders");
    if (!container) return;
    container.textContent = "";
    const left = document.createElement("div");
    left.className = "pad-shoulder-rail";
    const right = document.createElement("div");
    right.className = "pad-shoulder-rail";
    layout.shoulders.forEach((spec, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "shoulder-btn" + (spec.trigger ? " trigger" : "");
      button.dataset.action = spec.action;
      button.textContent = spec.label;
      button.title = spec.label;
      attachPress(button);
      (index < 2 ? left : right).appendChild(button);
    });
    container.appendChild(left);
    container.appendChild(right);
  }

  function renderDpad() {
    const container = $("padDpad");
    if (!container) return;
    container.textContent = "";
    const dirs = [
      ["up", "▲", "up"], ["down", "▼", "down"], ["left", "◀", "left"], ["right", "▶", "right"]
    ];
    dirs.forEach(([action, glyph, pos]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "pad-btn dpad-btn " + pos;
      button.dataset.action = action;
      button.textContent = glyph;
      button.setAttribute("aria-label", action);
      attachPress(button);
      container.appendChild(button);
    });
  }

  function renderFaces(layout) {
    const container = $("padFaces");
    if (!container) return;
    container.textContent = "";
    layout.faces.forEach(spec => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "pad-btn face-btn pos-" + spec.pos + " color-" + spec.color;
      button.dataset.action = spec.action;
      button.dataset.position = spec.pos;
      button.textContent = spec.label;
      button.title = spec.label + " → " + spec.action;
      attachPress(button);
      container.appendChild(button);
    });
  }

  function renderCenter(layout) {
    const container = $("padCenter");
    if (!container) return;
    container.textContent = "";
    layout.center.forEach(spec => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "center-btn" + (spec.touchpad ? " touchpad" : "");
      button.dataset.action = spec.action;
      button.title = spec.label + " → " + spec.action;
      button.textContent = spec.glyph ? spec.glyph + " " + spec.label : spec.label;
      attachPress(button);
      container.appendChild(button);
    });
  }

  function setupStick(container, side) {
    if (!container) return;
    container.textContent = "";
    const base = document.createElement("div");
    base.className = "stick-base";
    const knob = document.createElement("div");
    knob.className = "stick-knob";
    const label = document.createElement("span");
    label.className = "stick-label";
    label.textContent = side === "left" ? "L" : "R";
    base.appendChild(knob);
    base.appendChild(label);
    container.appendChild(base);

    const maxTravel = 30;
    let active = null;
    let currentDir = "";
    let repeatTimer = null;
    let repeatInterval = null;

    const stopRepeat = () => {
      clearTimeout(repeatTimer);
      clearInterval(repeatInterval);
      repeatTimer = null;
      repeatInterval = null;
    };
    const reset = () => {
      active = null;
      currentDir = "";
      base.classList.remove("dragging");
      knob.style.transform = "translate(0px, 0px)";
      stopRepeat();
    };
    const move = event => {
      if (!active) return;
      const rect = base.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      let dx = (event.clientX - cx) / (rect.width / 2);
      let dy = (event.clientY - cy) / (rect.height / 2);
      const length = Math.hypot(dx, dy);
      if (length > 1) { dx /= length; dy /= length; }
      knob.style.transform = "translate(" + (dx * maxTravel) + "px, " + (dy * maxTravel) + "px)";
      const direction = applyDeadzone(dx, dy, DEADZONE).direction;
      if (direction !== currentDir) {
        currentDir = direction;
        stopRepeat();
        if (direction) {
          sendAction(direction);
          repeatTimer = setTimeout(() => {
            repeatInterval = setInterval(() => { if (currentDir) sendAction(currentDir); }, 160);
          }, 320);
        }
      }
    };
    base.addEventListener("pointerdown", event => {
      event.preventDefault();
      active = event.pointerId;
      base.classList.add("dragging");
      if (base.setPointerCapture) {
        try { base.setPointerCapture(event.pointerId); } catch { /* capture optional */ }
      }
      move(event);
    });
    base.addEventListener("pointermove", move);
    const finish = () => {
      if (!active && !currentDir) return;
      reset();
    };
    base.addEventListener("pointerup", finish);
    base.addEventListener("pointercancel", finish);
    base.addEventListener("lostpointercapture", finish);
  }

  function renderUtilities() {
    const container = $("padUtilities");
    if (!container) return;
    container.textContent = "";
    UTILITIES.forEach(spec => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "util-btn";
      button.dataset.action = spec.action;
      button.textContent = spec.label;
      button.title = spec.label + " → " + spec.action;
      attachPress(button);
      container.appendChild(button);
    });
  }

  function applyLayout(layoutKey, persist) {
    const key = PAD_LAYOUTS[layoutKey] ? layoutKey : "xbox";
    currentLayout = key;
    const layout = PAD_LAYOUTS[key];
    const shell = $("gamepadShell");
    if (shell) shell.dataset.layout = key;
    document.querySelectorAll(".layout-btn").forEach(button => {
      const active = button.dataset.layout === key;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    const label = $("gamepadLayoutLabel");
    if (label) label.textContent = layout.name + " 布局";
    renderShoulders(layout);
    renderDpad();
    renderFaces(layout);
    renderCenter(layout);
    renderUtilities();
    setupStick($("padLeftStick"), "left");
    setupStick($("padRightStick"), "right");
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, key); } catch { /* storage may be disabled */ }
    }
  }

  document.querySelectorAll(".layout-btn").forEach(button => {
    button.addEventListener("click", () => {
      applyLayout(button.dataset.layout, true);
      const layout = PAD_LAYOUTS[currentLayout];
      window.FreeTV.toast("手柄布局已切换为 " + layout.name);
    });
  });

  /* Keyboard passthrough */
  const kbToggle = $("keyboardGameToggle");
  function syncKeyboardMode() {
    const on = Boolean(kbToggle && kbToggle.checked);
    window.FreeTV.state.gameKeyboardActive = on;
    try { localStorage.setItem(KEY_STORAGE, on ? "1" : "0"); } catch { /* storage may be disabled */ }
  }
  if (kbToggle) {
    let stored = false;
    try { stored = localStorage.getItem(KEY_STORAGE) === "1"; } catch { stored = false; }
    kbToggle.checked = stored;
    kbToggle.addEventListener("change", () => {
      syncKeyboardMode();
      if (kbToggle.checked) {
        window.FreeTV.setView("gamepad");
        window.FreeTV.toast("游戏键盘直通已开启：方向键/WASD + J K U I 操控游戏");
      } else {
        window.FreeTV.toast("游戏键盘直通已关闭");
      }
    });
    syncKeyboardMode();
  }

  const hintToggle = $("keyHintToggle");
  const hintOverlay = $("keyHintOverlay");
  if (hintToggle && hintOverlay) {
    hintToggle.addEventListener("click", () => {
      hintOverlay.hidden = !hintOverlay.hidden;
      hintToggle.textContent = hintOverlay.hidden ? "键位对照" : "收起键位";
    });
  }

  const keyThrottle = {};
  document.addEventListener("keydown", event => {
    const active = window.FreeTV.state.gameKeyboardActive && window.FreeTV.state.view === "gamepad";
    if (!active) return;
    const target = event.target;
    const tag = (target && target.tagName ? target.tagName : "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable)) return;
    const action = KEY_BINDINGS[event.key];
    if (!action) return;
    event.preventDefault();
    const now = Date.now();
    if (keyThrottle[action] && now - keyThrottle[action] < 70) return;
    keyThrottle[action] = now;
    pressedKeys.add(event.key);
    const selector = '[data-action="' + action + '"]';
    const button = document.querySelector("#gamepadShell " + selector);
    if (button) {
      button.classList.add("pressed");
      setTimeout(() => button.classList.remove("pressed"), 120);
    }
    sendAction(action);
  });
  document.addEventListener("keyup", event => {
    pressedKeys.delete(event.key);
  });

  /* HTML5 Gamepad API support */
  function pollGamepads() {
    const chip = $("gamepadDetected");
    if (!navigator.getGamepads) return;
    let pads = [];
    try { pads = Array.from(navigator.getGamepads()).filter(Boolean); } catch { pads = []; }
    if (!pads.length) {
      gamepadIndex = null;
      lastPadButtons = {};
      if (chip) {
        chip.textContent = "未检测到实体手柄";
        chip.classList.remove("detected");
      }
      return;
    }
    const pad = pads.find(item => item.index === gamepadIndex) || pads[0];
    gamepadIndex = pad.index;
    if (chip) {
      chip.textContent = "已检测到实体手柄 · " + (pad.id || "Gamepad").slice(0, 40);
      chip.classList.add("detected");
    }
    const mapping = mapStandardGamepad(pad, currentLayout);
    Object.keys(mapping).forEach(action => {
      if (!lastPadButtons[action]) {
        lastPadButtons[action] = true;
        const button = document.querySelector('#gamepadShell [data-action="' + action + '"]');
        if (button) {
          button.classList.add("pressed");
          setTimeout(() => button.classList.remove("pressed"), 140);
        }
        sendAction(action);
      }
    });
    Object.keys(lastPadButtons).forEach(action => {
      if (!mapping[action]) delete lastPadButtons[action];
    });
  }

  /* Boot */
  let savedLayout = "xbox";
  try { savedLayout = localStorage.getItem(STORAGE_KEY) || "xbox"; } catch { savedLayout = "xbox"; }
  applyLayout(savedLayout, false);
  setInterval(pollGamepads, 70);
  window.FreeTV.padLayouts = PAD_LAYOUTS;
  window.FreeTV.physicalFaceMap = PHYSICAL_FACE_MAP;
  window.FreeTV.applyGamepadLayout = applyLayout;
  window.FreeTV.detectLayoutFromId = detectLayoutFromId;
  window.FreeTV.gamepadCore = gamepadCore;
})(typeof window !== "undefined" ? window : globalThis);
