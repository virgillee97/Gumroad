"""Chinese-English flashcards (sample, not part of the weekly run yet).

Cards are a fixed, human-reviewed word list (no LLM writing). Every card is checked
against Google Translate (unofficial free endpoint, stdlib only) before the PDF is made.
A card that fails the check is reported and left out; if the check cannot run, nothing is
rendered (fail closed).

Usage:  python flashcards.py verify     # check the list, print a report
        python flashcards.py build      # verify, then write output/<slug>.pdf
"""
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, KeepTogether, NextPageTemplate, PageBreak, Paragraph, Spacer
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

import design

OUT_DIR = Path(__file__).parent / "output"
TITLE = "Chinese-English Flashcards: Housing and Moving"
SUBTITLE = ("32 fold-over flashcards for renters and movers: English on the front, "
            "Chinese characters, Pinyin and an example sentence on the back.")
INTRO = ("Learn the words you meet when you rent a home and move house. Each card has the "
         "English word, the Chinese characters, Pinyin with tone marks, and one short "
         "example sentence. Print the pages, cut out the cards, fold each one along the "
         "dotted line and tape or glue it shut.")
DISCLAIMER = ("These cards teach everyday vocabulary only. They are general information, not "
              "legal advice, and say nothing about your rights or duties as a tenant.")

FONT_ZH = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
FONT_LATIN = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# english, hanzi, pinyin, example hanzi, example pinyin, example english, icon
CARDS = [
    ("apartment", "公寓", "gōngyù", "我租了一间公寓。", "Wǒ zūle yī jiān gōngyù.", "I rented an apartment.", "house"),
    ("landlord", "房东", "fángdōng", "房东住在楼下。", "Fángdōng zhù zài lóuxià.", "The landlord lives downstairs.", "key"),
    ("tenant", "租客", "zūkè", "租客每个月付房租。", "Zūkè měi gè yuè fù fángzū.", "The tenant pays rent every month.", "key"),
    ("rent", "房租", "fángzū", "房租是多少？", "Fángzū shì duōshao?", "How much is the rent?", "coin"),
    ("lease", "租约", "zūyuē", "请仔细看租约。", "Qǐng zǐxì kàn zūyuē.", "Please read the lease carefully.", "clipboard"),
    ("deposit", "押金", "yājīn", "我付了押金。", "Wǒ fùle yājīn.", "I paid the deposit.", "coin"),
    ("key", "钥匙", "yàoshi", "我找不到钥匙。", "Wǒ zhǎo bù dào yàoshi.", "I cannot find my key.", "key"),
    ("box", "箱子", "xiāngzi", "我需要更多箱子。", "Wǒ xūyào gèng duō xiāngzi.", "I need more boxes.", "box"),
    ("to move house", "搬家", "bānjiā", "我们下周搬家。", "Wǒmen xià zhōu bānjiā.", "We are moving next week.", "box"),
    ("furniture", "家具", "jiājù", "这些家具很重。", "Zhèxiē jiājù hěn zhòng.", "This furniture is heavy.", "box"),
    ("refrigerator", "冰箱", "bīngxiāng", "冰箱里有牛奶。", "Bīngxiāng lǐ yǒu niúnǎi.", "There is milk in the refrigerator.", "snowflake"),
    ("microwave", "微波炉", "wēibōlú", "微波炉在厨房里。", "Wēibōlú zài chúfáng lǐ.", "The microwave is in the kitchen.", "sparkle"),
    ("heater", "暖气", "nuǎnqì", "暖气坏了。", "Nuǎnqì huài le.", "The heater is broken.", "flame"),
    ("kitchen", "厨房", "chúfáng", "厨房很干净。", "Chúfáng hěn gānjìng.", "The kitchen is very clean.", "sparkle"),
    ("bedroom", "卧室", "wòshì", "卧室在二楼。", "Wòshì zài èr lóu.", "The bedroom is on the second floor.", "house"),
    ("bathroom", "卫生间", "wèishēngjiān", "卫生间在哪里？", "Wèishēngjiān zài nǎlǐ?", "Where is the bathroom?", "drop"),
    ("living room", "客厅", "kètīng", "客厅有一个沙发。", "Kètīng yǒu yī gè shāfā.", "The living room has a sofa.", "house"),
    ("window", "窗户", "chuānghu", "请关上窗户。", "Qǐng guānshàng chuānghu.", "Please close the window.", "window"),
    ("door", "门", "mén", "门没有锁。", "Mén méiyǒu suǒ.", "The door is not locked.", "window"),
    ("elevator", "电梯", "diàntī", "电梯在左边。", "Diàntī zài zuǒbiān.", "The elevator is on the left.", "pin"),
    ("stairs", "楼梯", "lóutī", "我走楼梯。", "Wǒ zǒu lóutī.", "I take the stairs.", "pin"),
    ("neighbor", "邻居", "línjū", "我的邻居很友好。", "Wǒ de línjū hěn yǒuhǎo.", "My neighbor is friendly.", "heart"),
    ("address", "地址", "dìzhǐ", "你的新地址是什么？", "Nǐ de xīn dìzhǐ shì shénme?", "What is your new address?", "envelope"),
    ("mailbox", "信箱", "xìnxiāng", "信箱在门口。", "Xìnxiāng zài ménkǒu.", "The mailbox is at the entrance.", "envelope"),
    ("electricity", "电", "diàn", "今天没有电。", "Jīntiān méiyǒu diàn.", "There is no electricity today.", "bolt"),
    ("internet", "网络", "wǎngluò", "网络很慢。", "Wǎngluò hěn màn.", "The internet is slow.", "bolt"),
    ("water", "水", "shuǐ", "我想喝水。", "Wǒ xiǎng hē shuǐ.", "I want to drink water.", "drop"),
    ("leak", "漏水", "lòushuǐ", "水管漏水了。", "Shuǐguǎn lòushuǐ le.", "The pipe is leaking.", "drop"),
    ("repair", "修理", "xiūlǐ", "请修理水龙头。", "Qǐng xiūlǐ shuǐlóngtóu.", "Please repair the faucet.", "clipboard"),
    ("garbage", "垃圾", "lājī", "垃圾放在哪里？", "Lājī fàng zài nǎlǐ?", "Where do I put the garbage?", "leaf"),
    ("washing machine", "洗衣机", "xǐyījī", "洗衣机在地下室。", "Xǐyījī zài dìxiàshì.", "The washing machine is in the basement.", "sparkle"),
    ("parking space", "停车位", "tíngchēwèi", "这里有停车位吗？", "Zhèlǐ yǒu tíngchēwèi ma?", "Is there a parking space here?", "car"),
]


