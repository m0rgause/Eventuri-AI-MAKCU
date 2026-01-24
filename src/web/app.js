/**
 * EVENTURI-AI Web Remote Control - Application Logic
 * Handles WebSocket connection, API calls, and UI updates
 */

// ============================================================================
// Configuration
// ============================================================================

const API_BASE = window.location.origin;
const WS_URL = `ws://${window.location.host}/ws`;

// ============================================================================
// State Management
// ============================================================================

const state = {
  config: {},
  wsConnected: false,
  aimbotRunning: false,
  deviceConnected: false,
};

// ============================================================================
// WebSocket Connection
// ============================================================================

let ws = null;
let wsReconnectTimer = null;

function connectWebSocket() {
  if (ws && ws.readyState === WebSocket.OPEN) return;

  console.log("[WS] Connecting to", WS_URL);
  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    console.log("[WS] Connected");
    state.wsConnected = true;
    updateWSIndicator(true);
    showToast("Connected to server", "success");

    // Clear reconnect timer
    if (wsReconnectTimer) {
      clearTimeout(wsReconnectTimer);
      wsReconnectTimer = null;
    }
  };

  ws.onclose = () => {
    console.log("[WS] Disconnected");
    state.wsConnected = false;
    updateWSIndicator(false);

    // Reconnect after 2 seconds
    wsReconnectTimer = setTimeout(connectWebSocket, 2000);
  };

  ws.onerror = (error) => {
    console.error("[WS] Error:", error);
  };

  ws.onmessage = (event) => {
    try {
      const message = JSON.parse(event.data);
      handleWSMessage(message);
    } catch (e) {
      console.error("[WS] Parse error:", e);
    }
  };
}

function handleWSMessage(message) {
  switch (message.type) {
    case "status":
      updateStatus(message.data);
      break;
    case "config_full":
      state.config = message.data;
      updateAllUI();
      break;
    case "config_update":
      Object.assign(state.config, message.data);
      // Update specific UI elements
      for (const key of Object.keys(message.data)) {
        updateUIForConfig(key, message.data[key]);
      }
      break;
  }
}

function updateWSIndicator(connected) {
  const indicator = document.getElementById("ws-indicator");
  if (indicator) {
    indicator.classList.toggle("connected", connected);
    indicator.title = connected ? "Connected" : "Disconnected";
  }
}

// ============================================================================
// API Functions
// ============================================================================

async function apiCall(endpoint, method = "GET", data = null) {
  const options = {
    method,
    headers: {
      "Content-Type": "application/json",
    },
  };

  if (data && method !== "GET") {
    options.body = JSON.stringify(data);
  }

  try {
    const response = await fetch(`${API_BASE}${endpoint}`, options);
    const result = await response.json();

    if (!response.ok) {
      throw new Error(result.detail || "API Error");
    }

    return result;
  } catch (error) {
    console.error("[API] Error:", error);
    showToast(error.message, "error");
    throw error;
  }
}

// Config API
async function getConfig() {
  return await apiCall("/api/config");
}

async function updateConfig(data) {
  return await apiCall("/api/config", "PUT", { data });
}

// Aimbot API
async function startAimbot() {
  const result = await apiCall("/api/aimbot/start", "POST");
  showToast("Aimbot started", "success");
  return result;
}

async function stopAimbot() {
  const result = await apiCall("/api/aimbot/stop", "POST");
  showToast("Aimbot stopped", "warning");
  return result;
}

// Device API
async function connectDevice() {
  const result = await apiCall("/api/device/connect", "POST");
  if (result.success) {
    showToast("Device connected: " + result.status, "success");
    // Immediately update UI with new status
    updateStatus({
      fps: 0,
      aimbot_running: state.aimbotRunning,
      device_connected: result.connected,
      device_status: result.status,
    });
  } else {
    showToast("Failed to connect device: " + result.status, "error");
  }
  return result;
}

async function testDevice() {
  return await apiCall("/api/device/test", "POST");
}

