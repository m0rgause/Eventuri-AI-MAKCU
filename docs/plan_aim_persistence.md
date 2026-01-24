# Plan: Improved Aim Persistence System

## Masalah Saat Ini

```
Timeline saat ini:
[HOLD]---[RELEASE]---[PERSISTENCE 150ms]---[STOP]
                          ↑
                    Jika CLICK di sini = RESET ke 0, aim berhenti sebentar lalu mulai lagi

User Experience:
- Tap-fire cepat (Sheriff, Guardian) = aim sering "putus-putus"
- Strafe-shooting = aim tidak konsisten
- Spray transfer = kehilangan lock saat re-click
```

## Analisis Perilaku User

| Situasi | Perilaku | Yang Diharapkan |
|---------|----------|-----------------|
| Spray (hold) | Hold terus | Aim + Recoil terus |
| Tap-fire | Click-release-click-release... | Aim tetap lock antar click |
| Strafe tap | Click sambil strafe | Aim smooth ikut target |
| Spray transfer | Hold → release → hold (target baru) | Smooth transition |

---

## Ide Solusi

### Ide 1: Extend Instead of Reset ⭐ (Recommended)

**Konsep**: Setiap click baru MEMPERPANJANG timer, bukan reset ke 0.

```
[CLICK]---[RELEASE]---[PERSISTENCE]---[CLICK]---[EXTEND PERSISTENCE]---[STOP]
                                         ↑
                                   Timer diperpanjang, bukan reset
```

**Implementasi**:
```python
# Saat button pressed
if _aim_persist_until > 0:
    # Sedang dalam persistence mode, extend waktu
    _aim_persist_until = max(_aim_persist_until, now + aim_hold_time)
else:
    # Fresh click, start normal
    pass
```

**Pros**: Simple, natural feel
**Cons**: Bisa infinite jika terus click

---

### Ide 2: Grace Period After Release

**Konsep**: Ada window singkat setelah release dimana click baru langsung continue aim tanpa jeda.

```
[HOLD]---[RELEASE]---[GRACE 50ms]---[PERSISTENCE rest]
                          ↑
                    Click di sini = instant continue, no gap
```

**Implementasi**:
```python
_last_release_time = 0
_grace_period = 50  # ms

# Saat button pressed
if (now - _last_release_time) < _grace_period:
    # Dalam grace period, continue seamlessly
    _aim_persist_until = now + aim_hold_time  # Extend
```

**Pros**: Smooth transition antar click
**Cons**: Butuh tracking release time

---

### Ide 3: Click Rate Detection (Smart Persistence)

**Konsep**: Detect pola tembakan. Rapid clicks = auto-extend persistence.

```
Click history: [t1, t2, t3, t4]
If average interval < 200ms → User sedang tap-fire → Extend persistence
If interval > 500ms → New engagement → Normal behavior
```

**Implementasi**:
```python
_click_history = []  # List of timestamps
_rapid_fire_threshold = 200  # ms

def is_rapid_fire():
    if len(_click_history) < 2:
        return False
    intervals = [_click_history[i] - _click_history[i-1] for i in range(1, len(_click_history))]
    avg_interval = sum(intervals) / len(intervals)
    return avg_interval < _rapid_fire_threshold
```

**Pros**: Intelligent, adapts to playstyle
**Cons**: Lebih kompleks, butuh history tracking

---

### Ide 4: Minimum Lock Window

**Konsep**: Setelah lock target, ada minimum window dimana aim TIDAK BISA berhenti.

```
[CLICK]---[MINIMUM LOCK 100ms]---[NORMAL PERSISTENCE]---[STOP]
              ↑
         Tidak bisa berhenti di sini, apapun yang terjadi
```

**Implementasi**:
```python
_aim_lock_start = 0
_minimum_lock_time = 100  # ms

# Di aim loop
if (now - _aim_lock_start) < _minimum_lock_time:
    # Force continue aiming
    continue_aim = True
```

