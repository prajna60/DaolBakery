# 인수인계 노트 (2026-12-15 작성)

새 세션에서 이어 작업할 때 가장 먼저 읽는 문서. 코드·git 이력에서 읽어낸 사실만 적었고, **확인 필요**로 표시한 항목은 이전 세션의 대화에서만 알 수 있어 검증하지 못한 것이다.

## 1. 현재 상태

- 브랜치 `main`, 원격 `origin = github.com/prajna60/DaolBakery`. 마지막 커밋 `98eba13` (시연 스크립트). 작업 트리는 깨끗하다(추적 파일 변경 없음).
- `feat/lite-mes` 브랜치를 main 에 병합 완료(`cf3b6b8`): **Lite MES 1차 구현 완료**. 계획서 Task 1~14 전부 구현.
- 테스트: `.venv312/bin/python -m pytest -q` → **262 passed, 1 deselected**(integration, 2026-12-21 확인). PostgreSQL 이 떠 있어야 한다.
- 구현된 기능: 로그인·사용자 관리, 기준정보(품목)·거래처·생산계획 CRUD+엑셀, PLC 생산실적(자동 작업 열기, MES 에서 종료, 수동 등록/수정/삭제, audit), 저울 누적 계량·판정·품질 조회, 실시간 현황(PG NOTIFY → WebSocket), 장비 시뮬레이터, `scripts/demo.sh`, Windows 설치/서비스/백업 스크립트, 개발환경·운영 매뉴얼.

## 2. 정리가 필요한 것 (먼저 확인)

1. **`DaolBakery/` 중첩 폴더 — 무시 처리됨** — 저장소 안에 자체 `.git` 을 가진 사본(HEAD `cf3b6b8`)이 있다. 2026-12-15 에 `.gitignore`(`/DaolBakery/`)에 추가해 추적 대상에서 제외했다(`6d19a3f`). 폴더 자체는 남아 있으며, 필요 없으면 사용자 확인 후 삭제한다.
2. **`.venv` 와 `.venv312`** — `.venv` 는 Python **3.14.4**, `.venv312` 는 3.12. 프로젝트는 `>=3.12`, 문서·`requirements.lock.txt` 는 3.12 기준. `scripts/demo.sh` 와 `docs/개발환경.md` 는 `.venv` 를 쓰고, 이번 테스트는 `.venv312` 로 통과시켰다. 3.14 `.venv` 에서도 시연·테스트가 되는지, 아니면 demo.sh 를 `.venv312` 로 바꿀지 결정 필요.
3. `config.toml`(gitignored)은 `config.example.toml` 과 동일한 예시 값. 개발은 `config.dev.toml` 사용.

## 3. 알려진 한계·남은 일

- **실장비 미검증**: PLC(Delta DVP16ES2, D1000/D1002 가정)·저울(CAS EC-D) 실제 연결은 해 본 적 없다. PLC 주소 맵, 통신 설정(ASCII/RTU, 속도, 국번), EC-D 출력 포맷(`config.toml [scale] line_regex`)은 **현장에서 확정**해야 한다. 고객에게 받을 자료 목록은 설계서 §9.
- **Windows 설치 미검증**: `install.ps1`·`register-services.ps1`·`backup.ps1` 은 문법 검사만 했다(`tests/test_windows_scripts.py`). 실제 Windows 11 서버 설치 시험은 현장에서.
- 시뮬레이터 포맷은 EC-D 매뉴얼 확인 전의 가정(`ST,GS,+0.0321kg`).
- 비목표(1차 제외): 원재료 입고·재고, 출하·포장 실적, LOT 추적, 원가, ERP 연동, 모바일 앱, 불량 조치 이력 구조화, PLC 쓰기.
- **수정·보완 1차(2026-12-21) 완료** — 요청서 `docs/수정보완요청서.md`, 설계서 `docs/superpowers/specs/2026-12-21-수정보완-design.md`, 계획서 `docs/superpowers/plans/2026-12-21-수정보완.md`(Task 1~12). 거래처 담당자 연락처(마이그레이션 `0002`), id 자동 채번·PLC 제품번호 채움·단위/규격 대문자, 메뉴 개편, 상호 "쁘다마래", 로그인·헤더·푸터·페이지 나누기·버튼 디자인. 테스트 262 passed. 데모 확인 후 보정: 목록 20줄, 글꼴(헤더 22/메뉴 18/본문 16px), 코드 자연 정렬, 로그인 이미지 교체.
- **미확인**: 새 디자인(로그인·헤더·푸터 시계·줄무늬·버튼 효과)은 자동 시험(HTML·CSS 규칙)과 서버 응답만 확인했고 **실제 브라우저로 본 적은 없다** — 첫 시연 때 눈으로 확인하고 색·간격을 손볼 것. 로그인 주황색은 시안 이미지에서 눈대중으로 옮긴 값(`--brand`).

## 4. 주요 설계 결정 (코드만 봐서는 이유가 안 보이는 것)

설계서(`docs/superpowers/specs/2026-12-09-daol-mes-design.md`)에 [결정]/[제안]으로 모두 기록되어 있다. 요점:

- 작업 종료는 **MES 화면 버튼**(결정). HMI 종료 후에도 D1000·D1002 값은 유지, 리셋해야 0. 카운트>0 이 되면 작업 자동 열기, 종료 후 리셋 없이 다시 오르면 그때 값을 baseline 으로 새 작업.
- 종료 전에 카운트가 리셋되거나 제품번호가 바뀌면 직전 작업을 "미종료"로 보존 + 알림. 미등록 PLC 제품번호는 `item_id=None` 작업으로 열고 경고.
- 계량은 생산 작업과 **자동 연결하지 않음**(별개 공정). 계량 묶음은 제품 선택 + 시작/종료 버튼, 판정 기준은 묶음에 스냅샷 저장. 누적 계량 Δ 판정: 노이즈 <0.3×std 무시, 1.6~2.4×std 는 동시 적재 의심(작업자 선택), 0 복귀 ±1g, 2.5kg 초과 경고.
- collector 는 DB 에만 쓰고 `pg_notify`; 웹은 LISTEN → WebSocket. 웹의 종료 요청도 DB 상태 변경으로만 전달.
- 계획 대비 실적은 작업 **시작 날짜** + 제품으로 합산(자정 넘겨도 시작일 귀속).

## 5. 마지막 수정들에서 배운 함정 (git log 의 fix 커밋)

- Windows ProactorEventLoop → psycopg 비동기 LISTEN 불가 → SelectorEventLoop (`77cded0`)
- Python 3.12 에서 `Request` import 누락 NameError (`a55d6da`)
- DB 시간대 고정, 저울 연결 알림, 종료된 작업의 갱신 방지, 계량 시작 중복 방지 (`2be2966`)
- 저울 재시작 기준값, 과부하 경고, 현황 수량 표시, 설정 검증 (`dec4c15`)
- collector 최후 예외 보호·저울 무응답 감지 (`df959c6`), 재시작 기준값 선택·진행중 작업 보호 (`e26fa90`)
- 엑셀 텍스트 안전 처리·KST 파일명 (`c82b54e`)
- 시연 FIFO 는 Windows 드라이브(`/mnt/d`)에 못 만들어 `/tmp` 사용 (`demo.sh`)

## 6. 새 세션 시작 프롬프트 예시

> CLAUDE.md 와 docs/HANDOFF.md 를 읽고, `git log -15` 와 비교해 현황을 한 단락으로 요약해 줘. 그다음 수정·보완 항목은 다음과 같아: …
