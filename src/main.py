import numpy as np
import time
import threading
from mouse import Mouse, is_button_pressed  # Use the thread-safe function
from capture import get_camera
from detection import load_model, perform_detection
from config import config
from windmouse_smooth import smooth_aimer
import os
import math
import cv2
import queue
import random

# --- Global state for aimbot control ---
_aimbot_running = False
_aimbot_thread = None
_capture_thread = None
_smooth_thread = None
fps = 0
frame_queue = queue.Queue(maxsize=1)
smooth_move_queue = queue.Queue(maxsize=10)  # Queue for smooth movements
makcu = None  # <-- Declare Mouse instance globally, will be initialized once
_last_trigger_time_ms = 0.0
_in_zone_since_ms = 0.0

# --- Target Lock System (prevents crosshair oscillation) ---
_locked_target = None  # Stores the currently locked target info
_lock_time = 0.0  # When the target was locked
# Note: _lock_threshold and _lock_switch_threshold now come from config

# --- Aim Persistence State (for left-click tap-fire) ---
_last_aim_button_release_time = 0.0  # When aim button was last released
_aim_was_active = False  # Track if aim was active last frame

# --- Recoil Control State ---
_recoil_start_time = 0.0  # When firing started (for ramp-up)
_is_firing = False  # Track if we're currently firing
_accumulated_recoil_y = 0.0  # Track total recoil applied (for recovery)
_shot_end_time = 0.0  # When firing stopped (for recovery timing)
_is_recovering = False  # Currently in recovery phase

def smooth_movement_loop():
    """
    Dedicated thread for executing smooth movements.
    This ensures movements are executed with precise timing.
    """
    global _aimbot_running, makcu
    print("[INFO] Smooth movement thread started")
    while _aimbot_running:
        try:
            # Get next movement from queue (blocking with timeout)
            move_data = smooth_move_queue.get(timeout=0.1)
            dx, dy, delay = move_data


            # Execute the movement
            makcu.move(dx, dy)

            # Wait for the specified delay
            if delay > 0:
                time.sleep(delay)

        except queue.Empty:
            # No movements in queue, continue
            continue
        except Exception as e:
            print(f"[ERROR] Smooth movement failed: {e}")
            time.sleep(0.01)

    print("[INFO] Smooth movement thread stopped")

def _now_ms():
    return time.perf_counter() * 1000.0

def select_best_target(all_targets, crosshair_x, crosshair_y, region_left, region_top):
    """
    Smart target selection with locking to prevent oscillation between targets.
    Once a target is locked, it stays locked until:
    1. Target is no longer detected
    2. A significantly closer target appears (30%+ closer)
    3. Button is released (handled externally)
    """
    global _locked_target, _lock_time
    
    if not all_targets:
        _locked_target = None
        return None
    
    # Check if target lock is enabled
    if not getattr(config, 'target_lock_enabled', True):
        # Target lock disabled, always return closest
        return min(all_targets, key=lambda t: t['dist'])
    
    # Get config values
    lock_threshold = getattr(config, 'target_lock_threshold', 50)
    lock_switch_threshold = getattr(config, 'target_lock_switch_ratio', 0.7)
    
    # Find the closest target
    closest_target = min(all_targets, key=lambda t: t['dist'])
    
    # If no locked target, lock to closest
    if _locked_target is None:
        _locked_target = {
            'center_x': closest_target['center_x'],
            'center_y': closest_target['center_y'],
            'type': closest_target.get('type', 'unknown'),
            'dist': closest_target['dist']
        }
        _lock_time = time.perf_counter()
        return closest_target
    
    # Try to find the previously locked target in current detections
    # Match by proximity to last known position
    matched_target = None
    min_match_dist = float('inf')
    
    for target in all_targets:
        # Calculate distance from last locked position
        pos_diff = math.hypot(
            target['center_x'] - _locked_target['center_x'],
            target['center_y'] - _locked_target['center_y']
        )
        
        # If this target is close to our locked target position, it's likely the same target
        if pos_diff < lock_threshold and pos_diff < min_match_dist:
            min_match_dist = pos_diff
            matched_target = target
    
    # If we found the locked target, check if we should switch
    if matched_target is not None:
        # Update locked target position (target may have moved)
        _locked_target['center_x'] = matched_target['center_x']
        _locked_target['center_y'] = matched_target['center_y']
        _locked_target['dist'] = matched_target['dist']
        
        # Only switch if new target is SIGNIFICANTLY closer (reduces oscillation)
        if closest_target != matched_target:
            # New target must be at least 30% closer to switch
            if closest_target['dist'] < matched_target['dist'] * lock_switch_threshold:
                _locked_target = {
                    'center_x': closest_target['center_x'],
                    'center_y': closest_target['center_y'],
                    'type': closest_target.get('type', 'unknown'),
                    'dist': closest_target['dist']
                }
                _lock_time = time.perf_counter()
                return closest_target
        
        return matched_target
    
    # Locked target no longer detected, switch to closest
    _locked_target = {
        'center_x': closest_target['center_x'],
        'center_y': closest_target['center_y'],
        'type': closest_target.get('type', 'unknown'),
        'dist': closest_target['dist']
    }
    _lock_time = time.perf_counter()
    return closest_target

