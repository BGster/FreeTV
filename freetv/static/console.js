const $ = id => document.getElementById(id);
const sessionId = "web-" + Math.random().toString(36).slice(2, 10);
const remoteLabels = {
  up: "上", down: "下", left: "左", right: "右", select: "确认", back: "返回",
  home: "主页", info: "信息", context_menu: "菜单", play_pause: "播放/暂停",
  stop: "停止", mute: "静音", seek_forward: "快进", seek_backward: "快退",
  play: "播放", pause: "暂停", power: "电源"
};
const vncUrl = location.protocol + "//" + location.hostname +
  ":6080/vnc.html?autoconnect=true&resize=scale&view_only=false&quality=6&compression=2";

const agentLabels = { stack: "组合栈 Stack", auto: "Auto", orca: "Orca", pi: "Pi Agent", magpie: "Magpie", rules: "Rules" };
const gamingLabels = {
  a: "A", b: "B", x: "X", y: "Y", start: "Start", select: "Select",
  up: "上", down: "下", left: "左", right: "右", l: "L", r: "R",
  lb: "LB", rb: "RB", l2: "L2", r2: "R2", l3: "L3", r3: "R3",
  l1: "L1", r1: "R1", zl: "ZL", zr: "ZR",
  pause: "暂停/继续", menu: "菜单", home: "Home / Menu", reset: "重置",
  save_state: "存档", load_state: "读档", fast_forward: "快进", rewind: "倒带"
};

let channels = [];
let mediaItems = [];
let jellyfinItems = [];
let currentChannelIndex = -1;
let currentVolume = 30;
let toastTimer = null;
let gamingCurrentGame = "";
let repeatTimer = null;
let repeatInterval = null;
let suppressClick = false;

const state = {
  gamingMode: "unknown",
  gamingInstalled: false,
  gameKeyboardActive: false,
  view: "remote",
  volume: 30,
  muted: false
};
window.FreeTV = { state, sessionId, api, toast, logMessage, showResponse, sendRemote, adjustVolume,
  updateNowPlaying, refresh, refreshGaming, launchGame, stopGaming, sendGameInput, setView,
  command, gamingLabels };

function requireNode(id) {
  const node = $(id);
  if (!node) throw new Error("missing element #" + id);
  return node;
}

async function api(path, body) {
  const options = body ? {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  } : {};
  const response = await fetch(path, options);
  return response.json();
}

function toast(text) {
  const node = requireNode("toast");
  node.textContent = text;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 2200);
}

