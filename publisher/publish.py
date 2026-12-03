"""Nextbite 자동 게시: 인스타 캐러셀 → 쓰레드 글(이미지 2장) → 쓰레드 첫 답글(인스타·노션 링크).

queue.json에서 승인됐고 게시 시각이 지난 항목 하나를 올린다(하루 2편: 아침 am · 저녁 pm, 실행 1회에 1편).
단계별로 결과를 queue.json에 적어 두므로, 중간에 실패해도 다음 실행은 남은 단계만 한다.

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
MAX_LATE_HOURS = 4          # 예정보다 4시간 넘게 밀리면 올리지 않고 missed 처리(아침 콘텐츠라서)
MAX_WAIT_MIN = 150          # --wait로 기다리는 최대 시간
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


# --- 단계 -------------------------------------------------------------------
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
    urls = [media_url(f) for f in item["threads_files"]]
    check_urls(urls, dry)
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
    th = Api(TH, "THREADS_TOKEN_NEXTBITE", dry)
    lines = [item.get("threads_reply_intro") or "오늘 자료 전체는 여기 있어요 👇"]
    if item.get("ig_permalink"):
        lines.append(f"📸 인스타 카드뉴스: {item['ig_permalink']}")
    lines.append(f"📒 노션 실전 가이드: {item['notion_url']}")
    if item.get("pickle"):
        lines.append(f"🎟️ 제가 쓰는 AI 비서 피클 초대장: {item['pickle']}")
    text = "\n".join(lines)
    if len(text) > 500:
        raise RuntimeError(f"쓰레드 답글이 500자를 넘습니다({len(text)}자)")
    cid = th.call("POST", "me/threads", media_type="TEXT", text=text, reply_to_id=item["threads_id"])["id"]
    th.wait_ready(cid, 60, field="status")
    rid = th.call("POST", "me/threads_publish", creation_id=cid)["id"]
    item["threads_reply_id"] = rid
    log("threads_replied", id=item["id"], reply=rid)
    print("  쓰레드 첫 답글 완료")


def publish(item, q, dry):
    print(f"[{item['id']}] {item.get('title', '')}")
    for step in (step_instagram, step_threads, step_threads_reply):
        try:
            step(item, dry)
        except Exception as e:
            item["last_error"] = f"{step.__name__}: {e}"
            if not dry:
                save_queue(q)
            log("error", id=item["id"], step=step.__name__, error=str(e))
            raise
        if not dry:
            save_queue(q)
    item["status"] = "published"
    item.pop("last_error", None)
    item["published_at"] = now().isoformat(timespec="seconds")
    if not dry:
        save_queue(q)


def due_items(q):
    t = now()
    out = []
    for it in q["items"]:
        if it.get("status") not in ("pending", "partial") or not it.get("approved"):
            continue
        at = datetime.fromisoformat(it["publish_at"])
        if at <= t:
            if t - at > timedelta(hours=MAX_LATE_HOURS) and not it.get("ig_media_id"):
                it["status"] = "missed"
                log("missed", id=it["id"], publish_at=it["publish_at"])
                continue
            out.append(it)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--item")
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
    if a.item:
        items = [i for i in q["items"] if i["id"] == a.item]
        if not items or not items[0].get("approved"):
            sys.exit(f"[중단] {a.item} 항목이 없거나 승인 전입니다")
    else:
        if a.wait and not due_items(q):
            # 지금 올릴 것이 없을 때만, 오늘 아직 오지 않은 가장 이른 시각까지 기다린다
            # (실패로 남은 지난 항목 때문에 안 기다리고 끝나서 저녁 편을 놓치는 일 방지)
            later = [datetime.fromisoformat(i["publish_at"]) for i in q["items"]
                     if i.get("status") == "pending" and i.get("approved")
                     and i["publish_at"][:10] == now().strftime("%Y-%m-%d")
                     and datetime.fromisoformat(i["publish_at"]) > now()]
            if later:
                at = min(later)
                sec = (at - now()).total_seconds()
                if 0 < sec <= MAX_WAIT_MIN * 60:
                    print(f"{at:%H:%M}까지 {int(sec // 60)}분 기다립니다")
                    time.sleep(sec)
        items = due_items(q)[:1]  # 실행 1회에 1편만(아침·저녁 편은 각자 실행에서)
        if not a.dry_run:
            save_queue(q)
    if not items:
        print("올릴 항목 없음")
        return
    for it in items:
        publish(it, q, a.dry_run)


if __name__ == "__main__":
    main()
