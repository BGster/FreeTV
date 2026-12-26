/* G9N9N Google TV remote interactions layered on top of the shared console API. */
(function () {
  const $ = id => document.getElementById(id);
  const api = window.FreeTV ? window.FreeTV.api : null;
  if (!api) return;

  /* Keep the side rocker readout and mute key highlight in sync with shared state. */
  const readout = () => {
    const state = window.FreeTV && window.FreeTV.state ? window.FreeTV.state : {};
    const level = $("volumeLevel");
    if (level) {
      const raw = typeof state.volume === "number" && !Number.isNaN(state.volume) ? state.volume : 30;
      const value = Math.max(0, Math.min(100, Math.round(raw)));
      level.textContent = value + "%";
    }
    const muteKey = $("muteKey");
    if (muteKey) {
      const muted = Boolean(state.muted);
      muteKey.classList.toggle("muted", muted);
      muteKey.setAttribute("aria-pressed", muted ? "true" : "false");
      muteKey.title = muted ? "已静音（点击取消静音）" : "静音（键盘 M）";
    }
  };
  window.FreeTV.syncRemoteIndicators = readout;
  setInterval(readout, 400);
  readout();

  /* G9N9N Assistant / voice key: focus the voice input and give a clear cue. */
  const assistantKey = $("assistantKey");
  if (assistantKey) {
    assistantKey.addEventListener("click", () => {
      assistantKey.classList.add("listening");
      setTimeout(() => assistantKey.classList.remove("listening"), 1500);
      const panel = $("assistantPanel");
      if (panel) {
        panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
        panel.classList.add("is-highlighted");
        setTimeout(() => panel.classList.remove("is-highlighted"), 1200);
      }
      const input = $("voiceText");
      if (input) {
        input.focus();
        input.placeholder = "小飞语音已就绪：说话或输入指令，按 Enter 发送";
      }
      window.FreeTV.toast("小飞语音 / Assistant：已聚焦语音输入");
    });
  }

  /* D-Pad ring: allow swipe/drag gestures around the ring in addition to presses. */
  const ring = document.querySelector(".dpad-ring");
  if (ring) {
    let dragging = false;
    let lastAt = 0;
    let lastDir = "";
    const directionAt = event => {
      const rect = ring.getBoundingClientRect();
      const dx = event.clientX - (rect.left + rect.width / 2);
      const dy = event.clientY - (rect.top + rect.height / 2);
      if (Math.hypot(dx, dy) < 18) return "";
      if (Math.abs(dx) > Math.abs(dy)) return dx > 0 ? "right" : "left";
      return dy > 0 ? "down" : "up";
    };
    ring.addEventListener("pointermove", event => {
      if (!dragging) return;
      const dir = directionAt(event);
      if (!dir || dir === lastDir) return;
      const now = Date.now();
      if (now - lastAt < 220) return;
      lastAt = now;
      lastDir = dir;
      window.FreeTV.sendRemote(dir);
      const button = ring.querySelector('[data-remote="' + dir + '"]');
      if (button) {
        button.classList.add("pressed");
        setTimeout(() => button.classList.remove("pressed"), 130);
      }
    });
    ring.addEventListener("pointerdown", () => { dragging = true; lastDir = ""; });
    const stop = () => { dragging = false; lastDir = ""; };
    ring.addEventListener("pointerup", stop);
    ring.addEventListener("pointercancel", stop);
    ring.addEventListener("pointerleave", stop);
    ring.addEventListener("dblclick", event => {
      if (event.target.closest(".ring-ok")) return;
      window.FreeTV.sendRemote("select");
    });
  }

  /* Mirror physical keyboard remote presses onto the matching G9N9N keys. */
  const keyToSelector = {
    ArrowUp: '[data-remote="up"]', ArrowDown: '[data-remote="down"]',
    ArrowLeft: '[data-remote="left"]', ArrowRight: '[data-remote="right"]',
    Enter: '[data-remote="select"]', Escape: '[data-remote="back"]',
    Backspace: '[data-remote="back"]',
    h: '[data-remote="home"]', H: '[data-remote="home"]',
    i: '[data-remote="info"]', I: '[data-remote="info"]',
    m: "#muteKey", M: "#muteKey", " ": '[data-remote="play_pause"]',
    "+": "#volumeUp", "=": "#volumeUp", "-": "#volumeDown", "_": "#volumeDown"
  };
  document.addEventListener("keydown", event => {
    const target = event.target;
    const tag = (target && target.tagName ? target.tagName : "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || (target && target.isContentEditable)) return;
    if (window.FreeTV.state.gameKeyboardActive && window.FreeTV.state.view === "gamepad") return;
    if (event.repeat) return;
    const selector = keyToSelector[event.key];
    if (!selector) return;
    const button = document.querySelector(selector);
    if (!button) return;
    button.classList.add("pressed");
    setTimeout(() => button.classList.remove("pressed"), 140);
  });

  /* Entering gaming mode recommends/auto-switches to the gamepad view once. */
  let lastGaming = "unknown";
  setInterval(() => {
    const mode = window.FreeTV.state.gamingMode;
    if (mode === "gaming" && lastGaming !== "gaming" && window.FreeTV.state.view === "remote") {
      window.FreeTV.setView("gamepad");
      window.FreeTV.toast("已进入游戏模式，自动切换到手柄视图");
    }
    lastGaming = mode;
  }, 1000);

  /* Power/Input keys flash like physical buttons. */
  ["powerBtn", "inputBtn"].forEach(id => {
    const button = $(id);
    if (!button) return;
    button.addEventListener("pointerdown", () => button.classList.add("pressed"));
    const clear = () => button.classList.remove("pressed");
    button.addEventListener("pointerup", clear);
    button.addEventListener("pointercancel", clear);
    button.addEventListener("pointerleave", clear);
  });

  /* Touch feedback for media and mini keys. */
  document.querySelectorAll(".media-key, .mini-key, .rocker-key, .quick-card").forEach(button => {
    button.addEventListener("pointerdown", () => button.classList.add("pressed"));
    const clear = () => button.classList.remove("pressed");
    button.addEventListener("pointerup", clear);
    button.addEventListener("pointercancel", clear);
    button.addEventListener("pointerleave", clear);
  });
})();