function logMessage(role, text) {
  const node = document.createElement("div");
  node.className = "msg " + role;
  node.textContent = text;
  const log = requireNode("assistantLog");
  log.appendChild(node);
  while (log.children.length > 12) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

function showResponse(text) {
  const node = $("response");
  if (node) node.textContent = text;
  logMessage("ai", text);
}

function updateNowPlaying(title, stateName, meta) {
  if (title) requireNode("playingTitle").textContent = title;
  if (stateName) {
    const label = stateName === "playing" ? "PLAYING" : stateName === "paused" ? "PAUSED"
      : stateName === "switching" ? "SWITCHING…" : "IDLE";
    requireNode("playingState").textContent = label;
    requireNode("playingState").className = "state-pill " + (stateName || "");
  }
  if (meta !== undefined) requireNode("playingMeta").textContent = meta;
}

function candidatesText(result) {
  const media = (result.results || []).find(item => item.tool === "media.search_play" && item.ok);
  if (!media) return "";
  if (media.result.status === "playing") return "正在播放 " + media.result.playback.title;
  if (media.result.status === "candidates_required") {
    return media.result.candidates.map(item => item.index + ". " + item.title).join("  ") + "；发送“第N个”选择。";
  }
  return "";
}

function describe(result) {
  if (result.response) {
    const extra = candidatesText(result);
    return extra && result.response.indexOf("候选") >= 0 ? result.response + "\n" + extra : result.response;
  }
  if (result.observation) {
    const page = result.observation.page || {};
    return page.state === "playing" ? "正在播放 " + (page.title || "")
      : page.state === "paused" ? "已暂停 " + (page.title || "") : "Kodi 空闲";
  }
  const item = result.results && result.results[0];
  const error = result.error || (item && item.error);
  if (error && error.code === "CONFIRM_REQUIRED") {
    return "需要本机终端确认（30 秒内有效），确认码：" + (error.details && error.details.confirm_id);
  }
  if (error) return "未执行：" + error.code + (error.message ? " · " + error.message : "");
  if (result.volume !== undefined) return "音量已调整为 " + result.volume;
  if (item && item.result && item.result.volume !== undefined) {
    return "音量已调整为 " + item.result.volume;
  }
  if (result.remote) {
    return "遥控 " + (remoteLabels[result.action] || result.action) + " → " + (result.remote.result || "OK");
  }
  const mediaText = candidatesText(result);
  if (mediaText) return mediaText;
  return result.ok ? "完成" : "未完成，请查看审计";
}

function setupScreen() {
  const frame = requireNode("tvFrame");
  frame.addEventListener("load", () => {
    requireNode("vncStatus").textContent = "实时画面 · noVNC :6080";
    requireNode("vncDot").className = "dot on";
  });
  frame.addEventListener("error", () => {
    requireNode("vncStatus").textContent = "noVNC :6080 连接失败";
    requireNode("vncDot").className = "dot";
  });
  requireNode("reconnectBtn").onclick = () => {
    frame.src = vncUrl + "&t=" + Date.now();
  };
  requireNode("openWindowBtn").onclick = () => {
    const link = document.createElement("a");
    link.href = vncUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    document.body.appendChild(link);
    link.click();
    link.remove();
  };
  requireNode("fullscreenBtn").onclick = () => {
    const target = requireNode("tvFrameWrap");
    if (target.requestFullscreen) target.requestFullscreen().catch(() => toast("无法进入全屏"));
  };
  connectScreen();
}

function connectScreen() {
  requireNode("vncStatus").textContent = "noVNC :6080 连接中…";
  requireNode("vncDot").className = "dot warn";
  requireNode("tvFrame").src = vncUrl;
}

/* ---------- views & quick jump ---------- */
function setView(view) {
  const target = view === "gamepad" ? "gamepad" : "remote";
  state.view = target;
  const remoteView = requireNode("remoteView");
  const gamepadView = requireNode("gamepadView");
  remoteView.hidden = target !== "remote";
  gamepadView.hidden = target !== "gamepad";
  document.querySelectorAll("[data-view]").forEach(tab => {
    const active = tab.dataset.view === target;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", active ? "true" : "false");
  });
}

function highlightPanel(panelId) {
  const panel = $(panelId);
  if (!panel) return;
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  panel.classList.add("is-highlighted");
  setTimeout(() => panel.classList.remove("is-highlighted"), 1200);
}
document.querySelectorAll("[data-view]").forEach(tab => {
  tab.addEventListener("click", () => setView(tab.dataset.view || "remote"));
});

document.querySelectorAll("[data-jump]").forEach(button => {
  button.addEventListener("click", () => {
    const target = button.dataset.jump;
    if (target === "iptv") {
      highlightPanel("iptvPanel");
      toast("已定位 IPTV 直播频道");
    } else if (target === "jellyfin") {
      const details = $("jellyfinDetails");
      if (details) details.open = true;
      highlightPanel("iptvPanel");
      toast("已定位 Jellyfin 影库");
    } else if (target === "gaming") {
      setView("gamepad");
      highlightPanel("gamingPanel");
      if (state.gamingInstalled) launchGame();
      else toast("已切换到游戏手柄视图");
    }
  });
});

/* ---------- remote & volume ---------- */
async function sendRemote(action, options) {
  let label = remoteLabels[action] || action;
  if (options && options.label) label = options.label;
  try {
    const result = await api("/api/remote", { action, session_id: sessionId });
    if (!result.ok) {
      toast("遥控失败：" + describe(result));
      return null;
    }
    if (!options || !options.quiet) {
      const output = result.remote || {};
      toast("遥控 " + label + " → " + (output.result || "OK"));
    }
    if (action === "stop") updateNowPlaying("", "idle", "已停止播放");
    if (action === "mute" && result.remote && typeof result.remote.muted === "boolean") {
      updateMuteUI(result.remote.muted);
      if (typeof window.FreeTV.syncRemoteIndicators === "function") window.FreeTV.syncRemoteIndicators();
    }
    return result;
  } catch (error) {
    toast("遥控失败：" + error.message);
    return null;
  }
}

function pressFeedback(button) {
  if (!button) return;
  button.classList.add("pressed");
  setTimeout(() => button.classList.remove("pressed"), 130);
}

function bindRemoteButton(button) {
  button.addEventListener("click", event => {
    if (suppressClick) {
      event.preventDefault();
      suppressClick = false;
      return;
    }
    pressFeedback(button);
    sendRemote(button.dataset.remote);
  });
  if (!button.dataset.repeat) return;
  const stop = () => {
    clearTimeout(repeatTimer);
    clearInterval(repeatInterval);
    repeatTimer = null;
    repeatInterval = null;
  };
  button.addEventListener("pointerdown", event => {
    if (event.button !== undefined && event.button !== 0) return;
    let held = false;
    stop();
    repeatTimer = setTimeout(() => {
      held = true;
      repeatInterval = setInterval(() => sendRemote(button.dataset.remote, { quiet: true }), 130);
    }, 420);
    const onUp = () => {
      stop();
      if (held) {
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 220);
      }
      button.removeEventListener("pointerup", onUp);
      button.removeEventListener("pointercancel", onUp);
      button.removeEventListener("pointerleave", onUp);
    };
    button.addEventListener("pointerup", onUp);
    button.addEventListener("pointercancel", onUp);
    button.addEventListener("pointerleave", onUp);
  });
}
document.querySelectorAll("[data-remote]").forEach(bindRemoteButton);