// Model API
async function getModels() {
  return await apiCall("/api/models");
}

async function selectModel(modelName) {
  const result = await apiCall("/api/model/select", "POST", {
    model_name: modelName,
  });
  if (result.success) {
    showToast(`Model loaded: ${modelName}`, "success");
    // Update classes dropdown
    updateClassDropdowns(result.classes || []);
  }
  return result;
}

// Profile API
async function saveProfile() {
  const result = await apiCall("/api/profile/save", "POST");
  showToast("Profile saved", "success");
  return result;
}

async function loadProfile() {
  const result = await apiCall("/api/profile/load", "POST");
  if (result.config) {
    // Immediately update UI with loaded config
    state.config = result.config;
    updateAllUI();
  }
  // Update class dropdowns if model was loaded
  if (result.model_classes && result.model_classes.length > 0) {
    updateClassDropdowns(result.model_classes);
    // Set selected values from config
    if (result.config) {
      setSelect("player-class-select", result.config.custom_player_label);
      setSelect("head-class-select", result.config.custom_head_label);
    }
  }
  showToast("Profile loaded", "success");
  return result;
}

async function resetProfile() {
  const result = await apiCall("/api/profile/reset", "POST");
  if (result.config) {
    // Immediately update UI with reset config
    state.config = result.config;
    updateAllUI();
  }
  showToast("Profile reset to defaults", "warning");
  return result;
}

// ============================================================================
// UI Update Functions
// ============================================================================

function updateStatus(data) {
  // FPS
  const fpsEl = document.getElementById("fps-value");
  if (fpsEl) fpsEl.textContent = data.fps.toFixed(1);

  // Device Status
  const deviceStatusEl = document.getElementById("device-status");
  const deviceTextEl = document.getElementById("device-status-text");
  const deviceDisplay = document.querySelector(".device-status-display");

  if (deviceStatusEl) {
    deviceStatusEl.textContent = data.device_connected
      ? "Connected"
      : "Disconnected";
    deviceStatusEl.classList.toggle("status-connected", data.device_connected);
    deviceStatusEl.classList.toggle(
      "status-disconnected",
      !data.device_connected,
    );
  }

  if (deviceTextEl) {
    deviceTextEl.textContent = data.device_status || "Not Connected";
  }

  if (deviceDisplay) {
    deviceDisplay.classList.toggle("connected", data.device_connected);
  }

  // Aimbot Status
  const aimbotStatusEl = document.getElementById("aimbot-status");
  if (aimbotStatusEl) {
    aimbotStatusEl.textContent = data.aimbot_running ? "Running" : "Stopped";
    aimbotStatusEl.classList.toggle("status-running", data.aimbot_running);
    aimbotStatusEl.classList.toggle("status-stopped", !data.aimbot_running);
  }

  state.aimbotRunning = data.aimbot_running;
  state.deviceConnected = data.device_connected;
}

