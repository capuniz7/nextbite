"""Nextbite 카드뉴스 렌더러 (1080×1350, 4:5 PNG).

deck.json 하나를 읽어 인스타 카드 5장 + 쓰레드용 요약 카드 1장을 만든다.
글자에 **이렇게** 감싸면 형광 라임으로 강조된다.
글이 칸을 넘치면 경고를 내고 종료 코드 2로 끝난다(게시 대기열에 넣지 않게).

사용법
  python render/card_render.py content/2026-12-03/deck.json
  python render/card_render.py content/2026-12-03/deck.json --out content/2026-12-03/out
"""

import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BRAND = json.loads((ROOT / "brand.json").read_text(encoding="utf-8"))
C = BRAND["colors"]
W, H = BRAND["size"]["w"], BRAND["size"]["h"]
PAD = 96

_font_path = None
_font_cache = {}
warnings = []


def font_path():
    global _font_path
    if _font_path is None:
        for cand in BRAND["fonts"]["candidates"]:
            p = Path(cand) if Path(cand).is_absolute() else ROOT / cand
            if p.exists():
                _font_path = str(p)
                break
        else:
            sys.exit("[중단] 쓸 수 있는 한글 글꼴이 없습니다. brand.json fonts.candidates를 확인하세요.")
    return _font_path


def font(size, weight=700):
    key = (size, weight)
    if key not in _font_cache:
        f = ImageFont.truetype(font_path(), size)
        try:  # 가변 글꼴(NotoSansKR-VF 등)이면 굵기를 맞춘다.
            f.set_variation_by_axes([weight])
        except (OSError, AttributeError):
            pass
        _font_cache[key] = f
    return _font_cache[key]


# --- 글자 배치 -------------------------------------------------------------
def spans(text):
    """'**강조**' 표시를 (글자, 강조여부) 조각으로 나눈다."""
    out = []
    for i, part in enumerate(re.split(r"\*\*", text)):
        if part:
            out.append((part, i % 2 == 1))
    return out


def tokens(text):
    """줄바꿈 단위: 공백 기준 단어(강조 정보 유지). 강제 줄바꿈은 '\n'."""
    result = []
    for part, hi in spans(text):
        for piece in re.split(r"(\s+)", part):
            if piece == "":
                continue
            if "\n" in piece:
                result.append(("\n", hi))
            elif piece.isspace():
                result.append((" ", hi))
            else:
                result.append((piece, hi))
    return result


def wrap(text, f, max_w):
    """줄 목록을 돌려준다. 각 줄은 [(글자, 강조)] 조각 목록."""
    lines, cur, cur_w = [], [], 0
    space_w = f.getlength(" ")

    def push():
        nonlocal cur, cur_w
        while cur and cur[-1][0] == " ":
            cur.pop()
        lines.append(cur)
        cur, cur_w = [], 0

    for tok, hi in tokens(text):
        if tok == "\n":
            push()
            continue
        if tok == " ":
            if cur:
                cur.append((" ", hi))
                cur_w += space_w
            continue
        w = f.getlength(tok)
        if cur_w + w <= max_w:
            cur.append((tok, hi))
            cur_w += w
            continue
        if cur:
            push()
        # 한 단어가 한 줄보다 길면 글자 단위로 자른다.
        buf = ""
        for ch in tok:
            if f.getlength(buf + ch) > max_w and buf:
                cur.append((buf, hi))
                push()
                buf = ""
            buf += ch
        cur.append((buf, hi))
        cur_w = f.getlength(buf)
    if cur:
        push()
    return lines


def draw_text(d, xy, text, size, weight=700, color=None, hi_color=None, max_w=None,
              line_gap=1.32, max_lines=None, label="", align="left"):
    """글을 그리고 마지막 줄 아래 y를 돌려준다."""
    color = color or C["text"]
    hi_color = hi_color or C["accent"]
    f = font(size, weight)
    max_w = max_w or (W - 2 * PAD)
    lines = wrap(text, f, max_w)
    if max_lines and len(lines) > max_lines:
        warnings.append(f"{label}: {len(lines)}줄 (최대 {max_lines}줄) — 글을 줄이세요")
    x0, y = xy
    lh = int(size * line_gap)
    for line in lines:
        line_w = sum(f.getlength(t) for t, _ in line)
        x = x0 + (max_w - line_w) / 2 if align == "center" else x0
        for t, hi in line:
            d.text((x, y), t, font=f, fill=hi_color if hi else color)
            x += f.getlength(t)
        y += lh
    return y