**Pros**: Guarantees smooth start
**Cons**: Mungkin feel "sticky"

---

### Ide 5: Momentum-Based Persistence

**Konsep**: Aim tidak langsung berhenti, tapi "slow down" gradual. Lebih banyak aktivitas = lebih lama momentum.

```
Momentum = 0
Setiap click: Momentum += 50
Setiap frame tanpa click: Momentum -= 1
Aim aktif selama Momentum > 0
```

**Implementasi**:
```python
_aim_momentum = 0
_momentum_per_click = 50
_momentum_decay = 1  # per frame

def update_momentum():
    global _aim_momentum
    if button_pressed:
        _aim_momentum = min(200, _aim_momentum + _momentum_per_click)
    else:
        _aim_momentum = max(0, _aim_momentum - _momentum_decay)
    
    return _aim_momentum > 0  # Should aim?
```

**Pros**: Very natural, builds up with activity
**Cons**: More complex state management

---

### Ide 6: Hybrid Approach ⭐⭐ (Best)

**Kombinasi Ide 1 + Ide 2 + Ide 4**

```python
# Constants
GRACE_PERIOD = 50       # ms - instant continue window
MIN_LOCK_TIME = 80      # ms - minimum aim time
BASE_PERSISTENCE = 150  # ms - base hold time after release
MAX_PERSISTENCE = 300   # ms - cap for extended persistence

# State
_aim_start_time = 0
_last_release_time = 0
_aim_persist_until = 0

def should_aim(button_pressed, now):
    global _aim_start_time, _last_release_time, _aim_persist_until
    
    if button_pressed:
        if _aim_start_time == 0:
            # Fresh start
            _aim_start_time = now
        
        # Check if within grace period of last release
        if (now - _last_release_time) < GRACE_PERIOD:
            # Extend persistence (user is tap-firing)
            _aim_persist_until = min(now + BASE_PERSISTENCE, now + MAX_PERSISTENCE)
        
        return True
    
    else:  # Button released
        if _aim_start_time > 0:
            _last_release_time = now
            
            # Set persistence if not already set
            if _aim_persist_until == 0:
                _aim_persist_until = now + BASE_PERSISTENCE
            
            # Check minimum lock time
            time_held = now - _aim_start_time
            if time_held < MIN_LOCK_TIME:
                # Extend to meet minimum
                _aim_persist_until = max(_aim_persist_until, _aim_start_time + MIN_LOCK_TIME)
        
        # Check if still in persistence window
        if now < _aim_persist_until:
            return True
        else:
            # Fully stopped, reset state
            _aim_start_time = 0
            _aim_persist_until = 0
            return False
```

---

## Rekomendasi

### Quick Win (Implementasi Cepat):
**Ide 1: Extend Instead of Reset**
- Paling simple
- Langsung solve masalah utama
- Low risk

### Best Solution (Jika ada waktu):
**Ide 6: Hybrid Approach**
- Grace period untuk smooth transition
- Minimum lock untuk consistency
- Extension untuk tap-fire
- Cap untuk prevent infinite aim

---

## Config Options (Opsional)

```python
# Bisa ditambahkan ke config untuk fine-tuning
self.aim_grace_period = 50        # ms - window untuk instant continue
self.aim_min_lock_time = 80       # ms - minimum aim time
self.aim_persistence_base = 150   # ms - base persistence
self.aim_persistence_max = 300    # ms - max persistence (cap)
self.aim_extend_on_reclick = True # Enable/disable extension behavior
```

---

## Next Steps

1. [ ] Pilih solusi (Quick Win atau Best Solution)
2. [ ] Implement di main.py
3. [ ] Tambah config options di config.py (opsional)
4. [ ] Tambah GUI controls (opsional)
5. [ ] Test dengan berbagai senjata (Sheriff, Guardian, Vandal spray)

---

## Notes

- Semua timing dalam milliseconds
- Perlu test di game untuk fine-tune values
- Consider different values untuk different weapon types