function updateVolumeUI(volume) {
  if (typeof volume !== "number" || Number.isNaN(volume)) return;
  const clamped = Math.max(0, Math.min(100, Math.round(volume)));
  currentVolume = clamped;
  state.volume = clamped;
  const node = $("volumeLevel");
  if (node) node.textContent = clamped + "%";
}

function updateMuteUI(muted) {
  if (typeof muted !== "boolean") return;
  state.muted = muted;
  const button = $("muteKey");
  if (button) {
    button.classList.toggle("muted", muted);
    button.setAttribute("aria-pressed", muted ? "true" : "false");
  }
}

async function adjustVolume(delta) {
  const target = Math.max(0, Math.min(100, currentVolume + delta));
  if (target === currentVolume) return toast("音量已在边界");
  try {
    const result = await api("/api/volume", { delta: delta, step: 5, session_id: sessionId });
    if (result.ok && result.volume !== undefined) {
      updateVolumeUI(result.volume);
      toast("音量 " + result.volume + "%");
    } else {
      toast("音量设置失败：" + describe(result));
    }
  } catch (error) {
    toast("音量设置失败：" + error.message);
  }
}

/* ---------- power & input ---------- */
async function powerToggle() {
  const wasGaming = state.gamingMode === "gaming";
  await sendRemote("stop", { quiet: true });
  if (wasGaming) await stopGaming();
  updateNowPlaying("", "idle", "已停止播放 · 待机提示");
  toast("电源：已停止播放" + (wasGaming ? "并退出游戏" : "") + "（待机）");
  refresh(false);
}
async function inputToggle() {
  if (state.gamingMode === "gaming") {
    await stopGaming();
    toast("输入源：游戏 → TV（Kodi）");
  } else {
    setView("gamepad");
    if (state.gamingInstalled) await launchGame();
    else toast("输入源：TV ↔ 游戏（RetroArch 未安装）");
  }
}

/* ---------- library & playback ---------- */
async function playLibrary(item) {
  const title = item.title || item.name;
  const provider = item.provider || "iptv";
  if (provider === "iptv") {
    const index = channels.findIndex(channel => channel.title === title);
    if (index >= 0) markActiveChannel(index);
  }
  requireNode("currentChannel").textContent = title + " · 切换中…";
  updateNowPlaying(title, "switching", "正在切换频道 " + title + " …");
  showResponse("小飞正在播放 " + title + "…");
  try {
    const result = await api("/api/tool", {
      tool: "media.search_play",
      arguments: { query: title, provider, autoplay: true },
      session_id: sessionId
    });
    const itemResult = result.results && result.results[0];
    if (itemResult && itemResult.ok && itemResult.result && itemResult.result.status === "playing") {
      const playback = itemResult.result.playback || {};
      requireNode("currentChannel").textContent = playback.title || title;
      updateNowPlaying(playback.title || title, playback.state || "playing",
        (provider === "iptv" ? "真实 IPTV 直播 · " : "") + (item.group || "") +
        (item.stream ? " · " + item.stream.toUpperCase() : ""));
      logMessage("ai", "正在播放 " + (playback.title || title));
    } else {
      requireNode("currentChannel").textContent = title;
      updateNowPlaying("", "idle", "切换失败");
      showResponse(describe(result));
    }
  } catch (error) {
    requireNode("currentChannel").textContent = title;
    updateNowPlaying("", "idle", "连接失败");
    showResponse("连接失败：" + error.message);
  }
  await refresh(false);
}

function markActiveChannel(index) {
  currentChannelIndex = index;
  document.querySelectorAll(".channel-item").forEach((node, idx) => {
    node.classList.toggle("active", idx === index);
  });
  if (channels[index]) requireNode("currentChannel").textContent = channels[index].title;
}

