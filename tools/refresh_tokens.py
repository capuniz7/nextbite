"""인스타·쓰레드 장기 토큰 연장. 새 토큰은 화면에 찍지 않고 --out 폴더의 파일(ig, threads)에만 쓴다."""

import argparse
import os
import sys
from pathlib import Path

import requests

TARGETS = [
    ("ig", "IG_TOKEN_NEXTBITE", "https://graph.instagram.com/refresh_access_token", "ig_refresh_token"),
    ("threads", "THREADS_TOKEN_NEXTBITE", "https://graph.threads.net/refresh_access_token", "th_refresh_token"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = Path(ap.parse_args().out)
    failed = False
    for name, env, url, grant in TARGETS:
        token = os.environ.get(env, "").strip().strip("﻿").strip()
        if not token:
            print(f"{name}: 토큰 없음, 건너뜀")
            continue
        if name == "ig" and token.startswith("EAA"):
            print("ig: 시스템 사용자 토큰(만료 없음) — 연장 불필요, 건너뜀")
            continue
        r = requests.get(url, params={"grant_type": grant, "access_token": token}, timeout=60)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or "access_token" not in body:
            print(f"{name}: 연장 실패 {r.status_code} {body.get('error', {}).get('message', '')}")
            failed = True
            continue
        (out / name).write_text(body["access_token"], encoding="utf-8")
        print(f"{name}: 연장 완료, 남은 기간 약 {int(body.get('expires_in', 0)) // 86400}일")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
