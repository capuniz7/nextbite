"""Nextbite 자동 게시: 인스타 캐러셀 → 쓰레드 글(이미지 2장) → 쓰레드 첫 답글(인스타·노션 링크).

queue.json에서 승인됐고(tools/approve.py — 2026-12-16부터 제작 작업이 자체 점검 뒤 승인, 승인 뒤 바뀌지 않음) 게시 시각이 지난 항목 하나를 올린다.
2026-12-15 사용자 제작 기준: 하루 1건 아침 9시, 승인 전에는 게시·답글 자동 실행 금지.
단계별로 결과를 queue.json에 적어 두므로, 중간에 실패해도 다음 실행은 남은 단계만 한다.

안정화(2026-12-07, 다른 채널 게시기와 같은 방식):
- GitHub가 30분마다 깨워 "시각 지난 항목만" 올린다(오래 기다리지 않음).
- 인스타와 쓰레드는 서로 막지 않는다. 한쪽이 실패해도 다른 쪽은 올리고, 실패한 쪽만 다음 실행에서 다시 한다.
- 오늘 창(am/pm)에 올릴 편이 대기열에 없으면 비상 재고(status "stock")로 채운다.

이미지 주소: 인스타·쓰레드 서버가 내려받을 수 있는 공개 주소가 필요하다.
  MEDIA_BASE_URL + "/" + 저장소 안 경로  (예: https://raw.githubusercontent.com/<개인계정>/nextbite/main)

환경 변수(GitHub Secrets 또는 로컬 .env)
  IG_TOKEN_NEXTBITE       인스타 로그인 방식 토큰(graph.instagram.com)
  THREADS_TOKEN_NEXTBITE  쓰레드 토큰(graph.threads.net)
  MEDIA_BASE_URL          이미지 공개 주소 앞부분

사용법
  python publisher/publish.py --check          토큰·계정 이름만 확인
  python publisher/publish.py --dry-run        무엇을 올릴지 보여만 줌(API 호출 없음)
  python publisher/publish.py                  시각 지난 승인 항목 게시
  python publisher/publish.py --wait           오늘 항목의 publish_at까지 기다렸다가 게시(Actions용)
  python publisher/publish.py --item ID        항목 하나를 시각과 관계없이 게시
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "publisher" / "queue.json"
LOGS = ROOT / "publisher" / "logs"
IG = "https://graph.instagram.com/v23.0"   # 인스타 로그인 토큰(IGA…)
FB = "https://graph.facebook.com/v23.0"    # 비즈니스 포트폴리오 시스템 사용자 토큰(EAA…, 만료 없음)
TH = "https://graph.threads.net/v1.0"
KST = timezone(timedelta(hours=9))
MAX_LATE_HOURS = 3          # 아무 데도 못 올린 채 예정보다 3시간 넘게 밀리면 missed(아침·저녁 편이라서)
RETRY_HOURS = 12            # 한쪽만 올라간 편은 남은 플랫폼을 이 시간까지 다시 시도
STOCK_GRACE_MIN = 12        # 창이 열리고 이만큼 지나도 그 칸이 비어 있으면 비상 재고로 채움
MAX_WAIT_MIN = 150          # --wait로 기다리는 최대 시간
MAX_WAIT_ONLY_MIN = 270     # --wait-only(이 PC가 미리 띄운 실행)로 기다리는 최대 시간 — 작업 제한 300분 안
# 어느 플랫폼에 올릴지(brand.json platforms). 인스타 토큰 연결 전에는 instagram: false 로 쓰레드만 올린다.
PLATFORMS = json.loads((ROOT / "brand.json").read_text(encoding="utf-8")).get(
    "platforms", {"instagram": True, "threads": True})


def now():
    return datetime.now(KST)


def load_env_file():
    """로컬 실행 때 nextbite/.env를 읽는다(.gitignore 대상)."""
    p = ROOT / ".env"
    if p.exists():
        # 메모장 저장 시 붙는 BOM 때문에 첫 줄 변수를 못 읽지 않도록 utf-8-sig로 읽는다.
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(clean(k), clean(v))


def clean(s):
    """앞뒤 공백·줄바꿈과 보이지 않는 BOM(\\ufeff)을 지운다(토큰 헤더 인코딩 오류 방지)."""
    return (s or "").strip().strip("﻿").strip()


def env(name):
    return clean(os.environ.get(name, ""))


def log(event, **detail):
    LOGS.mkdir(parents=True, exist_ok=True)
    row = {"ts": now().isoformat(timespec="seconds"), "event": event, **detail}
    with (LOGS / f"runs-{now():%Y-%m}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def content_hash(item):
    """승인한 그대로인지 보는 지문: 캡션·쓰레드 글·첫 답글·자료 링크·이미지 파일 내용.
    2026-12-15 사용자: 승인된 문구·이미지는 임의 변경 금지, 수정하면 재승인."""
    import hashlib
    h = hashlib.sha256()
    for k in ("caption", "threads_text", "threads_reply_intro", "notion_url"):
        h.update(f"{k}\0{item.get(k) or ''}\0".encode("utf-8"))
    for rel in list(item.get("files") or []) + list(item.get("threads_files") or []):
        h.update(rel.encode("utf-8") + b"\0")
        p = ROOT / rel
        h.update(p.read_bytes() if p.exists() else b"<missing>")
    return h.hexdigest()


def approval_ok(item):
    """승인(tools/approve.py)이 있고, 승인 뒤 문구·이미지가 바뀌지 않았는지."""
    if not item.get("approved"):
        return False
    if not item.get("approved_hash"):
        return False   # 2026-12-15 이후 승인 지문 없는 편은 게시하지 않음(승인 전)
    if item["approved_hash"] != content_hash(item):
        if item.get("last_error") != "승인 뒤 문구·이미지가 바뀜 — 재승인 필요":
            item["last_error"] = "승인 뒤 문구·이미지가 바뀜 — 재승인 필요"
            log("approval_mismatch", id=item["id"])
            print(f"[보류] {item['id']} 승인 뒤 문구·이미지가 바뀌어 올리지 않습니다(재승인 필요)")
        return False
    return True


def load_queue():
    return json.loads(QUEUE.read_text(encoding="utf-8"))


def save_queue(q):
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Api:
    def __init__(self, base, token_env, dry=False):
        self.base, self.dry = base, dry
        token = env(token_env)
        if not token and not dry:
            raise RuntimeError(f"{token_env} 가 비어 있습니다")
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"

    def call(self, method, path, **params):
        if self.dry:
            print(f"  [시험] {method} {path} {sorted(params)}")
            return {"id": f"dry_{path.replace('/', '_')}", "permalink": "https://example.com/dry"}
        try:
            r = (self.s.post(f"{self.base}/{path}", data=params, timeout=90) if method == "POST"
                 else self.s.get(f"{self.base}/{path}", params=params, timeout=90))
        except requests.RequestException as e:
            raise RuntimeError(f"연결 실패 {path}: {type(e).__name__}") from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400 or "error" in body:
            err = body.get("error", {}) if isinstance(body.get("error"), dict) else {}
            raise RuntimeError(f"API 오류 {r.status_code} {path} (code {err.get('code')}): "
                               f"{err.get('error_user_msg') or err.get('message') or r.text[:200]}")
        return body

    def wait_ready(self, cid, timeout=180, field="status_code"):
        if self.dry:
            return
        end = time.time() + timeout
        while True:
            st = self.call("GET", cid, fields="status" if field == "status" else "status_code,status")
            v = st.get(field) or st.get("status")
            if v in ("FINISHED", "PUBLISHED"):
                return
            if v in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"미디어 처리 실패 {cid}: {st}")
            if time.time() > end:
                raise RuntimeError(f"미디어 처리 시간 초과 {cid} (마지막 {v})")
            time.sleep(5)


def media_url(rel):
    base = env("MEDIA_BASE_URL").rstrip("/")
    if not base:
        raise RuntimeError("MEDIA_BASE_URL 이 비어 있습니다")
    return f"{base}/{rel.replace(os.sep, '/')}"


def check_urls(urls, dry):
    if dry:
        return
    for u in urls:
        r = requests.head(u, timeout=30, allow_redirects=True)
        if r.status_code != 200:
            raise RuntimeError(f"이미지 공개 주소가 열리지 않음({r.status_code}): {u}")


def instagram(dry=False):
    """토큰 종류에 맞는 인스타 API와 계정 ID를 돌려준다.
    - 시스템 사용자 토큰(EAA…): graph.facebook.com, 계정 ID는 me/assigned_instagram_accounts (또는 IG_USER_ID)
    - 인스타 로그인 토큰: graph.instagram.com, 계정 ID는 me.user_id"""
    if env("IG_TOKEN_NEXTBITE").startswith("EAA"):
        ig = Api(FB, "IG_TOKEN_NEXTBITE", dry)
        uid = env("IG_USER_ID")
        if not uid:
            data = ig.call("GET", "me/assigned_instagram_accounts").get("data") or [{"id": "dry_ig_user"}]
            if len(data) != 1:
                raise RuntimeError(f"토큰에 연결된 인스타 계정이 {len(data)}개 — IG_USER_ID 를 지정하세요")
            uid = data[0]["id"]
        return ig, uid
    ig = Api(IG, "IG_TOKEN_NEXTBITE", dry)
    me = ig.call("GET", "me", fields="user_id,username")
    return ig, me.get("user_id") or me["id"]


# --- 중복 게시 방지(2026-12-11 사용자 「중복 업로드가 되지 않게」) ------------------------------
# 12/8·12/10 저녁 편이 두 번씩 올라감: 옛 대기열을 본 실행(또는 다른 PC)이 "아직 안 올림"으로 알고 다시 게시.
# 그래서 올리기 직전에 ① 저장소 최신 대기열 ② 실제 계정의 최근 게시물을 둘 다 보고, 이미 있으면 올리지 않고 그 기록을 가져온다.
DUP_LOOKBACK_H = 48


def norm(s):
    return " ".join((s or "").split())[:80]


def recent(ts):
    try:
        t = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
    except (TypeError, ValueError):
        return True
    return now() - t <= timedelta(hours=DUP_LOOKBACK_H)


def sync_from_origin(item):
    """다른 실행이 이미 저장소에 올린 게시 기록을 가져온다(로컬 대기열이 옛것이어도 다시 올리지 않게)."""
    import subprocess
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, timeout=60,
                       check=True, capture_output=True)
        raw = subprocess.run(["git", "show", "origin/main:publisher/queue.json"], cwd=ROOT, timeout=30,
                             check=True, capture_output=True).stdout.decode("utf-8")
    except Exception:
        return  # git이 없거나 오프라인이면 계정 확인(아래)에 맡긴다
    for o in json.loads(raw).get("items", []):
        if o.get("id") != item["id"]:
            continue
        for k in ("ig_media_id", "ig_permalink", "threads_id", "threads_permalink", "threads_reply_id"):
            if o.get(k) and not item.get(k):
                item[k] = o[k]
                log("dup_guard_synced", id=item["id"], field=k)
                print(f"  저장소 최신 기록에 이미 있음 → {k} 가져옴(다시 올리지 않음)")


def existing_ig(ig, uid, item):
    want = norm(item["caption"])
    for m in ig.call("GET", f"{uid}/media", fields="id,permalink,caption,timestamp", limit=15).get("data") or []:
        if recent(m.get("timestamp")) and norm(m.get("caption")) == want:
            return m
    return None


def existing_threads(th, item):
    want = norm(item["threads_text"])
    for m in th.call("GET", "me/threads", fields="id,permalink,text,timestamp", limit=15).get("data") or []:
        if recent(m.get("timestamp")) and norm(m.get("text")) == want:
            return m
    return None


def existing_reply(th, tid):
    me = th.call("GET", "me", fields="username").get("username")
    for m in th.call("GET", f"{tid}/replies", fields="id,username").get("data") or []:
        if me and m.get("username") == me:
            return m
    return None


# --- 단계 -------------------------------------------------------------------
def reel_container(ig, uid, item, dry):
    """릴스 컨테이너를 만들고 처리가 끝날 때까지 기다린다(게시는 하지 않음)."""
    if len(item["files"]) != 1 or not item["files"][0].endswith(".mp4"):
        raise RuntimeError(f"릴스는 mp4 1개입니다(지금 {item['files']})")
    url = media_url(item["files"][0])
    check_urls([url], dry)
    cid = ig.call("POST", f"{uid}/media", media_type="REELS", video_url=url, caption=item["caption"],
                  share_to_feed="true")["id"]
    ig.wait_ready(cid, 600)   # 영상 처리는 수십 초~몇 분
    return cid


def publish_reel(ig, uid, item, dry):
    cid = reel_container(ig, uid, item, dry)
    return ig.call("POST", f"{uid}/media_publish", creation_id=cid)["id"]


def step_instagram(item, dry):
    if item.get("ig_media_id"):
        return
    if not PLATFORMS.get("instagram", True):  # 명시적으로 꺼 둔 경우만 건너뜀(토큰 누락은 오류로 멈춤)
        if not item.get("ig_skipped"):
            item["ig_skipped"] = True
            log("ig_skipped", id=item["id"])
            print("  인스타 건너뜀(brand.json platforms.instagram=false)")
        return
    ig, uid = instagram(dry)
    dup = None if dry else existing_ig(ig, uid, item)
    if dup:
        item["ig_media_id"], item["ig_permalink"] = dup["id"], dup.get("permalink", "")
        log("dup_guard_ig", id=item["id"], media=dup["id"])
        print(f"  인스타에 같은 글이 이미 있음 → 다시 올리지 않음: {item['ig_permalink']}")
        return
    if item.get("kind") == "reel":   # 2026-12-18 오너 직접 지시: 릴스 주력(운영기준 0-1)
        mid = publish_reel(ig, uid, item, dry)
        item["ig_media_id"] = mid
        item["ig_permalink"] = ig.call("GET", mid, fields="permalink").get("permalink", "")
        log("ig_published", id=item["id"], media=mid, url=item["ig_permalink"], kind="reel")
        print(f"  인스타 릴스 게시: {item['ig_permalink']}")
        return
    urls = [media_url(f) for f in item["files"]]
    if not 2 <= len(urls) <= 10:
        raise RuntimeError(f"캐러셀은 2~10장 (지금 {len(urls)}장)")
    check_urls(urls, dry)
    children = []
    for u in urls:
        cid = ig.call("POST", f"{uid}/media", image_url=u, is_carousel_item="true")["id"]
        ig.wait_ready(cid, 120)
        children.append(cid)
    cid = ig.call("POST", f"{uid}/media", media_type="CAROUSEL", children=",".join(children),
                  caption=item["caption"])["id"]
    ig.wait_ready(cid, 180)
    mid = ig.call("POST", f"{uid}/media_publish", creation_id=cid)["id"]
    item["ig_media_id"] = mid
    item["ig_permalink"] = ig.call("GET", mid, fields="permalink").get("permalink", "")
    log("ig_published", id=item["id"], media=mid, url=item["ig_permalink"])
    print(f"  인스타 게시: {item['ig_permalink']}")


def step_threads(item, dry):
    if item.get("threads_id"):
        return
    th = Api(TH, "THREADS_TOKEN_NEXTBITE", dry)
    text = item["threads_text"]
    if "http" in text or "www." in text:
        raise RuntimeError("쓰레드 본문에 링크가 있습니다(본문 링크 금지)")
    dup = None if dry else existing_threads(th, item)
    if dup:
        item["threads_id"], item["threads_permalink"] = dup["id"], dup.get("permalink", "")
        log("dup_guard_threads", id=item["id"], media=dup["id"])
        print(f"  쓰레드에 같은 글이 이미 있음 → 다시 올리지 않음: {item['threads_permalink']}")
        return
    urls = [media_url(f) for f in item["threads_files"]]
    check_urls(urls, dry)
    if len(urls) == 1:   # 릴스 편: 첫 화면 이미지 1장 + 글
        params = {"media_type": "IMAGE", "image_url": urls[0], "text": text}
    else:
        children = []
        for u in urls:
            cid = th.call("POST", "me/threads", media_type="IMAGE", image_url=u, is_carousel_item="true")["id"]
            th.wait_ready(cid, 120, field="status")
            children.append(cid)
        params = {"media_type": "CAROUSEL", "children": ",".join(children), "text": text}
    if item.get("threads_topic"):
        params["topic_tag"] = item["threads_topic"]
    cid = th.call("POST", "me/threads", **params)["id"]
    th.wait_ready(cid, 180, field="status")
    tid = th.call("POST", "me/threads_publish", creation_id=cid)["id"]
    item["threads_id"] = tid
    item["threads_permalink"] = th.call("GET", tid, fields="permalink").get("permalink", "")
    log("threads_published", id=item["id"], media=tid, url=item["threads_permalink"])
    print(f"  쓰레드 게시: {item['threads_permalink']}")


def step_threads_reply(item, dry):
    if item.get("threads_reply_id"):
        return
    if not item.get("notion_url"):   # 노션 자료 없는 릴스 편은 답글 없이 끝
        item["threads_reply_id"] = "none"
        return
    th = Api(TH, "THREADS_TOKEN_NEXTBITE", dry)
    dup = None if dry else existing_reply(th, item["threads_id"])
    if dup:
        item["threads_reply_id"] = dup["id"]
        log("dup_guard_reply", id=item["id"], reply=dup["id"])
        print("  쓰레드 첫 답글이 이미 있음 → 다시 달지 않음")
        return
    # 2026-12-10 사용자: 첫 답글은 그 뉴스의 노션 자료실 링크만(피클 초대·인스타 링크 X), 적당한 문구와 함께
    intro = item.get("threads_reply_intro") or "원문 출처와 자세한 정리는 노션 자료실에 모아 뒀어요."
    intro = intro.replace("자료 페이지", "노션 자료실").rstrip(" .")
    text = f"{intro} 👇\n\n📒 {item['notion_url']}"
    if len(text) > 500:
        raise RuntimeError(f"쓰레드 답글이 500자를 넘습니다({len(text)}자)")
    cid = th.call("POST", "me/threads", media_type="TEXT", text=text, reply_to_id=item["threads_id"])["id"]
    th.wait_ready(cid, 60, field="status")
    rid = th.call("POST", "me/threads_publish", creation_id=cid)["id"]
    item["threads_reply_id"] = rid
    log("threads_replied", id=item["id"], reply=rid)
    print("  쓰레드 첫 답글 완료")


def enabled(key):
    return PLATFORMS.get(key, True)


def publish(item, q, dry):
    """인스타·쓰레드를 따로 시도한다. 하나가 실패해도 다른 쪽은 진행하고, 실패한 쪽만 다음 실행에서 다시 한다."""
    print(f"[{item['id']}] {item.get('title', '')}")
    errors = {}
    if not dry:
        sync_from_origin(item)

    def run(step):
        try:
            step(item, dry)
            return True
        except Exception as e:
            errors[step.__name__] = str(e)
            log("error", id=item["id"], step=step.__name__, error=str(e))
            print(f"  [실패] {step.__name__}: {e}")
            return False
        finally:
            if not dry:
                save_queue(q)

    run(step_instagram)
    wants_threads = enabled("threads") and bool(item.get("threads_text"))   # 릴스 편은 쓰레드 글이 있을 때만
    if wants_threads:
        if run(step_threads):
            ig_done = (not enabled("instagram")) or item.get("ig_media_id") or item.get("ig_skipped")
            ig_gave_up = late_hours(item) >= RETRY_HOURS
            # 첫 답글에는 인스타 링크가 들어가므로 인스타가 올라간 뒤(또는 포기한 뒤)에 단다
            if ig_done or ig_gave_up or "step_instagram" in errors and late_hours(item) >= 1:
                run(step_threads_reply)
            else:
                print("  쓰레드 첫 답글은 인스타 게시 뒤에 달기로 미룸")

    ig_ok = (not enabled("instagram")) or bool(item.get("ig_media_id") or item.get("ig_skipped"))
    th_ok = (not wants_threads) or bool(item.get("threads_id") and item.get("threads_reply_id"))
    if ig_ok and th_ok:
        item["status"] = "published"
        item.pop("last_error", None)
        item["published_at"] = now().isoformat(timespec="seconds")
    else:
        item["status"] = "partial" if (item.get("ig_media_id") or item.get("threads_id")) else "pending"
        item["last_error"] = " | ".join(f"{k}: {v}" for k, v in errors.items()) or "남은 단계 대기"
    if not dry:
        save_queue(q)
    if errors:
        raise RuntimeError(item["last_error"])


def late_hours(item):
    return (now() - datetime.fromisoformat(item["publish_at"])).total_seconds() / 3600


SLOTS = json.loads((ROOT / "brand.json").read_text(encoding="utf-8"))["schedule"]["publish_windows_kst"]
STOCK_SLOTS = ("am",)   # 비상 재고(캐러셀)는 아침 칸만 메운다. 릴스 칸은 비면 빈 채로 둔다(2026-12-18)


def slot_key(item):
    """칸 이름(YYYY-MM-DD-am|pm). 비상 재고로 채운 편은 slot_key 필드에 있다."""
    if item.get("slot_key"):
        return item["slot_key"]
    i = item.get("id", "")
    if i.startswith("NB") and len(i) >= 13 and i[2:10].isdigit():
        return f"{i[2:6]}-{i[6:8]}-{i[8:10]}-{i.split('-')[-1]}"
    return ""


def fill_from_stock(q, dry):
    """지금 열린 창(am/pm)의 칸이 대기열에 아예 없으면 비상 재고 한 편을 그 칸으로 돌린다."""
    t = now()
    for slot, (lo, hi) in SLOTS.items():
        if slot not in STOCK_SLOTS:
            continue
        start = datetime.fromisoformat(f"{t:%Y-%m-%d}T{lo}:00+09:00")
        end = datetime.fromisoformat(f"{t:%Y-%m-%d}T{hi}:00+09:00")
        if not (start + timedelta(minutes=STOCK_GRACE_MIN) <= t <= end + timedelta(hours=MAX_LATE_HOURS)):
            continue
        key = f"{t:%Y-%m-%d}-{slot}"
        if any(slot_key(i) == key for i in q["items"]):
            return None  # 제작된 편(또는 수동 처리 중인 편)이 있으면 손대지 않음
        stock = [i for i in q["items"] if i.get("status") == "stock" and approval_ok(i)]
        if not stock:
            log("stock_empty", slot=key)
            print(f"[경고] {key} 칸이 비었는데 승인된 비상 재고가 없습니다")
            return None
        it = stock[0]
        it.update(status="pending", slot_key=key, slot=slot, stock_used=True,
                  publish_at=t.replace(microsecond=0).isoformat())
        log("stock_used", id=it["id"], slot=key)
        print(f"{key} 칸이 비어 비상 재고 {it['id']}로 채웁니다")
        if not dry:
            save_queue(q)
        return it
    return None


def due_items(q):
    t = now()
    out = []
    for it in q["items"]:
        if it.get("status") not in ("pending", "partial") or not approval_ok(it):
            continue
        at = datetime.fromisoformat(it["publish_at"])
        if at <= t:
            posted = it.get("ig_media_id") or it.get("threads_id")
            if not posted and t - at > timedelta(hours=MAX_LATE_HOURS):
                it["status"] = "missed"
                log("missed", id=it["id"], publish_at=it["publish_at"])
                continue
            if posted and t - at > timedelta(hours=RETRY_HOURS):
                it["status"] = "partial_done"   # 한쪽만 올라간 채 마감(다시 시도하지 않음)
                log("partial_done", id=it["id"], error=it.get("last_error", ""))
                continue
            out.append(it)
    return out


def sleep_until_next(q):
    """GitHub 예약 실행이 빠져도 게시되게, 이 PC의 Windows 작업이 미리 띄운 실행이 쓰는 대기.
    오늘 아직 오지 않은 승인 편의 게시 시각, 또는 비어 있는 칸이 비상 재고로 채워질 시각
    (창 시작 + STOCK_GRACE_MIN) 중 가장 이른 때까지 잔다(최대 MAX_WAIT_ONLY_MIN).
    워크플로는 깬 뒤 git pull로 최신 대기열을 받고 나서 보통 실행을 한다."""
    t = now()
    today = f"{t:%Y-%m-%d}"
    targets = [datetime.fromisoformat(i["publish_at"]) for i in q["items"]
               if i.get("status") == "pending" and approval_ok(i)
               and i.get("publish_at", "")[:10] == today]
    for slot, (lo, _hi) in SLOTS.items():
        if slot not in STOCK_SLOTS:
            continue
        key = f"{today}-{slot}"
        if not any(slot_key(i) == key for i in q["items"]):
            targets.append(datetime.fromisoformat(f"{today}T{lo}:00+09:00")
                           + timedelta(minutes=STOCK_GRACE_MIN, seconds=30))
    targets = sorted(x for x in targets if x > t)
    if not targets:
        print("오늘 더 기다릴 게시 없음")
        return
    sec = (targets[0] - t).total_seconds()
    if sec > MAX_WAIT_ONLY_MIN * 60:
        print(f"다음 게시 {targets[0]:%H:%M}는 너무 멀어 기다리지 않음")
        return
    print(f"{targets[0]:%H:%M}까지 {int(sec // 60)}분 기다립니다")
    time.sleep(sec + 5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--wait-only", action="store_true",
                    help="다음 게시 시각(또는 빈 칸을 비상 재고로 채울 시각)까지 기다리기만 하고 끝냄")
    ap.add_argument("--item")
    ap.add_argument("--probe-reel", help="릴스 항목 ID 또는 저장소 안 mp4 경로: 영상 처리만 시험하고 게시하지 않음")
    a = ap.parse_args()
    load_env_file()

    if a.check:  # 플랫폼마다 따로 점검해서 하나가 안 돼도 나머지 결과를 보여 준다
        ok = True
        for key, name in (("instagram", "인스타"), ("threads", "쓰레드")):
            if not PLATFORMS.get(key, True):
                print(f"{name}: 꺼 둠(brand.json platforms) — 점검 생략")
                continue
            try:
                if key == "instagram":
                    ig, uid = instagram()
                    me = ig.call("GET", uid, fields="username")
                else:
                    me = Api(TH, "THREADS_TOKEN_NEXTBITE").call("GET", "me", fields="id,username")
                print(f"{name} 연결 정상: @{me.get('username')}")
            except RuntimeError as e:
                ok = False
                print(f"{name} 연결 실패: {e}")
        base_url = env("MEDIA_BASE_URL")
        print(f"MEDIA_BASE_URL: {'있음' if base_url else '없음'}")
        sys.exit(0 if ok and base_url else 1)

    q = load_queue()
    if a.probe_reel:   # 릴스 영상 주소가 인스타에서 처리되는지 시험(컨테이너만 만들고 게시하지 않음)
        it = next((i for i in q["items"] if i["id"] == a.probe_reel), None)
        if it is None and a.probe_reel.endswith(".mp4"):   # 저장소에 올라간 영상 경로로도 시험 가능
            it = {"id": "probe", "kind": "reel", "files": [a.probe_reel], "caption": "시험(게시 안 함)"}
        if not it or it.get("kind") != "reel":
            sys.exit(f"[중단] 릴스 항목 {a.probe_reel} 없음")
        ig, uid = instagram()
        cid = reel_container(ig, uid, it, False)
        print(f"릴스 처리 완료(게시 안 함): 컨테이너 {cid} — 24시간 뒤 자동 만료")
        return
    if a.wait_only:
        sleep_until_next(q)
        return
    if a.item:
        items = [i for i in q["items"] if i["id"] == a.item]
        if not items or not approval_ok(items[0]):
            sys.exit(f"[중단] {a.item} 항목이 없거나 승인 전(또는 승인 뒤 바뀜)입니다")
    else:
        if a.wait and not due_items(q):
            # 지금 올릴 것이 없을 때만, 오늘 아직 오지 않은 가장 이른 시각까지 기다린다
            # (실패로 남은 지난 항목 때문에 안 기다리고 끝나서 저녁 편을 놓치는 일 방지)
            later = [datetime.fromisoformat(i["publish_at"]) for i in q["items"]
                     if i.get("status") == "pending" and approval_ok(i)
                     and i["publish_at"][:10] == now().strftime("%Y-%m-%d")
                     and datetime.fromisoformat(i["publish_at"]) > now()]
            if later:
                at = min(later)
                sec = (at - now()).total_seconds()
                if 0 < sec <= MAX_WAIT_MIN * 60:
                    print(f"{at:%H:%M}까지 {int(sec // 60)}분 기다립니다")
                    time.sleep(sec)
        fill_from_stock(q, a.dry_run)
        items = due_items(q)[:1]  # 실행 1회에 1편만(아침·저녁 편은 각자 실행에서)
        if not a.dry_run:
            save_queue(q)
    if not items:
        print("올릴 항목 없음")
        return
    failed = False
    for it in items:
        try:
            publish(it, q, a.dry_run)
        except RuntimeError:
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