function updateAllUI() {
  const c = state.config;

  // FOV
  setSlider("fov-slider", "fov-value", c.region_size, (v) => v);

  // Confidence
  setSlider("conf-slider", "conf-value", c.conf, (v) => v.toFixed(2));

  // Image Size
  setSlider("imgsz-slider", "imgsz-value", c.imgsz, (v) => v);

  // Max Detect
  setSlider("max-detect-slider", "max-detect-value", c.max_detect, (v) => v);

  // Y Offset
  setSlider("offset-slider", "offset-value", c.player_y_offset, (v) => v);

  // Sensitivity
  setSlider("sens-slider", "sens-value", c.in_game_sens, (v) => v.toFixed(2));

  // Capture Mode - normalize to uppercase to match HTML options
  const capturerMode = c.capturer_mode ? c.capturer_mode.toUpperCase() : "NDI";
  setSelect("capturer-mode", capturerMode);
  updateNDIVisibility();

  // Main PC Resolution
  setValue("main-pc-width", c.main_pc_width);
  setValue("main-pc-height", c.main_pc_height);

  // Toggles
  setToggle("debug-toggle", c.show_debug_window);
  setToggle("always-on-toggle", c.always_on_aim);
  setToggle("button-mask-toggle", c.button_mask);
  setToggle("anti-detection-toggle", c.anti_detection_enabled);

  // Anti-Detection Settings
  setValue("delay-min", c.aim_start_delay_min);
  setValue("delay-max", c.aim_start_delay_max);
  setSlider("jitter-slider", "jitter-value", c.aim_jitter_amount, (v) =>
    v.toFixed(1),
  );
  setSlider("speed-var-slider", "speed-var-value", c.aim_speed_variation, (v) =>
    v.toFixed(2),
  );

  // Mode
  updateModeSelection(c.mode);

  // Mouse Button
  updateButtonSelection(c.selected_mouse_button);

  // Triggerbot
  setToggle("trigger-enabled-toggle", c.trigger_enabled);
  updateTriggerbotVisibility();
  setToggle("trigger-always-on-toggle", c.trigger_always_on);
  setSelect("trigger-button", c.trigger_button);
  setSlider(
    "trigger-radius-slider",
    "trigger-radius-value",
    c.trigger_radius_px,
    (v) => v,
  );
  setSlider(
    "trigger-delay-slider",
    "trigger-delay-value",
    c.trigger_delay_ms,
    (v) => v,
  );
  setSlider(
    "trigger-cooldown-slider",
    "trigger-cooldown-value",
    c.trigger_cooldown_ms,
    (v) => v,
  );
  setSlider(
    "trigger-conf-slider",
    "trigger-conf-value",
    c.trigger_min_conf,
    (v) => v.toFixed(2),
  );

  // Recoil
  setToggle("recoil-enabled-toggle", c.recoil_enabled);
  updateRecoilVisibility();
  setSelect("weapon-profile", c.recoil_weapon_profile);
  setSlider(
    "recoil-strength-slider",
    "recoil-strength-value",
    c.recoil_strength,
    (v) => v.toFixed(1),
  );
  setSlider(
    "recoil-max-slider",
    "recoil-max-value",
    c.recoil_max_strength,
    (v) => v.toFixed(1),
  );
  setSlider(
    "recoil-delay-slider",
    "recoil-delay-value",
    c.recoil_start_delay,
    (v) => v,
  );
  setSlider(
    "recoil-ramp-slider",
    "recoil-ramp-value",
    c.recoil_ramp_time,
    (v) => v,
  );
  setSlider(
    "recoil-random-slider",
    "recoil-random-value",
    c.recoil_random_x,
    (v) => v.toFixed(2),
  );

  // Recovery
  setToggle("recovery-enabled-toggle", c.recoil_recovery_enabled);
  updateRecoveryVisibility();
  setSlider(
    "recovery-delay-slider",
    "recovery-delay-value",
    c.recoil_recovery_delay,
    (v) => v,
  );
  setSlider(
    "recovery-speed-slider",
    "recovery-speed-value",
    c.recoil_recovery_speed,
    (v) => v.toFixed(1),
  );

  // Update mode-specific settings
  updateModeSettings(c.mode);

  // Update model dropdown selection
  if (c.model_path) {
    const modelSelect = document.getElementById("model-select");
    if (modelSelect) {
      // Extract just the filename from the full path
      const modelName = c.model_path.split(/[/\\]/).pop();
      // Find and select the matching option
      for (let option of modelSelect.options) {
        if (option.value === modelName) {
          modelSelect.value = modelName;
          break;
        }
      }
    }
  }
}

