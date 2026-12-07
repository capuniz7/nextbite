"""Nextbite 토큰 관리 — 이 PC(회사 PC) 전용, 2026-12-07부터 Nextbite는 이 PC에서만 돈다.

  python tools/token_sync.py --refresh        인스타·쓰레드 60일 토큰 연장 → .env 갱신 → GitHub Secrets 갱신
  python tools/token_sync.py --push IG_TOKEN_NEXTBITE THREADS_TOKEN_NEXTBITE   .env 값을 Secrets로만 올림

- 토큰 값은 화면·로그에 찍지 않는다. 결과는 logs/token-sync.log 에 한 줄씩 남긴다.
- GitHub 인증은 gh 대신 이 PC의 git 자격 증명(capuniz7, Git Credential Manager)을 쓴다.
  저장소 설정 credential.https://github.com.username=capuniz7 이 있어야 회사 계정과 섞이지 않는다.
- 쓰레드 토큰은 발급 24시간이 지나야 연장된다(그 전엔 실패로 남지만 문제없음).
"""

import argparse
import base64
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
LOG = ROOT / "logs" / "token-sync.log"
REPO = "capuniz7/nextbite"
TARGETS = {
    "IG_TOKEN_NEXTBITE": ("https://graph.instagram.com/refresh_access_token", "ig_refresh_token"),
    "THREADS_TOKEN_NEXTBITE": ("https://graph.threads.net/refresh_access_token", "th_refresh_token"),
}


def log(msg):
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(line)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_env():
    env = {}
    for line in ENV.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'").strip("﻿")
    return env


def write_env_value(name, value):
    txt = ENV.read_text(encoding="utf-8-sig")
    if re.search(rf"(?m)^{name}=", txt):
        txt = re.sub(rf"(?m)^{name}=.*$", lambda _: f"{name}={value}", txt)
    else:
        txt = txt.rstrip("\n") + f"\n{name}={value}\n"
    ENV.write_text(txt, encoding="utf-8")


def github_token():
    p = subprocess.run(
        ["git", "credential", "fill"], cwd=ROOT, capture_output=True, text=True, timeout=60,
        input="protocol=https\nhost=github.com\nusername=capuniz7\n\n",
        env={**os.environ, "GCM_INTERACTIVE": "never", "GIT_TERMINAL_PROMPT": "0"},
    )
    m = re.search(r"(?m)^password=(.+)$", p.stdout)
    if not m:
        raise RuntimeError("GitHub 자격 증명(capuniz7)을 못 읽음 — 이 PC에서 git push 한 번으로 로그인 확인 필요")
    return m.group(1).strip()


def push_secret(name, value, gh):
    from nacl import encoding, public  # pip install pynacl
    h = {"Authorization": f"Bearer {gh}", "Accept": "application/vnd.github+json"}
    base = f"https://api.github.com/repos/{REPO}/actions/secrets"
    key = requests.get(base + "/public-key", headers=h, timeout=30).json()
    box = public.SealedBox(public.PublicKey(key["key"].encode(), encoding.Base64Encoder()))
    enc = base64.b64encode(box.encrypt(value.encode())).decode()
    r = requests.put(f"{base}/{name}", headers=h, json={"encrypted_value": enc, "key_id": key["key_id"]}, timeout=30)
    if r.status_code not in (201, 204):
        raise RuntimeError(f"Secret {name} 올리기 실패 {r.status_code}")
    log(f"{name}: GitHub Secret 갱신")


def refresh(env):
    """연장에 성공한 이름 목록을 돌려준다. 실패가 있으면 ok=False."""
    done, ok = [], True
    for name, (url, grant) in TARGETS.items():
        token = env.get(name, "")
        if not token:
            log(f"{name}: 비어 있음, 건너뜀")
            continue
        if token.startswith("EAA"):
            log(f"{name}: 시스템 사용자 토큰(만료 없음), 건너뜀")
            continue
        r = requests.get(url, params={"grant_type": grant, "access_token": token}, timeout=60)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or "access_token" not in body:
            log(f"{name}: 연장 실패 {r.status_code} {body.get('error', {}).get('message', '')}")
            ok = False
            continue
        write_env_value(name, body["access_token"])
        log(f"{name}: 연장 완료, 남은 기간 약 {int(body.get('expires_in', 0)) // 86400}일 (.env 갱신)")
        done.append(name)
    return done, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--push", nargs="*", default=[])
    a = ap.parse_args()
    if not ENV.exists():
        sys.exit("[중단] .env 없음")
    ok = True
    names = list(a.push)
    if a.refresh:
        done, ok = refresh(read_env())
        names += done
    if names:
        env, gh = read_env(), github_token()
        for n in dict.fromkeys(names):
            if not env.get(n):
                log(f"{n}: .env 값 없음, 올리지 않음")
                ok = False
                continue
            try:
                push_secret(n, env[n], gh)
            except Exception as e:  # noqa: BLE001
                log(f"{n}: {e}")
                ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
