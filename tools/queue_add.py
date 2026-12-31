"""deck.json 한 편을 검사하고 게시 대기열(publisher/queue.json)에 승인 전 상태로 넣는다.

2026-12-15 사용자 제작 기준(노션 운영실 「제작 기준」):
- 하루 1건, 아침 9시(brand.json publish_windows_kst 창 안 무작위). 저녁 편 없음
- 카드 5~10장(2026-12-16 사용자: 5장 고정 아님, 조회·팔로우에 맞으면 10장까지):
  첫 장 후킹(hook) / 가운데 3~8장 news·point·prompt(뉴스형은 news 1장 이상) / 마지막 장 cta(뉴스형은 보조 소식 side 포함)
  「기본 5장」은 없다. 장 수·형식은 최근 터진 게시물과 성과를 보고 정한다(2026-12-18 사용자: 같은 틀 반복 금지)
- 같은 틀 4편 연속 금지(2026-12-18): 직전 3편과 형식·장 구성(장 종류 순서)이 모두 같으면 대기열에 넣지 않는다
- CTA 1개, 댓글 키워드 '가이드' 고정. 캡션: 첫 줄 결론 / ①②③ 소식별 + 출처 / CTA / 해시태그 6~8개 / 팔로우 1줄
- 쓰레드: 캡션 복사 금지, 첫 줄 검색 키워드, 4~6문단, CTA 없음
- 승인 흐름: 여기서는 승인하지 않는다. 2026-12-16 사용자부터 제작 작업(Claude)이 검사·자체 점검을 통과한 뒤
  tools/approve.py 로 스스로 승인한다(사람 승인 필요 없음). publish.py는 승인 뒤 바뀐 편(문구·이미지)을 올리지 않는다

2026-12-18 오너 직접 지시(prompts/운영기준.md 0-1): 릴스(칸 reel, 20:30~21:00)가 주력. content/DATE-reel/reel.json 을 넣으면
릴스 검사(check_reel)를 한다 — 10~15초, 장면 0.5~2초, 첫 장면 결과(result·compare), 마지막 장면만 CTA, 고정 제목 2줄·강조 한 덩어리,
영상 1080×1920·소리 있음·길이 일치, 캡션 마지막 줄 = 영상 CTA, 정책·소송 소식 금지, 목적·훅 3채널 기록.

그 밖의 검사: 카드 이미지, 금지어, 쓰레드 본문 링크·500자, 최근 30일 주제 중복, 게시 당일 아침에만 등록

사용법
  python tools/queue_add.py content/2026-12-16-am/deck.json --check-only
  python tools/queue_add.py content/2026-12-16-am/deck.json --notion-url https://app.notion.com/p/...
  python tools/queue_add.py content/_stock-04/deck.json --notion-url ... --stock
"""
import argparse
import json
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAND = json.loads((ROOT / "brand.json").read_text(encoding="utf-8"))
# 금지어는 공개 저장소에 올리지 않는 로컬 파일에 있다. 없으면 검사를 할 수 없으므로 멈춘다.
PRIVATE = ROOT / "brand.private.json"
if not PRIVATE.exists():
    sys.exit("[중단] brand.private.json 이 없습니다 — 금지어 검사를 할 수 없습니다(로컬 전용 파일)")
BANNED = list(BRAND.get("banned_words", [])) + json.loads(PRIVATE.read_text(encoding="utf-8")).get("banned_words", [])
QUEUE = ROOT / "publisher" / "queue.json"
HISTORY = ROOT / "history" / "topics.json"


CTA = BRAND["cta"]          # 2026-12-15 제작 기준: CTA 1개('가이드' 고정) + 팔로우 유도는 캡션 마지막 1줄
FIXED_TAGS = BRAND["hashtags_base"]
MARKS = "①②③④⑤"


def build_caption(deck):
    """첫 줄 = 1장 결론 / 소식별 ①②③(각 2~3줄 + 출처) / CTA 1줄 / 해시태그 / 팔로우 1줄(마지막)."""
    c = deck["caption"]
    tags = c.get("hashtags") or FIXED_TAGS
    body = []
    for i, it in enumerate(c["items"]):
        body += [f"{MARKS[i]} {it['text'].strip()}", f"(출처: {it['source']})", ""]
    parts = [c["hook"], "", *body, CTA["caption_line"], "", " ".join(tags), "", CTA["follow_line"]]
    return "\n".join(parts)


