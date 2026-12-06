"""Cartoon animation for Shorts: a code-drawn mascot that talks, emoji props, karaoke captions.

Pillow (installed with reportlab) draws every frame at 30 fps; ffmpeg joins the frames and the
narration. No image files, no new Python dependency, no outside artwork: the mascot, scenery
and effects are drawn here, props come from the Noto Color Emoji font and text uses Inter
(both open licences; DejaVu is the fallback).

render(plan, out) where plan = {
  "rate": sample rate of every segment's PCM,
  "theme": {"top": (r, g, b), "bottom": (r, g, b), "accent": (r, g, b)},
  "footer": small text at the bottom (or ""),
  "segments": [{"kind": "hook" | "fact" | "word" | "outro", "label": str, "caption": str,
                "pcm": bytes (16-bit mono), "emoji": str (one from ALLOWED_EMOJI),
                "card": (english, chinese, pinyin, example_zh, example_en) for "word"}]}
"""
import array
import math
import os
import random
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
LEAD, TAIL = 0.25, 0.4                 # silence before and after each segment (seconds)


def _first(*paths):
    return next((p for p in paths if os.path.exists(p)), paths[-1])


DEJAVU = "/usr/share/fonts/truetype/dejavu/"
INTER = "/usr/share/fonts/opentype/inter/"
FONT_CAPTION = _first(INTER + "InterDisplay-Black.otf", DEJAVU + "DejaVuSans-Bold.ttf")
FONT_BOLD = _first(INTER + "InterDisplay-ExtraBold.otf", DEJAVU + "DejaVuSans-Bold.ttf")
FONT = _first(INTER + "Inter-SemiBold.otf", DEJAVU + "DejaVuSans.ttf")
FONT_PINYIN = DEJAVU + "DejaVuSans-Bold.ttf"   # sure to have every tone mark
FONT_ZH = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
FONT_EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
INK = (45, 30, 38)
LINE = (74, 44, 36)                    # warm outline for the cartoon
HIGHLIGHT = (255, 214, 10)
MASCOT = (255, 182, 72)               # the channel's mascot keeps one colour: brand identity
MASCOT_LIGHT = (255, 222, 150)
MASCOT_DARK = (232, 132, 44)

# Props the script may use: harmless everyday things only (no alcohol, weapons, drugs, flags,
# body parts, people or suggestive fruit). shorts.py rejects anything else.
ALLOWED_EMOJI = (
    "🍞🥐🥖🧀🥚🍳🥞🧇🥓🍔🍟🍕🌭🥪🌮🌯🥗🍝🍜🍲🍛🍣🍱🥟🍤🍙🍚🍘🍥🥮🍢🍡🍧🍨🍦🥧🧁🍰🎂🍮🍭🍬🍫🍿🍩🍪🌰🥜"
    "🍯🥛☕🍵🧃🥤🧋🧂🧈🥄🍴🥢🍽🥣🥡🫖🍎🍏🍐🍊🍋🍌🍉🍇🍓🫐🍈🍒🍍🥭🥥🥝🍅🥑🥦🥬🥒🌽🥕🧄🧅🥔🍠🫑"
    "🌶🍄🥜🫘🧊⏰⌚📱💻⌨🖨🖱💡🔦🕯🧯🛋🪑🚪🛏🧸🪞🪟🧹🧺🧻🪣🧼🪥🧽🧴🛁🚿🚽🪒🧷🧵🧶🪡👕👖🧦🧤🧣👗"
    "👟👞🥾👢🧢🎩👒🕶👓🎒👜👛💼🌂☂🧳⛱🎈🎉🎊🎁🎀🪁🪀🧩🎲♟🎯🎳🎮🕹🎨🖌🖍✏✒🖊📝📏📐✂📎🖇📌📍📚📖"
    "📕📒📓📔📰🗞📦📫📮✉📧🔑🗝🔒🔓🔨🪛🔧🪚🧰🧲🪜⚖🔭🔬🧪🧫🧬📡🔋🔌🧭⏳⌛🌡☀🌤⛅🌧⛈🌩🌨❄☃⛄🌬"
    "🌈☔🌊💧🔥⭐🌟✨🌙🌍🌎🌏🪐🌋⛰🏔🏕🏖🏝🏜🌲🌳🌴🌵🌱🌿☘🍀🍁🍂🍃🌷🌹🌺🌸🌼🌻🐶🐱🐭🐹🐰🦊🐻"
    "🐼🐨🐯🦁🐮🐷🐸🐵🐔🐧🐦🐤🦆🦉🐝🐛🦋🐌🐞🐢🐙🦑🦀🐠🐟🐡🐬🐳🐋🦒🐘🦔🦥🦦🐿🚲🛴🚗🚕🚌🚂🚀✈🛶⛵🚢"
    "🏠🏡🏰🗼🎡🎢🎠⛲🗽🏛🔔🎵🎶🎹🥁🎸🎺🎻🪕📷📸🎥📺📻🧮🪴🧱🪨🪵🛎🧿🪄💎👋👉✅❓❗💬🤔😮😄😂🤓")