function stepChannel(delta) {
  if (!channels.length) return toast("当前没有真实 IPTV 频道，请先刷新直播源");
  const next = currentChannelIndex < 0
    ? (delta >= 0 ? 0 : channels.length - 1)
    : (currentChannelIndex + delta + channels.length) % channels.length;
  playLibrary(channels[next]);
}
requireNode("prevChannel").onclick = () => stepChannel(-1);
requireNode("nextChannel").onclick = () => stepChannel(1);

function renderChannels(items) {
  const container = requireNode("channelList");
  container.textContent = "";
  requireNode("channelCount").textContent = items.length;
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "empty-hint";
    empty.textContent = "当前没有真实 IPTV 频道。请点击“刷新直播源”，或在 VM 中运行 " +
      "freetv iptv-sync，也可通过 --iptv-playlist / FREETV_IPTV_PLAYLIST 配置自定义 M3U。";
    container.appendChild(empty);
    return;
  }
  items.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "channel-item" + (index === currentChannelIndex ? " active" : "");
    const number = document.createElement("span");
    number.className = "channel-index";
    number.textContent = String(index + 1).padStart(2, "0");
    const info = document.createElement("span");
    const name = document.createElement("div");
    name.className = "channel-name";
    name.textContent = item.title || item.name || "未命名频道";
    const group = document.createElement("div");
    group.className = "channel-group";
    group.textContent = (item.group || "未分组") + (item.subtitle ? " · " + item.subtitle : "");
    info.appendChild(name);
    info.appendChild(group);
    const tag = document.createElement("span");
    tag.className = "stream-tag";
    const latency = Number(item.latency_ms || 0);
    tag.textContent = latency > 0 ? latency + "ms" : (item.stream || "http").toUpperCase();
    if (latency > 0) {
      tag.title = "探活起播延迟 " + latency + "ms";
      tag.classList.add(latency <= 1500 ? "latency-fast" : latency <= 4000 ? "latency-mid" : "latency-slow");
    }
    button.appendChild(number);
    button.appendChild(info);
    button.appendChild(tag);
    button.onclick = () => playLibrary(item);
    container.appendChild(button);
  });
}

function renderMediaList(containerId, countId, items, emptyText) {
  const container = $(containerId);
  const count = $(countId);
  if (!container) return;
  container.textContent = "";
  if (count) count.textContent = items.length;
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "empty-hint";
    empty.textContent = emptyText;
    container.appendChild(empty);
    return;
  }
  items.forEach(item => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "media-chip";
    button.textContent = (item.title || item.name) + (item.group ? " · " + item.group : "");
    button.onclick = () => playLibrary(item);
    container.appendChild(button);
  });
}

async function loadLibrary() {
  try {
    const data = await api("/api/library");
    channels = data.channels || [];
    mediaItems = data.media || [];
    jellyfinItems = data.jellyfin || [];
    renderChannels(channels);
    renderMediaList("mediaList", "mediaCount", mediaItems, "暂无本地媒体");
    renderMediaList("jellyfinList", "jellyfinCount", jellyfinItems,
      data.jellyfin_configured === false ? "Jellyfin 未配置（在 VM 中设置 JELLYFIN_URL / JELLYFIN_API_KEY）" : "暂无 Jellyfin 媒体");
    const playlist = data.iptv && data.iptv.playlists && data.iptv.playlists.length
      ? data.iptv.playlists.join(", ") : "尚未生成 live.m3u";
    requireNode("syncStatus").textContent = "真实可播频道 " + channels.length + " 个 · 播放列表：" + playlist;
  } catch (error) {
    requireNode("channelList").textContent = "加载失败：" + error.message;
  }
}

requireNode("syncBtn").onclick = async () => {
  const button = requireNode("syncBtn");
  button.disabled = true;
  requireNode("syncStatus").textContent = "正在拉取公开 IPTV 源并并发探活真实可播频道（约 30–60 秒）…";
  try {
    const result = await api("/api/iptv/sync", {
      max_channels: 15, timeout: 6, session_id: sessionId
    });
    if (result.ok) {
      requireNode("syncStatus").textContent = result.message ||
        ("已同步 " + result.count + " 个真实频道（探测 " + result.probed + "，失败 " + result.failed + "）");
      toast("真实 IPTV 频道已刷新：" + result.count + " 个");
      await loadLibrary();
    } else {
      const message = (result.error && result.error.message) || "同步失败";
      requireNode("syncStatus").textContent = message;
      toast(message);
    }
  } catch (error) {
    requireNode("syncStatus").textContent = "同步失败：" + error.message;
    toast("同步失败：" + error.message);
  } finally {
    button.disabled = false;
  }
};