# ---------- Google Translate check ----------
class CheckError(Exception):
    pass


def _norm_py(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower()
    return re.sub(r"[^a-zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]", "", s)


def _bare(s: str) -> str:
    """Pinyin with tone marks removed."""
    d = unicodedata.normalize("NFD", _norm_py(s))
    return unicodedata.normalize("NFC", "".join(ch for ch in d if ch not in "\u0304\u0301\u030c\u0300"))


def _marks(s: str) -> int:
    return len(re.findall(r"[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]", _norm_py(s)))


def pinyin_same(card_py: str, google_py: str) -> bool:
    """Equal, or equal apart from neutral tones (one side leaves a syllable unmarked)."""
    a, b = _norm_py(card_py), _norm_py(google_py)
    if a == b:
        return True
    return _bare(a) == _bare(b) and _marks(a) != _marks(b)


# Google's English for a word is often a synonym; these are accepted as the same meaning.
SYNONYMS = {"heater": {"heating", "radiator"}, "internet": {"network", "web"},
            "garbage": {"rubbish", "trash"}, "leak": {"leakage"}}

def translate(text: str) -> tuple:
    """(english, pinyin) from Google Translate for a Chinese text."""
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=zh-CN&tl=en"
           "&dt=t&dt=rm&q=" + urllib.parse.quote(text))
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
            en = "".join(seg[0] for seg in data[0] if seg and seg[0])
            py = "".join(seg[3] for seg in data[0] if seg and len(seg) > 3 and seg[3]
                         and seg[0] is None)
            return en, py
        except Exception as exc:  # network, HTTP or parse trouble
            last = exc
            time.sleep(2 * (attempt + 1))
    raise CheckError(f"Google Translate unavailable: {last}")


def _words(s: str) -> set:
    return set(re.findall(r"[a-z]+", s.lower()))


STOP = {"a", "an", "the", "to", "of"}


