"""GitHub 예약 실행이 빠지거나 늦을 때를 대비해, 이 PC가 게시 워크플로를 직접 깨운다.

  python tools/dispatch.py wait   # 다음 게시 시각까지 GitHub에서 기다렸다 게시 (아침 08:20 · 저녁 17:45)
  python tools/dispatch.py run    # 지금 시각이 지난 편 게시·빈 칸 비상 재고 채우기 (아침 09:45)

Windows 작업 「Nextbite 게시 깨우기 …」가 prompts/dispatch_*.cmd 로 부른다.
GitHub 토큰은 git 자격 증명(capuniz7)에서 꺼내 쓰고 출력하지 않는다. 기록은 logs/dispatch.log.
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REPO = "capuniz7/nextbite"
LOG = ROOT / "logs" / "dispatch.log"


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    line = f"{datetime.now():%Y-%m-%dT%H:%M:%S} {msg}"
    print(line)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def github_token():
    out = subprocess.run(
        ["git", "credential", "fill"], input="protocol=https\nhost=github.com\nusername=capuniz7\n\n",
        capture_output=True, text=True, timeout=30, cwd=ROOT,
        env={**__import__("os").environ, "GCM_INTERACTIVE": "never", "GIT_TERMINAL_PROMPT": "0"})
    for ln in out.stdout.splitlines():
        if ln.startswith("password="):
            return ln.split("=", 1)[1]
    raise RuntimeError("git 자격 증명에서 GitHub 토큰을 못 찾음")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode not in ("run", "wait", "check"):
        sys.exit("mode는 run / wait / check")
    try:
        r = requests.post(
            f"https://api.github.com/repos/{REPO}/actions/workflows/publish.yml/dispatches",
            headers={"Authorization": f"Bearer {github_token()}", "Accept": "application/vnd.github+json"},
            json={"ref": "main", "inputs": {"mode": mode}}, timeout=30)
        if r.status_code == 204:
            log(f"{mode}: 게시 워크플로 깨움")
        else:
            log(f"{mode}: 실패 {r.status_code} {r.text[:200]}")
            sys.exit(1)
    except Exception as e:  # noqa: BLE001 — 작업 스케줄러 기록용
        log(f"{mode}: 실패 {type(e).__name__} {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