/* ---------- assistant / command / voice ---------- */
function agentTrace(result) {
  const planner = result.planner || {};
  const requested = planner.requested || "-";
  const used = planner.used || "-";
  let text = "后端：" + (agentLabels[used] || used);
  if (requested !== used) text += "（请求 " + (agentLabels[requested] || requested) + "）";
  if (planner.effective_chain && planner.effective_chain.length) text += " · 链路：" + planner.effective_chain.join(" → ");
  if (planner.fallback_reason) text += " · 降级：" + planner.fallback_reason;
  if (planner.degrade_reason) text += " · 原因：" + planner.degrade_reason;
  const tools = (result.results || []).map(item => item.tool + (item.ok ? " ✓" : " ✗"));
  if (tools.length) text += " · 工具：" + tools.join("、");
  return text;
}

function renderAgentLayer(id, label, layer) {
  const node = $(id);
  if (!node) return;
  const ready = Boolean(layer && (layer.ready || layer.available));
  const detail = (layer && layer.detail) || "";
  node.textContent = label + "：" + (ready ? "就绪" : "未就绪") + (detail ? " · " + detail : "");
  node.dataset.ready = ready ? "true" : "false";
}

function renderAgentStack(status) {
  const layers = status.layers || {};
  renderAgentLayer("layerMagpie", "Magpie 网关", layers.magpie);
  renderAgentLayer("layerPi", "Pi 运行时", layers.pi);
  renderAgentLayer("layerOrca", "Orca 包装层", layers.orca);
  const chainNode = $("agentChain");
  if (!chainNode) return;
  const chain = (status.effective_chain || []).join(" → ") || "-";
  let text = "生效链路：" + chain;
  if (status.model_source) text += " · 模型来源：" + status.model_source;
  if (status.wrapper_mode) text += " · 包装层：" + status.wrapper_mode;
  if (status.degrade_reason) text += " · 降级原因：" + status.degrade_reason;
  chainNode.textContent = text;
}

async function refreshAgent() {
  const pill = $("agentPill");
  if (!pill) return;
  try {
    const status = await api("/api/agent/status");
    const select = requireNode("agentBackend");
    ["stack", "auto", "orca", "pi", "magpie", "rules"].forEach(name => {
      const option = select.querySelector('option[value="' + name + '"]');
      const probe = status.backends && status.backends[name];
      const available = name === "stack" || name === "auto" || name === "rules" || Boolean(probe && probe.available);
      if (option) option.textContent = (agentLabels[name] || name) + (available ? "" : " (未安装)");
    });
    select.value = status.configured_backend;
    const configured = agentLabels[status.configured_backend] || status.configured_backend;
    const active = agentLabels[status.active_backend] || status.active_backend;
    const chain = (status.effective_chain || []).join(" → ");
    pill.textContent = "Agent · " + configured + " → " + active +
      (chain ? " [" + chain + "]" : "") + " · MCP " + status.mcp_tool_count + " 工具";
    pill.title = Object.keys(status.backends || {}).map(name =>
      name + ": " + (status.backends[name].available ? "可用" : (status.backends[name].detail || "不可用"))
    ).join("\n");
    renderAgentStack(status);
  } catch {
    pill.textContent = "Agent 状态不可用";
  }
}

async function command(text) {
  if (!text.trim()) return showResponse("请输入指令");
  logMessage("user", text.trim());
  const responseNode = $("response");
  if (responseNode) responseNode.textContent = "小飞正在处理…";
  try {
    const result = await api("/api/command", { text, session_id: sessionId });
    const trace = $("agentTrace");
    if (trace) trace.textContent = agentTrace(result);
    showResponse(describe(result));
    if (result.results) {
      const media = result.results.find(item => item.tool === "media.search_play" && item.ok);
      if (media && media.result.status === "playing") {
        const playback = media.result.playback || {};
        requireNode("currentChannel").textContent = playback.title || "";
        updateNowPlaying(playback.title, playback.state, "AI 助手指令播放");
      }
    }
  } catch (error) {
    showResponse("连接失败：" + error.message);
  }
  await refresh(false);
}
requireNode("send").onclick = () => command(requireNode("command").value);
requireNode("agentBackend").onchange = async () => {
  try {
    const status = await api("/api/agent/backend", { backend: requireNode("agentBackend").value });
    toast("已切换 Agent 后端：" + (agentLabels[status.configured_backend] || status.configured_backend));
    await refreshAgent();
  } catch (error) {
    toast("切换失败：" + error.message);
  }
};
requireNode("command").addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") command(requireNode("command").value);
});
document.querySelectorAll("[data-text]").forEach(button => {
  button.onclick = () => command(button.dataset.text);
});

