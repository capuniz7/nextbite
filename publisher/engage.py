"""Nextbite 댓글·DM 응대 입출력 도구. (분류·답장 문구는 Claude 예약 작업이 정한다)

  sync : 최근 게시물의 인스타 댓글, 쓰레드 답글, 인스타 DM 중 새 것만 engage/inbox.json에 쌓는다.
  send : engage/outbox.json에서 status=ready 인 항목을 보낸다(사이에 20~90초 무작위 간격).
         action=escalate 항목은 보내지 않고 reports/보고_YYYYMMDD.md에 원문 그대로 적는다.

outbox 항목 예
  {"key": "ig_comment:1789...", "action": "reply", "text": "...", "status": "ready"}
  {"key": "ig_dm:aWdf...", "action": "dm", "text": "...", "status": "ready"}
  {"key": "ig_comment:1790...", "action": "escalate", "reason": "협찬 문의", "status": "ready"}
  {"key": "th_reply:1801...", "action": "skip", "status": "ready"}

사용법
  python publisher/engage.py sync
  python publisher/engage.py send [--dry-run]
"""

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish import IG, TH, Api, load_env_file, log, now  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BOX = ROOT / "engage"
INBOX, OUTBOX, SEEN = BOX / "inbox.json", BOX / "outbox.json", BOX / "seen.json"
REPORTS = ROOT / "reports"
MAX_SEND_PER_RUN = 20
RECENT_POSTS = 7


