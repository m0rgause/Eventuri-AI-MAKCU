import os
import json
import ctypes
from ctypes import wintypes

# Structures
class RECT(ctypes.Structure):
    _fields_ = [
        ("left",   ctypes.c_long),
        ("top",    ctypes.c_long),
        ("right",  ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize",   ctypes.c_ulong),
        ("rcMonitor", RECT),
        ("rcWork",    RECT),
        ("dwFlags",   ctypes.c_ulong),
    ]

def get_foreground_monitor_resolution():
    # DPI awareness so we get actual pixels
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    user32 = ctypes.windll.user32
    monitor = user32.MonitorFromWindow(user32.GetForegroundWindow(), 2)  # MONITOR_DEFAULTTONEAREST = 2
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)

    if ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
        w = mi.rcMonitor.right - mi.rcMonitor.left
        h = mi.rcMonitor.bottom - mi.rcMonitor.top
        return w, h
    else:
        # fallback to primary if anything fails
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)

w, h = get_foreground_monitor_resolution()

class Config:
    def __init__(self):
        # --- General Settings ---
        self.region_size = 200
        w, h = get_foreground_monitor_resolution()
        self.screen_width = w # Revert to original
        self.screen_height = h  # Revert to original
        self.player_y_offset = 5 # Offset for player detection
        self.capturer_mode = "NDI"  # Default to MSS mode
        self.always_on_aim = False
        self.main_pc_width = 1920  # Default width for main PC
        self.main_pc_height = 1080  # Default height for main PC

        # --- Model and Detection ---
        # Use absolute path for models directory (relative to this file)
        self.models_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
        self.model_path = os.path.join(self.models_dir, "Click here to Load a model")
        self.custom_player_label = "Select a Player Class"  
        self.custom_head_label = "Select a Head Class"  
        self.model_file_size = 0
        self.model_load_error = ""
        self.conf = 0.2
        self.imgsz = 640
        self.max_detect = 50
        
        # --- Mouse / MAKCU ---
        self.selected_mouse_button = 3   # Default to middle mouse button
        self.makcu_connected = False # Updated to reflect device type
        self.makcu_status_msg = "Disconnected"  # Updated to reflect device type
        self.aim_humanization = 0 # Default to no humanization
        self.in_game_sens = 1.3 # Default smoothing
        self.button_mask = False # Default to no button masking
        
        # --- Anti-Detection / Humanization Settings ---
        self.anti_detection_enabled = True       # Master toggle for humanization
        self.aim_start_delay_min = 5             # ms - minimum random delay before aim starts
        self.aim_start_delay_max = 25            # ms - maximum random delay before aim starts
        self.aim_jitter_amount = 0.3             # pixels - micro-jitter during movement
        self.aim_overshoot_chance = 0.15         # 15% chance to overshoot and correct
        self.aim_overshoot_amount = 0.1          # 10% overshoot multiplier
        self.aim_acceleration_curve = True       # Enable acceleration/deceleration
        self.aim_speed_variation = 0.15          # ±15% random speed variation per frame
        
        # --- Aim Persistence (for tap-fire/strafing) ---
        self.aim_hold_time = 150          # ms - keep aiming after button released (helps with tap-fire)
        self.aim_momentum_enabled = True  # Enable aim persistence/momentum between clicks
        
        # --- Secondary Aim Activation (Right Click) ---
        self.right_click_aim_enabled = True   # Enable aim when right click (ADS) is held
        self.right_click_silent_aim = False   # Use silent aim mode when right click is held

        # --- Target Lock Settings (prevents crosshair oscillation) ---
        self.target_lock_enabled = True         # Enable/disable target locking
        self.target_lock_threshold = 50         # Pixels - max distance to maintain lock on same target
        self.target_lock_switch_ratio = 0.7     # New target must be this ratio closer to switch (0.7 = 30% closer)

        # --- Recoil Control Settings ---
        self.recoil_enabled = False         # Master on/off for recoil control
        self.recoil_strength = 1.0          # How much to pull down (pixels per frame)
        self.recoil_start_delay = 50        # ms before recoil kicks in (first few bullets have less recoil)
        self.recoil_max_strength = 5.0      # Maximum recoil pull (pixels per frame)
        self.recoil_ramp_time = 500         # ms to reach max recoil (simulates spray pattern)
        self.recoil_random_x = 0.3          # Random horizontal compensation (for spray patterns)
        self.recoil_random_y = 0.2          # Random vertical variation (anti-detection)
        self.recoil_weapon_profile = "Custom"  # Current weapon profile name
        
        # --- Recoil Recovery Settings (for semi-auto weapons) ---
        self.recoil_recovery_enabled = False  # Enable recoil recovery (crosshair returns to original position)
        self.recoil_recovery_delay = 50       # ms after shot before recovery starts
        self.recoil_recovery_speed = 2.0      # How fast to recover (pixels per frame)
        self.recoil_is_single_shot = False    # True for semi-auto (Sheriff, Guardian), False for auto

        # --- Weapon Recoil Profiles (Valorant) ---
        self.weapon_profiles = {
            "Custom": {
                "strength": 1.0,
                "max_strength": 5.0,
                "start_delay": 50,
                "ramp_time": 500,
                "random_x": 0.3,
                "is_single_shot": False,
                "recovery_enabled": False,
                "recovery_delay": 50,
                "recovery_speed": 2.0
            },
            "Vandal": {
                "strength": 2.5,
                "max_strength": 15.0,
                "start_delay": 40,
                "ramp_time": 450,
                "random_x": 0.4,
                "is_single_shot": False,     # Full-auto weapon
                "recovery_enabled": False,   # No recovery for spray
                "recovery_delay": 0,
                "recovery_speed": 0
            },
            "Phantom": {
                "strength": 1.8,
                "max_strength": 8.0,
                "start_delay": 35,
                "ramp_time": 400,
                "random_x": 0.3,
                "is_single_shot": False,     # Full-auto weapon
                "recovery_enabled": False,   # No recovery for spray
                "recovery_delay": 0,
                "recovery_speed": 0
            },
            "Guardian": {
                "strength": 2.5,             # Moderate recoil per shot
                "max_strength": 4.0,         # Slight increase for follow-up shots
                "start_delay": 0,            # Immediate recoil
                "ramp_time": 150,            # Quick ramp for tap firing
                "random_x": 0.15,            # Low horizontal
                "is_single_shot": True,      # Semi-auto weapon
                "recovery_enabled": True,    # Crosshair returns to original
                "recovery_delay": 60,        # Faster recovery than Sheriff
                "recovery_speed": 2.5        # Speed to return to original position
            },
            "Sheriff": {
                "strength": 2.0,            # Initial recoil strength
                "max_strength": 2.0,         # Same as strength (single shot)
                "start_delay": 0,            # Immediate recoil
                "ramp_time": 50,             # Very short (single shot)
                "random_x": 0.05,            # Minimal horizontal
                "is_single_shot": True,      # Semi-auto weapon
                "recovery_enabled": True,    # Crosshair returns to original
                "recovery_delay": 80,        # ms after recoil before recovery
                "recovery_speed": 2.0        # Speed to return to original position
            },
            "Spectre": {
                "strength": 1.2,
                "max_strength": 5.0,
                "start_delay": 30,
                "ramp_time": 350,
                "random_x": 0.25,
                "is_single_shot": False,     # Full-auto weapon
                "recovery_enabled": False,   # No recovery for spray
                "recovery_delay": 0,
                "recovery_speed": 0
            },
            "Odin": {
                "strength": 2.0,
                "max_strength": 15.0,
                "start_delay": 60,
                "ramp_time": 800,
                "random_x": 0.5,
                "is_single_shot": False,     # Full-auto weapon
                "recovery_enabled": False,   # No recovery for spray
                "recovery_delay": 0,
                "recovery_speed": 0
            },
            "Ares": {
                "strength": 1.8,
                "max_strength": 10.0,
                "start_delay": 50,
                "ramp_time": 600,
                "random_x": 0.4,
                "is_single_shot": False,     # Full-auto weapon
                "recovery_enabled": False,   # No recovery for spray
                "recovery_delay": 0,
                "recovery_speed": 0
            }
        }

        # --- Trigger Settings ---
        self.trigger_enabled         = getattr(self, "trigger_enabled", False)   # master on/off
        self.trigger_always_on       = getattr(self, "trigger_always_on", False) # fire even without holding key
        self.trigger_button          = getattr(self, "trigger_button", 1)        # 0..4 -> Left, Right, Middle, Side4, Side5

        self.trigger_radius_px       = getattr(self, "trigger_radius_px", 8)     # how close to crosshair (px)
        self.trigger_delay_ms        = getattr(self, "trigger_delay_ms", 30)     # delay before click
        self.trigger_cooldown_ms     = getattr(self, "trigger_cooldown_ms", 120) # time between clicks
        self.trigger_min_conf        = getattr(self, "trigger_min_conf", 0.35)   # min conf to shoot


        # --- Aimbot Mode ---
        self.mode = "normal"    
        self.aimbot_running = False
        self.aimbot_status_msg = "Stopped"

        # --- Normal Aim ---
        self.normal_x_speed = 0.5
        self.normal_y_speed = 0.5

        # --- Bezier Aim ---
        self.bezier_segments = 8
        self.bezier_ctrl_x = 16
        self.bezier_ctrl_y = 16

        # --- Silent Aim ---
        self.silent_segments = 7
        self.silent_ctrl_x = 18
        self.silent_ctrl_y = 18
        self.silent_speed = 3
        self.silent_cooldown = 0.18

        # --- Smooth Aim (WindMouse) ---
        self.smooth_gravity = 9.0          # Gravitational pull towards target (1-20)
        self.smooth_wind = 3.0             # Wind randomness effect (1-20)  
        self.smooth_min_delay = 0.0      # Minimum delay between steps (seconds)
        self.smooth_max_delay = 0.002     # Maximum delay between steps (seconds)
        self.smooth_max_step = 40.0        # Maximum pixels per step
        self.smooth_min_step = 2.0         # Minimum pixels per step
        self.smooth_max_step_ratio = 0.20   # Max step as ratio of total distance
        self.smooth_target_area_ratio = 0.06  # Stop when within this ratio of distance
        
        # Human-like behavior settings
        self.smooth_reaction_min = 0.05    # Min reaction time to new targets (seconds)
        self.smooth_reaction_max = 0.21    # Max reaction time to new targets (seconds)
        self.smooth_close_range = 35       # Distance considered "close" (pixels)
        self.smooth_far_range = 250        # Distance considered "far" (pixels) 
        self.smooth_close_speed = 0.8      # Speed multiplier when close to target
        self.smooth_far_speed = 1.00        # Speed multiplier when far from target
        self.smooth_acceleration = 1.15     # Acceleration curve strength
        self.smooth_deceleration = 1.05     # Deceleration curve strength
        self.smooth_fatigue_effect = 1.2   # How much fatigue affects shakiness
        self.smooth_micro_corrections = 0  # Small random corrections (pixels)

        # --- Last error/status for GUI display
        self.last_error = ""
        self.last_info = ""

        # --- Debug window toggle ---
        self.show_debug_window = False

        # --- Ndi Settings ---
        self.ndi_width = 0
        self.ndi_height = 0
        self.ndi_sources = []
        self.ndi_selected_source = None

    # -- Profile functions --
    # Keys that should NOT be saved/loaded (system-computed values)
    _EXCLUDE_FROM_PROFILE = {'models_dir'}
    
    def _get_profile_path(self, path="config_profile.json"):
        """Get absolute path for profile file relative to this script"""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base_dir, path)
    
    def save(self, path="config_profile.json"):
        full_path = self._get_profile_path(path)
        # Exclude system paths from saved profile
        data = {k: v for k, v in self.__dict__.items() 
                if k not in self._EXCLUDE_FROM_PROFILE}
        with open(full_path, "w") as f:
            json.dump(data, f, indent=2)
            
    def load(self, path="config_profile.json"):
        full_path = self._get_profile_path(path)
        if os.path.exists(full_path):
            with open(full_path, "r") as f:
                data = json.load(f)
                # Exclude system paths when loading
                for k, v in data.items():
                    if k not in self._EXCLUDE_FROM_PROFILE:
                        setattr(self, k, v)
                
    def reset_to_defaults(self):
        self.__init__()

    # --- Utility ---
    def list_models(self):
        """List all available models (.pt, .onnx, .engine)"""
        models = []
        for ext in ["pt", "onnx", "engine"]:
            models.extend([f for f in os.listdir(self.models_dir) if f.endswith(f".{ext}")])
        return models

    def to_dict(self):
        """Convert config to JSON-serializable dictionary for web API"""
        result = {}
        for k, v in self.__dict__.items():
            if not k.startswith('_'):
                # Handle non-serializable types
                if isinstance(v, (str, int, float, bool, list, dict, type(None))):
                    result[k] = v
        return result

    def from_dict(self, data):
        """Update config from dictionary (partial update supported)"""
        for k, v in data.items():
            if hasattr(self, k) and not k.startswith('_'):
                setattr(self, k, v)

config = Config()