def public_notion_url(url):
    """app.notion.com/notion.so 주소를 웹 게시 주소(public_base/<페이지ID>)로 — 로그인 안 한 사람도 바로 열림."""
    base = BRAND.get("notion", {}).get("public_base")
    m = re.search(r"([0-9a-f]{32})(?:[?#]|$)", url.replace("-", "")) if base else None
    return f"{base}/{m.group(1)}" if m else url


def all_text(deck):
    return json.dumps(deck, ensure_ascii=False)


def spec_errors(deck):
    """2026-12-15 사용자 제작 기준(노션 운영실 「제작 기준」) 검사. 통과 못 하면 대기열에 넣지 않는다."""
    e = []
    kw = CTA["keyword"]
    if deck.get("comment_keyword", kw) != kw:
        e.append(f"댓글 키워드는 '{kw}' 고정입니다(지금 '{deck.get('comment_keyword')}')")
    deck["comment_keyword"] = kw
    slides = deck["slides"]
    kinds = [s["type"] for s in slides]
    # 2026-12-16 사용자: 5장 고정 아님 — 조회·팔로우 목표에 맞으면 10장까지(인스타 캐러셀 API 상한 10)
    mid = kinds[1:-1]
    ok = (5 <= len(kinds) <= 10 and kinds[0] == "hook" and kinds[-1] == "cta"
          and all(k in ("point", "prompt", "news") for k in mid))
    if deck.get("format", "news") == "save":   # 저장형: 출시 일정표·가격 비교표·도구 모음·체크리스트
        shape = "5~10장: hook / (point·prompt·news)×3~8 / cta"
    else:   # 뉴스형: 후킹 · 사실관계(news) · 달라지는 점·주의점(point) … · 보조 소식 + CTA
        ok = ok and "news" in mid
        shape = "5~10장: hook / news(사실관계) 포함 point·prompt·news ×3~8 / cta(보조 소식+CTA)"
        if ok and not slides[-1].get("side"):
            e.append("마지막 장(cta)에 보조 소식 1건(side: label·title·body·source)이 있어야 합니다")
    if not ok:
        e.append(f"장 구성이 기준과 다릅니다: {shape} (지금 {' / '.join(kinds)})")
    for n, s in enumerate(slides, 1):
        if n > 1 and "\n" in s.get("title", ""):
            e.append(f"{n}장 제목은 1줄입니다(줄바꿈 없이)")
        if len(s.get("bullets", [])) > 3:
            e.append(f"{n}장 본문은 최대 3줄입니다")
        for k in ("vote", "vote_ask", "actions", "why"):
            if k in s:
                e.append(f"{n}장 '{k}'는 쓰지 않습니다(투표 금지·CTA는 1개·긴 설명은 캡션으로)")
    c = deck["caption"]
    if c.get("question") or c.get("cta"):
        e.append("캡션에 질문·별도 안내 문구를 넣지 않습니다(CTA는 '가이드' 1개, 자동으로 붙음)")
    items = c.get("items") or []
    if not 1 <= len(items) <= 3 or any(not it.get("text") or not it.get("source") for it in items):
        e.append("캡션 items는 소식별 1~3개, 각각 text(2~3줄)와 source(매체명)가 있어야 합니다")
    tags = c.get("hashtags") or []
    if not 6 <= len(tags) <= 8 or any(t not in tags for t in FIXED_TAGS):
        e.append(f"해시태그는 6~8개, {' '.join(FIXED_TAGS)} 고정 + 고유명사 태그(지금 {len(tags)}개)")
    th = deck["threads"]
    text = th["hook"]
    first = text.strip().split("\n", 1)[0]
    if not th.get("keyword") or th["keyword"] not in first:
        e.append("쓰레드 첫 줄에 검색 키워드(서비스명·제품명, threads.keyword)를 넣어야 합니다")
    paras = [p for p in text.split("\n\n") if p.strip()]
    if not 4 <= len(paras) <= 6:
        e.append(f"쓰레드는 4~6문단입니다(지금 {len(paras)}문단, 빈 줄로 구분)")
    if any(w in text for w in ("댓글에", "팔로우", "DM")):
        e.append("쓰레드에는 CTA(댓글·DM·팔로우 유도)를 넣지 않습니다")
    for it in items:
        if it["text"].strip()[:30] in text:
            e.append("쓰레드는 캡션을 복사하지 말고 다시 씁니다")
            break
    return e