def meaning_ok(card_en: str, google_en: str, whole: bool = False) -> bool:
    g = _words(google_en)
    g |= {w.rstrip("s") for w in g}
    if whole:   # sentences: at least half of the content words appear in Google's English
        want = _words(card_en) - STOP
        return len(want & g) >= max(2, len(want) // 2)
    want = _words(card_en) - STOP
    if want & (g | SYNONYMS.get(card_en, set()) & g):
        return True
    return "".join(sorted(card_en.replace(" ", ""))) != "" and \
        card_en.replace(" ", "") in re.sub(r"[^a-z]", "", google_en.lower())


def check_card(card: tuple) -> list:
    """Problems found for one card (empty list = passed)."""
    en, zh, py, ex_zh, ex_py, ex_en, _ = card
    problems = []
    g_en, g_py = translate(zh)
    if not pinyin_same(py, g_py):
        problems.append(f"pinyin differs: card '{py}' vs google '{g_py}'")
    if not meaning_ok(en, g_en) and not (SYNONYMS.get(en, set()) & _words(g_en)):
        problems.append(f"meaning differs: card '{en}' vs google '{g_en}'")
    time.sleep(0.4)
    g_sen_en, g_sen_py = translate(ex_zh)
    if not pinyin_same(ex_py, g_sen_py):
        problems.append(f"sentence pinyin differs: card '{ex_py}' vs google '{g_sen_py}'")
    if not meaning_ok(ex_en, g_sen_en, whole=True):
        problems.append(f"sentence meaning differs: card '{ex_en}' vs google '{g_sen_en}'")
    time.sleep(0.4)
    return problems


# RULE (owner, 2026-12-06): keep only cards Google Translate agrees with. A card Google
# disagrees with is never accepted by hand; it is regenerated instead: the first variant
# below that Google agrees with replaces it, then spare cards fill any gap.
ALTERNATES = {
    "apartment": [("apartment", "公寓", "gōngyù", "这个公寓很大。", "Zhège gōngyù hěn dà.", "This apartment is big.", "house")],
    "key": [("lock", "门锁", "ménsuǒ", "门锁坏了。", "Ménsuǒ huài le.", "The door lock is broken.", "key")],
    "microwave": [("oven", "烤箱", "kǎoxiāng", "烤箱在厨房里。", "Kǎoxiāng zài chúfáng lǐ.", "The oven is in the kitchen.", "sparkle")],
    "garbage": [("balcony", "阳台", "yángtái", "阳台很小。", "Yángtái hěn xiǎo.", "The balcony is small.", "leaf")],
}
RESERVE = [
    ("floor", "地板", "dìbǎn", "地板很干净。", "Dìbǎn hěn gānjìng.", "The floor is very clean.", "sparkle"),
    ("wall", "墙", "qiáng", "墙是白色的。", "Qiáng shì báisè de.", "The wall is white.", "house"),
    ("sofa", "沙发", "shāfā", "沙发很舒服。", "Shāfā hěn shūfu.", "The sofa is comfortable.", "house"),
]


def verify(cards=CARDS) -> tuple:
    """(passed cards, {english: problems}). Raises CheckError if the check cannot run."""
    ok, bad = [], {}
    spare = list(RESERVE)

    def try_card(card):
        problems = check_card(card)
        if problems:
            bad[card[0]] = problems
        return not problems

    for card in cards:
        if try_card(card):
            ok.append(card)
            continue
        for alt in ALTERNATES.get(card[0], []):
            if try_card(alt):
                ok.append(alt)
                print(f"- {card[0]}: Google disagreed, regenerated as '{alt[0]}'")
                break
    while len(ok) < len(cards) and spare:   # fill gaps with spare cards that pass
        card = spare.pop(0)
        if try_card(card):
            ok.append(card)
            print(f"- spare card '{card[0]}' added")
    return ok, bad


# ---------- PDF ----------
def register_fonts() -> None:
    for name, path, kw in (("ZH", FONT_ZH, {"subfontIndex": 0}), ("Latin", FONT_LATIN, {}),
                           ("Latin-Bold", FONT_LATIN_BOLD, {})):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, path, **kw))


CARD_W = design.CONTENT_W / 2
CARD_H = 2.2 * inch