function setupVoiceText() {
  const voiceText = requireNode("voiceText");
  const autoSend = requireNode("autoSend");
  let voiceTimer = null;
  let voiceComposing = false;
  const autoParam = new URLSearchParams(location.search).get("autosend");
  let storedAuto = false;
  try { storedAuto = localStorage.getItem("freetv.autoSend") === "1"; } catch { storedAuto = false; }
  autoSend.checked = autoParam === null ? storedAuto : autoParam === "1";
  function submitVoiceText() {
    const text = voiceText.value.trim();
    if (!text) return;
    voiceText.value = "";
    command(text);
  }
  function scheduleVoiceSubmit() {
    clearTimeout(voiceTimer);
    voiceTimer = setTimeout(() => { if (!voiceComposing) submitVoiceText(); }, 800);
  }
  autoSend.onchange = () => {
    try { localStorage.setItem("freetv.autoSend", autoSend.checked ? "1" : "0"); } catch { /* storage may be disabled */ }
  };
  voiceText.addEventListener("compositionstart", () => { voiceComposing = true; clearTimeout(voiceTimer); });
  voiceText.addEventListener("compositionend", () => { voiceComposing = false; if (autoSend.checked) scheduleVoiceSubmit(); });
  voiceText.addEventListener("input", () => { if (autoSend.checked && !voiceComposing) scheduleVoiceSubmit(); });
  voiceText.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      clearTimeout(voiceTimer);
      submitVoiceText();
    }
  });
  requireNode("sendVoiceText").onclick = () => { clearTimeout(voiceTimer); submitVoiceText(); };
}

function encodeWav(chunks, sampleRate) {
  let length = 0;
  chunks.forEach(chunk => { length += chunk.length; });
  const buffer = new ArrayBuffer(44 + length * 2);
  const view = new DataView(buffer);
  const writeString = (offset, text) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  writeString(0, "RIFF"); view.setUint32(4, 36 + length * 2, true); writeString(8, "WAVE");
  writeString(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  writeString(36, "data"); view.setUint32(40, length * 2, true);
  let offset = 44;
  chunks.forEach(chunk => {
    for (let i = 0; i < chunk.length; i++) {
      const sample = Math.max(-1, Math.min(1, chunk[i]));
      view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      offset += 2;
    }
  });
  return new Blob([view], { type: "audio/wav" });
}

async function sendWavBlob(blob) {
  showResponse("正在识别语音…");
  try {
    const response = await fetch("/api/voice?session_id=" + encodeURIComponent(sessionId), {
      method: "POST", headers: { "Content-Type": "audio/wav" }, body: blob
    });
    const result = await response.json();
    const prefix = result.transcript ? "识别：" + result.transcript + "\n" : "";
    showResponse(prefix + describe(result));
  } catch (error) {
    showResponse("连接失败：" + error.message);
  }
  await refresh(false);
}

function setupWavVoice() {
  const holdButton = requireNode("holdTalk");
  let recorder = null;
  requireNode("sendWav").onclick = async () => {
    const file = requireNode("wavFile").files && requireNode("wavFile").files[0];
    if (!file) return showResponse("请先选择或录制 WAV 文件");
    await sendWavBlob(file);
  };
  async function startTalk() {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices || !Context) return showResponse("当前浏览器不支持录音，请改用 WAV 文件上传");
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const context = new Context();
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    processor.onaudioprocess = event => { chunks.push(new Float32Array(event.inputBuffer.getChannelData(0))); };
    source.connect(processor);
    processor.connect(context.destination);
    recorder = { stream, context, source, processor, chunks, sampleRate: context.sampleRate };
    holdButton.textContent = "松开结束录音";
  }
  async function stopTalk() {
    if (!recorder) return;
    const active = recorder;
    recorder = null;
    holdButton.textContent = "按住说话（上传 WAV）";
    active.processor.disconnect();
    active.source.disconnect();
    active.stream.getTracks().forEach(track => track.stop());
    const wav = encodeWav(active.chunks, active.sampleRate);
    await active.context.close();
    if (wav.size <= 44) return showResponse("没有录到音频，请按住按钮说话后再松开");
    await sendWavBlob(wav);
  }
  holdButton.addEventListener("pointerdown", event => {
    event.preventDefault();
    startTalk().catch(error => showResponse("录音失败：" + error.message));
  });
  holdButton.addEventListener("pointerup", event => { event.preventDefault(); stopTalk(); });
  holdButton.addEventListener("pointercancel", () => { stopTalk(); });
}

