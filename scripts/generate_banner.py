import math
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
SCRATCH_FONTS = Path("/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/b4a59d96-c588-40de-8f6e-fbb1c144d19c/scratch")

# Native pixel grid upscaled 2x nearest-neighbor for ultra-crisp 1-bit dither texture
GRID_W, GRID_H = 500, 160
SCALE = 2
OUT_W, OUT_H = GRID_W * SCALE, GRID_H * SCALE
FRAMES = 48
DURATION_MS = 85

def build_bayer8():
    m = [[0]]
    while len(m) < 8:
        n = len(m)
        nxt = [[0] * (n * 2) for _ in range(n * 2)]
        for y in range(n):
            for x in range(n):
                v = m[y][x] * 4
                nxt[y][x] = v
                nxt[y][x + n] = v + 2
                nxt[y + n][x] = v + 3
                nxt[y + n][x + n] = v + 1
        m = nxt
    return [[(m[y][x] + 0.5) / 64.0 for x in range(8)] for y in range(8)]

BAYER8 = build_bayer8()

def bayer(x, y):
    return BAYER8[y & 7][x & 7]

def smoothstep(a, b, v):
    t = max(0.0, min(1.0, (v - a) / (b - a))) if b != a else 0.0
    return t * t * (3.0 - 2.0 * t)

def normalize(vx, vy, vz):
    l = math.sqrt(vx * vx + vy * vy + vz * vz) or 1.0
    return vx / l, vy / l, vz / l

# Deterministic starfield
rng = random.Random(4207)
STARS = []
for _ in range(135):
    sx = rng.randint(6, GRID_W - 6)
    sy = rng.randint(6, GRID_H - 6)
    kind = rng.random()
    phase = rng.uniform(0, math.tau)
    speed = rng.choice([1, 1, 2])
    STARS.append((sx, sy, kind, phase, speed))

# Orbiting faint dust specks around Saturn
DUST = []
for _ in range(38):
    ang = rng.uniform(0, math.tau)
    rad = rng.uniform(62, 118)
    spd = rng.choice([1, -1])
    sz = rng.random()
    DUST.append((ang, rad, spd, sz))