class CardGrid(Flowable):
    """Up to eight fold-over cards: front half on top, back half upside down below the fold."""
    def __init__(self, cards, theme):
        super().__init__()
        self.cards, self.th = cards, theme
        self.width, self.height = design.CONTENT_W, CARD_H * 4

    def draw(self):
        c, th = self.canv, self.th
        for i, card in enumerate(self.cards):
            col, row = i % 2, i // 2
            x, y = col * CARD_W, self.height - (row + 1) * CARD_H
            self._card(c, card, x, y, th)

    def _card(self, c, card, x, y, th):
        en, zh, py, ex_zh, ex_py, ex_en, icon = card
        w, h = CARD_W - 6, CARD_H - 6
        x, y = x + 3, y + 3
        half = h / 2
        c.saveState()
        c.setStrokeColor(th.primary)
        c.setLineWidth(0.8)
        c.setFillColor(colors.white)
        c.roundRect(x, y, w, h, 8, stroke=1, fill=1)
        # front (top half)
        c.setFillColor(th.tint)
        c.roundRect(x + 4, y + half + 2, w - 8, half - 6, 6, stroke=0, fill=1)
        design.draw_icon(c, icon, x + 26, y + half + half / 2, 15, th.accent, badge=colors.white)
        c.setFillColor(design.INK)
        size = 20
        while pdfmetrics.stringWidth(en, "Latin-Bold", size) > w - 70 and size > 10:
            size -= 1
        c.setFont("Latin-Bold", size)
        c.drawCentredString(x + 46 + (w - 54) / 2, y + half + half / 2 - 6, en)
        # fold line
        c.setDash(2, 3)
        c.setStrokeColor(design.MUTED)
        c.line(x, y + half, x + w, y + half)
        c.setDash()
        # back (bottom half, upside down so it reads upright once folded)
        c.translate(x + w / 2, y + half / 2 + 4)
        c.rotate(180)
        c.setFillColor(th.primary)
        c.setFont("ZH", 28 if len(zh) <= 3 else 22)
        c.drawCentredString(0, 14, zh)
        c.setFillColor(design.INK)
        c.setFont("Latin-Bold", 12)
        c.drawCentredString(0, 0, py)
        c.setFillColor(design.MUTED)
        c.setFont("ZH", 8.5)
        c.drawCentredString(0, -12, ex_zh)
        c.setFont("Latin", 7.5)
        c.drawCentredString(0, -22, ex_py)
        c.drawCentredString(0, -31, ex_en)
        c.restoreState()


def render(cards: list, path: Path) -> None:
    register_fonts()
    th = design.Theme(TITLE, SUBTITLE, INTRO)
    base = getSampleStyleSheet()
    intro = ParagraphStyle("In", parent=base["Normal"], fontSize=11.5, leading=17,
                           textColor=design.INK, spaceAfter=12)
    h2 = ParagraphStyle("H2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=14,
                        textColor=th.primary, spaceBefore=14, spaceAfter=8)
    item = ParagraphStyle("I", parent=base["Normal"], fontSize=11, leading=15, textColor=design.INK)
    small = ParagraphStyle("D", parent=item, fontSize=8, leading=11, textColor=design.MUTED,
                           spaceBefore=14)
    doc = design.make_doc(path, TITLE, th, SUBTITLE, "PRINTABLE FLASHCARDS")
    story = [NextPageTemplate("later"), Paragraph(INTRO, intro), Spacer(1, 4),
             design.Pills([(str(len(cards)), "flashcards"), ("2", "languages"),
                           ("PDF", f"{th.paper}, print and cut")], th),
             KeepTogether([Paragraph("How to use it", h2),
                           design.Steps([("clipboard", "Print and cut", f"Print on {th.paper} paper, then cut along the solid lines."),
                                         ("check", "Fold", "Fold each card on the dotted line so the English is outside."),
                                         ("star", "Practise", "Say the word, flip, check the Chinese and Pinyin.")], th)]),
             Paragraph(DISCLAIMER, small)]
    for k in range(0, len(cards), 8):
        story += [PageBreak(), CardGrid(cards[k:k + 8], th)]
    doc.build(story)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    try:
        ok, bad = verify()
    except CheckError as exc:
        print(f"CHECK FAILED, nothing built: {exc}")
        return 1
    print(f"{len(ok)} of {len(CARDS)} cards passed the Google Translate check")
    for name, problems in bad.items():
        print(f"- {name}: " + "; ".join(problems))
    if mode == "build":
        OUT_DIR.mkdir(exist_ok=True)
        path = OUT_DIR / "chinese-english-flashcards-housing-and-moving.pdf"
        render(ok, path)
        print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
