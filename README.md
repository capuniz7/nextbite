# Nextbite 자동 운영 (@nextbite.kr)

최신 AI 뉴스를 가장 빠르게 — 인스타그램·쓰레드 카드뉴스 자동 게시 도구(하루 2편).
이 저장소는 카드 이미지를 공개 주소로 넘기기 위해 공개되어 있다. 토큰은 GitHub Secrets에만 있다.

## 하루 흐름
| 시각 | 누가 | 무엇 |
|---|---|---|
| 이틀마다 10시대 | 로컬 기획 작업 | 다음 2일 × 하루 2편 = 4칸(형식·독자 고민)만 노션 보드에 |
| 저녁 편 당일 13시대 · 아침 편 전날 17시대 | 로컬 제작 작업(편마다 1번) | 최근 24시간 AI 소식으로 주제 확정 → 노션 가이드 페이지 → deck.json → 카드 렌더·검사 → 대기열 → push |
| 08:40~09:30 / 20:40~21:30 무작위 | GitHub Actions `publish.yml`(30분마다 확인) | 인스타 캐러셀 5장·쓰레드(표지·요약 2장 + 훅)를 따로 시도 → 쓰레드 첫 답글(인스타·노션 링크). 칸이 비면 창 시작 20분 뒤 비상 재고(`content/_stock-NN`, status stock)로 대체. 3시간 넘게 못 올리면 missed |
| 하루 3회 이상 불규칙 | 모바일 비서(사람 확인) | 댓글·DM 자료 링크·쓰레드 답글 / 광고·협찬·항의는 답하지 않고 보고 |
| 매주 월·목 12:40 | 이 PC Windows 작업 「Nextbite 토큰 연장」 → `tools/token_sync.py --refresh` | 인스타·쓰레드 60일 토큰 연장 → `.env`·GitHub Secrets 갱신(gh 대신 git 자격 증명 capuniz7). 결과 `logs/token-sync.log` |

## 폴더
```
brand.json                 색·글꼴·핸들·노션 허브·게시 시간대
render/card_render.py      deck.json → 01~05.png + threads_summary.png + 00_preview.png (넘치면 종료 코드 2)
tools/queue_add.py         검사(금지어·링크·중복 주제·장 구성) + 무작위 게시 시각 + 대기열 추가
tools/refresh_tokens.py    토큰 연장(값은 파일로만)
tools/token_sync.py        토큰 연장 + .env·Secrets 갱신(이 PC 전용, --push 로 새 토큰 올리기)
tools/refresh_local.ps1    (옛 개인 PC용, 2026-12-07부터 안 씀)
publisher/publish.py       게시 (--check / --dry-run / --wait / --item)
publisher/engage.py        댓글·DM 받기(sync)·보내기(send)
publisher/queue.json       게시 대기열 (단계별 결과 기록 → 실패해도 남은 단계만 재시도)
history/topics.json        다룬 주제(30일 중복 금지)
content/YYYY-MM-DD-am|pm/  deck.json(slot: am|pm) + out/*.png  (_sample_1202 = 디자인 확인용)
```
로컬 전용(커밋하지 않음): `.env`, `brand.private.json`(금지어), `prompts/`, `engage/`, `reports/`.

## 직접 돌려 보기
```
python render/card_render.py content/_sample_1202/deck.json
python tools/queue_add.py content/_sample_1202/deck.json --check-only
python publisher/publish.py --dry-run
python publisher/publish.py --check        (.env에 토큰 넣은 뒤)
```

## GitHub Secrets
`IG_TOKEN_NEXTBITE`, `THREADS_TOKEN_NEXTBITE`, `MEDIA_BASE_URL`(`https://raw.githubusercontent.com/<계정>/nextbite/main`)

## 알아둘 한계
- 선팔로우는 자동화하지 않는다(공식 API 없음, 자동 팔로우는 활동 제한 위험). 후보 목록만 만들고 사람이 누른다.
- DM 자동 답장은 메타 앱 메시지 권한 검수 전에는 테스터에게만 동작한다. 그전에는 대댓글로만 응대한다.
- 쓰레드 첫 답글의 링크는 허용, 본문 링크는 검사에서 막는다.
- GitHub 예약 실행은 늦게 뜰 때가 있어 창마다 세 번(08:00·09:00·09:40 / 18:00·19:00·19:40) 시도한다. 실행 1회에 1편만 올리고, 예정보다 4시간 넘게 밀리면 missed로 남긴다.
