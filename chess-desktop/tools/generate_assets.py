#!/usr/bin/env python3
"""
Generates board texture PNGs and UI sound WAVs for Chess Desktop.

Run:  python tools/generate_assets.py
Outputs are written to ../assets/boards and ../assets/sounds.

Board textures are 768x768 full-board images (8x8 squares of 96px),
the same concept as the chess.com theme images used by chess.html
(e.g. https://assets-themes.chess.com/image/tru8a/200.png).
"""
import os
import struct
import wave

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "..", "assets")
BOARD_DIR = os.path.join(ASSETS, "boards")
SOUND_DIR = os.path.join(ASSETS, "sounds")

SIZE = 768
SQUARE = SIZE // 8


# ----------------------------------------------------------------------------
# Noise helpers
# ----------------------------------------------------------------------------
def value_noise(rng, size, cells_x, cells_y=None):
    """Smooth value noise: random low-res grid bicubically upsampled."""
    if cells_y is None:
        cells_y = cells_x
    grid = (rng.random((cells_y + 1, cells_x + 1)) * 255).astype(np.uint8)
    img = Image.fromarray(grid, mode="L").resize((size, size), Image.BICUBIC)
    return np.asarray(img, dtype=np.float32) / 255.0


def fractal_noise(rng, size, octaves=5, base_cells=4, persistence=0.55,
                  aniso=1):
    """fractal noise; aniso>1 stretches features vertically (wood streaks)."""
    total = np.zeros((size, size), dtype=np.float32)
    amp = 1.0
    norm = 0.0
    cells = base_cells
    for _ in range(octaves):
        total += amp * value_noise(rng, size, cells, cells * aniso)
        norm += amp
        amp *= persistence
        cells *= 2
    return total / norm


def wood_texture(rng, size):
    """Continuous wood-grain texture in [0,1] (1 = light)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    warp = fractal_noise(rng, size, octaves=5, base_cells=4, aniso=3) - 0.5
    rings = np.sin((yy * 0.16 + warp * 34.0 + np.sin(xx * 0.02 + warp * 10.0) * 6.0))
    grain = 0.5 + 0.30 * rings
    grain += 0.18 * (fractal_noise(rng, size, octaves=5, base_cells=12, aniso=4) - 0.5)
    grain += 0.07 * (rng.random((size, size)).astype(np.float32) - 0.5)
    return np.clip(grain, 0.0, 1.0)


def marble_texture(rng, size):
    """Marble texture in [0,1]."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    turb = fractal_noise(rng, size, octaves=7, base_cells=4, persistence=0.6)
    veins = np.sin((xx + yy) * 0.035 + turb * 30.0)
    tex = 0.5 + 0.36 * veins
    tex += 0.16 * (fractal_noise(rng, size, octaves=6, base_cells=10) - 0.5)
    return np.clip(tex, 0.0, 1.0)


def stone_texture(rng, size):
    """Speckled stone/concrete texture in [0,1]."""
    tex = 0.5 + 0.34 * (fractal_noise(rng, size, octaves=7, base_cells=6, persistence=0.62) - 0.5)
    speck = (rng.random((size, size)).astype(np.float32) - 0.5)
    tex += 0.13 * speck
    return np.clip(tex, 0.0, 1.0)


def flat_texture(rng, size):
    """Almost-flat texture: very subtle fine noise only."""
    tex = 0.5 + 0.16 * (fractal_noise(rng, size, octaves=4, base_cells=24, persistence=0.5) - 0.5)
    return np.clip(tex, 0.0, 1.0)