/* ---------- remote keyboard ---------- */
const keyMap = {
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
  Enter: "select", Escape: "back", Backspace: "back", h: "home", H: "home",
  i: "info", I: "info", m: "mute", M: "mute", " ": "play_pause"
};
document.addEventListener("keydown", event => {
  const target = event.target;
  const tag = (target && target.tagName ? target.tagName : "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || (target && target.isContentEditable)) return;
  if (state.gameKeyboardActive && state.view === "gamepad") return;
  if (event.key === "+" || event.key === "=") {
    event.preventDefault();
    pressFeedback($("volumeUp"));
    adjustVolume(5);
    return;
  }
  if (event.key === "-" || event.key === "_") {
    event.preventDefault();
    pressFeedback($("volumeDown"));
    adjustVolume(-5);
    return;
  }
  const action = keyMap[event.key];
  if (!action) return;
  event.preventDefault();
  sendRemote(action);
});

/* ---------- gaming panel ---------- */
async function refreshGaming() {
  try {
    const status = await api("/api/gaming/status");
    if (!status.ok) throw new Error(status.error || "unavailable");
    const installed = Boolean(status.retroarch && status.retroarch.installed);
    const cores = status.cores || [];
    const games = status.games || [];
    const running = status.running || {};
    const mode = status.mode;
    state.gamingInstalled = installed;
    state.gamingMode = mode;
    requireNode("gamingMode").textContent = !installed ? "未安装 RetroArch"
      : mode === "gaming" ? "游戏中 · " + (running.game || running.core || "") : "电视模式";
    requireNode("gamingStatus").textContent = !installed
      ? "RetroArch 未安装：在 VM 内运行 scripts/install-gaming.sh 后可用。"
      : mode === "gaming"
        ? "正在通过 " + running.core + " 运行 “" + running.game + "”（pid " + running.pid + "），主屏已切换到游戏画面。"
        : "主屏为 Kodi 电视画面；启动游戏后 noVNC 主屏会直接切换到真实游戏画面。";
    requireNode("gamingStopBtn").disabled = mode !== "gaming";
    requireNode("gamingLaunchBtn").disabled = !installed || !games.length;
    const select = requireNode("gamingGameSelect");
    select.innerHTML = "";
    games.forEach((game, index) => {
      const option = document.createElement("option");
      option.value = game.id;
      option.textContent = game.title + (game.core_hint ? "（" + game.core_hint + "）" : "");
      if ((running.game === game.id) || (!running.game && gamingCurrentGame === game.id && index === 0)) option.selected = true;
      select.appendChild(option);
    });
    requireNode("gamingCount").textContent = cores.length + " 核心 / " + games.length + " 游戏";
    const library = requireNode("gamingLibrary");
    library.textContent = "";
    if (!cores.length && !games.length) {
      const empty = document.createElement("div");
      empty.className = "empty-hint";
      empty.textContent = "无已装核心或游戏";
      library.appendChild(empty);
    }
    cores.forEach(core => {
      const node = document.createElement("div");
      node.className = "msg sys";
      node.textContent = "核心：" + core.name;
      library.appendChild(node);
    });
    games.forEach(game => {
      const node = document.createElement("div");
      node.className = "msg ai";
      node.textContent = "游戏：" + game.title + "（" + game.path + "）";
      library.appendChild(node);
    });
    const config = status.config || {};
    if (document.activeElement === document.body) {
      requireNode("gamingDriver").value = config.video_driver || "gl";
      requireNode("gamingAspect").value = config.video_aspect_ratio || "4:3";
      requireNode("gamingVsync").checked = config.video_vsync === "true";
      requireNode("gamingSmooth").checked = config.video_smooth === "true";
      requireNode("gamingFrameDelay").value = parseInt(config.video_frame_delay || "0", 10);
    }
  } catch {
    state.gamingInstalled = false;
    state.gamingMode = "unavailable";
    requireNode("gamingMode").textContent = "不可用";
    requireNode("gamingStatus").textContent = "游戏模式状态获取失败，请检查 VM 中的 freetv-web 服务。";
    requireNode("gamingLaunchBtn").disabled = true;
    requireNode("gamingStopBtn").disabled = true;
  }
}

async function launchGame() {
  const game = requireNode("gamingGameSelect").value || null;
  try {
    const result = await api("/api/gaming/launch", game ? { game, session_id: sessionId } : { session_id: sessionId });
    if (!result.ok) {
      toast("启动游戏失败：" + (result.error && result.error.message || "未知错误"));
      return false;
    }
    gamingCurrentGame = result.game;
    state.gamingMode = "gaming";
    toast("已启动 " + result.game + "（" + result.core + "），主屏切换到游戏画面");
    setTimeout(refreshGaming, 1500);
    return true;
  } catch (error) {
    toast("启动游戏失败：" + error.message);
    return false;
  }
}

async function stopGaming() {
  try {
    const result = await api("/api/gaming/stop", { session_id: sessionId });
    if (!result.ok) {
      toast("退出游戏失败：" + (result.error && result.error.message || "未知错误"));
      return;
    }
    state.gamingMode = "tv";
    toast("已退出游戏，恢复 Kodi 电视画面");
    refreshGaming();
  } catch (error) {
    toast("退出游戏失败：" + error.message);
  }
}

async function sendGameInput(action, options) {
  try {
    const result = await api("/api/gaming/input", {
      action, hold_ms: (options && options.holdMs) || 150, session_id: sessionId
    });
    if (!result.ok) {
      toast("按键失败：" + (result.error && result.error.message || "未知错误"));
      return null;
    }
    if (!options || !options.quiet) toast("已发送 " + (gamingLabels[result.action] || result.action));
    return result;
  } catch (error) {
    toast("按键失败：" + error.message);
    return null;
  }
}

async function saveGamingConfig() {
  const updates = {
    video_driver: requireNode("gamingDriver").value,
    video_aspect_ratio: requireNode("gamingAspect").value,
    video_vsync: requireNode("gamingVsync").checked ? "true" : "false",
    video_smooth: requireNode("gamingSmooth").checked ? "true" : "false",
    video_frame_delay: String(parseInt(requireNode("gamingFrameDelay").value || "0", 10) || 0)
  };
  try {
    const result = await api("/api/gaming/config", { updates });
    if (!result.ok) {
      toast("保存配置失败：" + (result.error && result.error.message || "未知错误"));
      return;
    }
    toast("游戏显示配置已保存");
    refreshGaming();
  } catch (error) {
    toast("保存配置失败：" + error.message);
  }
}

/* ---------- status ---------- */
async function refresh(showError = true) {
  try {
    const status = await api("/api/status");
    const observation = status.observation || {};
    const page = observation.page || {};
    const pageState = page.state || "idle";
    const title = page.title || "";
    requireNode("tvStatus").textContent = "Kodi · " + (pageState === "playing" ? "播放中" : pageState === "paused" ? "已暂停" : "空闲");
    requireNode("tvDot").className = "dot on";
    requireNode("statusLine").textContent = title
      ? ("当前状态：" + pageState + " · " + title)
      : "Kodi 空闲，等待频道或指令。";
    const clock = $("clock");
    if (clock) clock.textContent = new Date().toLocaleTimeString();
    if (pageState === "playing" || pageState === "paused") {
      updateNowPlaying(title || requireNode("playingTitle").textContent, pageState,
        requireNode("playingMeta").textContent);
    } else if (pageState === "idle" && requireNode("playingState").textContent === "PLAYING") {
      updateNowPlaying("", "idle", "已停止播放");
    }
    if (typeof status.volume === "number") updateVolumeUI(status.volume);
    if (typeof status.muted === "boolean") updateMuteUI(status.muted);
    if (typeof window.FreeTV.syncRemoteIndicators === "function") window.FreeTV.syncRemoteIndicators();
    if (showError && status.error) showResponse(describe(status));
  } catch {
    requireNode("tvStatus").textContent = "Web 服务连接失败";
    requireNode("tvDot").className = "dot";
  }
}

function boot() {
  setupScreen();
  setupVoiceText();
  setupWavVoice();
  requireNode("powerBtn").onclick = powerToggle;
  requireNode("inputBtn").onclick = inputToggle;
  const configApply = $("gamingConfigApply");
  if (configApply) configApply.onclick = saveGamingConfig;
  [["volumeUp", 5], ["volumeDown", -5]].forEach(([id, delta]) => {
    const button = $(id);
    if (button) button.onclick = () => { pressFeedback(button); adjustVolume(delta); };
  });
  setView("remote");
  refresh(false);
  refreshAgent();
  refreshGaming();
  loadLibrary().then(() => {
    logMessage("sys", "小飞已就绪：选择真实 IPTV 频道、使用遥控器，或在下方输入指令。");
  });
  setInterval(() => refresh(false), 5000);
  setInterval(() => refreshGaming(), 8000);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