def text_height(text, size, weight=700, max_w=None, line_gap=1.32):
    f = font(size, weight)
    return len(wrap(text, f, max_w or (W - 2 * PAD))) * int(size * line_gap)


# --- 공통 틀 ---------------------------------------------------------------
def canvas():
    img = Image.new("RGB", (W, H), C["bg"])
    return img, ImageDraw.Draw(img)


def header(d, deck, page, total):
    f = font(30, 700)
    d.text((PAD, 72), "NEXTBITE", font=f, fill=C["accent"])
    right = f"{page} / {total}"
    d.text((W - PAD - f.getlength(right), 72), right, font=font(30, 500), fill=C["muted"])
    d.line([(PAD, 128), (W - PAD, 128)], fill=C["line"], width=2)


def footer(d, deck, text=None):
    f = font(28, 500)
    text = text or f"{BRAND['handle']}  ·  {deck['date_label']}"
    d.text((PAD, H - 96), text, font=f, fill=C["muted"])


def check_bottom(y, limit, label):
    if y > limit:
        warnings.append(f"{label}: 아래 여백 침범 ({int(y)} > {limit}px) — 글을 줄이세요")


# --- 장별 --------------------------------------------------------------------
def slide_hook(deck, s, n, total):
    img, d = canvas()
    header(d, deck, n, total)
    y = 230
    if s.get("kicker"):
        f = font(36, 700)
        tw = f.getlength(s["kicker"])
        d.rounded_rectangle([PAD, y, PAD + tw + 48, y + 66], radius=33, fill=C["accent"])
        d.text((PAD + 24, y + 10), s["kicker"], font=f, fill=C["bg"])
        y += 120
    if s.get("big"):  # 표지 큰 숫자(2026-12-14 지시서 v1: 한 편 = 한 소식)
        y = draw_text(d, (PAD, y + 40), s["big"], 220, 900, color=C["accent"], max_lines=1,
                      label="1장 큰 숫자", line_gap=1.34)
        if s.get("big_caption"):
            y = draw_text(d, (PAD, y), s["big_caption"], 36, 500, color=C["muted"], max_lines=2,
                          label="1장 숫자 설명")
        y += 60
    y = draw_text(d, (PAD, y), s["title"], 92, 900, max_lines=5, label="1장 제목", line_gap=1.22)
    if s.get("sub"):
        y = draw_text(d, (PAD, y + 40), s["sub"], 40, 500, color=C["muted"], max_lines=3, label="1장 부제")
    if s.get("list"):
        y += 50
        for i, item in enumerate(s["list"], 1):
            d.text((PAD, y), f"{i:02d}", font=font(40, 900), fill=C["accent"])
            y = draw_text(d, (PAD + 80, y), item, 40, 700, max_w=W - 2 * PAD - 80, max_lines=2,
                          label=f"1장 목록 {i}") + 14
    check_bottom(y, H - 150, "1장")
    f = font(32, 700)
    swipe = "옆으로 넘겨 보기  →"
    d.text((W - PAD - f.getlength(swipe), H - 100), swipe, font=f, fill=C["accent"])
    footer(d, deck)
    return img


def slide_point(deck, s, n, total):
    img, d = canvas()
    header(d, deck, n, total)
    y = 196
    label = f"{s.get('num', '')}  {s.get('label', '')}".strip()
    if label:
        d.text((PAD, y), label, font=font(36, 700), fill=C["accent"])
        y += 80
    if s.get("big"):
        y = draw_text(d, (PAD, y), s["big"], 156, 900, color=C["accent"], max_lines=1,
                      label=f"{n}장 큰 숫자", line_gap=1.18) + 10
        if s.get("big_caption"):
            y = draw_text(d, (PAD, y), s["big_caption"], 36, 500, color=C["muted"], max_lines=2,
                          label=f"{n}장 숫자 설명")
        y += 44
    one = "\n" not in s["title"]   # 2026-12-15 제작 기준: 제목 1줄 + 본문(번호 목록) 최대 3줄
    y = draw_text(d, (PAD, y), s["title"], 62, 800, max_lines=1 if one else 3, label=f"{n}장 제목",
                  line_gap=1.25)
    y += 36
    d.line([(PAD, y), (PAD + 80, y)], fill=C["accent"], width=6)
    y += 44
    if one:
        y = numbered(d, y, s.get("bullets", []), 40, n, "본문")
    else:
        for i, b in enumerate(s.get("bullets", [])[:3], 1):
            d.ellipse([PAD, y + 20, PAD + 14, y + 34], fill=C["accent"])
            y = draw_text(d, (PAD + 40, y), b, 40, 500, max_w=W - 2 * PAD - 40, max_lines=3,
                          label=f"{n}장 항목 {i}", line_gap=1.4) + 22
    check_bottom(y - 22, H - 150, f"{n}장")
    footer(d, deck, f"출처: {s['source']}" if s.get("source") else None)
    return img