def render_space_frame(frame_idx):
    t = (frame_idx / FRAMES) * math.tau
    img = Image.new("RGB", (GRID_W, GRID_H), (0, 0, 0))
    pix = img.load()

    # Solar system shifted right so typography sits calmly in clean deep void on the left
    sun_x, sun_y, sun_r = 434.0, 42.0, 14.0
    sat_x, sat_y, sat_r = 342.0, 88.0, 26.5
    sat_tilt = math.radians(-16.0)
    sat_cos, sat_sin = math.cos(sat_tilt), math.sin(sat_tilt)
    ring_in, ring_out = 1.32, 2.34
    ring_rx = sat_r * ring_out
    ring_ry = ring_rx * 0.27

    # Distant ringed planet (upper left-center)
    p2_x, p2_y, p2_r = 166.0, 44.0, 10.0

    # Orbiting moon around Saturn (seamless loop across FRAMES)
    moon_ang = t + 0.45
    moon_rx, moon_ry = 76.0, 19.0
    m_lx = math.cos(moon_ang) * moon_rx
    m_ly = math.sin(moon_ang) * moon_ry
    moon_x = sat_x + m_lx * sat_cos - m_ly * sat_sin
    moon_y = sat_y + m_lx * sat_sin + m_ly * sat_cos
    moon_front = math.sin(moon_ang) > 0
    moon_r = 5.4 if moon_front else 4.2

    sat_light = normalize(sun_x - sat_x, sun_y - sat_y, 24.0)
    p2_light = normalize(sun_x - p2_x, sun_y - p2_y, 20.0)
    moon_light = normalize(sun_x - moon_x, sun_y - moon_y, 18.0)

    # 1. Seamless Bayer 8x8 dithered nebula + continuous solar corona (no hard ring seam!)
    for y in range(GRID_H):
        for x in range(GRID_W):
            # Subtle left-edge falloff keeps the left typography side deeper & cleaner
            left_quiet = smoothstep(20.0, 260.0, x)

            # Diagonal Milky Way dust ribbon
            band_dist = ((x - 215) * 0.34 + (y - 76)) / 54.0
            band = math.exp(-band_dist * band_dist) * 0.22
            ripple = 0.5 + 0.5 * math.sin(x * 0.042 - y * 0.068 + 0.6)
            val = band * (0.5 + 0.5 * ripple) * (0.45 + 0.55 * left_quiet)

            # Continuous radial Bayer corona around sun (soft natural exponential falloff)
            sdx, sdy = x - sun_x, y - sun_y
            sdist = math.sqrt(sdx * sdx + sdy * sdy)
            if sdist < 175.0:
                u = max(0.0, 1.0 - sdist / 175.0)
                corona = (u ** 2.65) * 0.88
                # Subtle ray modulation
                ang = math.atan2(sdy, sdx)
                rays = 0.92 + 0.08 * math.cos(ang * 8.0)
                corona *= rays
                if corona > bayer(x, y):
                    c = 255 if corona > 0.24 else 210
                    pix[x, y] = (c, c, c)
                    continue

            # Smooth bottom horizon dither (no x==220 discontinuity!)
            h_fade = ((y / GRID_H) ** 3.4) * (0.04 + 0.14 * left_quiet)
            val = max(val, h_fade)

            if val > bayer(x, y):
                c = 195 if band > 0.11 else 120
                pix[x, y] = (c, c, c)

    # 2. Dashed planetary orbit ellipse around the sun
    orbit_rx, orbit_ry = 114.0, 56.0
    for step in range(420):
        a = (step / 420.0) * math.tau
        ox = int(round(sun_x + math.cos(a) * orbit_rx))
        oy = int(round(sun_y + math.sin(a) * orbit_ry))
        if 0 <= ox < GRID_W and 0 <= oy < GRID_H and (step % 6 < 3):
            if pix[ox, oy] == (0, 0, 0):
                pix[ox, oy] = (74, 74, 74)

    # Dashed moon orbit track around Saturn
    for step in range(260):
        a = (step / 260.0) * math.tau
        lx = math.cos(a) * moon_rx
        ly = math.sin(a) * moon_ry
        ox = int(round(sat_x + lx * sat_cos - ly * sat_sin))
        oy = int(round(sat_y + lx * sat_sin + ly * sat_cos))
        if 0 <= ox < GRID_W and 0 <= oy < GRID_H and (step % 5 < 2):
            if pix[ox, oy] == (0, 0, 0):
                pix[ox, oy] = (92, 92, 92)

    # 3. Twinkling 4-point cross-stars and pinpoint starfield
    for sx, sy, kind, phase, speed in STARS:
        tw = 0.5 + 0.5 * math.sin(t * speed + phase)
        if kind > 0.90:
            pix[sx, sy] = (255, 255, 255)
            arm = 2 if tw > 0.58 else 1
            for d in range(1, arm + 1):
                c = 255 if d == 1 else 185
                for nx, ny in ((sx - d, sy), (sx + d, sy), (sx, sy - d), (sx, sy + d)):
                    if 0 <= nx < GRID_W and 0 <= ny < GRID_H:
                        pix[nx, ny] = (c, c, c)
        elif kind > 0.55:
            c = int(175 + 80 * tw)
            pix[sx, sy] = (c, c, c)
        elif tw > 0.25:
            c = int(95 + 115 * tw)
            pix[sx, sy] = (c, c, c)

    # Subtle drifting dust specks
    for ang, rad, spd, sz in DUST:
        a = ang + spd * t
        dx = int(round(sat_x + math.cos(a) * rad * 1.12))
        dy = int(round(sat_y + math.sin(a) * rad * 0.42))
        if 0 <= dx < GRID_W and 0 <= dy < GRID_H and pix[dx, dy] == (0, 0, 0):
            pix[dx, dy] = (155, 155, 155) if sz > 0.5 else (96, 96, 96)

    # 4. Crisp Sun disc
    for y in range(max(0, int(sun_y - sun_r - 2)), min(GRID_H, int(sun_y + sun_r + 3))):
        for x in range(max(0, int(sun_x - sun_r - 2)), min(GRID_W, int(sun_x + sun_r + 3))):
            d = math.sqrt((x - sun_x) ** 2 + (y - sun_y) ** 2)
            if d <= sun_r:
                pix[x, y] = (255, 255, 255)
            elif d <= sun_r + 1.3 and ((x + y) & 1 == 0):
                pix[x, y] = (255, 255, 255)

    def draw_planet(cx, cy, r, light, stripes=False, rim=0.28):
        lx, ly, lz = light
        for y in range(max(0, int(cy - r - 2)), min(GRID_H, int(cy + r + 3))):
            for x in range(max(0, int(cx - r - 2)), min(GRID_W, int(cx + r + 3))):
                dx = (x - cx) / r
                dy = (y - cy) / r
                r2 = dx * dx + dy * dy
                if r2 > 1.0:
                    continue
                nz = math.sqrt(max(0.0, 1.0 - r2))
                ndotl = dx * lx + dy * ly + nz * lz
                bright = max(0.0, ndotl)
                if stripes:
                    bright *= 0.85 + 0.15 * math.sin(dy * 15.0 + 0.3)
                if r2 > 0.84 and ndotl < 0.10:
                    bright = max(bright, rim * ((r2 - 0.84) / 0.16))
                if bright > 0.88 or bright > bayer(x, y):
                    pix[x, y] = (255, 255, 255)
                else:
                    pix[x, y] = (0, 0, 0)

    def draw_ring_half(front: bool):
        pad_x = int(ring_rx + 4)
        pad_y = int(ring_ry + 36)
        for y in range(max(0, int(sat_y - pad_y)), min(GRID_H, int(sat_y + pad_y))):
            for x in range(max(0, int(sat_x - pad_x)), min(GRID_W, int(sat_x + pad_x))):
                dx = x - sat_x
                dy = y - sat_y
                ux = dx * sat_cos + dy * sat_sin
                uy = -dx * sat_sin + dy * sat_cos
                if (front and uy < 0) or (not front and uy >= 0):
                    continue
                er = math.sqrt((ux / sat_r) ** 2 + (uy / (sat_r * 0.27)) ** 2)
                if ring_in <= er <= ring_out:
                    if 1.86 <= er <= 1.96:
                        continue
                    dens = 0.62 + 0.28 * math.sin((er - ring_in) * 18.0)
                    if er > 1.96:
                        dens *= 0.84
                    if ux < -sat_r * 0.42 and uy < 0:
                        dens *= 0.26
                    if dens > bayer(x, y):
                        pix[x, y] = (255, 255, 255)
                    elif not front:
                        pix[x, y] = (0, 0, 0)

    # Secondary ringed planet
    draw_planet(p2_x, p2_y, p2_r, p2_light, stripes=False, rim=0.35)
    for step in range(80):
        a = (step / 80.0) * math.tau
        ox = int(round(p2_x + math.cos(a) * 16.0))
        oy = int(round(p2_y + math.sin(a) * 4.2))
        if 0 <= ox < GRID_W and 0 <= oy < GRID_H and math.sin(a) > 0 and (step % 2 == 0):
            pix[ox, oy] = (255, 255, 255)

    # Proper Z-order: moon behind -> back ring -> Saturn -> front ring -> moon front
    if not moon_front:
        draw_planet(moon_x, moon_y, moon_r, moon_light, stripes=False, rim=0.48)
    draw_ring_half(front=False)
    draw_planet(sat_x, sat_y, sat_r, sat_light, stripes=True, rim=0.32)
    draw_ring_half(front=True)
    if moon_front:
        draw_planet(moon_x, moon_y, moon_r, moon_light, stripes=False, rim=0.48)

    # Outer frame & crisp corner brackets
    for x in range(GRID_W):
        pix[x, 0] = (58, 58, 58)
        pix[x, GRID_H - 1] = (58, 58, 58)
    for y in range(GRID_H):
        pix[0, y] = (58, 58, 58)
        pix[GRID_W - 1, y] = (58, 58, 58)
    for cx, cy, sx, sy in [(0, 0, 1, 1), (GRID_W - 1, 0, -1, 1), (0, GRID_H - 1, 1, -1), (GRID_W - 1, GRID_H - 1, -1, -1)]:
        for k in range(9):
            pix[cx + k * sx, cy] = (255, 255, 255)
            pix[cx, cy + k * sy] = (255, 255, 255)

    # Small telescope crosshair
    rx, ry = 472, 134
    for d in (-4, -3, 3, 4):
        pix[rx + d, ry] = (200, 200, 200)
        pix[rx, ry + d] = (200, 200, 200)

    return img.resize((OUT_W, OUT_H), Image.Resampling.NEAREST)