def reset_target_lock():
    """Reset the target lock (call when aim button is released)"""
    global _locked_target, _lock_time
    _locked_target = None
    _lock_time = 0.0

def calculate_recoil_compensation():
    """
    Calculate recoil compensation values.
    Returns (recoil_x, recoil_y) to add to mouse movement.
    
    For full-auto weapons: Recoil increases over time (spray pattern).
    For semi-auto weapons (Sheriff, Guardian): Recoil on shot, then RECOVERY back to original position.
    """
    global _recoil_start_time, _is_firing, _accumulated_recoil_y, _shot_end_time, _is_recovering
    
    if not getattr(config, 'recoil_enabled', False):
        return 0.0, 0.0
    
    now = _now_ms()
    
    # Check if left mouse button is held (firing) - using MAKCU feedback
    is_left_click_held = is_button_pressed(0)  # 0 = left mouse button
    
    # Get recovery settings from config
    recovery_enabled = getattr(config, 'recoil_recovery_enabled', False)
    recovery_delay = getattr(config, 'recoil_recovery_delay', 50)
    recovery_speed = getattr(config, 'recoil_recovery_speed', 2.0)
    is_single_shot = getattr(config, 'recoil_is_single_shot', False)
    
    # DEBUG: Print button states
    print(f"[DEBUG RECOIL] L={is_left_click_held}, accumulated={_accumulated_recoil_y:.2f}, recovering={_is_recovering}")
    
    # === RECOVERY PHASE ===
    # If not firing and recovery is enabled, try to recover
    if not is_left_click_held:
        if _is_firing:
            # Just stopped firing - record when
            _shot_end_time = now
            _is_firing = False
            print(f"[DEBUG RECOIL] Stopped firing, accumulated_recoil={_accumulated_recoil_y:.2f}")
        
        # Check if we should recover
        if recovery_enabled and _accumulated_recoil_y > 0.1:
            time_since_shot = now - _shot_end_time
            
            if time_since_shot >= recovery_delay:
                # Start/continue recovery - move mouse UP (negative Y)
                _is_recovering = True
                recovery_amount = min(recovery_speed, _accumulated_recoil_y)
                _accumulated_recoil_y -= recovery_amount
                
                print(f"[DEBUG RECOIL] RECOVERING: moving up by {recovery_amount:.2f}, remaining={_accumulated_recoil_y:.2f}")
                
                # Return NEGATIVE Y to move crosshair back up
                return 0.0, -recovery_amount
            else:
                # Waiting for recovery delay
                return 0.0, 0.0
        else:
            # Recovery complete or disabled
            if _is_recovering:
                print(f"[DEBUG RECOIL] Recovery complete!")
                _is_recovering = False
            _accumulated_recoil_y = 0.0
            _recoil_start_time = 0.0
            return 0.0, 0.0
    
    # === FIRING PHASE ===
    _is_recovering = False  # Cancel any recovery
    
    # Start tracking fire time
    if not _is_firing:
        _is_firing = True
        _recoil_start_time = now
        if not is_single_shot:
            _accumulated_recoil_y = 0.0  # Reset accumulator on new spray (not for single shot)
        print(f"[DEBUG RECOIL] Started firing!")
        return 0.0, 0.0  # No recoil on first frame
    
    # Calculate time since firing started
    fire_duration = now - _recoil_start_time
    
    # Apply start delay (first few bullets have minimal recoil)
    if fire_duration < config.recoil_start_delay:
        return 0.0, 0.0
    
    # Calculate ramp-up factor (0.0 to 1.0)
    effective_duration = fire_duration - config.recoil_start_delay
    ramp_factor = min(1.0, effective_duration / max(config.recoil_ramp_time, 1))
    
    # Calculate recoil strength (ramps up from base to max)
    base_strength = config.recoil_strength
    max_strength = config.recoil_max_strength
    current_strength = base_strength + (max_strength - base_strength) * ramp_factor
    
    # Recoil Y is positive (pull down = mouse moves down in screen coordinates)
    recoil_y = current_strength
    
    # Apply random Y variation for anti-detection
    random_y = getattr(config, 'recoil_random_y', 0.2)
    if random_y > 0:
        recoil_y *= (1.0 + random.uniform(-random_y, random_y))
    
    # Track accumulated recoil for recovery
    _accumulated_recoil_y += recoil_y
    
    # For single-shot weapons, cap the accumulated recoil at max_strength
    if is_single_shot:
        if _accumulated_recoil_y > max_strength:
            # Already applied max recoil for this shot
            _accumulated_recoil_y = max_strength
            recoil_y = 0.0  # Don't apply more
    
    # Random X for horizontal spray pattern compensation
    recoil_x = 0.0
    if config.recoil_random_x > 0:
        recoil_x = random.uniform(-config.recoil_random_x, config.recoil_random_x) * ramp_factor
    
    print(f"[DEBUG RECOIL] duration={fire_duration:.0f}ms, recoil_y={recoil_y:.2f}, accumulated={_accumulated_recoil_y:.2f}")
    
    return recoil_x, recoil_y