def shape(deck):
    if deck.get("slot") == "reel":
        return ("reel", tuple(s["type"] for s in deck["scenes"]))
    return (deck.get("format", "news"), tuple(s["type"] for s in deck["slides"]))


def repeat_errors(deck, deck_dir):
    """2026-12-18 사용자: 성과 없는 같은 형식이 계속 자동 발행됨 → 직전 3편과 틀이 모두 같으면 막는다."""
    if deck_dir.name.startswith("_"):      # 비상 재고·샘플은 제외
        return []
    prev = []
    slot = deck.get("slot", "am")
    fname = "reel.json" if slot == "reel" else "deck.json"
    for d in sorted((ROOT / "content").glob(f"20??-??-??-{slot}"), reverse=True):
        if d == deck_dir or d.name[:10] >= deck["date"] or not (d / fname).exists():
            continue
        prev.append(json.loads((d / fname).read_text(encoding="utf-8")))
        if len(prev) == 3:
            break
    if len(prev) == 3 and all(shape(p) == shape(deck) for p in prev):
        f, kinds = shape(deck)
        return [f"직전 3편과 같은 틀입니다({f} · {len(kinds)}개 · {' / '.join(kinds)}). "
                "형식·장(장면) 수·구성 중 하나 이상을 바꾸세요(같은 틀 4편 연속 금지)"]
    return []


REEL_SCENES = ("result", "compare", "screen", "receipt", "relay", "video", "app", "cutout", "step", "prompt", "note", "cta")
TEXT_ONLY = ("prompt", "note", "step")   # 글자만 있는 장면(2026-12-22 규칙, 12/28부터 검사)
POLICY_TAGS = {"policy", "lawsuit", "regulation", "정책", "소송", "규제"}


def reel_cta_line(reel):
    cta = reel["scenes"][-1]
    return CTA["caption_line"] if cta.get("cta", "keyword") == "keyword" else CTA["reel_follow_line"]


def build_reel_caption(reel):
    """첫 줄 결론 / ①②③ 소식(출처) / 해시태그 / 마지막 줄 = 영상 마지막 화면 CTA와 같은 말(2026-12-18 오너)."""
    c = reel["caption"]
    body = []
    for i, it in enumerate(c["items"]):
        body += [f"{MARKS[i]} {it['text'].strip()}", f"(출처: {it['source']})", ""]
    return "\n".join([c["hook"], "", *body, " ".join(c["hashtags"]), "", reel_cta_line(reel)])


