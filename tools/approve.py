"""운영자 승인 기록(2026-12-15 사용자 제작 기준: 초안 제출 → 운영자 승인 → 게시).

운영자(사용자)가 채팅에서 그 편을 승인한다고 말한 뒤에만 실행한다. 제작 작업이 스스로 실행하지 않는다.
승인할 때 문구·이미지의 지문(approved_hash)을 남기고, publish.py는 지문이 맞는 편만 올린다.
승인 뒤 문구·이미지를 고치면 지문이 달라져 게시되지 않으므로 다시 승인받아야 한다.

사용법
  python tools/approve.py                                   승인 기다리는 편 목록
  python tools/approve.py NB20261216-am --note "12/16 07:40 채팅 승인"   승인
  python tools/approve.py NB20261216-am --revoke            승인 취소
승인·취소 뒤 queue.json을 commit·push 해야 게시 작업(GitHub)이 본다.
"""

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "publisher" / "queue.json"
spec = importlib.util.spec_from_file_location("publish", ROOT / "publisher" / "publish.py")
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)
KST = timezone(timedelta(hours=9))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("item", nargs="?")
    ap.add_argument("--note", help="운영자가 승인한 말과 시각(기록용, 필수)")
    ap.add_argument("--revoke", action="store_true")
    a = ap.parse_args()
    q = json.loads(QUEUE.read_text(encoding="utf-8"))

    if not a.item:
        waiting = [i for i in q["items"] if i.get("status") in ("pending", "stock") and not publish.approval_ok(i)]
        if not waiting:
            print("승인 기다리는 편 없음")
        for i in waiting:
            why = "승인 뒤 바뀜" if i.get("approved_hash") else "승인 전"
            print(f"{i['id']}  {i.get('publish_at') or '(비상 재고)'}  {why}  {i.get('title', '')}")
        return

    it = next((i for i in q["items"] if i["id"] == a.item), None)
    if not it:
        sys.exit(f"[중단] {a.item} 이 대기열에 없습니다")
    if it.get("status") not in ("pending", "stock", "partial"):
        sys.exit(f"[중단] {a.item} 은 상태가 {it.get('status')} 라 승인을 바꾸지 않습니다")
    if a.revoke:
        for k in ("approved_hash", "approved_at", "approved_note"):
            it.pop(k, None)
        it["approved"] = False
        print(f"{a.item} 승인 취소")
    else:
        if not a.note:
            sys.exit("[중단] --note 에 운영자가 승인한 말과 시각을 적으세요(운영자 승인 없이는 실행하지 않습니다)")
        missing = [f for f in it.get("files", []) + it.get("threads_files", []) if not (ROOT / f).exists()]
        if missing:
            sys.exit(f"[중단] 이미지 없음: {', '.join(missing)}")
        it.update(approved=True, approved_hash=publish.content_hash(it),
                  approved_at=datetime.now(KST).isoformat(timespec="seconds"), approved_note=a.note)
        it.pop("last_error", None)
        print(f"{a.item} 승인 · 게시 예정 {it.get('publish_at') or '(비상 재고)'}")
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