def reset_recoil_state():
    """Reset recoil tracking state"""
    global _recoil_start_time, _is_firing, _accumulated_recoil_y, _shot_end_time, _is_recovering
    _recoil_start_time = 0.0
    _is_firing = False
    _accumulated_recoil_y = 0.0
    _shot_end_time = 0.0
    _is_recovering = False

# --- Anti-Detection / Humanization State ---
_aim_start_time = 0.0
_aim_delay_applied = False
_last_aim_distance = 0.0
_overshoot_active = False
_overshoot_correction_frame = 0

def apply_humanization(dx, dy, distance_to_target):
    """
    Apply humanization to mouse movement for anti-detection.
    Returns modified (dx, dy) with human-like imperfections.
    """
    global _aim_start_time, _aim_delay_applied, _last_aim_distance, _overshoot_active, _overshoot_correction_frame
    
    if not getattr(config, 'anti_detection_enabled', True):
        return dx, dy
    
    now = _now_ms()
    
    # --- 1. Random Start Delay (first frame only) ---
    if not _aim_delay_applied:
        delay_min = getattr(config, 'aim_start_delay_min', 5)
        delay_max = getattr(config, 'aim_start_delay_max', 25)
        _aim_start_time = now + random.uniform(delay_min, delay_max)
        _aim_delay_applied = True
    
    if now < _aim_start_time:
        return 0.0, 0.0  # Wait before starting
    
    # --- 2. Speed Variation (±15% per frame) ---
    speed_var = getattr(config, 'aim_speed_variation', 0.15)
    if speed_var > 0:
        speed_mult = 1.0 + random.uniform(-speed_var, speed_var)
        dx *= speed_mult
        dy *= speed_mult
    
    # --- 3. Acceleration Curve (slow start, slow end) ---
    if getattr(config, 'aim_acceleration_curve', True):
        # Slow down when close to target (natural deceleration)
        if distance_to_target < 50:
            decel_factor = 0.5 + (distance_to_target / 100.0)  # 0.5 to 1.0
            dx *= decel_factor
            dy *= decel_factor
        # Slow start when far (acceleration)
        elif distance_to_target > 150:
            if _last_aim_distance == 0 or _last_aim_distance > distance_to_target:
                accel_factor = 0.7 + random.uniform(0, 0.3)
                dx *= accel_factor
                dy *= accel_factor
    
    _last_aim_distance = distance_to_target
    
    # --- 4. Micro-Overshoot with Correction ---
    overshoot_chance = getattr(config, 'aim_overshoot_chance', 0.15)
    overshoot_amount = getattr(config, 'aim_overshoot_amount', 0.1)
    
    if not _overshoot_active and distance_to_target < 30 and random.random() < overshoot_chance:
        # Trigger overshoot
        _overshoot_active = True
        _overshoot_correction_frame = 3  # Correct over 3 frames
        # Overshoot by 10%
        dx *= (1.0 + overshoot_amount)
        dy *= (1.0 + overshoot_amount)
    elif _overshoot_active and _overshoot_correction_frame > 0:
        # Correct the overshoot
        _overshoot_correction_frame -= 1
        # Move back slightly
        correction = overshoot_amount / 3
        dx *= (1.0 - correction)
        dy *= (1.0 - correction)
        if _overshoot_correction_frame == 0:
            _overshoot_active = False
    
    # --- 5. Micro-Jitter (tiny random movement) ---
    jitter = getattr(config, 'aim_jitter_amount', 0.3)
    if jitter > 0:
        dx += random.uniform(-jitter, jitter)
        dy += random.uniform(-jitter, jitter)
    
    return dx, dy