function updateUIForConfig(key, value) {
  // Map config keys to UI elements
  const mappings = {
    region_size: () => setSlider("fov-slider", "fov-value", value, (v) => v),
    conf: () =>
      setSlider("conf-slider", "conf-value", value, (v) => v.toFixed(2)),
    imgsz: () => setSlider("imgsz-slider", "imgsz-value", value, (v) => v),
    max_detect: () =>
      setSlider("max-detect-slider", "max-detect-value", value, (v) => v),
    player_y_offset: () =>
      setSlider("offset-slider", "offset-value", value, (v) => v),
    in_game_sens: () =>
      setSlider("sens-slider", "sens-value", value, (v) => v.toFixed(2)),
    mode: () => {
      updateModeSelection(value);
      updateModeSettings(value);
    },
    selected_mouse_button: () => updateButtonSelection(value),
    // Add more as needed
  };

  if (mappings[key]) {
    mappings[key]();
  }
}

// ============================================================================
// Helper Functions
// ============================================================================

function setSlider(sliderId, valueId, value, formatter = (v) => v) {
  const slider = document.getElementById(sliderId);
  const valueEl = document.getElementById(valueId);
  if (slider && value !== undefined) slider.value = value;
  if (valueEl && value !== undefined) valueEl.textContent = formatter(value);
}

function setSelect(selectId, value) {
  const select = document.getElementById(selectId);
  if (select && value !== undefined) select.value = value;
}

function setValue(inputId, value) {
  const input = document.getElementById(inputId);
  if (input && value !== undefined) input.value = value;
}

function setToggle(toggleId, value) {
  const toggle = document.getElementById(toggleId);
  if (toggle) toggle.checked = !!value;
}

function updateModeSelection(mode) {
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.mode === mode);
  });
}

function updateButtonSelection(buttonIndex) {
  document.querySelectorAll(".btn-tab").forEach((tab) => {
    tab.classList.toggle("active", parseInt(tab.dataset.btn) === buttonIndex);
  });
}