# ----------------------------------------------------------------------------
# Board rendering
# ----------------------------------------------------------------------------
def hex_rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def render_board(name, light_hex, dark_hex, texture_fn, seed,
                 light_boost=0.14, dark_boost=-0.14, vignette=0.05):
    rng = np.random.default_rng(seed)
    tex = texture_fn(rng, SIZE)          # 0..1
    tex_col = np.clip(tex, 0, 1)[:, :, None]

    light = hex_rgb(light_hex)[None, None, :]
    dark = hex_rgb(dark_hex)[None, None, :]

    img = np.empty((SIZE, SIZE, 3), dtype=np.float32)

    # square mask (checkerboard) — top-left is a8, a light square
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    is_light = ((yy // SQUARE) + (xx // SQUARE)) % 2 == 0

    # texture modulation around each square's base colour
    light_col = light * (1.0 + light_boost * (tex_col - 0.5) * 2.0)
    dark_col = dark * (1.0 + dark_boost * (tex_col - 0.5) * 2.0)

    img[is_light] = light_col[is_light]
    img[~is_light] = dark_col[~is_light]

    # gentle vignette
    cx = cy = (SIZE - 1) / 2.0
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (SIZE * 0.75)
    img *= (1.0 - vignette * np.clip(dist, 0, 1) ** 2)[:, :, None]

    img = np.clip(img, 0, 255).astype(np.uint8)
    out = Image.fromarray(img, mode="RGB")
    path = os.path.join(BOARD_DIR, f"{name}.png")
    out.save(path, optimize=True)
    print(f"  board  {name:12s} -> {path}")


# ----------------------------------------------------------------------------
# Sound synthesis
# ----------------------------------------------------------------------------
SR = 44100


def _lowpass(x, cutoff):
    """One-pole low-pass filter."""
    dt = 1.0 / SR
    rc = 1.0 / (2 * np.pi * cutoff)
    a = dt / (rc + dt)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += a * (x[i] - acc)
        y[i] = acc
    return y


def _envelope(n, attack=0.002, decay=0.08, power=2.2):
    t = np.arange(n) / SR
    env = np.exp(-t / decay) ** 1.0
    atk = np.clip(t / max(attack, 1e-4), 0, 1)
    return (env * atk) ** 1.0 * (1.0 if power == 1 else 1.0)


def wood_click(dur=0.10, pitch=1400.0, noise_amt=0.9, tone_amt=0.35,
               decay=0.035, volume=0.8, seed=1):
    rng = np.random.default_rng(seed)
    n = int(SR * dur)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    click = _lowpass(noise, pitch) * noise_amt
    tone = np.sin(2 * np.pi * (pitch * 0.45) * t) * np.exp(-t / (decay * 0.7)) * tone_amt
    body = np.sin(2 * np.pi * (pitch * 0.22) * t) * np.exp(-t / (decay * 1.6)) * tone_amt * 0.8
    sig = (click * np.exp(-t / decay) + tone + body)
    sig /= max(np.max(np.abs(sig)), 1e-6)
    return (sig * volume * 32767).astype(np.int16)


def tone_beep(freq, dur=0.16, volume=0.5, decay=0.10, slide=0.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = freq + slide * (t / max(dur, 1e-6))
    phase = 2 * np.pi * np.cumsum(f) / SR
    sig = np.sin(phase) * np.exp(-t / decay)
    sig += 0.30 * np.sin(2 * phase) * np.exp(-t / (decay * 0.6))
    sig /= max(np.max(np.abs(sig)), 1e-6)
    return (sig * volume * 32767).astype(np.int16)


def concat(*parts):
    return np.concatenate(parts)


def silence(dur=0.05):
    return np.zeros(int(SR * dur), dtype=np.int16)


def save_wav(name, samples):
    path = os.path.join(SOUND_DIR, f"{name}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(samples.tobytes())
    print(f"  sound  {name:12s} -> {path}")


def generate_sounds():
    save_wav("move", wood_click(pitch=1250, decay=0.032, volume=0.75, seed=3))
    save_wav("capture", concat(
        wood_click(pitch=2000, decay=0.026, volume=0.95, noise_amt=1.1, tone_amt=0.5, seed=7),
        silence(0.012),
        wood_click(pitch=900, decay=0.055, volume=0.7, seed=8)))
    save_wav("check", concat(
        wood_click(pitch=1500, decay=0.03, volume=0.7, seed=11),
        silence(0.02),
        tone_beep(880, 0.11, volume=0.42, decay=0.07)))
    save_wav("castle", concat(
        wood_click(pitch=1050, decay=0.035, volume=0.7, seed=13),
        silence(0.03),
        wood_click(pitch=1150, decay=0.035, volume=0.7, seed=14)))
    save_wav("promote", concat(
        tone_beep(660, 0.10, volume=0.4, decay=0.09),
        silence(0.01),
        tone_beep(990, 0.16, volume=0.45, decay=0.13)))
    save_wav("game_start", concat(
        tone_beep(523, 0.12, volume=0.35, decay=0.11),
        silence(0.02),
        tone_beep(784, 0.18, volume=0.38, decay=0.15)))
    save_wav("game_end", concat(
        tone_beep(660, 0.14, volume=0.38, decay=0.12),
        silence(0.02),
        tone_beep(494, 0.14, volume=0.38, decay=0.12),
        silence(0.02),
        tone_beep(392, 0.30, volume=0.42, decay=0.28)))
    save_wav("illegal", tone_beep(180, 0.12, volume=0.35, decay=0.06))
    save_wav("tick", wood_click(pitch=2600, decay=0.012, volume=0.35, noise_amt=0.6, seed=21))


# ----------------------------------------------------------------------------
# Theme table (kept in sync with app/themes.py)
# ----------------------------------------------------------------------------
BOARDS = {
    #  name          light      dark       texture        seed
    "wood":      ("#E8CFA0", "#A97B4F", wood_texture, 11),
    "walnut":    ("#E3C292", "#8C5F3C", wood_texture, 23),
    "stone":     ("#C9CDD2", "#767E86", stone_texture, 31),
    "green":     ("#EAECD0", "#779556", flat_texture, 41),
    "blue":      ("#DEE3E6", "#8CA2AD", flat_texture, 47),
    "marble":    ("#DCE4D2", "#4E6B52", marble_texture, 53),
    "ice":       ("#E9F1F7", "#9FBBD1", stone_texture, 61),
    "midnight":  ("#7D8FA3", "#3E4C5E", stone_texture, 71),
    "rose":      ("#F0D9D2", "#A96A6E", flat_texture, 83),
}


def main():
    os.makedirs(BOARD_DIR, exist_ok=True)
    os.makedirs(SOUND_DIR, exist_ok=True)
    print("Generating boards:")
    for name, (l, d, fn, seed) in BOARDS.items():
        render_board(name, l, d, fn, seed)
    print("Generating sounds:")
    generate_sounds()
    print("Done.")


if __name__ == "__main__":
    main()
