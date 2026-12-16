# Nextbite 자동 운영 (@nextbite.kr)

어제오늘 나온 AI 소식을 한국 기준으로 — 인스타그램·쓰레드 카드뉴스 게시 도구(하루 1건, 아침 9시, 제작 작업이 검사·자체 점검 후 스스로 승인해 게시 — 2026-12-16 사용자).
이 저장소는 카드 이미지를 공개 주소로 넘기기 위해 공개되어 있다. 토큰은 GitHub Secrets에만 있다.

## 하루 흐름
| 시각 | 누가 | 무엇 |
|---|---|---|
| 게시 당일 아침(05:00~09:05) | 제작 작업 | 어제~오늘 AI 소식으로 초안(deck.json·카드 5~10장 렌더·검사) → 대기열(`queue_add.py`, `--approve` 금지) → 자체 점검 통과 시 `tools/approve.py ID --note …`로 스스로 승인 → push |
| 승인 즉시 | 제작 작업 자체 승인(2026-12-16 사용자: 사람 승인 필요 없음) | 승인 지문(문구·이미지) 기록. 승인 뒤 바뀐 편은 게시되지 않음(재승인 필요) |
| 09:03~09:18 무작위 | GitHub Actions `publish.yml` | 승인된 편만 인스타 캐러셀 5~10장·쓰레드(표지·요약 2장 + 본문) → 쓰레드 첫 답글(노션 자료 링크). 비상 재고도 승인된 것만. 3시간 넘게 못 올리면 missed |
| 하루 3회 이상 불규칙 | 모바일 비서(사람 확인) | 댓글 키워드 '가이드' → DM 자료 링크·쓰레드 답글 / 광고·협찬·항의는 답하지 않고 보고 |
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
content/YYYY-MM-DD-am/  deck.json(slot: am) + out/*.png  (_sample_1202 = 디자인 확인용)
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