def jload(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def jsave(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --- 받기 -------------------------------------------------------------------
def sync_instagram(ig, me, seen, new):
    uid, myname = me.get("user_id") or me["id"], me.get("username")
    media = ig.call("GET", f"{uid}/media", fields="id,permalink,timestamp", limit=RECENT_POSTS).get("data", [])
    for m in media:
        comments = ig.call("GET", f"{m['id']}/comments",
                           fields="id,text,username,timestamp,replies{id,username}", limit=50).get("data", [])
        for c in comments:
            key = f"ig_comment:{c['id']}"
            if key in seen or c.get("username") == myname:
                continue
            answered = any(r.get("username") == myname for r in c.get("replies", {}).get("data", []))
            if answered:
                seen[key] = "answered_before"
                continue
            new.append({"key": key, "platform": "instagram", "kind": "comment", "author": c.get("username"),
                        "text": c.get("text", ""), "ts": c.get("timestamp"), "post_url": m.get("permalink")})


def sync_instagram_dm(ig, me, seen, new):
    """인스타 DM. 앱에 instagram_business_manage_messages 권한이 있어야 한다(없으면 건너뜀)."""
    try:
        convs = ig.call("GET", "me/conversations", platform="instagram",
                        fields="id,messages.limit(5){id,message,from,created_time}").get("data", [])
    except RuntimeError as e:
        print(f"[DM 건너뜀] {e}")
        return
    my_id = str(me.get("user_id") or me["id"])
    for cv in convs:
        for msg in cv.get("messages", {}).get("data", []):
            sender = msg.get("from", {})
            key = f"ig_dm:{msg['id']}"
            if key in seen or str(sender.get("id")) == my_id:
                continue
            new.append({"key": key, "platform": "instagram", "kind": "dm", "author": sender.get("username"),
                        "author_id": sender.get("id"), "text": msg.get("message", ""), "ts": msg.get("created_time")})


def sync_threads(th, seen, new):
    me = th.call("GET", "me", fields="id,username")
    posts = th.call("GET", "me/threads", fields="id,permalink,timestamp", limit=RECENT_POSTS).get("data", [])
    for p in posts:
        replies = th.call("GET", f"{p['id']}/replies", fields="id,text,username,timestamp").get("data", [])
        for r in replies:
            key = f"th_reply:{r['id']}"
            if key in seen or r.get("username") == me.get("username"):
                continue
            new.append({"key": key, "platform": "threads", "kind": "reply", "author": r.get("username"),
                        "text": r.get("text", ""), "ts": r.get("timestamp"), "post_url": p.get("permalink"),
                        "reply_to": r["id"]})


def cmd_sync():
    seen = jload(SEEN, {})
    inbox = jload(INBOX, {"items": []})
    pending = {i["key"] for i in inbox["items"]}
    new = []
    if os.environ.get("IG_TOKEN_NEXTBITE"):
        ig = Api(IG, "IG_TOKEN_NEXTBITE")
        me = ig.call("GET", "me", fields="user_id,username")
        sync_instagram(ig, me, seen, new)
        sync_instagram_dm(ig, me, seen, new)
    if os.environ.get("THREADS_TOKEN_NEXTBITE"):
        sync_threads(Api(TH, "THREADS_TOKEN_NEXTBITE"), seen, new)
    new = [n for n in new if n["key"] not in pending]
    inbox["items"].extend(new)
    inbox["synced_at"] = now().isoformat(timespec="seconds")
    jsave(INBOX, inbox)
    log("engage_sync", new=len(new))
    print(f"새 댓글·DM {len(new)}건 (대기 {len(inbox['items'])}건)")


# --- 보내기 ------------------------------------------------------------------
def report_escalation(entry, src):
    REPORTS.mkdir(exist_ok=True)
    p = REPORTS / f"보고_{now():%Y%m%d}.md"
    head = "" if p.exists() else f"# Nextbite 직접 확인 필요 ({now():%Y-%m-%d})\n\n답하지 않고 원문 그대로 남깁니다.\n"
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{head}\n## {entry.get('reason', '확인 필요')} · {src.get('platform')} {src.get('kind')}\n"
                f"- 보낸 사람: @{src.get('author')}\n- 시각: {src.get('ts')}\n- 게시물: {src.get('post_url', '-')}\n"
                f"- 원문:\n\n> " + (src.get("text") or "").replace("\n", "\n> ") + "\n")


def cmd_send(dry):
    inbox = jload(INBOX, {"items": []})
    by_key = {i["key"]: i for i in inbox["items"]}
    outbox = jload(OUTBOX, {"items": []})
    seen = jload(SEEN, {})
    ig = th = None
    sent = 0
    for e in outbox["items"]:
        if e.get("status") != "ready":
            continue
        src = by_key.get(e["key"], {})
        try:
            if e["action"] == "escalate":
                if dry:
                    print(f"  [시험] 보고에 원문 기록: {e['key']} ({e.get('reason', '')})")
                else:
                    report_escalation(e, src)
            elif e["action"] == "skip":
                pass
            else:
                if sent >= MAX_SEND_PER_RUN:
                    break
                if sent:
                    time.sleep(0 if dry else random.randint(20, 90))
                kind, obj_id = e["key"].split(":", 1)
                if kind == "ig_comment" and e["action"] == "reply":
                    ig = ig or Api(IG, "IG_TOKEN_NEXTBITE", dry)
                    ig.call("POST", f"{obj_id}/replies", message=e["text"])
                elif kind == "ig_comment" and e["action"] == "dm":  # 댓글 단 사람에게 비공개 답장(1회)
                    ig = ig or Api(IG, "IG_TOKEN_NEXTBITE", dry)
                    ig.call("POST", "me/messages", recipient=json.dumps({"comment_id": obj_id}),
                            message=json.dumps({"text": e["text"]}))
                elif kind == "ig_dm":
                    ig = ig or Api(IG, "IG_TOKEN_NEXTBITE", dry)
                    ig.call("POST", "me/messages", recipient=json.dumps({"id": src["author_id"]}),
                            message=json.dumps({"text": e["text"]}))
                elif kind == "th_reply":
                    th = th or Api(TH, "THREADS_TOKEN_NEXTBITE", dry)
                    cid = th.call("POST", "me/threads", media_type="TEXT", text=e["text"], reply_to_id=obj_id)["id"]
                    th.wait_ready(cid, 60, field="status")
                    th.call("POST", "me/threads_publish", creation_id=cid)
                else:
                    raise RuntimeError(f"알 수 없는 조합 {kind}/{e['action']}")
                sent += 1
            e["status"] = "done"
            e["done_at"] = now().isoformat(timespec="seconds")
            seen[e["key"]] = e["action"]
        except Exception as ex:  # 한 건 실패가 나머지를 막지 않게
            e["status"] = "error"
            e["error"] = str(ex)[:300]
            log("engage_error", key=e["key"], error=str(ex)[:300])
    if dry:
        print(f"[시험] 보낼 것 {sent}건 — 저장하지 않음")
        return
    done = {k for k, v in seen.items()}
    inbox["items"] = [i for i in inbox["items"] if i["key"] not in done]
    outbox["items"] = [e for e in outbox["items"] if e.get("status") != "done"]
    jsave(INBOX, inbox)
    jsave(OUTBOX, outbox)
    jsave(SEEN, seen)
    log("engage_send", sent=sent)
    print(f"보냄 {sent}건")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sync", "send"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    load_env_file()
    cmd_sync() if a.cmd == "sync" else cmd_send(a.dry_run)


if __name__ == "__main__":
    main()