function updateModeSettings(mode) {
  const container = document.getElementById("mode-settings");
  if (!container) return;

  const c = state.config;
  let html = "";

  switch (mode) {
    case "normal":
      html = `
                <div class="mode-section-title">Normal Mode Settings</div>
                <div class="form-group">
                    <label>X Speed</label>
                    <div class="slider-container">
                        <input type="range" id="normal-x-slider" class="slider" min="0.1" max="2" step="0.01" value="${c.normal_x_speed || 0.5}">
                        <span id="normal-x-value" class="slider-value">${(c.normal_x_speed || 0.5).toFixed(2)}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Y Speed</label>
                    <div class="slider-container">
                        <input type="range" id="normal-y-slider" class="slider" min="0.1" max="2" step="0.01" value="${c.normal_y_speed || 0.5}">
                        <span id="normal-y-value" class="slider-value">${(c.normal_y_speed || 0.5).toFixed(2)}</span>
                    </div>
                </div>
            `;
      break;

    case "bezier":
      html = `
                <div class="mode-section-title">Bezier Mode Settings</div>
                <div class="form-group">
                    <label>Segments</label>
                    <div class="slider-container">
                        <input type="range" id="bezier-seg-slider" class="slider" min="1" max="20" value="${c.bezier_segments || 8}">
                        <span id="bezier-seg-value" class="slider-value">${c.bezier_segments || 8}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Control X</label>
                    <div class="slider-container">
                        <input type="range" id="bezier-cx-slider" class="slider" min="0" max="50" value="${c.bezier_ctrl_x || 16}">
                        <span id="bezier-cx-value" class="slider-value">${c.bezier_ctrl_x || 16}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Control Y</label>
                    <div class="slider-container">
                        <input type="range" id="bezier-cy-slider" class="slider" min="0" max="50" value="${c.bezier_ctrl_y || 16}">
                        <span id="bezier-cy-value" class="slider-value">${c.bezier_ctrl_y || 16}</span>
                    </div>
                </div>
            `;
      break;

    case "silent":
      html = `
                <div class="mode-section-title">Silent Mode Settings</div>
                <div class="form-group">
                    <label>Segments</label>
                    <div class="slider-container">
                        <input type="range" id="silent-seg-slider" class="slider" min="1" max="20" value="${c.silent_segments || 7}">
                        <span id="silent-seg-value" class="slider-value">${c.silent_segments || 7}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Control X</label>
                    <div class="slider-container">
                        <input type="range" id="silent-cx-slider" class="slider" min="0" max="50" value="${c.silent_ctrl_x || 18}">
                        <span id="silent-cx-value" class="slider-value">${c.silent_ctrl_x || 18}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Control Y</label>
                    <div class="slider-container">
                        <input type="range" id="silent-cy-slider" class="slider" min="0" max="50" value="${c.silent_ctrl_y || 18}">
                        <span id="silent-cy-value" class="slider-value">${c.silent_ctrl_y || 18}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Speed</label>
                    <div class="slider-container">
                        <input type="range" id="silent-speed-slider" class="slider" min="1" max="10" value="${c.silent_speed || 3}">
                        <span id="silent-speed-value" class="slider-value">${c.silent_speed || 3}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Cooldown</label>
                    <div class="slider-container">
                        <input type="range" id="silent-cooldown-slider" class="slider" min="0" max="1" step="0.01" value="${c.silent_cooldown || 0.18}">
                        <span id="silent-cooldown-value" class="slider-value">${(c.silent_cooldown || 0.18).toFixed(2)}</span>
                    </div>
                </div>
            `;
      break;

    case "smooth":
      html = `
                <div class="mode-section-title">Smooth Mode Settings (WindMouse)</div>
                <div class="form-group">
                    <label>Gravity</label>
                    <div class="slider-container">
                        <input type="range" id="smooth-gravity-slider" class="slider" min="1" max="20" step="0.5" value="${c.smooth_gravity || 9}">
                        <span id="smooth-gravity-value" class="slider-value">${(c.smooth_gravity || 9).toFixed(1)}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Wind</label>
                    <div class="slider-container">
                        <input type="range" id="smooth-wind-slider" class="slider" min="1" max="20" step="0.5" value="${c.smooth_wind || 3}">
                        <span id="smooth-wind-value" class="slider-value">${(c.smooth_wind || 3).toFixed(1)}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Close Range Speed</label>
                    <div class="slider-container">
                        <input type="range" id="smooth-close-slider" class="slider" min="0.1" max="2" step="0.05" value="${c.smooth_close_speed || 0.8}">
                        <span id="smooth-close-value" class="slider-value">${(c.smooth_close_speed || 0.8).toFixed(2)}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Far Range Speed</label>
                    <div class="slider-container">
                        <input type="range" id="smooth-far-slider" class="slider" min="0.1" max="2" step="0.05" value="${c.smooth_far_speed || 1}">
                        <span id="smooth-far-value" class="slider-value">${(c.smooth_far_speed || 1).toFixed(2)}</span>
                    </div>
                </div>
                <div class="form-group">
                    <label>Max Step</label>
                    <div class="slider-container">
                        <input type="range" id="smooth-step-slider" class="slider" min="5" max="100" value="${c.smooth_max_step || 40}">
                        <span id="smooth-step-value" class="slider-value">${c.smooth_max_step || 40}</span>
                    </div>
                </div>
            `;
      break;
  }

  container.innerHTML = html;

  // Bind mode-specific slider events
  bindModeSliderEvents(mode);
}

