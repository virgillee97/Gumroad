"""Cartoon animation for Shorts: a code-drawn mascot that talks, emoji props, karaoke captions.

Pillow (installed with reportlab) draws every frame at 30 fps; ffmpeg joins the frames and the
narration. No image files, no new dependency, no outside artwork: the mascot and scenery are
drawn here, and props come from the Noto Color Emoji font (open licence).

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
import random
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
LEAD, TAIL = 0.25, 0.4                 # silence before and after each segment (seconds)
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_ZH = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
FONT_EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
INK = (34, 28, 40)
HIGHLIGHT = (255, 214, 0)
MASCOT = (255, 176, 59)               # the channel's mascot keeps one colour: brand identity
MASCOT_DARK = (226, 128, 30)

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


@lru_cache(maxsize=None)
def font(path, size):
    return ImageFont.truetype(path, size, index=0) if path.endswith(".ttc") else ImageFont.truetype(path, size)


def is_cjk(text):
    return any("㐀" <= ch <= "鿿" for ch in text)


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
    return big.filter(ImageFilter.UnsharpMask(radius=3, percent=60, threshold=2))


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
        a = sp.getchannel("A").point(lambda v: int(v * alpha))
        sp = sp.copy()
        sp.putalpha(a)
    frame.paste(sp, (round(cx - sp.width / 2), round(cy - sp.height / 2)), sp)


def shade(rgb, k):
    return tuple(max(0, min(255, round(c * k))) for c in rgb)


@lru_cache(maxsize=8)
def background(top, bottom, accent):
    """Gradient sky, soft hills and a floor: drawn once per video."""
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    hills = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hills)
    hd.ellipse((-300, 1380, 700, 2100), fill=shade(bottom, 0.86) + (255,))
    hd.ellipse((450, 1420, 1450, 2150), fill=shade(bottom, 0.8) + (255,))
    hd.rectangle((0, 1700, W, H), fill=shade(bottom, 0.72) + (255,))
    hd.rectangle((0, 1700, W, 1712), fill=shade(accent, 1.0) + (255,))
    im.paste(hills, (0, 0), hills)
    return im


@lru_cache(maxsize=8)
def blob_sprite(r, color):
    im = Image.new("RGBA", (r * 2 + 80, r * 2 + 80), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((40, 40, 40 + 2 * r, 40 + 2 * r), fill=color + (60,))
    return im.filter(ImageFilter.GaussianBlur(18))


def drifting(frame, t, theme):
    """Slow clouds and sparkles behind everything."""
    light = shade(theme["top"], 1.5)
    for i, (x, y, r) in enumerate(((180, 420, 150), (900, 300, 120), (820, 1050, 170), (120, 1250, 110))):
        paste(frame, blob_sprite(r, light), x + 50 * math.sin(t * 0.35 + i * 1.7),
              y + 25 * math.sin(t * 0.5 + i))
    d = ImageDraw.Draw(frame)
    rng = random.Random(7)
    for i in range(16):
        x0, speed, ph = rng.uniform(0, W), rng.uniform(25, 60), rng.uniform(0, 100)
        y = 1650 - ((t * speed + ph * 17) % 1500)
        x = x0 + 18 * math.sin(t + ph)
        r = 4 + (i % 3) * 2
        d.ellipse((x - r, y - r, x + r, y + r), fill=shade(theme["top"], 1.7))


# ---------- the mascot ----------
def mascot(level, t, look=(0.25, -0.6), arm=0.0, wave=False, jump=0.0, surprise=0.0):
    """The channel's mascot, drawn at 2x and scaled down for smooth edges. level: mouth
    opening 0-1 (from the narration's loudness). arm: 0 = rest, 1 = pointing up at the prop."""
    S = 2
    cw, ch = 460 * S, 560 * S
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ox, base = cw // 2, ch - 40 * S
    talk = level > 0.04
    bob = (0.045 if talk else 0.015) * math.sin(t * (13 if talk else 2.6))
    sx, sy = 1 - bob * 0.6, 1 + bob
    rx, ry = 150 * S * sx, 175 * S * sy
    lift = 140 * S * jump
    cy = base - 40 * S - ry - lift
    out = INK
    lw = 7 * S
    # shadow on the floor
    sh = 1 - 0.5 * jump
    d.ellipse((ox - 150 * S * sh, base - 14 * S, ox + 150 * S * sh, base + 14 * S), fill=(0, 0, 0, 60))
    # feet
    for fx in (-70, 70):
        d.ellipse((ox + (fx - 55) * S, base - 40 * S - lift, ox + (fx + 55) * S, base - lift),
                  fill=MASCOT_DARK, outline=out, width=lw)
    # arms (behind the body)
    shoulder_y = cy + 10 * S
    for side in (-1, 1):
        if side == 1:
            ang = math.radians(-30 + 105 * arm + (25 * math.sin(t * 9) if wave else 0))
        else:
            ang = math.radians(-35 + 6 * math.sin(t * 3))
        sx0 = ox + side * (rx - 25 * S)
        hx = sx0 + side * math.cos(ang) * 120 * S
        hy = shoulder_y - math.sin(ang) * 120 * S
        d.line((sx0, shoulder_y, hx, hy), fill=out, width=30 * S)
        d.line((sx0, shoulder_y, hx, hy), fill=MASCOT_DARK, width=18 * S)
        d.ellipse((hx - 30 * S, hy - 30 * S, hx + 30 * S, hy + 30 * S), fill=MASCOT, outline=out, width=lw)
    # sprout on top
    top = cy - ry
    d.line((ox, top + 10 * S, ox + 10 * S, top - 45 * S), fill=(70, 140, 60), width=9 * S)
    lx, ly = ox + 12 * S, top - 50 * S
    d.ellipse((lx, ly - 22 * S, lx + 70 * S, ly + 16 * S), fill=(110, 200, 90), outline=out, width=lw - 4)
    # body
    d.ellipse((ox - rx, cy - ry, ox + rx, cy + ry), fill=MASCOT, outline=out, width=lw)
    d.ellipse((ox - rx * 0.62, cy - ry * 0.78, ox - rx * 0.1, cy - ry * 0.35), fill=(255, 214, 140))
    # eyes
    blink = 0.12 if (t % 3.4) < 0.12 else 1.0
    big = 1 + 0.25 * surprise
    for side in (-1, 1):
        ex, ey = ox + side * 62 * S, cy - 55 * S
        ew, eh = 42 * S * big, 54 * S * big * blink
        d.ellipse((ex - ew, ey - eh, ex + ew, ey + eh), fill=(255, 255, 255), outline=out, width=lw - 4)
        if blink > 0.5:
            px, py = ex + look[0] * 16 * S, ey + look[1] * 18 * S
            pr = (20 - 6 * surprise) * S
            d.ellipse((px - pr, py - pr, px + pr, py + pr), fill=out)
            d.ellipse((px - pr * 0.2, py - pr * 0.75, px + pr * 0.35, py - pr * 0.2), fill=(255, 255, 255))
        brow = ey - (70 + 24 * surprise) * S
        d.arc((ex - 34 * S, brow - 10 * S, ex + 34 * S, brow + 26 * S), 200, 340, fill=out, width=8 * S)
    # cheeks
    for side in (-1, 1):
        cx = ox + side * 112 * S
        d.ellipse((cx - 30 * S, cy + 5 * S, cx + 30 * S, cy + 35 * S), fill=(255, 130, 120))
    # mouth
    my = cy + 50 * S
    if talk or surprise > 0.3:
        oh = (14 + 62 * min(level, 1.0)) * S if talk else 34 * S * surprise
        mw = (46 if talk else 28) * S
        d.ellipse((ox - mw, my - oh / 2, ox + mw, my + oh / 2), fill=(110, 30, 45), outline=out, width=lw - 4)
        if oh > 30 * S:
            d.ellipse((ox - mw * 0.55, my + oh / 2 - 26 * S, ox + mw * 0.55, my + oh / 2 - 4 * S),
                      fill=(240, 110, 120))
    else:
        d.arc((ox - 46 * S, my - 40 * S, ox + 46 * S, my + 22 * S), 20, 160, fill=out, width=8 * S)
    return im.resize((cw // S, ch // S), Image.LANCZOS)


# ---------- text ----------
def caption_layout(text):
    """Words with their font, in chunks of a few words shown together."""
    words = text.split()
    chunks, cur, length = [], [], 0
    for i, w in enumerate(words):
        if cur and (len(cur) >= 4 or length + len(w) > 22):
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


def draw_caption(frame, words, chunks, times, lt):
    if not words:
        return
    cur = max([i for i, s in enumerate(times) if s <= lt] or [0])
    chunk = next(c for c in chunks if cur in c)
    since = lt - times[chunk[0]]
    pop = 0.88 + 0.12 * ease_back(since / 0.18)
    size = round(84 * pop)
    d = ImageDraw.Draw(frame)
    fonts = [font(FONT_ZH if is_cjk(words[i]) else FONT_BOLD, size) for i in chunk]
    gap = size * 0.3
    widths = [f.getlength(words[i]) for f, i in zip(fonts, chunk)]
    lines, line, lw = [], [], 0
    for k, wdt in enumerate(widths):           # wrap to at most 2 lines of 940 px
        if line and lw + gap + wdt > 940:
            lines.append(line)
            line, lw = [], 0
        lw += (gap if line else 0) + wdt
        line.append(k)
    lines.append(line)
    y = 1190 - (len(lines) - 1) * size * 0.62
    for ln in lines:
        total = sum(widths[k] for k in ln) + gap * (len(ln) - 1)
        x = (W - total) / 2
        for k in ln:
            i = chunk[k]
            color = HIGHLIGHT if i == cur else (255, 255, 255)
            d.text((x, y), words[i], font=fonts[k], fill=color, anchor="lm",
                   stroke_width=9, stroke_fill=INK)
            x += widths[k] + gap
        y += size * 1.24


@lru_cache(maxsize=32)
def pill(text, color):
    f = font(FONT_BOLD, 46)
    w = round(f.getlength(text)) + 80
    im = Image.new("RGBA", (w + 12, 100), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((6, 10, w + 6, 94), 42, fill=INK)
    d.rounded_rectangle((0, 0, w, 84), 42, fill=color, outline=INK, width=6)
    d.text((w / 2, 42), text, font=f, fill=INK, anchor="mm")
    return im


@lru_cache(maxsize=16)
def card_face(card, back):
    """A flashcard face: English on the front; Chinese, Pinyin and the example on the back."""
    en, zh, py, ex_zh, ex_en = card
    cw, chh = 900, 640
    im = Image.new("RGBA", (cw + 20, chh + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((14, 18, cw + 14, chh + 18), 50, fill=INK)
    d.rounded_rectangle((0, 0, cw, chh), 50, fill=(255, 255, 255), outline=INK, width=8)
    if not back:
        f = font(FONT_BOLD, 120)
        while f.getlength(en) > cw - 100 and f.size > 50:
            f = font(FONT_BOLD, f.size - 6)
        d.text((cw / 2, chh / 2), en, font=f, fill=INK, anchor="mm")
    else:
        d.text((cw / 2, 200), zh, font=font(FONT_ZH, 220), fill=(200, 60, 40), anchor="mm")
        d.text((cw / 2, 375), py, font=font(FONT_BOLD, 76), fill=INK, anchor="mm")
        for text, y, path, size in ((ex_zh, 480, FONT_ZH, 46), (ex_en, 560, FONT, 40)):
            f = font(path, size)
            while f.getlength(text) > cw - 80 and f.size > 22:
                f = font(path, f.size - 2)
            d.text((cw / 2, y), text, font=f, fill=(90, 90, 100), anchor="mm")
    return im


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
    prepared = []
    for seg, start, a0, adur, end in tl:
        words, chunks = caption_layout(seg["caption"])
        prepared.append((seg, start, a0, adur, end, words, chunks, word_times(words, adur),
                         levels(seg["pcm"], plan["rate"])))
    n = math.ceil(total * FPS)
    for fi in range(n):
        t = fi / FPS
        frame = bg.copy()
        drifting(frame, t, th)
        seg, start, a0, adur, end, words, chunks, times, lev = next(
            p for p in prepared if p[1] <= t < p[4] or p is prepared[-1])
        lt, at = t - start, t - a0
        exit_p = max(0.0, (t - (end - 0.22)) / 0.22)
        fade = 1 - ease_out(exit_p)
        # label
        if seg.get("label"):
            sp = pill(seg["label"], th["accent"])
            paste(frame, sp, W / 2 - 500 * (1 - ease_out(lt / 0.35)), 230 - 40 * exit_p, alpha=fade)
        # prop or card
        pop = ease_back(lt / 0.5)
        float_y = 16 * math.sin(t * 2.2)
        if seg["kind"] == "word":
            flip_at = times[next((i for i, w in enumerate(words) if is_cjk(w)), len(words) - 1)] - 0.25
            p = (at - flip_at) / 0.3
            back = p >= 0.5
            sx = abs(math.cos(math.pi * min(max(p, 0), 1))) if 0 <= p <= 1 else 1.0
            paste(frame, card_face(seg["card"], back), W / 2, 640 + float_y, scale=pop * max(sx, 0.02),
                  scale_y=pop, alpha=fade)
        elif seg.get("emoji"):
            spin = (1 - ease_out(lt / 0.6)) * (-90 if seg["kind"] == "hook" else 25)
            paste(frame, emoji_sprite(seg["emoji"], 400), W / 2, 640 + float_y - 60 * exit_p,
                  scale=pop, alpha=fade, angle=spin + 4 * math.sin(t * 1.6))
        # captions
        if 0 <= at <= adur + TAIL * 0.6:
            draw_caption(frame, words, chunks, times, min(at, adur))
        # mascot
        fi_a = int(at * FPS)
        level = lev[fi_a] if 0 <= fi_a < len(lev) else 0.0
        jump = math.sin(math.pi * min(lt / 0.45, 1)) * 0.5 if lt < 0.45 else 0.0
        surprise = max(0.0, 1 - lt / 0.8) if seg["kind"] == "fact" else 0.0
        arm = ease_out(lt / 0.4) * (1 - ease_out((lt - 1.6) / 0.5)) if seg["kind"] != "outro" else 0.8
        m = mascot(level, t, arm=arm, wave=seg["kind"] == "outro", jump=jump, surprise=surprise)
        paste(frame, m, W / 2, 1880 - m.height / 2)
        # progress bar and footer
        d = ImageDraw.Draw(frame)
        d.rectangle((0, 0, W, 14), fill=shade(th["top"], 0.6))
        d.rectangle((0, 0, round(W * t / total), 14), fill=HIGHLIGHT)
        if plan.get("footer"):
            d.text((W / 2, 1895), plan["footer"], font=font(FONT, 28), fill=(255, 255, 255),
                   anchor="mm", stroke_width=3, stroke_fill=INK)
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