def slide_news(deck, s, n, total):
    """뉴스 큐레이션 장: 제목 + 출처 + 핵심 숫자 + 사실 3개 + '왜 놓치면 안 되나'."""
    img, d = canvas()
    header(d, deck, n, total)
    y = 186
    label = f"{s.get('num', '')}  {s.get('label', '')}".strip()
    if label:
        d.text((PAD, y), label, font=font(34, 700), fill=C["accent"])
        y += 64
    one = "\n" not in s["title"]
    y = draw_text(d, (PAD, y), s["title"], 64, 800, max_lines=1 if one else 3, label=f"{n}장 제목",
                  line_gap=1.24)
    if s.get("source"):
        y = draw_text(d, (PAD, y + 14), s["source"], 28, 500, color=C["muted"], max_lines=1,
                      label=f"{n}장 출처줄")
    y += 28
    d.line([(PAD, y), (PAD + 80, y)], fill=C["accent"], width=6)
    y += 34
    if s.get("stat"):
        y = draw_text(d, (PAD, y), s["stat"], 100, 900, color=C["accent"], max_lines=1,
                      label=f"{n}장 숫자", line_gap=1.12)
        if s.get("stat_caption"):
            y = draw_text(d, (PAD, y + 6), s["stat_caption"], 32, 500, color=C["muted"], max_lines=2,
                          label=f"{n}장 숫자 설명")
        y += 26
    if one:
        y = numbered(d, y, s.get("bullets", []), 36, n, "본문") - 4
    else:
        for i, b in enumerate(s.get("bullets", [])[:3], 1):
            d.ellipse([PAD, y + 20, PAD + 13, y + 33], fill=C["accent"])
            y = draw_text(d, (PAD + 40, y), b, 36, 500, max_w=W - 2 * PAD - 40, max_lines=2,
                          label=f"{n}장 항목 {i}", line_gap=1.4) + 18
    bottom = H - 148
    if s.get("why"):
        inner_w = W - 2 * PAD - 72
        why_h = 70 + text_height(s["why"], 34, 500, max_w=inner_w, line_gap=1.42) + 40
        top = bottom - why_h
        check_bottom(y - 14, top - 18, f"{n}장")
        d.rounded_rectangle([PAD, top, W - PAD, bottom], radius=26, fill=C["bg2"],
                            outline=C["line"], width=2)
        d.rectangle([PAD, top + 24, PAD + 8, bottom - 40], fill=C["accent"])
        d.text((PAD + 34, top + 22), "왜 놓치면 안 되나", font=font(27, 700), fill=C["accent"])
        draw_text(d, (PAD + 34, top + 62), s["why"], 34, 500, max_w=inner_w, max_lines=3,
                  label=f"{n}장 왜 놓치면")
    else:
        check_bottom(y - 14, bottom, f"{n}장")
    footer(d, deck)
    return img