function bindModeSliderEvents(mode) {
  const sliderConfigs = {
    normal: [
      {
        id: "normal-x-slider",
        valueId: "normal-x-value",
        configKey: "normal_x_speed",
        format: (v) => v.toFixed(2),
      },
      {
        id: "normal-y-slider",
        valueId: "normal-y-value",
        configKey: "normal_y_speed",
        format: (v) => v.toFixed(2),
      },
    ],
    bezier: [
      {
        id: "bezier-seg-slider",
        valueId: "bezier-seg-value",
        configKey: "bezier_segments",
        format: (v) => Math.round(v),
      },
      {
        id: "bezier-cx-slider",
        valueId: "bezier-cx-value",
        configKey: "bezier_ctrl_x",
        format: (v) => Math.round(v),
      },
      {
        id: "bezier-cy-slider",
        valueId: "bezier-cy-value",
        configKey: "bezier_ctrl_y",
        format: (v) => Math.round(v),
      },
    ],
    silent: [
      {
        id: "silent-seg-slider",
        valueId: "silent-seg-value",
        configKey: "silent_segments",
        format: (v) => Math.round(v),
      },
      {
        id: "silent-cx-slider",
        valueId: "silent-cx-value",
        configKey: "silent_ctrl_x",
        format: (v) => Math.round(v),
      },
      {
        id: "silent-cy-slider",
        valueId: "silent-cy-value",
        configKey: "silent_ctrl_y",
        format: (v) => Math.round(v),
      },
      {
        id: "silent-speed-slider",
        valueId: "silent-speed-value",
        configKey: "silent_speed",
        format: (v) => Math.round(v),
      },
      {
        id: "silent-cooldown-slider",
        valueId: "silent-cooldown-value",
        configKey: "silent_cooldown",
        format: (v) => v.toFixed(2),
      },
    ],
    smooth: [
      {
        id: "smooth-gravity-slider",
        valueId: "smooth-gravity-value",
        configKey: "smooth_gravity",
        format: (v) => v.toFixed(1),
      },
      {
        id: "smooth-wind-slider",
        valueId: "smooth-wind-value",
        configKey: "smooth_wind",
        format: (v) => v.toFixed(1),
      },
      {
        id: "smooth-close-slider",
        valueId: "smooth-close-value",
        configKey: "smooth_close_speed",
        format: (v) => v.toFixed(2),
      },
      {
        id: "smooth-far-slider",
        valueId: "smooth-far-value",
        configKey: "smooth_far_speed",
        format: (v) => v.toFixed(2),
      },
      {
        id: "smooth-step-slider",
        valueId: "smooth-step-value",
        configKey: "smooth_max_step",
        format: (v) => Math.round(v),
      },
    ],
  };

  const configs = sliderConfigs[mode] || [];
  configs.forEach((cfg) => {
    bindSlider(cfg.id, cfg.valueId, cfg.configKey, cfg.format);
  });
}

function updateTriggerbotVisibility() {
  const settings = document.getElementById("triggerbot-settings");
  const enabled = document.getElementById("trigger-enabled-toggle")?.checked;
  if (settings) {
    settings.classList.toggle("hidden", !enabled);
  }
}

function updateRecoilVisibility() {
  const settings = document.getElementById("recoil-settings");
  const enabled = document.getElementById("recoil-enabled-toggle")?.checked;
  if (settings) {
    settings.classList.toggle("hidden", !enabled);
  }
}

function updateRecoveryVisibility() {
  const settings = document.getElementById("recovery-settings");
  const enabled = document.getElementById("recovery-enabled-toggle")?.checked;
  if (settings) {
    settings.classList.toggle("hidden", !enabled);
  }
}

function updateNDIVisibility() {
  const settings = document.getElementById("ndi-settings");
  const mode = document.getElementById("capturer-mode")?.value;
  if (settings) {
    settings.style.display = mode === "NDI" ? "block" : "none";
  }
}

function updateClassDropdowns(classes) {
  const playerSelect = document.getElementById("player-class-select");
  const headSelect = document.getElementById("head-class-select");

  if (playerSelect) {
    playerSelect.innerHTML = classes
      .map((c, i) => `<option value="${c}">${c}</option>`)
      .join("");
  }

  if (headSelect) {
    headSelect.innerHTML =
      '<option value="None">None</option>' +
      classes.map((c, i) => `<option value="${c}">${c}</option>`).join("");
  }
}

// ============================================================================
// Toast Notifications
// ============================================================================

function showToast(message, type = "info") {
  const toast = document.getElementById("toast");
  if (!toast) return;

  toast.textContent = message;
  toast.className = `toast show ${type}`;

  setTimeout(() => {
    toast.classList.remove("show");
  }, 3000);
}