def probe(video):
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height",
                        "-show_entries", "format=duration", "-of", "json", str(video)], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def check_reel(reel, reel_dir):
    """2026-12-18 오너 직접 지시(운영기준 0-1) 릴스 규칙. 문서가 아니라 여기서 거절해 강제한다."""
    e = []
    sc = reel.get("scenes") or []
    kinds = [x.get("type") for x in sc]
    durs = [float(x.get("dur", 0)) for x in sc]
    total = sum(durs)
    if not 10 <= total <= 15:
        e.append(f"릴스 길이는 10~15초입니다(지금 {total:.1f}초)")
    for n, (k, d) in enumerate(zip(kinds, durs), 1):
        if k not in REEL_SCENES:
            e.append(f"{n}번째 장면 종류 '{k}'는 없습니다({'/'.join(REEL_SCENES)})")
        if not 0.5 <= d <= 2.0:
            e.append(f"{n}번째 장면 {d}초 — 화면은 0.5~2초마다 바뀌어야 합니다")
    if kinds[:1] and kinds[0] not in ("result", "compare", "screen", "receipt", "relay", "video", "app", "cutout"):
        e.append("첫 장면(0~2초)은 결과(cutout: 사진 배경 지우기, app: 말 한 줄→눌러 보는 앱 화면, video: 영상 화면+소리 트랙, relay: 창→창 전달, receipt: 종이→표, screen: 익숙한 화면 위 결과, compare: 전후, result: 숫자)여야 합니다 — 인사·로고·시리즈 띠로 시작 금지")
    if kinds.count("cta") != 1 or kinds[-1:] != ["cta"]:
        e.append("CTA는 정확히 1개, 마지막 장면에만 둡니다")
    elif sc[-1].get("cta", "keyword") not in ("keyword", "follow"):
        e.append("마지막 장면 cta는 keyword('가이드') 또는 follow 중 하나입니다")
    elif reel.get("date", "") <= "2026-12-23" and sc[-1].get("cta", "keyword") != "follow":
        # 2026-12-18 튄 이유 벤치마크: 시험 1(첫 릴스 3편)은 도달이 목적 → CTA는 팔로우 1개, 키워드는 캐러셀에서만
        e.append("12/23까지(시험 1) 릴스 CTA는 팔로우(\"cta\": \"follow\")만 씁니다 — 운영기준 0-1 벤치마크 반영")
    ft = reel.get("fixed_title", "")
    if reel.get("date", "") >= "2026-12-28":   # 운영기준 0-4
        fam = (reel.get("familiar") or "").strip()
        plain = " ".join(ft.replace("**", "").split())
        if not fam or fam not in plain:
            e.append('familiar에 보는 사람이 이미 아는 대상(생활 상황이나 많이 쓰는 앱·물건 이름)을 적고, '
                     '그 말이 고정 제목에 그대로 들어가야 합니다(운영기준 0-4). 예: "familiar": "영수증"')
        for n, (a, b) in enumerate(zip(kinds, kinds[1:]), 1):
            if a in TEXT_ONLY and b in TEXT_ONLY:
                e.append(f"{n}·{n + 1}번째 장면({a}→{b})이 연달아 글자만 있습니다. 사이에 screen·receipt·relay·video·compare 장면을 넣으세요(운영기준 0-4)")
    if len([l for l in ft.split("\n") if l.strip()]) != 2:
        e.append("고정 제목은 2줄입니다(줄바꿈 1번)")
    if ft.count("**") != 2:
        e.append("고정 제목의 강조(**…**)는 한 덩어리만 둡니다")
    if ft.rstrip().endswith("?"):
        e.append("고정 제목은 질문형이 아니라 결과·단정형으로 씁니다")
    if reel.get("purpose") not in ("인지", "신뢰", "전환"):
        e.append("purpose(목적)는 인지·신뢰·전환 중 하나로 적습니다")
    hook = reel.get("hook") or {}
    if not all(hook.get(k) for k in ("screen", "sound", "first_line")):
        e.append("hook에 3채널(screen 화면 글자 · sound 소리 · first_line 첫 문장)을 적습니다")
    if not reel.get("usable_today"):
        e.append("릴스는 「오늘 바로 써 볼 수 있는 기능」만 만듭니다(usable_today: true). 정책·소송 소식은 릴스 금지")
    if set(reel.get("tags", [])) & POLICY_TAGS:
        e.append("정책·소송 소식은 릴스로 만들지 않습니다")
    if not reel.get("source"):
        e.append("출처(source)를 적습니다(영상에는 넣지 않고 캡션에만)")
    c = reel.get("caption") or {}
    items = c.get("items") or []
    if not 1 <= len(items) <= 3 or any(not it.get("text") or not it.get("source") for it in items):
        e.append("캡션 items는 1~3개, 각각 text와 source(매체명)가 있어야 합니다")
    if c.get("question") or c.get("cta"):
        e.append("캡션에 질문·별도 안내 문구를 넣지 않습니다(마지막 줄은 영상 CTA와 같은 말, 자동으로 붙음)")
    tags = c.get("hashtags") or []
    if not 6 <= len(tags) <= 8 or any(t not in tags for t in FIXED_TAGS):
        e.append(f"해시태그는 6~8개, {' '.join(FIXED_TAGS)} 고정 + 고유명사 태그(지금 {len(tags)}개)")
    if len(c.get("hook", "")) > 40:
        e.append(f"캡션 첫 줄은 40자 이하입니다(지금 {len(c.get('hook', ''))}자)")
    if reel.get("comment_keyword", CTA["keyword"]) != CTA["keyword"]:
        e.append(f"댓글 키워드는 '{CTA['keyword']}' 고정입니다")
    # 영상 실물
    video = reel_dir / "out" / "reel.mp4"
    if not video.exists():
        e.append("영상 없음: out/reel.mp4 (node render/reel_render.mjs 먼저)")
    else:
        info = probe(video)
        streams = info.get("streams", [])
        v = [x for x in streams if x.get("codec_type") == "video"]
        if not v or (v[0].get("width"), v[0].get("height")) != (1080, 1920):
            e.append("영상은 1080×1920이어야 합니다")
        if not any(x.get("codec_type") == "audio" for x in streams):
            e.append("영상에 소리가 없습니다(0초부터 소리)")
        dur = float(info.get("format", {}).get("duration", 0))
        if abs(dur - total) > 0.4:
            e.append(f"영상 길이 {dur:.1f}초가 장면 합 {total:.1f}초와 다릅니다(reel.json을 고친 뒤 다시 렌더)")
        meta = reel_dir / "out" / "reel_meta.json"
        if meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            if m.get("first_half_sec_peak_db", -99) < -20:
                e.append(f"첫 0.5초 소리가 너무 작습니다(최대 {m.get('first_half_sec_peak_db')}dB)")
            if video.stat().st_mtime < reel_dir.joinpath("reel.json").stat().st_mtime - 1:
                e.append("reel.json이 영상보다 나중에 바뀌었습니다 — 다시 렌더하세요")
    if reel.get("threads"):
        th = reel["threads"]
        first = th["hook"].strip().split("\n", 1)[0]
        if not th.get("keyword") or th["keyword"] not in first:
            e.append("쓰레드 첫 줄에 검색 키워드(threads.keyword)를 넣어야 합니다")
        paras = [x for x in th["hook"].split("\n\n") if x.strip()]
        if not 4 <= len(paras) <= 6:
            e.append(f"쓰레드는 4~6문단입니다(지금 {len(paras)}문단)")
        if any(w in th["hook"] for w in ("댓글에", "팔로우", "DM", "http", "www.")):
            e.append("쓰레드 본문에는 링크·CTA를 넣지 않습니다")
        if len(th["hook"]) > 500:
            e.append(f"쓰레드 본문 {len(th['hook'])}자 (500자 이하)")
        if not (reel_dir / "out" / "cover.png").exists():
            e.append("쓰레드용 첫 화면 이미지 out/cover.png 없음")
    low = all_text(reel).lower()
    for w in BANNED:
        if w.lower() in low:
            e.append(f"금지어 '{w}' 포함 — Nextbite는 회사 브랜드와 섞지 않습니다")
    e += repeat_errors(reel, reel_dir)
    hist = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else {"topics": []}
    since = (date.fromisoformat(reel["date"]) - timedelta(days=30)).isoformat()
    recent = {(t["key"], t.get("slot", "")) for t in hist["topics"] if t["date"] >= since and t["date"] != reel["date"]}
    for t in reel.get("topics", []):
        if (t["key"], "reel") in recent:
            e.append(f"최근 30일에 릴스로 다룬 주제: {t['key']}")
    files = [video]
    tfiles = [reel_dir / "out" / "cover.png"] if reel.get("threads") else []
    return e, [], files, tfiles