def reset_humanization_state():
    """Reset humanization state when aim button released"""
    global _aim_start_time, _aim_delay_applied, _last_aim_distance, _overshoot_active, _overshoot_correction_frame
    _aim_start_time = 0.0
    _aim_delay_applied = False
    _last_aim_distance = 0.0
    _overshoot_active = False
    _overshoot_correction_frame = 0

def capture_loop():
    """PRODUCER: This loop runs on a dedicated CPU thread."""
    camera, _ = get_camera()
    last_selected = None

    while _aimbot_running:
        try:
            try:
                config.ndi_sources = camera.list_sources()
            except Exception:
                config.ndi_sources = []

            if config.capturer_mode.lower() == "ndi":
                desired = config.ndi_selected_source

                if isinstance(desired, str) and desired in config.ndi_sources:
                    if (desired != last_selected) or not camera.connected:
                        camera.select_source(desired)
                        last_selected = desired

            image = camera.get_latest_frame()
            if image is not None:
                try:
                    frame_queue.put(image, block=False)
                except queue.Full:
                    try: frame_queue.get_nowait()
                    except queue.Empty: pass
                    try: frame_queue.put(image, block=False)
                    except queue.Full: pass

        except Exception as e:
            print(f"[ERROR] Capture loop failed: {e}")
            time.sleep(1)

    try:
        camera.stop()
    except Exception as e:
        print(f"[ERROR] Camera stop failed: {e}")
    print("[INFO] Capture loop stopped.")