// ============================================================================
// Event Binding
// ============================================================================

function bindSlider(sliderId, valueId, configKey, formatter = (v) => v) {
  const slider = document.getElementById(sliderId);
  const valueEl = document.getElementById(valueId);

  if (!slider) return;

  slider.addEventListener("input", () => {
    const value = parseFloat(slider.value);
    if (valueEl) valueEl.textContent = formatter(value);
  });

  slider.addEventListener("change", () => {
    const value = parseFloat(slider.value);
    state.config[configKey] = value;
    updateConfig({ [configKey]: value });
  });
}

function bindToggle(toggleId, configKey, callback = null) {
  const toggle = document.getElementById(toggleId);
  if (!toggle) return;

  toggle.addEventListener("change", () => {
    const value = toggle.checked;
    state.config[configKey] = value;
    updateConfig({ [configKey]: value });
    if (callback) callback(value);
  });
}

function bindSelect(selectId, configKey, callback = null) {
  const select = document.getElementById(selectId);
  if (!select) return;

  select.addEventListener("change", () => {
    const value = select.value;
    state.config[configKey] = value;
    updateConfig({ [configKey]: value });
    if (callback) callback(value);
  });
}

function bindInput(inputId, configKey, isNumber = true) {
  const input = document.getElementById(inputId);
  if (!input) return;

  input.addEventListener("change", () => {
    const value = isNumber ? parseInt(input.value) : input.value;
    state.config[configKey] = value;
    updateConfig({ [configKey]: value });
  });
}