MESSAGES = [
    "Full-Stack Software Engineer",
    "Nigeria · Remote worldwide",
    "TypeScript · React · Next.js · Django",
]
SCRAMBLE_CHARS = "!@#$%&*+=/<>01_~:;?"

def scramble_text(frame_idx):
    seg = frame_idx // 16
    local = frame_idx % 16
    target = MESSAGES[seg]
    rng_s = random.Random(1000 + frame_idx * 37)
    if local < 3:
        reveal = int(((local + 1) / 3.5) * len(target))
        return "".join(
            ch if (ch == " " or i < reveal) else rng_s.choice(SCRAMBLE_CHARS)
            for i, ch in enumerate(target)
        )
    elif local == 15:
        return "".join(
            ch if (ch == " " or rng_s.random() > 0.45) else rng_s.choice(SCRAMBLE_CHARS)
            for ch in target
        )
    return target

def main():
    f_title = ImageFont.truetype(str(SCRATCH_FONTS / "space_grotesk_700.ttf"), 58)
    f_sub = ImageFont.truetype(str(SCRATCH_FONTS / "jetbrains_mono_500.ttf"), 17)

    # Measure exact title & longest subtitle so backing plate always fits cleanly
    dummy = ImageDraw.Draw(Image.new("RGB", (OUT_W, OUT_H)))
    tb = dummy.textbbox((44, 192), "MAHMUD TELLA", font=f_title)
    sb = dummy.textbbox((46, 260), max(MESSAGES, key=len) + " █", font=f_sub)
    plate_x0 = 28
    plate_y0 = 180
    plate_x1 = max(tb[2], sb[2]) + 24
    plate_y1 = 294

    frames = []
    for i in range(FRAMES):
        canvas = render_space_frame(i)
        draw = ImageDraw.Draw(canvas)

        # Clean black plate around headline + subtle white corner brackets
        draw.rectangle([plate_x0, plate_y0, plate_x1, plate_y1], fill=(0, 0, 0))
        draw.rectangle([plate_x0, plate_y0, plate_x1, plate_y1], outline=(52, 52, 52), width=1)
        for bx, by, sx, sy in [(plate_x0, plate_y0, 1, 1), (plate_x1, plate_y1, -1, -1)]:
            draw.line([(bx, by), (bx + 16 * sx, by)], fill=(255, 255, 255), width=2)
            draw.line([(bx, by), (bx, by + 16 * sy)], fill=(255, 255, 255), width=2)

        # Main title & animated scramble line
        draw.text((44, 192), "MAHMUD TELLA", font=f_title, fill=(255, 255, 255))
        sub = scramble_text(i)
        cursor = " █" if (i % 6 < 3) else "  "
        draw.text((46, 260), sub + cursor, font=f_sub, fill=(225, 225, 225))

        q = canvas.convert("L").quantize(colors=8, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        frames.append(q)

    out_gif = ASSETS_DIR / "banner.gif"
    frames[0].save(
        out_gif,
        save_all=True,
        append_images=frames[1:],
        duration=DURATION_MS,
        loop=0,
        optimize=True,
    )
    print(f"Wrote {out_gif} ({out_gif.stat().st_size:,} bytes, {len(frames)} frames)")

    # Save key preview frames: readable decoded frame + moon front frame
    preview = Image.new("RGB", (OUT_W, OUT_H * 2 + 12), (25, 25, 25))
    preview.paste(frames[6].convert("RGB"), (0, 0))
    preview.paste(frames[26].convert("RGB"), (0, OUT_H + 12))
    p_path = Path("/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/b4a59d96-c588-40de-8f6e-fbb1c144d19c/scratch/banner_preview2.png")
    preview.save(p_path)
    print(f"Saved preview {p_path}")

if __name__ == "__main__":
    main()