def ease_out(p):
    p = min(max(p, 0.0), 1.0)
    return 1 - (1 - p) ** 3


def ease_back(p):
    p = min(max(p, 0.0), 1.0)
    c = 1.7
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2


def ease_io(p):
    p = min(max(p, 0.0), 1.0)
    return 3 * p * p - 2 * p * p * p


@lru_cache(maxsize=None)
def font(path, size):
    return ImageFont.truetype(path, size, index=0) if path.endswith(".ttc") else ImageFont.truetype(path, size)


def is_cjk(text):
    return any("㐀" <= ch <= "鿿" for ch in text)


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def shade(rgb, k):
    return tuple(max(0, min(255, round(c * k))) for c in rgb)


# ---------- emoji ----------
@lru_cache(maxsize=None)
def _emoji_raw(ch):
    f = ImageFont.truetype(FONT_EMOJI, 109)
    im = Image.new("RGBA", (220, 180), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((20, 10), ch, font=f, embedded_color=True)
    box = im.getbbox()
    return im.crop(box) if box else None


def emoji_ok(ch):
    """True when ch is one allowed emoji that the font really draws (not a blank box)."""
    if not ch or ch not in ALLOWED_EMOJI or len(ch) > 2:
        return False
    try:
        im = _emoji_raw(ch)
    except Exception:
        return False
    return im is not None and im.size[0] > 40 and len(set(im.convert("RGB").getdata())) > 20


@lru_cache(maxsize=None)
def emoji_sprite(ch, size):
    raw = _emoji_raw(ch)
    k = size / max(raw.size)
    big = raw.resize((round(raw.width * k), round(raw.height * k)), Image.LANCZOS)
    return big.filter(ImageFilter.UnsharpMask(radius=3, percent=70, threshold=2))


# ---------- drawing helpers ----------
def paste(frame, sprite, cx, cy, scale=1.0, alpha=1.0, angle=0.0, scale_y=None):
    if sprite is None or alpha <= 0.01 or scale <= 0.01:
        return
    sy = scale if scale_y is None else scale_y
    sp = sprite
    if abs(scale - 1) > 0.01 or abs(sy - 1) > 0.01:
        sp = sp.resize((max(1, round(sp.width * scale)), max(1, round(sp.height * sy))), Image.BILINEAR)
    if abs(angle) > 0.3:
        sp = sp.rotate(angle, resample=Image.BICUBIC, expand=True)
    if alpha < 0.99:
        sp = sp.copy()
        sp.putalpha(sp.getchannel("A").point(lambda v: int(v * alpha)))
    frame.paste(sp, (round(cx - sp.width / 2), round(cy - sp.height / 2)), sp)


def soft_ellipse(w, h, color, alpha, blur):
    im = Image.new("RGBA", (w + 4 * blur, h + 4 * blur), color + (0,))
    ImageDraw.Draw(im).ellipse((2 * blur, 2 * blur, 2 * blur + w, 2 * blur + h), fill=color + (alpha,))
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im


def vgradient(w, h, top, bottom):
    col = Image.new("RGB", (1, h))
    for y in range(h):
        col.putpixel((0, y), mix(top, bottom, y / max(1, h - 1)))
    return col.resize((w, h))


@lru_cache(maxsize=8)
def background(top, bottom, accent):
    """Sky, glow, layered hills, grass and a vignette: drawn once per video."""
    im = vgradient(W, H, shade(top, 0.92), mix(top, bottom, 0.9))
    glow = soft_ellipse(1100, 1000, (255, 255, 255), 95, 90)
    im.paste(glow, (W // 2 - glow.width // 2, 640 - glow.height // 2), glow)
    for (x0, y0, x1, y1), k, light in (((-420, 1330, 760, 2200), 0.9, 1.08),
                                       ((380, 1400, 1520, 2250), 0.82, 1.04),
                                       ((-200, 1560, 1300, 2500), 0.74, 1.0)):
        hill = vgradient(x1 - x0, y1 - y0, shade(bottom, k * light), shade(bottom, k * 0.8))
        mask = Image.new("L", hill.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, hill.width - 1, hill.height - 1), fill=255)
        rim = Image.new("L", hill.size, 0)
        ImageDraw.Draw(rim).ellipse((0, 0, hill.width - 1, hill.height - 1), outline=255, width=10)
        im.paste(hill, (x0, y0), mask)
        im.paste(Image.new("RGB", hill.size, shade(bottom, k * 1.25)), (x0, y0), rim)
    d = ImageDraw.Draw(im)
    rng = random.Random(3)
    for _ in range(34):                         # grass tufts on the front hill
        x, y = rng.uniform(0, W), rng.uniform(1650, 1900)
        c = shade(bottom, rng.uniform(0.66, 0.8))
        for dx in (-9, 0, 9):
            d.line((x, y, x + dx * 1.6, y - rng.uniform(16, 30)), fill=c, width=5)
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse((-260, -200, W + 260, H + 200), fill=255)
    vig = ImageChops.invert(vig.filter(ImageFilter.GaussianBlur(160))).point(lambda v: int(v * 0.55))
    im.paste(Image.new("RGB", (W, H), shade(top, 0.35)), (0, 0), vig)
    return im


@lru_cache(maxsize=2)
def _rays_fade(w, h):
    fade = Image.new("L", (w, h), 0)
    ImageDraw.Draw(fade).ellipse((w * 0.5 - 330, h * 0.33 - 330, w * 0.5 + 330, h * 0.33 + 330), fill=255)
    return fade.filter(ImageFilter.GaussianBlur(70))


def rays(frame, t, cy):
    """Slowly turning sun rays behind the prop: drawn at quarter size, then scaled up soft."""
    q = 4
    w, h = W // q, H // q
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    cx, cyq, r = w / 2, cy / q, 700 / q
    for k in range(12):
        a0 = math.radians(k * 30 + t * 9)
        a1 = a0 + math.radians(13)
        d.polygon([(cx, cyq), (cx + r * math.cos(a0), cyq + r * math.sin(a0)),
                   (cx + r * math.cos(a1), cyq + r * math.sin(a1))], fill=30)
    m = ImageChops.multiply(m, _rays_fade(w, h)).resize((W, H), Image.BILINEAR)
    frame.paste((255, 255, 255), (0, 0, W, H), m)


def star_points(cx, cy, r, inner=0.45, n=5, rot=0.0):
    pts = []
    for k in range(n * 2):
        rr = r if k % 2 == 0 else r * inner
        a = rot + math.pi * k / n - math.pi / 2
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def confetti_colors(theme):
    return [theme["accent"], (255, 255, 255), (255, 120, 150), (120, 220, 255), (170, 240, 140)]


def floaters(frame, t, theme):
    """Slow drifting shapes: stars, dots and rings."""
    d = ImageDraw.Draw(frame)
    rng = random.Random(11)
    cols = confetti_colors(theme)
    for i in range(22):
        x0, speed, ph, size = rng.uniform(0, W), rng.uniform(18, 42), rng.uniform(0, 99), rng.uniform(7, 16)
        y = 1560 - ((t * speed + ph * 23) % 1500)
        x = x0 + 24 * math.sin(t * 0.7 + ph)
        c = mix(cols[i % len(cols)], (255, 255, 255), 0.35)
        kind = i % 3
        if kind == 0:
            d.polygon(star_points(x, y, size, rot=t * 0.8 + ph), fill=c)
        elif kind == 1:
            d.ellipse((x - size * 0.6, y - size * 0.6, x + size * 0.6, y + size * 0.6), fill=c)
        else:
            d.ellipse((x - size, y - size, x + size, y + size), outline=c, width=4)


def burst(frame, t0, t, cx, cy, theme, n=34):
    """Confetti burst from (cx, cy) starting at t0, falling with gravity for 1.4 s."""
    dt = t - t0
    if not 0 <= dt <= 1.4:
        return
    d = ImageDraw.Draw(frame)
    rng = random.Random(int(t0 * 1000))
    cols = confetti_colors(theme)
    for i in range(n):
        ang = rng.uniform(-math.pi, 0) if i % 2 else rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
        v = rng.uniform(700, 1300)
        x = cx + math.cos(ang) * v * dt
        y = cy + math.sin(ang) * v * dt + 1300 * dt * dt
        s = rng.uniform(9, 16) * (1 - dt / 1.6)
        rot = rng.uniform(0, 6) + dt * rng.uniform(4, 10)
        c = cols[i % len(cols)]
        if i % 3 == 0:
            d.polygon(star_points(x, y, s * 1.3, rot=rot), fill=c)
        else:
            w, h = s * 1.6, s * 0.7 * abs(math.cos(rot))
            d.polygon([(x - w * math.cos(rot) - h * math.sin(rot), y - w * math.sin(rot) + h * math.cos(rot)),
                       (x + w * math.cos(rot) - h * math.sin(rot), y + w * math.sin(rot) + h * math.cos(rot)),
                       (x + w * math.cos(rot) + h * math.sin(rot), y + w * math.sin(rot) - h * math.cos(rot)),
                       (x - w * math.cos(rot) + h * math.sin(rot), y - w * math.sin(rot) - h * math.cos(rot))],
                      fill=c)


def sparkles(frame, lt, t, cx, cy, r, color):
    """Four-point twinkles around a prop: a quick pop on entrance, then a gentle shimmer."""
    d = ImageDraw.Draw(frame)
    for k in range(6):
        a = k * math.pi / 3 + 0.4
        pop = ease_back((lt - 0.15 - k * 0.04) / 0.35)
        tw = 0.6 + 0.4 * math.sin(t * 3 + k * 1.7)
        s = (20 + 10 * (k % 2)) * pop * tw
        if s < 2:
            continue
        x, y = cx + math.cos(a) * r * (0.9 + 0.15 * pop), cy + math.sin(a) * r * (0.9 + 0.15 * pop)
        d.polygon(star_points(x, y, s, inner=0.28, n=4), fill=color)


@lru_cache(maxsize=8)
def badge(color):
    """White disc with a coloured ring and a soft shadow, behind the prop."""
    s = 560
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sh = soft_ellipse(440, 440, (0, 0, 0), 70, 24)
    im.paste(sh, ((s - sh.width) // 2, (s - sh.height) // 2 + 24), sh)
    d = ImageDraw.Draw(im)
    c0 = s // 2
    d.ellipse((c0 - 220, c0 - 220, c0 + 220, c0 + 220), fill=color)
    d.ellipse((c0 - 196, c0 - 196, c0 + 196, c0 + 196), fill=(255, 255, 255))
    d.ellipse((c0 - 196, c0 - 196, c0 + 196, c0 + 196), outline=mix(color, (255, 255, 255), 0.6), width=8)
    return im


def wipe(frame, t, boundaries, theme):
    """A quick diagonal swoosh of coloured bands across each scene change."""
    for b in boundaries:
        dt = t - b
        if not -0.2 <= dt <= 0.2:
            continue
        p = ease_io((dt + 0.2) / 0.4)
        d = ImageDraw.Draw(frame)
        cols = [theme["accent"], (255, 255, 255), mix(theme["top"], (255, 255, 255), 0.25)]
        for k, c in enumerate(cols):
            x = -900 + (W + 1800) * p - k * 170
            d.polygon([(x, 0), (x + 260, 0), (x + 260 - 700, H), (x - 700, H)], fill=c)


# ---------- the mascot ----------
def body_shading(w, h):
    q = 6
    return _shading(max(q, round(w / q) * q), max(q, round(h / q) * q)).resize((w, h))


@lru_cache(maxsize=128)
def _shading(w, h):
    """Radial light from the top left, as a sprite the size of the body."""
    s = 64
    im = Image.new("RGB", (s, s))
    for y in range(s):
        for x in range(s):
            dist = math.hypot((x - s * 0.32) / s, (y - s * 0.28) / s)
            k = min(1.0, dist * 1.35)
            c = mix(MASCOT_LIGHT, MASCOT, k / 0.6) if k < 0.6 else mix(MASCOT, (246, 150, 64), (k - 0.6) / 0.4)
            im.putpixel((x, y), c)
    return im.resize((w, h), Image.BICUBIC)


@lru_cache(maxsize=2)
def blush_sprite(S):
    return soft_ellipse(70 * S, 38 * S, (255, 110, 120), 150, 8 * S)


@lru_cache(maxsize=2)
def ground_shadow(S):
    return soft_ellipse(300 * S, 40 * S, (30, 20, 30), 90, 10 * S)


def mascot(level, t, look=(0.25, -0.6), arm=0.0, wave=False, jump=0.0, surprise=0.0):
    """The channel's mascot, drawn at 2x and scaled down for smooth edges. level: mouth
    opening 0-1 (from the narration's loudness). arm: 0 = rest, 1 = pointing up at the prop."""
    S = 2
    cw, ch = 470 * S, 580 * S
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ox, base = cw // 2, ch - 40 * S
    talk = level > 0.04
    bob = (0.045 if talk else 0.018) * math.sin(t * (13 if talk else 2.6))
    sx, sy = 1 - bob * 0.6, 1 + bob
    rx, ry = 150 * S * sx, 172 * S * sy
    lift = 140 * S * jump
    cy = base - 42 * S - ry - lift
    lw = 6 * S
    # ground shadow
    sh = ground_shadow(S)
    k = 1 - 0.45 * jump
    shs = sh.resize((max(1, round(sh.width * k)), max(1, round(sh.height * k))))
    im.paste(shs, (round(ox - shs.width / 2), round(base - shs.height / 2)), shs)
    # feet
    for fx in (-68, 68):
        d.rounded_rectangle((ox + (fx - 56) * S, base - 46 * S - lift, ox + (fx + 56) * S, base - 2 * S - lift),
                            22 * S, fill=MASCOT_DARK, outline=LINE, width=lw)
        d.ellipse((ox + (fx - 40) * S, base - 40 * S - lift, ox + (fx - 4) * S, base - 26 * S - lift),
                  fill=mix(MASCOT_DARK, (255, 255, 255), 0.35))
    # arms (behind the body)
    shoulder_y = cy + 14 * S
    hands = []
    for side in (-1, 1):
        if side == 1:
            ang = math.radians(-32 + 108 * arm + (24 * math.sin(t * 9) if wave else 0))
        else:
            ang = math.radians(-38 + 6 * math.sin(t * 3))
        x0 = ox + side * (rx - 28 * S)
        hx = x0 + side * math.cos(ang) * 118 * S
        hy = shoulder_y - math.sin(ang) * 118 * S
        mx, my = (x0 + hx) / 2 + side * 6 * S, (shoulder_y + hy) / 2 - 8 * S
        for width, col in ((34 * S, LINE), (22 * S, MASCOT_DARK)):
            d.line((x0, shoulder_y, mx, my, hx, hy), fill=col, width=width, joint="curve")
        hands.append((hx, hy))
    for hx, hy in hands:
        d.ellipse((hx - 32 * S, hy - 32 * S, hx + 32 * S, hy + 32 * S), fill=(255, 255, 255), outline=LINE, width=lw)
        d.ellipse((hx - 18 * S, hy - 22 * S, hx - 2 * S, hy - 8 * S), fill=(235, 235, 245))
    # sprout
    top = cy - ry
    stem = [(ox, top + 12 * S), (ox + 4 * S, top - 26 * S), (ox + 14 * S, top - 50 * S)]
    d.line(stem, fill=LINE, width=13 * S, joint="curve")
    d.line(stem, fill=(84, 168, 74), width=7 * S, joint="curve")
    sway = 6 * math.sin(t * 2.2)
    for lx, ly, w, h in ((ox + 12 * S, top - 76 * S + sway, 78, 40), (ox - 64 * S, top - 58 * S - sway, 66, 34)):
        d.ellipse((lx, ly, lx + w * S, ly + h * S), fill=(126, 210, 96), outline=LINE, width=lw - 2 * S)
        d.line((lx + 10 * S, ly + h * S / 2, lx + (w - 12) * S, ly + h * S / 2), fill=(90, 170, 70), width=3 * S)
    # body with shading
    box = (round(ox - rx), round(cy - ry), round(ox + rx), round(cy + ry))
    bw, bh = box[2] - box[0], box[3] - box[1]
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, bw - 1, bh - 1), fill=255)
    im.paste(body_shading(bw, bh), box[:2], mask)
    d.ellipse(box, outline=LINE, width=lw)
    d.ellipse((ox - rx * 0.58, cy - ry * 0.8, ox - rx * 0.22, cy - ry * 0.52), fill=(255, 244, 214))
    # belly patch
    d.ellipse((ox - rx * 0.52, cy + ry * 0.2, ox + rx * 0.52, cy + ry * 0.84), fill=(255, 236, 196))
    # eyes
    blink = 0.12 if (t % 3.4) < 0.12 else 1.0
    big = 1 + 0.22 * surprise
    for side in (-1, 1):
        ex, ey = ox + side * 60 * S, cy - 52 * S
        ew, eh = 44 * S * big, 56 * S * big * blink
        d.ellipse((ex - ew, ey - eh, ex + ew, ey + eh), fill=(255, 255, 255), outline=LINE, width=lw - S)
        if blink > 0.5:
            px, py = ex + look[0] * 14 * S, ey + look[1] * 16 * S
            ir = (28 - 4 * surprise) * S
            d.ellipse((px - ir, py - ir, px + ir, py + ir), fill=(96, 58, 40))
            pr = ir * 0.62
            d.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(30, 18, 22))
            d.ellipse((px - ir * 0.15, py - ir * 0.75, px + ir * 0.45, py - ir * 0.15), fill=(255, 255, 255))
            d.ellipse((px - ir * 0.55, py + ir * 0.25, px - ir * 0.25, py + ir * 0.55), fill=(255, 255, 255))
        else:
            d.arc((ex - ew, ey - 18 * S, ex + ew, ey + 18 * S), 200, 340, fill=LINE, width=6 * S)
        brow = ey - (74 + 24 * surprise) * S
        d.arc((ex - 30 * S, brow - 8 * S, ex + 30 * S, brow + 24 * S), 205, 335, fill=LINE, width=7 * S)
    # blush
    bl = blush_sprite(S)
    for side in (-1, 1):
        im.paste(bl, (round(ox + side * 112 * S - bl.width / 2), round(cy + 18 * S - bl.height / 2)), bl)
    # mouth
    my = cy + 46 * S
    if talk or surprise > 0.3:
        oh = (16 + 60 * min(level, 1.0)) * S if talk else 34 * S * surprise
        mw = (48 if talk else 28) * S
        d.rounded_rectangle((ox - mw, my - oh / 2, ox + mw, my + oh / 2), min(mw, oh / 2),
                            fill=(122, 36, 52), outline=LINE, width=lw - S)
        if oh > 34 * S:
            d.rounded_rectangle((ox - mw * 0.6, my - oh / 2 + 5 * S, ox + mw * 0.6, my - oh / 2 + 15 * S),
                                5 * S, fill=(255, 255, 255))
            d.ellipse((ox - mw * 0.55, my + oh / 2 - 26 * S, ox + mw * 0.55, my + oh / 2 - 5 * S),
                      fill=(246, 116, 128))
    else:
        d.arc((ox - 44 * S, my - 40 * S, ox + 44 * S, my + 20 * S), 22, 158, fill=LINE, width=8 * S)
    return im.reduce(S)


# ---------- text ----------
def caption_layout(text):
    """Words, in chunks of a few words shown together."""
    words = text.split()
    chunks, cur, length = [], [], 0
    for i, w in enumerate(words):
        if cur and (len(cur) >= 4 or length + len(w) > 20):
            chunks.append(cur)
            cur, length = [], 0
        cur.append(i)
        length += len(w) + 1
    if cur:
        chunks.append(cur)
    return words, chunks


def word_times(words, dur):
    weights = [len(w) + 2 + (4 if w[-1] in ".,!?:;" else 0) for w in words]
    total, acc, out = sum(weights), 0.0, []
    for wt in weights:
        out.append(acc / total * dur * 0.96)
        acc += wt
    return out


@lru_cache(maxsize=64)
def plate(w, h):
    im = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((20, 28, w + 20, h + 28), 46, fill=(0, 0, 0, 70))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(im).rounded_rectangle((20, 20, w + 20, h + 20), 46, fill=INK + (215,))
    return im


def draw_caption(frame, words, chunks, times, lt):
    if not words:
        return
    cur = max([i for i, s in enumerate(times) if s <= lt] or [0])
    chunk = next(c for c in chunks if cur in c)
    since = lt - times[chunk[0]]
    pop = ease_back(since / 0.2)
    size = 82
    fonts = [font(FONT_ZH if is_cjk(words[i]) else FONT_CAPTION, size) for i in chunk]
    gap = 30
    widths = [f.getlength(words[i]) for f, i in zip(fonts, chunk)]
    lines, line, lw = [], [], 0
    for k, wdt in enumerate(widths):           # at most 2 lines of 860 px
        if line and lw + gap + wdt > 860:
            lines.append(line)
            line, lw = [], 0
        lw += (gap if line else 0) + wdt
        line.append(k)
    lines.append(line)
    line_h = size * 1.22
    pw = round(max(sum(widths[k] for k in ln) + gap * (len(ln) - 1) for ln in lines) + 90)
    ph = round(line_h * len(lines) + 46)
    cy = 1190
    sp = plate(pw, ph)
    paste(frame, sp, W / 2, cy, scale=0.92 + 0.08 * pop, alpha=min(1.0, since / 0.12 + 0.3))
    d = ImageDraw.Draw(frame)
    y = cy - line_h * (len(lines) - 1) / 2
    for ln in lines:
        total = sum(widths[k] for k in ln) + gap * (len(ln) - 1)
        x = (W - total) / 2
        for k in ln:
            i = chunk[k]
            if i == cur:
                d.rounded_rectangle((x - 12, y - size * 0.62, x + widths[k] + 12, y + size * 0.6), 22,
                                    fill=HIGHLIGHT)
                d.text((x, y), words[i], font=fonts[k], fill=INK, anchor="lm")
            else:
                done = i < cur
                d.text((x, y), words[i], font=fonts[k], fill=(255, 255, 255) if done else (255, 246, 230),
                       anchor="lm")
            x += widths[k] + gap
        y += line_h


@lru_cache(maxsize=32)
def pill(text, color):
    f = font(FONT_BOLD, 44)
    tw = round(f.getlength(text))
    w, h = tw + 120, 88
    im = Image.new("RGBA", (w + 30, h + 30), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((15, 23, w + 15, h + 23), h // 2, fill=(0, 0, 0, 80))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(8)))
    g = vgradient(w, h, mix(color, (255, 255, 255), 0.35), color)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=255)
    im.paste(g, (15, 15), mask)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((15, 15, w + 14, h + 14), h // 2, outline=(255, 255, 255), width=5)
    d.polygon(star_points(15 + 50, 15 + h / 2, 20, inner=0.45), fill=INK)
    d.text((15 + 80 + tw / 2, 15 + h / 2), text, font=f, fill=INK, anchor="mm")
    return im


@lru_cache(maxsize=16)
def card_face(card, back, accent):
    """A flashcard face: English on the front; Chinese, Pinyin and the example on the back."""
    en, zh, py, ex_zh, ex_en = card
    cw, chh = 880, 640
    im = Image.new("RGBA", (cw + 60, chh + 60), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((30, 46, cw + 30, chh + 46), 56, fill=(0, 0, 0, 90))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((30, 30, cw + 30, chh + 30), 56, fill=(255, 255, 255))
    d.rounded_rectangle((30, 30, cw + 30, 130), 56, fill=accent)
    d.rectangle((30, 90, cw + 30, 130), fill=accent)
    d.text((30 + cw / 2, 80), "CHINESE" if back else "ENGLISH", font=font(FONT_BOLD, 40), fill=INK,
           anchor="mm")
    cx = 30 + cw / 2
    if not back:
        f = font(FONT_CAPTION, 130)
        while f.getlength(en) > cw - 100 and f.size > 50:
            f = font(FONT_CAPTION, f.size - 6)
        d.text((cx, 30 + 390), en, font=f, fill=INK, anchor="mm")
    else:
        d.text((cx, 30 + 270), zh, font=font(FONT_ZH, 200), fill=(214, 64, 48), anchor="mm")
        d.text((cx, 30 + 430), py, font=font(FONT_PINYIN, 70), fill=INK, anchor="mm")
        for text, y, path, size in ((ex_zh, 525, FONT_ZH, 44), (ex_en, 590, FONT, 38)):
            f = font(path, size)
            while f.getlength(text) > cw - 80 and f.size > 22:
                f = font(path, f.size - 2)
            d.text((cx, 30 + y), text, font=f, fill=(100, 96, 110), anchor="mm")
    return im


def progress(frame, t, tl, theme):
    """One rounded bar per scene at the top, like stories."""
    d = ImageDraw.Draw(frame)
    n, gap, x0, x1, y = len(tl), 12, 40, W - 40, 34
    w = (x1 - x0 - gap * (n - 1)) / n
    for k, (_, start, _, _, end) in enumerate(tl):
        x = x0 + k * (w + gap)
        d.rounded_rectangle((x, y, x + w, y + 12), 6, fill=shade(theme["top"], 0.6))
        p = min(max((t - start) / (end - start), 0), 1)
        if p > 0:
            d.rounded_rectangle((x, y, x + max(12, w * p), y + 12), 6, fill=(255, 255, 255))


# ---------- audio ----------
def levels(pcm, rate):
    """Mouth opening per video frame (0-1), from the loudness of the speech."""
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    step = rate // FPS
    out = []
    for i in range(0, len(a), step):
        seg = a[i:i + step]
        rms = math.sqrt(sum(x * x for x in seg) / max(1, len(seg)))
        out.append(min(1.0, rms / 6000))
    smooth, prev = [], 0.0
    for v in out:
        prev = prev * 0.45 + v * 0.55
        smooth.append(prev if prev > 0.06 else 0.0)
    return smooth


def timeline(plan):
    """[(segment, start, audio start, audio seconds, end)] and the total length."""
    t, out = 0.0, []
    for seg in plan["segments"]:
        dur = len(seg["pcm"]) / 2 / plan["rate"]
        out.append((seg, t, t + LEAD, dur, t + LEAD + dur + TAIL))
        t += LEAD + dur + TAIL
    return out, t


def write_audio(plan, path):
    rate = plan["rate"]
    gap = lambda s: b"\x00\x00" * round(s * rate)  # noqa: E731
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for seg in plan["segments"]:
            w.writeframes(gap(LEAD) + seg["pcm"] + gap(TAIL))


def duration(plan):
    return timeline(plan)[1]


# ---------- frames ----------
def frames(plan):
    tl, total = timeline(plan)
    th = plan["theme"]
    bg = background(th["top"], th["bottom"], th["accent"])
    boundaries = [start for _, start, _, _, _ in tl[1:]]
    prepared = []
    for seg, start, a0, adur, end in tl:
        words, chunks = caption_layout(seg["caption"])
        prepared.append((seg, start, a0, adur, end, words, chunks, word_times(words, adur),
                         levels(seg["pcm"], plan["rate"])))
    PROP_Y = 640
    n = math.ceil(total * FPS)
    for fi in range(n):
        t = fi / FPS
        frame = bg.copy()
        rays(frame, t, PROP_Y)
        floaters(frame, t, th)
        seg, start, a0, adur, end, words, chunks, times, lev = next(
            p for p in prepared if p[1] <= t < p[4] or p is prepared[-1])
        lt, at = t - start, t - a0
        exit_p = max(0.0, (t - (end - 0.22)) / 0.22)
        fade = 1 - ease_out(exit_p)
        float_y = 14 * math.sin(t * 2.2)
        # label
        if seg.get("label"):
            paste(frame, pill(seg["label"], th["accent"]), W / 2 - 600 * (1 - ease_back(lt / 0.45)),
                  150 - 40 * exit_p, alpha=fade)
        # prop on its badge, or the flashcard
        pop = ease_back(lt / 0.5)
        if seg["kind"] == "word":
            flip_at = times[next((i for i, w in enumerate(words) if is_cjk(w)), len(words) - 1)] - 0.25
            p = (at - flip_at) / 0.32
            back = p >= 0.5
            sx = abs(math.cos(math.pi * min(max(p, 0), 1))) if 0 <= p <= 1 else 1.0
            paste(frame, card_face(seg["card"], back, th["accent"]), W / 2, PROP_Y + float_y,
                  scale=pop * max(sx, 0.02), scale_y=pop, alpha=fade)
            if back:
                sparkles(frame, at - flip_at - 0.15, t, W / 2, PROP_Y, 470, HIGHLIGHT)
        elif seg.get("emoji"):
            paste(frame, badge(th["accent"]), W / 2, PROP_Y + float_y * 0.6, scale=pop, alpha=fade)
            spin = (1 - ease_out(lt / 0.6)) * (-120 if seg["kind"] == "hook" else 30)
            paste(frame, emoji_sprite(seg["emoji"], 330), W / 2, PROP_Y + float_y - 60 * exit_p,
                  scale=ease_back((lt - 0.08) / 0.5), alpha=fade, angle=spin + 5 * math.sin(t * 1.6))
            sparkles(frame, lt, t, W / 2, PROP_Y + float_y * 0.6, 280, (255, 255, 255))
        if seg["kind"] in ("hook", "outro"):
            burst(frame, start + 0.12, t, W / 2, PROP_Y + 60, th)
        # captions
        if 0 <= at <= adur + TAIL * 0.6:
            draw_caption(frame, words, chunks, times, min(at, adur))
        # mascot
        fi_a = int(at * FPS)
        level = lev[fi_a] if 0 <= fi_a < len(lev) else 0.0
        jump = math.sin(math.pi * min(lt / 0.45, 1)) * 0.5 if lt < 0.45 else 0.0
        surprise = max(0.0, 1 - lt / 0.8) if seg["kind"] == "fact" else 0.0
        arm = ease_out(lt / 0.4) * (1 - ease_out((lt - 1.6) / 0.5)) if seg["kind"] != "outro" else 0.85
        m = mascot(level, t, arm=arm, wave=seg["kind"] == "outro", jump=jump, surprise=surprise)
        paste(frame, m, W / 2, 1870 - m.height / 2)
        # scene change swoosh, progress and footer
        wipe(frame, t, boundaries, th)
        progress(frame, t, tl, th)
        if plan.get("footer"):
            d = ImageDraw.Draw(frame)
            f = font(FONT, 26)
            tw = f.getlength(plan["footer"])
            d.rounded_rectangle((W / 2 - tw / 2 - 18, 1872, W / 2 + tw / 2 + 18, 1908), 18, fill=shade(th["bottom"], 0.45))
            d.text((W / 2, 1890), plan["footer"], font=f, fill=(255, 255, 255), anchor="mm")
        yield frame


def render(plan, out: Path, fps=FPS) -> Path:
    """Write the MP4 (H.264 + AAC). fps below 30 is for quick tests only."""
    global FPS
    old, FPS = FPS, fps
    try:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "voice.wav"
            write_audio(plan, wav)
            proc = subprocess.Popen(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                 "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", str(wav), "-c:v", "libx264",
                 "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac",
                 "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(out)],
                stdin=subprocess.PIPE)
            try:
                for frame in frames(plan):
                    proc.stdin.write(frame.tobytes())
            finally:
                proc.stdin.close()
            if proc.wait(timeout=900) != 0:
                raise RuntimeError("ffmpeg failed")
    finally:
        FPS = old
    return Path(out)