function initEventBindings() {
  // Aimbot Control
  document.getElementById("btn-start")?.addEventListener("click", startAimbot);
  document.getElementById("btn-stop")?.addEventListener("click", stopAimbot);

  // Device Control
  document
    .getElementById("btn-connect")
    ?.addEventListener("click", connectDevice);
  document
    .getElementById("btn-test-move")
    ?.addEventListener("click", testDevice);

  // Profile
  document.getElementById("btn-save")?.addEventListener("click", saveProfile);
  document.getElementById("btn-load")?.addEventListener("click", loadProfile);
  document.getElementById("btn-reset")?.addEventListener("click", () => {
    if (confirm("Reset all settings to defaults?")) {
      resetProfile();
    }
  });

  // Model Selection
  document.getElementById("model-select")?.addEventListener("change", (e) => {
    if (e.target.value) {
      selectModel(e.target.value);
    }
  });

  // Main Sliders
  bindSlider("fov-slider", "fov-value", "region_size", (v) => Math.round(v));
  bindSlider("conf-slider", "conf-value", "conf", (v) => v.toFixed(2));
  bindSlider("imgsz-slider", "imgsz-value", "imgsz", (v) => Math.round(v));
  bindSlider("max-detect-slider", "max-detect-value", "max_detect", (v) =>
    Math.round(v),
  );
  bindSlider("offset-slider", "offset-value", "player_y_offset", (v) =>
    Math.round(v),
  );
  bindSlider("sens-slider", "sens-value", "in_game_sens", (v) => v.toFixed(2));

  // Anti-Detection Sliders
  bindSlider("jitter-slider", "jitter-value", "aim_jitter_amount", (v) =>
    v.toFixed(1),
  );
  bindSlider(
    "speed-var-slider",
    "speed-var-value",
    "aim_speed_variation",
    (v) => v.toFixed(2),
  );

  // Triggerbot Sliders
  bindSlider(
    "trigger-radius-slider",
    "trigger-radius-value",
    "trigger_radius_px",
    (v) => Math.round(v),
  );
  bindSlider(
    "trigger-delay-slider",
    "trigger-delay-value",
    "trigger_delay_ms",
    (v) => Math.round(v),
  );
  bindSlider(
    "trigger-cooldown-slider",
    "trigger-cooldown-value",
    "trigger_cooldown_ms",
    (v) => Math.round(v),
  );
  bindSlider(
    "trigger-conf-slider",
    "trigger-conf-value",
    "trigger_min_conf",
    (v) => v.toFixed(2),
  );

  // Recoil Sliders
  bindSlider(
    "recoil-strength-slider",
    "recoil-strength-value",
    "recoil_strength",
    (v) => v.toFixed(1),
  );
  bindSlider(
    "recoil-max-slider",
    "recoil-max-value",
    "recoil_max_strength",
    (v) => v.toFixed(1),
  );
  bindSlider(
    "recoil-delay-slider",
    "recoil-delay-value",
    "recoil_start_delay",
    (v) => Math.round(v),
  );
  bindSlider(
    "recoil-ramp-slider",
    "recoil-ramp-value",
    "recoil_ramp_time",
    (v) => Math.round(v),
  );
  bindSlider(
    "recoil-random-slider",
    "recoil-random-value",
    "recoil_random_x",
    (v) => v.toFixed(2),
  );
  bindSlider(
    "recovery-delay-slider",
    "recovery-delay-value",
    "recoil_recovery_delay",
    (v) => Math.round(v),
  );
  bindSlider(
    "recovery-speed-slider",
    "recovery-speed-value",
    "recoil_recovery_speed",
    (v) => v.toFixed(1),
  );

  // Toggles
  bindToggle("debug-toggle", "show_debug_window");
  bindToggle("always-on-toggle", "always_on_aim");
  bindToggle("button-mask-toggle", "button_mask");
  bindToggle("anti-detection-toggle", "anti_detection_enabled");
  bindToggle(
    "trigger-enabled-toggle",
    "trigger_enabled",
    updateTriggerbotVisibility,
  );
  bindToggle("trigger-always-on-toggle", "trigger_always_on");
  bindToggle("recoil-enabled-toggle", "recoil_enabled", updateRecoilVisibility);
  bindToggle(
    "recovery-enabled-toggle",
    "recoil_recovery_enabled",
    updateRecoveryVisibility,
  );

  // Selects
  bindSelect("capturer-mode", "capturer_mode", updateNDIVisibility);
  bindSelect("trigger-button", "trigger_button");
  bindSelect("weapon-profile", "recoil_weapon_profile");
  bindSelect("player-class-select", "custom_player_label");
  bindSelect("head-class-select", "custom_head_label");

  // Number Inputs
  bindInput("delay-min", "aim_start_delay_min");
  bindInput("delay-max", "aim_start_delay_max");
  bindInput("main-pc-width", "main_pc_width");
  bindInput("main-pc-height", "main_pc_height");

  // Mode Tabs
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const mode = tab.dataset.mode;
      state.config.mode = mode;
      updateModeSelection(mode);
      updateModeSettings(mode);
      updateConfig({ mode });
    });
  });

  // Button Tabs
  document.querySelectorAll(".btn-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const btn = parseInt(tab.dataset.btn);
      state.config.selected_mouse_button = btn;
      updateButtonSelection(btn);
      updateConfig({ selected_mouse_button: btn });
    });
  });
}

// ============================================================================
// Initialization
// ============================================================================

async function init() {
  console.log("[App] Initializing...");

  // Connect WebSocket
  connectWebSocket();

  // Load models list
  try {
    const { models } = await getModels();
    const modelSelect = document.getElementById("model-select");
    if (modelSelect && models.length > 0) {
      modelSelect.innerHTML = models
        .map((m) => `<option value="${m}">${m}</option>`)
        .join("");
    }
  } catch (e) {
    console.error("[App] Failed to load models:", e);
  }

  // Load initial config
  try {
    state.config = await getConfig();
    updateAllUI();
  } catch (e) {
    console.error("[App] Failed to load config:", e);
  }

  // Bind events
  initEventBindings();

  console.log("[App] Initialized");
}

// Start app when DOM is ready
document.addEventListener("DOMContentLoaded", init);
