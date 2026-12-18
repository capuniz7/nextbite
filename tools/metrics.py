"""Nextbite 숫자 읽기·게시 실물 확인 (2026-12-18 오너 직접 지시, prompts/운영기준.md 0-1).

  python tools/metrics.py daily    지난 3일(+참고로 최근 8편) 인스타 게시물 숫자 → reports/daily/DATE.md 표
                                   (도달·조회·평균 시청·저장·공유·댓글·좋아요, 팔로워). 맨 위 3줄
                                   「어제 무엇이 / 왜 / 오늘 바꾸는 1가지」는 제작 작업이 채운다.
  python tools/metrics.py verify   대기열에서 올라간 편(최근 2일)의 실물을 읽어 계획과 같은지 확인
                                   (릴스인가·캐러셀 장 수·캡션 첫 줄). 다르면 종료 코드 1.

읽기(GET)만 한다. 토큰 값은 출력하지 않는다.
"""
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "publisher"))
import publish as P  # noqa: E402  (토큰 읽기·API 호출을 그대로 쓴다)

KST = timezone(timedelta(hours=9))
REEL_METRICS = "reach,views,saved,shares,comments,likes,ig_reels_avg_watch_time"
FEED_METRICS = "reach,views,saved,shares,comments,likes"


def insights(ig, mid, reel):
    out = {}
    try:
        data = ig.call("GET", f"{mid}/insights", metric=REEL_METRICS if reel else FEED_METRICS).get("data", [])
        for d in data:
            v = d.get("values", [{}])[0].get("value", d.get("total_value", {}).get("value"))
            out[d["name"]] = v
    except RuntimeError as e:
        out["error"] = str(e)[:120]
    # 처음 보는 사람(팔로워 아님) 비율: 지원 안 되면 비워 둔다
    try:
        d = ig.call("GET", f"{mid}/insights", metric="reach", breakdown="follow_type",
                    metric_type="total_value").get("data", [])
        res = d[0]["total_value"]["breakdowns"][0]["results"] if d else []
        nf = sum(r["value"] for r in res if "NON" in "".join(r.get("dimension_values", [])).upper())
        tot = sum(r["value"] for r in res)
        if tot:
            out["new_ratio"] = round(nf / tot, 2)
    except (RuntimeError, KeyError, IndexError, TypeError):
        pass
    return out


def daily():
    P.load_env_file()
    ig, uid = P.instagram()
    acct = ig.call("GET", uid, fields="followers_count,media_count")
    media = ig.call("GET", f"{uid}/media", limit=12,
                    fields="id,timestamp,media_type,media_product_type,caption,permalink").get("data", [])
    now = datetime.now(KST)
    rows = []
    for m in media[:8]:
        ts = datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(KST)
        reel = m.get("media_product_type") == "REELS"
        ins = insights(ig, m["id"], reel)
        age_h = (now - ts).total_seconds() / 3600
        rows.append({"when": ts, "age_h": age_h, "reel": reel, "first": (m.get("caption") or "").split("\n")[0][:30],
                     "url": m.get("permalink", ""), **ins})
    day = f"{now:%Y-%m-%d}"
    out = ROOT / "reports" / "daily" / f"{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt = lambda v: "—" if v is None else (f"{v / 1000:.1f}초" if isinstance(v, (int, float)) and v > 100 else str(v))
    lines = [f"# Nextbite 숫자 {day} (tools/metrics.py daily, {now:%H:%M} KST)", "",
             "> 제작 작업이 아래 3줄을 채운다(운영기준 0-1 4-1):",
             "> - 어제 무엇이:", "> - 왜:", "> - 오늘 바꾸는 1가지:", "",
             f"팔로워 {acct.get('followers_count')} · 게시물 {acct.get('media_count')}", "",
             "| 게시(KST) | 경과 | 형식 | 첫 줄 | 도달 | 처음 보는 비율 | 조회 | 평균 시청 | 저장 | 공유 | 댓글 | 좋아요 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        avg = r.get("ig_reels_avg_watch_time")
        lines.append(f"| {r['when']:%m/%d %H:%M} | {int(r['age_h'])}시간{' (72h 안 됨)' if r['age_h'] < 72 else ''} | "
                     f"{'릴스' if r['reel'] else '캐러셀'} | {r['first']} | {r.get('reach', '—')} | "
                     f"{r.get('new_ratio', '—')} | {r.get('views', '—')} | {fmt(avg) if avg else '—'} | "
                     f"{r.get('saved', '—')} | {r.get('shares', '—')} | {r.get('comments', '—')} | {r.get('likes', '—')} |")
    last3 = [r for r in rows if r["age_h"] <= 72]
    reach = [r["reach"] for r in rows[:3] if isinstance(r.get("reach"), int)]
    lines += ["", f"- 최근 3편 도달 중앙값: {statistics.median(reach) if reach else '—'} (지난 3일 게시 {len(last3)}편)"]
    reels = [r for r in rows if r["reel"] and r.get("ig_reels_avg_watch_time")]
    if reels:
        lines.append("- 릴스 평균 시청(초): " + ", ".join(f"{r['when']:%m/%d} {r['ig_reels_avg_watch_time'] / 1000:.1f}"
                                                  for r in reels[:3])
                     + " — 길이 대비 25% 미만이면 후킹, 25~60%면 전개, 60% 이상인데 반응 없으면 결말을 고친다")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"썼음: {out.relative_to(ROOT)} (팔로워 {acct.get('followers_count')}, 최근 3편 도달 중앙값 "
          f"{statistics.median(reach) if reach else '—'})")


def verify():
    P.load_env_file()
    ig, uid = P.instagram()
    q = P.load_queue()
    since = (datetime.now(KST) - timedelta(days=2)).isoformat()
    bad = 0
    for it in q["items"]:
        if not it.get("ig_media_id") or (it.get("published_at") or "") < since or it["ig_media_id"].startswith("dry"):
            continue
        m = ig.call("GET", it["ig_media_id"], fields="media_type,media_product_type,caption,children{id}")
        probs = []
        if it.get("kind") == "reel":
            if m.get("media_product_type") != "REELS":
                probs.append(f"릴스가 아님({m.get('media_product_type')})")
        else:
            n = len((m.get("children") or {}).get("data", []))
            if n != len(it["files"]):
                probs.append(f"장 수 {n} ≠ 계획 {len(it['files'])}")
        want = it["caption"].split("\n")[0].strip()
        got = (m.get("caption") or "").split("\n")[0].strip()
        if want != got:
            probs.append(f"캡션 첫 줄 다름: 계획 「{want[:30]}」 / 실물 「{got[:30]}」")
        bad += bool(probs)
        print(f"[{it['id']}] " + ("실물 = 계획" if not probs else "다름: " + " · ".join(probs)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    {"daily": daily, "verify": verify}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