def detection_and_aim_loop():
    """CONSUMER: This loop runs on the main aimbot thread, utilizing the GPU."""
    global _aimbot_running, fps, makcu
    model, class_names = load_model(config.model_path)
    # makcu is already initialized in start_aimbot


    frame_count = 0
    start_time = time.perf_counter()  # Use a more precise clock
    debug_window_moved = False  # Track if debug window has been moved

    while _aimbot_running:
        try:
            image = frame_queue.get(timeout=1)
        except queue.Empty:
            print("[WARN] Frame queue is empty. Capture thread may have stalled.")
            continue
        if config.capturer_mode.lower() == "mss":
            region_left = (config.screen_width - config.region_size) // 2
            region_top  = (config.screen_height - config.region_size) // 2
            crosshair_x = config.screen_width // 2
            crosshair_y = config.screen_height // 2
        else:
            region_left = (config.main_pc_width - config.ndi_width) // 2
            region_top  = (config.main_pc_height - config.ndi_height) // 2
            crosshair_x = config.main_pc_width // 2
            crosshair_y = config.main_pc_height // 2
        if config.button_mask:
            Mouse.mask_manager_tick(selected_idx=config.selected_mouse_button, aimbot_running=is_aimbot_running())
            Mouse.mask_manager_tick(selected_idx=config.trigger_button, aimbot_running=is_aimbot_running())
        else:
            Mouse.mask_manager_tick(selected_idx=config.selected_mouse_button, aimbot_running=False)
            Mouse.mask_manager_tick(selected_idx=config.trigger_button, aimbot_running=False)

        
        all_targets = []
        debug_image = image.copy() if config.show_debug_window else None
        detected_classes = set()  # Track what classes are being detected

        results = perform_detection(model, image)

        # --- Target Processing Logic ---
        if results:
            for result in results:
                if result.boxes is None: continue
                for box in result.boxes:
                    coords = [val.item() for val in box.xyxy[0]]
                    if any(math.isnan(c) for c in coords):
                        print("[WARN] Skipping box with NaN coords:", coords)
                        continue

                    x1, y1, x2, y2 = [int(c) for c in coords]
                    conf = float(box.conf[0].item())
                    cls = int(box.cls[0].item())
                    class_name = class_names.get(cls, f"class_{cls}")

                    # Debug: Track all detected classes
                    detected_classes.add(class_name)



                    # Check if this detection should be a target
                    is_target = False
                    target_type = "unknown"

                    # Handle both string class names and numeric IDs
                    player_label = config.custom_player_label
                    head_label = config.custom_head_label

                    # Convert to string for comparison if needed
                    class_name_str = str(class_name)
                    player_label_str = str(player_label) if player_label is not None else None
                    head_label_str = str(head_label) if head_label is not None else None

                    # Check for exact matches (both string and numeric)
                    if class_name_str == player_label_str:
                        is_target = True
                        target_type = "player"
                    elif head_label_str and class_name_str == head_label_str:
                        is_target = True
                        target_type = "head"
                    # Also check if the class ID matches directly
                    elif str(cls) == player_label_str:
                        is_target = True
                        target_type = "player"
                    elif head_label_str and str(cls) == head_label_str:
                        is_target = True
                        target_type = "head"
                    # Fallback: partial string matching for text classes
                    elif player_label_str and len(player_label_str) > 1:  # Only for non-numeric
                        if not player_label_str.isdigit() and player_label_str.lower() in class_name_str.lower():
                            is_target = True
                            target_type = "player"
                            print(f"[DEBUG] Partial match for player: '{class_name}' contains '{player_label}'")
                    elif head_label_str and len(head_label_str) > 1:  # Only for non-numeric
                        if not head_label_str.isdigit() and head_label_str.lower() in class_name_str.lower():
                            is_target = True
                            target_type = "head"
                            print(f"[DEBUG] Partial match for head: '{class_name}' contains '{head_label}'")

                    if is_target:
                        center_x = (x1 + x2) / 2
                        center_y = (y1 + y2) / 2

                        # Adjust for headshot
                        if target_type == "player":
                            center_x = (x1 + x2) / 2
                            center_y = y1 + config.player_y_offset

                        # Calculate distance from crosshair
                        if config.capturer_mode.lower() == "mss":
                            dist = math.hypot(center_x - (config.region_size / 2), center_y - (config.region_size / 2))
                        else:
                            dist = math.hypot(center_x - (config.ndi_width / 2), center_y - (config.ndi_height / 2))
                        all_targets.append({
                            'dist': dist, 
                            'center_x': center_x, 
                            'center_y': center_y,
                            'type': target_type,
                            'class': class_name,
                            'conf': conf,
                            'bbox': (x1, y1, x2, y2)  # Store bounding box for trigger
                        })

                        

                    # Draw debug boxes
                    if debug_image is not None:
                        if is_target:
                            # Green for player, red for head
                            color = (0, 255, 0) if target_type == "player" else (0, 0, 255)
                            thickness = 3
                        else:
                            # Yellow for non-targets
                            color = (0, 255, 255)
                            thickness = 1

                        cv2.rectangle(debug_image, (x1, y1), (x2, y2), color, thickness)

                        # Label with class name and confidence
                        label = f"{class_name} {conf:.2f}"
                        if is_target:
                            label += f" [{target_type.upper()}]"

                        cv2.putText(debug_image, label, (x1, y1-10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

        # --- Target Selection and Aiming (Only when button is held) ---
        # Aim Persistence: For Left Click only, keep aiming for a short time after release
        # This helps with tap-fire/strafing where user doesn't hold the button
        global _last_aim_button_release_time, _aim_was_active
        
        button_held = is_button_pressed(config.selected_mouse_button)
        now = _now_ms()
        
        # Secondary activation: Right Click hold (button 1) - always active when held
        right_click_aim_enabled = getattr(config, 'right_click_aim_enabled', True)
        right_click_held = is_button_pressed(1)  # Right mouse button
        right_click_silent_aim = getattr(config, 'right_click_silent_aim', False)  # Use silent aim for ADS
        
        # Check for aim persistence (only for Left Click = button 0)
        aim_active = button_held
        if config.selected_mouse_button == 0:  # Left Click
            aim_hold_time = getattr(config, 'aim_hold_time', 150)
            aim_momentum_enabled = getattr(config, 'aim_momentum_enabled', True)
            
            if button_held:
                _aim_was_active = True
                # DON'T reset release time - instead EXTEND the persistence window
                # This way clicking during persistence won't cause a gap
                if _last_aim_button_release_time > 0:
                    # Currently in persistence mode, extend the window
                    _last_aim_button_release_time = now  # Extend from now
            elif _aim_was_active and aim_momentum_enabled:
                # Button just released or was released recently
                if _last_aim_button_release_time == 0:
                    # Just released - record the time
                    _last_aim_button_release_time = now
                
                # Check if we're still within hold time
                time_since_release = now - _last_aim_button_release_time
                if time_since_release < aim_hold_time:
                    aim_active = True  # Keep aiming!
                else:
                    # Hold time expired, reset
                    _aim_was_active = False
                    _last_aim_button_release_time = 0
        
        # Add right click as secondary activation (ADS/scope = aim assist)
        if right_click_aim_enabled and right_click_held:
            aim_active = True
        
        if all_targets and aim_active:
            # Use smart target selection with locking to prevent oscillation
            best_target = select_best_target(all_targets, crosshair_x, crosshair_y, region_left, region_top)
            
            if best_target is None:
                continue

            target_screen_x = region_left + best_target['center_x']
            target_screen_y = region_top + best_target['center_y']

            dx = target_screen_x - crosshair_x
            dy = target_screen_y - crosshair_y
            
            # Calculate raw distance for humanization
            raw_distance = math.hypot(dx, dy)

            # Apply im-game-sensitivity scaling
            sens = config.in_game_sens
            distance = 1.07437623 * math.pow(sens, -0.9936827126)
            # Apply distance scaling
            dx *= distance
            dy *= distance

            # Apply humanization (anti-detection)
            dx, dy = apply_humanization(dx, dy, raw_distance)
            
            # Determine which aim mode to use
            # If right click silent aim is enabled and right click is held, use silent aim
            current_mode = config.mode
            if right_click_silent_aim and right_click_held and right_click_aim_enabled:
                current_mode = "silent"
           
            if current_mode == "normal":
                # Apply x,y speeds scaling
                dx *= config.normal_x_speed
                dy *= config.normal_y_speed
                
                # Apply recoil compensation (pull down during sustained fire)
                recoil_x, recoil_y = calculate_recoil_compensation()
                dy += recoil_y  # Add to Y to pull down
                dx += recoil_x  # Random horizontal compensation
                
                makcu.move(dx, dy)
            elif current_mode == "bezier":
                # Apply recoil for bezier mode too
                recoil_x, recoil_y = calculate_recoil_compensation()
                dy += recoil_y
                dx += recoil_x
                makcu.move_bezier(dx, dy, config.bezier_segments, config.bezier_ctrl_x, config.bezier_ctrl_y)
            elif current_mode == "silent":
                makcu.move_bezier(dx, dy, config.silent_segments, config.silent_ctrl_x, config.silent_ctrl_y)
            elif current_mode == "smooth":
                # Apply recoil for smooth mode too
                recoil_x, recoil_y = calculate_recoil_compensation()
                dy += recoil_y
                dx += recoil_x
                
                # Use smooth aiming with WindMouse algorithm
                
                path = smooth_aimer.calculate_smooth_path(dx, dy, config)

                # Add all movements to the smooth movement queue
                movements_added = 0
                for move_dx, move_dy, delay in path:
                    if not smooth_move_queue.full():
                        smooth_move_queue.put((move_dx, move_dy, delay))
                        movements_added += 1
                        if movements_added <= 5:  # Only print first few to avoid spam
                            print(f"[DEBUG] Added movement: ({move_dx}, {move_dy}) with delay {delay:.3f}")
                    else:
                        # If queue is full, clear it and add this movement
                        print("[DEBUG] Queue full, clearing and adding movement")
                        try:
                            while not smooth_move_queue.empty():
                                smooth_move_queue.get_nowait()
                        except queue.Empty:
                            pass
                        smooth_move_queue.put((move_dx, move_dy, delay))
                        movements_added += 1
                        break

                print(f"[DEBUG] Added {movements_added} movements to queue")

                # Fallback: if no smooth movements generated, use direct movement
                if len(path) == 0:
                    print("[DEBUG] No smooth path generated, using direct movement")
                    makcu.move(dx, dy)

        elif all_targets and config.always_on_aim:
            # Use smart target selection with locking to prevent oscillation
            best_target = select_best_target(all_targets, crosshair_x, crosshair_y, region_left, region_top)
            
            if best_target is None:
                continue

            target_screen_x = region_left + best_target['center_x']
            target_screen_y = region_top + best_target['center_y']

            dx = target_screen_x - crosshair_x
            dy = target_screen_y - crosshair_y

            # Apply im-game-sensitivity scaling
            sens = config.in_game_sens
            distance = 1.07437623 * math.pow(sens, -0.9936827126)
            # Apply distance scaling
            dx *= distance
            dy *= distance


           
            if config.mode == "normal":
                # Apply x,y speeds scaling
                dx *= config.normal_x_speed
                dy *= config.normal_y_speed
                
                # Apply recoil compensation (pull down during sustained fire)
                recoil_x, recoil_y = calculate_recoil_compensation()
                dx += recoil_x
                dy += recoil_y
                
                makcu.move(dx, dy)
            elif config.mode == "bezier":
                # Apply recoil for bezier mode
                recoil_x, recoil_y = calculate_recoil_compensation()
                dy += recoil_y
                dx += recoil_x
                makcu.move_bezier(dx, dy, config.bezier_segments, config.bezier_ctrl_x, config.bezier_ctrl_y)
            elif config.mode == "silent":
                makcu.move_bezier(dx, dy, config.silent_segments, config.silent_ctrl_x, config.silent_ctrl_y)
            elif config.mode == "smooth":
                # Apply recoil for smooth mode
                recoil_x, recoil_y = calculate_recoil_compensation()
                dy += recoil_y
                dx += recoil_x
                
                # Use smooth aiming with WindMouse algorithm
                path = smooth_aimer.calculate_smooth_path(dx, dy, config)



                # Add all movements to the smooth movement queue
                movements_added = 0
                for move_dx, move_dy, delay in path:
                    if not smooth_move_queue.full():
                        smooth_move_queue.put((move_dx, move_dy, delay))
                        movements_added += 1
                        if movements_added <= 5:  # Only print first few to avoid spam
                            print(f"[DEBUG] Added movement: ({move_dx}, {move_dy}) with delay {delay:.3f}")
                    else:
                        # If queue is full, clear it and add this movement
                        print("[DEBUG] Queue full, clearing and adding movement")
                        try:
                            while not smooth_move_queue.empty():
                                smooth_move_queue.get_nowait()
                        except queue.Empty:
                            pass
                        smooth_move_queue.put((move_dx, move_dy, delay))
                        movements_added += 1
                        break

                print(f"[DEBUG] Added {movements_added} movements to queue")

                # Fallback: if no smooth movements generated, use direct movement
                if len(path) == 0:
                    print("[DEBUG] No smooth path generated, using direct movement")
                    makcu.move(dx, dy)
        else:
            # Reset fatigue when not aiming
            smooth_aimer.reset_fatigue()
            # Reset target lock when not aiming (allows fresh target selection next time)
            reset_target_lock()
            # Reset recoil state when not aiming
            reset_recoil_state()
            # Reset humanization state when not aiming
            reset_humanization_state()
        try:
            if getattr(config, "trigger_enabled", False):
                trigger_active = bool(getattr(config, "trigger_always_on", False))
                if not trigger_active:
                    # respect dedicated trigger hotkey
                    trigger_btn_idx = int(getattr(config, "trigger_button", 0))
                    trigger_active = is_button_pressed(trigger_btn_idx)

                # only evaluate when active
                if trigger_active and all_targets:
                    min_conf    = float(getattr(config, "trigger_min_conf", 0.35))
                    radius_px   = int(getattr(config, "trigger_radius_px", 8))
                    delay_ms = int(getattr(config, "trigger_delay_ms", 30) * random.uniform(0.8, 1.2))
                    cooldown_ms = int(getattr(config, "trigger_cooldown_ms", 120) * random.uniform(0.8, 1.2))

                    # Calculate crosshair position in frame coordinates
                    if config.capturer_mode.lower() == "mss":
                        frame_crosshair_x = config.region_size / 2
                        frame_crosshair_y = config.region_size / 2
                    else:
                        frame_crosshair_x = config.ndi_width / 2
                        frame_crosshair_y = config.ndi_height / 2

                    # Check if crosshair is inside any target's bounding box (with radius tolerance)
                    def is_crosshair_in_bbox(target, cx, cy, radius):
                        """Check if crosshair is inside target bbox with radius tolerance"""
                        if 'bbox' not in target:
                            return False
                        x1, y1, x2, y2 = target['bbox']
                        # Expand bbox by radius for tolerance
                        return (x1 - radius <= cx <= x2 + radius and 
                                y1 - radius <= cy <= y2 + radius)

                    # candidates: crosshair inside bbox and above confidence
                    candidates = [t for t in all_targets
                                if (t['conf'] >= min_conf and 
                                    is_crosshair_in_bbox(t, frame_crosshair_x, frame_crosshair_y, radius_px))]

                    now = _now_ms()
                    global _in_zone_since_ms, _last_trigger_time_ms

                    # Check if left mouse button is currently held (prevents burst when manually shooting)
                    left_mouse_held = is_button_pressed(0)  # 0 = left mouse button

                    if candidates and not left_mouse_held:
                        
                        if _in_zone_since_ms == 0.0:
                            _in_zone_since_ms = now

                        linger_ok = (now - _in_zone_since_ms) >= delay_ms
                        cooldown_ok = (now - _last_trigger_time_ms) >= cooldown_ms

                        if linger_ok and cooldown_ok:
                            try:
                                # Single click via MAKCU
                                makcu.click()
                            except Exception as e:
                                print(f"[WARN] Trigger click failed: {e}")
                            _last_trigger_time_ms = now
                            _in_zone_since_ms = 0.0  
                    else:
                        _in_zone_since_ms = 0.0
                else:
                    _in_zone_since_ms = 0.0
        except Exception as e:
            print(f"[ERROR] Triggerbot block: {e}")

            
        # --- Debug Window Display ---
        if debug_image is not None:
            # Add overlays (same as before)
            button_held = is_button_pressed(config.selected_mouse_button)
            status_text = f"Button {config.selected_mouse_button}: {'HELD' if button_held else 'released'}"
            color = (0, 255, 0) if button_held else (0, 0, 255)
            cv2.putText(debug_image, status_text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

            target_text = f"Targets: {len(all_targets)} | Detected: {len(detected_classes)} classes"
            cv2.putText(debug_image, target_text, (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

            settings_text = f"Looking for: '{config.custom_player_label}', '{config.custom_head_label}'"
            cv2.putText(debug_image, settings_text, (10, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)

            mode_text = f"Mode: {config.mode.upper()}"
            cv2.putText(debug_image, mode_text, (10, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 255), 2)

            if config.mode == "smooth":
                queue_text = f"Smooth Queue: {smooth_move_queue.qsize()}/10"
                cv2.putText(debug_image, queue_text, (10, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

            if detected_classes:
                classes_text = f"Classes: {', '.join(sorted(detected_classes))}"
                cv2.putText(debug_image, classes_text, (10, debug_image.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)

            # Draw crosshair
            if config.capturer_mode.lower() == "mss":
                center = (config.region_size // 2, config.region_size // 2)
            else:
                center = (config.ndi_width // 2, config.ndi_height // 2)

            cv2.drawMarker(debug_image, center, (255, 255, 255), cv2.MARKER_CROSS, 20, 2)

            # Show window in center of screen
            win_name = "AI Debug"
            cv2.imshow(win_name, debug_image)

            # Calculate center position
            if not debug_window_moved:
                screen_w, screen_h = config.screen_width, config.screen_height
                win_w, win_h = debug_image.shape[1], debug_image.shape[0]
                x = (screen_w - win_w) // 2
                y = (screen_h - win_h) // 2
                cv2.moveWindow(win_name, x, y)
                debug_window_moved = True 
            cv2.waitKey(1)


        # --- FPS Calculation ---
        frame_count += 1
        elapsed = time.perf_counter() - start_time
        if elapsed > 1.0:
            fps = frame_count / elapsed
            start_time = time.perf_counter()
            frame_count = 0

def start_aimbot():
    global _aimbot_running, _aimbot_thread, _capture_thread, _smooth_thread, makcu
    global _last_trigger_time_ms, _in_zone_since_ms
    _last_trigger_time_ms = 0.0
    _in_zone_since_ms = 0.0
    if _aimbot_running:
        return
    try:
        if makcu is None:  # <-- Initialize only once
            Mouse.cleanup()
            makcu=Mouse()
    except Exception as e:
        print(f"[ERROR] Failed to cleanup Mouse instance: {e}")

    _aimbot_running = True
    # Start capture thread
    _capture_thread = threading.Thread(target=capture_loop, daemon=True)
    _capture_thread.start()

    # Start smooth movement thread (for smooth mode)
    _smooth_thread = threading.Thread(target=smooth_movement_loop, daemon=True)
    _smooth_thread.start()

    # Start main detection thread
    _aimbot_thread = threading.Thread(target=detection_and_aim_loop, daemon=True)
    _aimbot_thread.start()

    button_names = ["Left", "Right", "Middle", "Side 4", "Side 5"]
    button_name = button_names[config.selected_mouse_button] if config.selected_mouse_button < len(button_names) else f"Button {config.selected_mouse_button}"
    print(f"[INFO] Aimbot started in {config.mode} mode. Hold {button_name} button to aim.")

def stop_aimbot():
    global _aimbot_running, _last_trigger_time_ms, _in_zone_since_ms
    _aimbot_running = False
    _last_trigger_time_ms = 0.0
    _in_zone_since_ms = 0.0
    Mouse.mask_manager_tick(selected_idx=config.selected_mouse_button, aimbot_running=False)
    Mouse.mask_manager_tick(selected_idx=config.trigger_button, aimbot_running=False)
    try:
        if makcu is None:  # <-- Initialize only once
            Mouse.cleanup()
    except Exception as e:
        print(f"[ERROR] Failed to cleanup Mouse instance: {e}")
    # Clear the smooth movement queue
    try:
        while not smooth_move_queue.empty():
            smooth_move_queue.get_nowait()
    except queue.Empty:
        pass

    if config.show_debug_window:
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass  # Ignore errors if window was already closed
    print("[INFO] Aimbot stopped.")

def is_aimbot_running():
    return _aimbot_running

# Rest of the utility functions remain the same
def reload_model(path=None):
    if path is None: path = config.model_path
    return load_model(path)

def get_model_classes(path=None):
    if path is None: path = config.model_path
    _, class_names = load_model(path)
    return [class_names[i] for i in sorted(class_names.keys())]

def get_model_size(path=None):
    if path is None: path = config.model_path
    try:
        return f"{os.path.getsize(path) / (1024*1024):.2f} MB"
    except Exception:
        return "?"

__all__ = [
    'start_aimbot', 'stop_aimbot', 'is_aimbot_running', 'reload_model',
    'get_model_classes', 'get_model_size', 'fps'
]