def slide_prompt(deck, s, n, total):
    """복붙 프롬프트 형식: 제목 + 프롬프트 상자(빈칸 [ ]은 라임 강조) + 주의 한 줄."""
    img, d = canvas()
    header(d, deck, n, total)
    y = 196
    label = f"{s.get('num', '')}  {s.get('label', 'PROMPT')}".strip()
    d.text((PAD, y), label, font=font(36, 700), fill=C["accent"])
    y += 76
    y = draw_text(d, (PAD, y), s["title"], 58, 800, max_lines=2, label=f"{n}장 제목", line_gap=1.22)
    y += 34
    inner, size, gap = 44, 40, 1.5
    body_w = W - 2 * PAD - 2 * inner
    body = re.sub(r"(\[[^\]\n]*\])", r"**\1**", s["prompt"].replace("**", ""))
    body_h = text_height(body, size, 500, max_w=body_w, line_gap=gap)
    top = y
    d.rounded_rectangle([PAD, top, W - PAD, top + 72 + body_h + inner], radius=28,
                        fill=C["bg2"], outline=C["line"], width=2)
    tag = "복사해서 쓰기"
    tf = font(28, 700)
    d.text((W - PAD - inner - tf.getlength(tag), top + 26), tag, font=tf, fill=C["muted"])
    d.text((PAD + inner, top + 26), "“", font=font(48, 900), fill=C["accent"])
    draw_text(d, (PAD + inner, top + 72), body, size, 500, max_w=body_w,
              max_lines=9, label=f"{n}장 프롬프트", line_gap=gap)
    y = top + 72 + body_h + inner + 34
    how = s.get("how", "AI 채팅창에 붙여넣고 **[ ]**만 내 정보로 바꾸기")
    y = draw_text(d, (PAD, y), f"→ {how}", 34, 700, max_lines=2, label=f"{n}장 사용법") + 10
    if s.get("tip"):
        y = draw_text(d, (PAD, y), f"⚠ {s['tip']}", 34, 500, color=C["muted"], max_lines=2,
                      label=f"{n}장 주의")
    check_bottom(y, H - 150, f"{n}장")
    footer(d, deck, f"출처: {s['source']}" if s.get("source") else None)
    return img


def numbered(d, y, items, size, n, label):
    """라임 번호 목록(2026-12-15 제작 기준). 본문은 항목당 1줄, 최대 3줄."""
    for i, b in enumerate(items[:3], 1):
        d.text((PAD, y), str(i), font=font(size + 4, 900), fill=C["accent"])
        y = draw_text(d, (PAD + 56, y), b, size, 500, max_w=W - 2 * PAD - 56, max_lines=1,
                      label=f"{n}장 {label} {i}", line_gap=1.4) + 22
    return y


def slide_cta_side(deck, s, n, total):
    """5장(2026-12-15 제작 기준): 보조 소식 1건 + CTA 1개('가이드' 고정)."""
    img, d = canvas()
    header(d, deck, n, total)
    side = s["side"]
    y = 196
    f = font(32, 700)
    tag = side.get("label", "함께 볼 소식")
    d.rounded_rectangle([PAD, y, PAD + f.getlength(tag) + 44, y + 58], radius=29, fill=C["accent"])
    d.text((PAD + 22, y + 9), tag, font=f, fill=C["bg"])
    y += 100
    y = draw_text(d, (PAD, y), side["title"], 60, 800, max_lines=1, label=f"{n}장 보조 소식 제목")
    y += 18
    y = draw_text(d, (PAD, y), side["body"], 38, 500, color=C["text"], max_lines=3,
                  label=f"{n}장 보조 소식 본문", line_gap=1.42)
    if side.get("source"):
        y = draw_text(d, (PAD, y + 10), f"출처: {side['source']}", 28, 500, color=C["muted"], max_lines=1,
                      label=f"{n}장 보조 소식 출처")
    check_bottom(y, 860, f"{n}장 보조 소식")
    top, bottom = 900, H - 160
    d.rounded_rectangle([PAD, top, W - PAD, bottom], radius=28, fill=C["bg2"], outline=C["accent"], width=3)
    draw_text(d, (PAD + 48, top + 56), BRAND["cta"]["card_line"].replace(f"'{BRAND['cta']['keyword']}'",
              f"**'{BRAND['cta']['keyword']}'**"), 46, 800, max_w=W - 2 * PAD - 96, max_lines=2,
              label=f"{n}장 CTA", line_gap=1.3)
    footer(d, deck)
    return img


