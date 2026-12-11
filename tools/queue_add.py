"""deck.json 한 편을 검사하고 게시 대기열(publisher/queue.json)에 넣는다.

- 카드 5장 + 쓰레드 이미지 2장(표지=01.png, 요약=threads_summary.png)이 있는지
- 금지어(회사 브랜드) 없는지, 쓰레드 본문에 링크 없는지, 해시태그 수
- 최근 30일 주제와 겹치지 않는지(history/topics.json)
- 게시 시각을 deck의 slot 창(brand.json publish_windows_kst, 2026-12-07부터 am 08:40~09:30 / pm 20:40~21:30) 안에서 무작위로 정함
- 대기열 ID: NB{날짜}-{slot}  (예: NB20261204-am). 그 칸이 이미 차 있으면(비상 재고로 채운 경우 포함) 넣지 않음
- --stock: 비상 재고로 넣기(ID NBSTOCK-NN, status stock, 게시 시각 없음). 빈 칸이 생기면 publish.py가 그 칸으로 돌림

사용법
  python tools/queue_add.py content/2026-12-04-am/deck.json --notion-url https://app.notion.com/p/...
  python tools/queue_add.py content/2026-12-04-pm/deck.json --notion-url ... --approve
  python tools/queue_add.py content/2026-12-04-am/deck.json --check-only
  python tools/queue_add.py content/_stock-01/deck.json --notion-url ... --stock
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


def build_caption(deck):
    c = deck["caption"]
    tags = c.get("hashtags") or BRAND["hashtags_base"]
    kw = deck.get("comment_keyword")
    if c.get("cta"):  # deck에서 직접 정한 안내 문구가 있으면 그대로
        cta = list(c["cta"])
    elif kw:  # 댓글 키워드 → DM 자료 발송(피클 응대) + 팔로우 유도
        cta = [f"📩 댓글에 '{kw}' 남겨 주시면 실전 가이드를 DM으로 보내드려요",
               "📌 저장해 두고 필요할 때 꺼내 보세요",
               "📒 지난 AI 뉴스·다가오는 일정은 프로필 링크(노션 자료실)",
               f"👉 {BRAND['handle']} 팔로우하면 매일 아침·밤 9시 최신 AI 뉴스"]
    else:
        cta = ["📌 저장해 두고 필요할 때 꺼내 보세요", "📒 가입 방법·주의점 전체는 프로필 링크 자료실"]
    parts = [c["hook"], "", *c["summary"], "", c["question"], "", *cta, "", " ".join(tags)]
    return "\n".join(parts)


def public_notion_url(url):
    """app.notion.com/notion.so 주소를 웹 게시 주소(public_base/<페이지ID>)로 — 로그인 안 한 사람도 바로 열림."""
    base = BRAND.get("notion", {}).get("public_base")
    m = re.search(r"([0-9a-f]{32})(?:[?#]|$)", url.replace("-", "")) if base else None
    return f"{base}/{m.group(1)}" if m else url


def all_text(deck):
    return json.dumps(deck, ensure_ascii=False)


def check(deck, deck_dir):
    errors, notes = [], []
    out = deck_dir / "out"
    files = [out / f"{i:02d}.png" for i in range(1, 6)]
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
    tags = deck["caption"].get("hashtags", [])
    if not 3 <= len(tags) <= 10:
        notes.append(f"해시태그 {len(tags)}개 (권장 5~8개)")
    cap = build_caption(deck)
    if len(cap) > 2200:
        errors.append(f"인스타 캡션 {len(cap)}자 (2,200자 이하)")
    kinds = [s["type"] for s in deck["slides"]]
    if len(kinds) != 5 or kinds[0] != "hook" or kinds[4] != "cta" or any(k not in ("point", "prompt", "news") for k in kinds[1:4]):
        errors.append("장 구성은 hook / (point·prompt·news)×3 / cta 이어야 합니다")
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
    ap.add_argument("--approve", action="store_true", help="자체 검사 통과 시 바로 승인")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--stock", action="store_true", help="비상 재고로 넣기(빈 칸이 생기면 자동으로 씀)")
    ap.add_argument("--force-time", action="store_true", help="사용자가 직접 지시한 즉시 교체에만: 제작 시간 제한 무시")
    a = ap.parse_args()

    deck_path = Path(a.deck).resolve()
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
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
    if not a.notion_url:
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
        key = f"{deck['date']}-{slot}"
        taken = [i["id"] for i in q["items"] if i["id"] == item_id or i.get("slot_key") == key]
        if taken:
            sys.exit(f"[중단] {key} 칸은 이미 대기열에 있습니다({', '.join(taken)})")
    rel = lambda p: p.relative_to(ROOT).as_posix()
    use_pickle = bool(set(deck.get("tags", [])) & set(BRAND["pickle"]["use_when_tags"]))
    item = {
        "id": item_id,
        "title": deck["title"],
        "slot": slot,
        "publish_at": None if a.stock else random_time(deck["date"], slot),
        "approved": bool(a.approve) or a.stock,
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
        print(f"대기열 추가: {item_id} · 게시 예정 {item['publish_at'][11:19]} · 승인 {'예' if a.approve else '아니오'}")


if __name__ == "__main__":
    main()