def check(deck, deck_dir):
    errors, notes = [], []
    out = deck_dir / "out"
    # 2026-12-18: 장 수만큼 올린다(예전엔 01~05만 넣어서 6장 이상이 잘렸음)
    files = [out / f"{i:02d}.png" for i in range(1, len(deck["slides"]) + 1)]
    tfiles = [out / "01.png", out / "threads_summary.png"]
    for f in files + tfiles:
        if not f.exists():
            errors.append(f"이미지 없음: {f.relative_to(ROOT)} (render/card_render.py 먼저)")
    low = all_text(deck).lower()
    for w in BANNED:
        if w.lower() in low:
            errors.append(f"금지어 '{w}' 포함 — Nextbite는 회사 브랜드와 섞지 않습니다")
    hook = deck["threads"]["hook"]
    if "http" in hook or "www." in hook:
        errors.append("쓰레드 본문에 링크가 있습니다(링크는 첫 답글에만)")
    if len(hook) > 500:
        errors.append(f"쓰레드 본문 {len(hook)}자 (500자 이하)")
    errors += spec_errors(deck)
    errors += repeat_errors(deck, deck_dir)
    if not errors:
        cap = build_caption(deck)
        if len(cap) > 2200:
            errors.append(f"인스타 캡션 {len(cap)}자 (2,200자 이하)")
    # 주제 중복
    hist = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else {"topics": []}
    since = (date.fromisoformat(deck["date"]) - timedelta(days=30)).isoformat()
    recent = {t["key"] for t in hist["topics"] if t["date"] >= since and t["date"] != deck["date"]}
    for t in deck.get("topics", []):
        if t["key"] in recent:
            errors.append(f"최근 30일에 다룬 주제: {t['key']}")
    return errors, notes, files, tfiles