def slide_cta(deck, s, n, total):
    if s.get("side"):
        return slide_cta_side(deck, s, n, total)
    img, d = canvas()
    header(d, deck, n, total)
    y = 200
    y = draw_text(d, (PAD, y), s["title"], 72, 900, max_lines=3, label="5장 제목", line_gap=1.22)
    y += 50
    for i, opt in enumerate(s.get("vote", [])[:3], 1):
        box_h = 116
        d.rounded_rectangle([PAD, y, W - PAD, y + box_h], radius=24, fill=C["bg2"], outline=C["line"], width=2)
        d.rounded_rectangle([PAD + 24, y + 26, PAD + 88, y + 90], radius=16, fill=C["accent"])
        num_f = font(40, 900)
        d.text((PAD + 56 - num_f.getlength(str(i)) / 2, y + 30), str(i), font=num_f, fill=C["bg"])
        draw_text(d, (PAD + 120, y + 34), opt, 38, 700, max_w=W - 2 * PAD - 150, max_lines=1,
                  label=f"5장 투표 {i}")
        y += box_h + 22
    y += 30
    if s.get("vote_ask"):
        y = draw_text(d, (PAD, y), s["vote_ask"], 40, 700, color=C["accent"], max_lines=2, label="5장 투표 질문")
    y += 40
    acts = s.get("actions") or ["저장해 두고 필요할 때 꺼내 보기", "사장님 단톡방에 공유하기", "프로필 링크에서 오늘 자료 전체 보기"]
    for a in acts[:3]:
        d.text((PAD, y), "✓", font=font(38, 900), fill=C["accent"])
        y = draw_text(d, (PAD + 56, y), a, 36, 500, max_w=W - 2 * PAD - 56, max_lines=2,
                      label="5장 안내") + 12
    check_bottom(y, H - 150, "5장")
    footer(d, deck, f"{BRAND['handle']}  ·  매일 AI 한 입")
    return img


def threads_summary(deck):
    """쓰레드용 요약 카드: 2~4장의 핵심을 한 장에."""
    img, d = canvas()
    d.text((PAD, 72), "NEXTBITE", font=font(30, 700), fill=C["accent"])
    d.line([(PAD, 128), (W - PAD, 128)], fill=C["line"], width=2)
    y = 190
    y = draw_text(d, (PAD, y), deck.get("summary_title", "오늘의 3줄 요약"), 64, 900, max_lines=2,
                  label="요약 카드 제목")
    y += 40
    for i, s in enumerate([s for s in deck["slides"] if s["type"] in ("point", "news", "prompt")][:3], 1):
        d.rounded_rectangle([PAD, y, W - PAD, y + 250], radius=24, fill=C["bg2"])
        d.text((PAD + 36, y + 30), f"{i:02d}", font=font(44, 900), fill=C["accent"])
        yy = draw_text(d, (PAD + 130, y + 30), s.get("summary") or s["title"], 40, 700,
                       max_w=W - 2 * PAD - 170, max_lines=3, label=f"요약 카드 {i}")
        if s.get("big"):
            draw_text(d, (PAD + 130, max(yy, y + 170)), s["big"], 40, 900, color=C["accent"],
                      max_w=W - 2 * PAD - 170, max_lines=1, label=f"요약 카드 숫자 {i}")
        y += 272
    check_bottom(y, H - 150, "요약 카드")
    footer(d, deck, f"{BRAND['handle']}  ·  {deck['date_label']}")
    return img


RENDER = {"hook": slide_hook, "point": slide_point, "news": slide_news, "prompt": slide_prompt,
          "cta": slide_cta}


def render(deck_path, out_dir=None):
    deck_path = Path(deck_path)
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    out = Path(out_dir) if out_dir else deck_path.parent / "out"
    out.mkdir(parents=True, exist_ok=True)
    slides = deck["slides"]
    if not 5 <= len(slides) <= 10:
        warnings.append(f"장 수 {len(slides)} — 5~10장이어야 합니다(2026-12-16 사용자)")
    files = []
    for i, s in enumerate(slides, 1):
        img = RENDER[s["type"]](deck, s, i, len(slides))
        p = out / f"{i:02d}.png"
        img.save(p, optimize=True)
        files.append(p)
    p = out / "threads_summary.png"
    threads_summary(deck).save(p, optimize=True)
    files.append(p)
    # 한눈에 보기(검수용)
    thumbs = [Image.open(f).resize((360, 450)) for f in files]
    sheet = Image.new("RGB", (360 * 3 + 40, 450 * 2 + 30), "#020617")
    for i, t in enumerate(thumbs):
        sheet.paste(t, (10 + (i % 3) * 370, 10 + (i // 3) * 460))
    sheet.save(out / "00_preview.png")
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("--out")
    a = ap.parse_args()
    files = render(a.deck, a.out)
    for f in files:
        print(f"만듦 {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}")
    if warnings:
        print("\n[넘침 경고]")
        for w in warnings:
            print(" -", w)
        sys.exit(2)
    print("넘침 없음")


if __name__ == "__main__":
    main()