SLOTS = BRAND["schedule"]["publish_windows_kst"]  # {"am": [시작, 끝], "pm": [...]}
MAKE_WINDOWS = BRAND["schedule"]["make_windows_kst"]  # 대기열에 넣어도 되는 당일 시각(전날 제작 금지)


def random_time(day, slot):
    lo, hi = SLOTS[slot]
    start = datetime.fromisoformat(f"{day}T{lo}:00+09:00")
    end = datetime.fromisoformat(f"{day}T{hi}:00+09:00")
    # 늦게(당일 아침 보조 제작 등) 넣을 때는 지금+20분 뒤부터 고른다. 창이 이미 지났으면 창 끝.
    soon = (datetime.now(start.tzinfo) + timedelta(minutes=20)).replace(microsecond=0)
    if soon > start:
        start = min(soon, end)
    sec = random.randint(0, max(0, int((end - start).total_seconds())))
    return (start + timedelta(seconds=sec)).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("--notion-url")
    ap.add_argument("--approve", action="store_true", help="(쓰지 않음 — 승인은 자체 점검 뒤 tools/approve.py, 2026-12-16 사용자)")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--stock", action="store_true", help="비상 재고로 넣기(빈 칸이 생기면 자동으로 씀)")
    ap.add_argument("--force-time", action="store_true", help="사용자가 직접 지시한 즉시 교체에만: 제작 시간 제한 무시")
    a = ap.parse_args()

    deck_path = Path(a.deck).resolve()
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    is_reel = deck_path.name == "reel.json"
    if is_reel:
        deck["slot"] = "reel"
        errors, notes, files, tfiles = check_reel(deck, deck_path.parent)
    else:
        errors, notes, files, tfiles = check(deck, deck_path.parent)
    for n in notes:
        print("[참고]", n)
    if errors:
        print("[검사 실패]")
        for e in errors:
            print(" -", e)
        sys.exit(2)
    print("검사 통과")
    if a.check_only:
        return
    if a.approve:
        # 승인은 대기열에 넣은 뒤 자체 점검을 거쳐 tools/approve.py 로 따로 한다(2026-12-16 사용자: 사람 승인 필요 없음).
        sys.exit("[중단] --approve 는 쓰지 않습니다. 승인 없이 넣은 뒤, 자체 점검(prompts/produce.md)을 통과하면 "
                 "tools/approve.py ID --note … 로 승인합니다.")
    needs_notion = (not is_reel) or deck["scenes"][-1].get("cta", "keyword") == "keyword" or bool(deck.get("threads"))
    if needs_notion and not a.notion_url:
        sys.exit("[중단] --notion-url 이 필요합니다(노션 가이드 페이지를 먼저 만드세요)")

    q = json.loads(QUEUE.read_text(encoding="utf-8"))
    if a.stock:
        n = 1 + sum(1 for i in q["items"] if i["id"].startswith("NBSTOCK-"))
        item_id, slot = f"NBSTOCK-{n:02d}", None
    else:
        slot = deck.get("slot", "am")
        if slot not in SLOTS:
            sys.exit(f"[중단] slot 은 {'/'.join(SLOTS)} 중 하나여야 합니다: {slot}")
        # 2026-12-11 사용자: 전날 미리 제작 금지 — 당일 직전에만(아침 편 07시대, 저녁 편 18:30~19:30).
        # 다른 PC·늦은 작업이 다음 날 칸을 미리 채우지 못하게 여기서 막는다.
        now = datetime.now(timezone(timedelta(hours=9)))
        lo, hi = MAKE_WINDOWS[slot]
        if not a.force_time and (deck["date"] != f"{now:%Y-%m-%d}" or not (lo <= f"{now:%H:%M}" <= hi)):
            sys.exit(f"[중단] {slot} 편은 게시 당일 {lo}~{hi}(KST)에만 대기열에 넣습니다 "
                     f"(지금 {now:%m/%d %H:%M}, 편 날짜 {deck['date']}). 전날 미리 만들지 않습니다.")
        item_id = f"NB{deck['date'].replace('-', '')}-{slot}"
        if slot == "am":   # 2026-12-18 오너: 캐러셀은 주 2~3편(저장할 이유가 있는 날만) — 문서가 아니라 여기서 막는다
            d0 = date.fromisoformat(deck["date"])
            mon = d0 - timedelta(days=d0.weekday())
            week = [f"NB{(mon + timedelta(days=k)):%Y%m%d}-am" for k in range(7)]
            used = [i["id"] for i in q["items"] if i["id"] in week and i.get("status") not in ("missed",)]
            if len(used) >= 3:
                sys.exit(f"[중단] 이번 주 캐러셀이 이미 {len(used)}편입니다(주 2~3편, 운영기준 0-1): {', '.join(used)}")
        key = f"{deck['date']}-{slot}"
        taken = [i["id"] for i in q["items"] if i["id"] == item_id or i.get("slot_key") == key]
        if taken:
            sys.exit(f"[중단] {key} 칸은 이미 대기열에 있습니다({', '.join(taken)})")
    rel = lambda p: p.relative_to(ROOT).as_posix()
    use_pickle = bool(set(deck.get("tags", [])) & set(BRAND["pickle"]["use_when_tags"]))
    if is_reel:
        item = {
            "id": item_id,
            "kind": "reel",
            "title": deck["title"],
            "slot": slot,
            "publish_at": None if a.stock else random_time(deck["date"], slot),
            "approved": False,
            "status": "stock" if a.stock else "pending",
            "files": [rel(f) for f in files],
            "threads_files": [rel(f) for f in tfiles],
            "caption": build_reel_caption(deck),
            "notion_url": public_notion_url(a.notion_url) if a.notion_url else None,
            "pickle": None,
        }
        if deck.get("threads"):
            item.update(threads_text=deck["threads"]["hook"], threads_topic=deck["threads"].get("topic_tag", "AI"),
                        threads_reply_intro=deck["threads"].get("reply_extra"))
        q["items"].append(item)
        QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        hist = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else {"topics": []}
        for t in deck.get("topics", []):
            hist["topics"].append({"date": deck["date"], "key": t["key"], "title": deck["title"], "slot": "reel"})
        HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"대기열 추가(승인 전): {item_id} · 게시 예정 {item['publish_at']} · 릴스 {files[0].name}")
        print(f"→ 자체 점검 통과 후: python tools/approve.py {item_id} --note \"자체 승인 …\"")
        return
    item = {
        "id": item_id,
        "title": deck["title"],
        "slot": slot,
        "publish_at": None if a.stock else random_time(deck["date"], slot),
        "approved": False,   # 승인 전(자체 점검 뒤 tools/approve.py). 비상 재고도 승인된 것만 쓴다
        "status": "stock" if a.stock else "pending",
        "files": [rel(f) for f in files],
        "threads_files": [rel(f) for f in tfiles],
        "caption": build_caption(deck),
        "threads_text": deck["threads"]["hook"],
        "threads_topic": deck["threads"].get("topic_tag", "AI"),
        "threads_reply_intro": deck["threads"].get("reply_extra"),
        "notion_url": public_notion_url(a.notion_url),
        "pickle": None,  # 2026-12-10 사용자: 피클 초대 링크는 어디에도 보내지 않음
    }
    q["items"].append(item)
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hist = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else {"topics": []}
    for t in deck.get("topics", []):
        hist["topics"].append({"date": deck["date"], "key": t["key"], "title": deck["title"]})
    HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if a.stock:
        print(f"비상 재고 추가: {item_id} (빈 칸이 생기면 자동 사용)")
    else:
        print(f"대기열 추가: {item_id} · 게시 예정 {item['publish_at'][11:19]} · 승인 전(자체 점검 뒤 tools/approve.py)")


if __name__ == "__main__":
    main()
