# 쁘다마래 Lite MES (구 가명: 다올베이커리) — Claude 작업 안내

PLC(포앙기 소분 카운트)와 전자저울(완제품 중량)을 자동 수집해 생산실적·중량 품질을 보여 주는 1인용 로컬 웹 MES.
화면 문구와 문서는 **한국어**. 코드 식별자·DB 코드값은 영문(`running`, `pass` 등), 화면에서 한국어 라벨로 변환(`labels.py`).

먼저 읽을 것: `docs/HANDOFF.md`(현황·남은 일) → `docs/superpowers/specs/2026-12-09-daol-mes-design.md`(설계서, [결정]/[제안] 표기) → `docs/superpowers/plans/2026-12-09-daol-mes.md`(Task 1~14 계획, 전부 완료).

## 구조

- `src/daol_mes/web/` FastAPI + Jinja2 + htmx. `routes/`(화면별), `realtime.py`(PG LISTEN → WebSocket 허브), `deps.py`, `paging.py`(목록 20줄 페이지 나누기, 템플릿 `_pager.html`)
- `src/daol_mes/collector/` 장비 수집 프로세스(`python -m daol_mes.collector`). `plc_worker.py`, `scale_worker.py` 스레드
- `src/daol_mes/devices/` `*_logic.py` = 장비·DB와 분리된 **순수 로직**(작업 판단, 누적 계량 판정), `*_reader.py` = Modbus/시리얼 I/O
- `src/daol_mes/services/` `production.py`, `quality.py`, `audit.py`, `notify.py`(pg_notify), `numbering.py`(신규 id = 최대 id + 1)
- `src/daol_mes/models.py`, `migrations/`(Alembic, 현재 `0001_initial`, `0002_partner_contact`), `config.py`, `excel.py`, `timeutil.py`, `sorting.py`(코드 자연 정렬 `natural_key` — 코드 정렬은 SQL `order_by` 대신 이걸 쓴다)
- `sim/plc_sim.py`, `sim/scale_sim.py` 장비 시뮬레이터, `scripts/demo.sh` 시연 일괄 실행, `scripts/windows/*.ps1` 설치·서비스·백업

## 명령

```bash
sudo service postgresql start           # WSL 에서 DB 가 꺼져 있으면
.venv312/bin/python -m pytest -q        # 단위 시험 (시험 DB daol_mes_test 필요). 현재 262 passed
.venv312/bin/python -m pytest -m integration -v   # 시뮬레이터 서브프로세스 통합 시험 (기본 제외)
scripts/demo.sh                         # 시뮬레이터 2 + collector + 웹. 로그인 admin / daol1234, http://localhost:8000
DAOL_MES_CONFIG=config.dev.toml alembic upgrade head
```

- 설정 파일 경로는 환경변수 `DAOL_MES_CONFIG`(기본 `./config.toml`). 개발은 `config.dev.toml`(PLC TCP 5020, 저울 `socket://127.0.0.1:7001`). `config.toml` 은 gitignore.
- 상세는 `docs/개발환경.md`(개발·시뮬레이터), `docs/운영매뉴얼.md`(현장 설치·운영).

## 반드시 지킬 규칙 (설계서·계획서 Global Constraints 요약)

- 시각은 Asia/Seoul. `timeutil.now_kst()` 만 사용, naive datetime 금지(컬럼은 `timestamptz`). DB 세션 시간대도 고정되어 있음.
- 레지스터 주소·COM 포트·임계값 **하드코딩 금지** → `config.toml`.
- MES 는 PLC 에 **쓰지 않는다**(읽기 전용). COM 포트는 collector 만 연다. 웹은 장비에 직접 접근하지 않고 DB 상태만 바꾼다.
- 실적 수량 = (현재 카운트 − baseline) × `pieces_per_cycle`. 계량 합격 ⇔ `std − tol_lower ≤ w ≤ std + tol_upper`, 미달/초과 = 불량(폐기).
- 기준정보·거래처는 참조되면 삭제 대신 `active=False`. 실적 수정·삭제는 `audit_logs` 에 before/after 기록.
- 권한: `admin` 전체+사용자 관리, `operator` 사용자 관리 제외 전체.
- 외부 CDN 금지(공방 PC 는 인터넷이 없을 수 있음). htmx·Chart.js 는 `static/vendor/` 에 포함.
- 장애·재시작 때 실적·계량 데이터가 소리 없이 사라지면 안 된다(설계서 반목표).
- **Windows 에서 웹은 `--loop asyncio:SelectorEventLoop` 로 실행**(기본 Proactor 에서는 psycopg 비동기 LISTEN 이 안 되어 실시간 갱신이 멈춤). 서비스 등록 스크립트에 이미 반영됨 — 지우지 말 것.
- 엑셀 출력은 텍스트 안전 처리(수식 주입 방지)와 KST 파일명을 이미 적용 — `excel.py` 를 통해서만 만든다.
- Python 3.12 기준. 순수 로직(`*_logic.py`)은 DB·장비 없이 단위 시험 가능하게 유지.

## 작업 방식

- 기능 추가·동작 변경은 brainstorming → 계획 → TDD 순서(superpowers 스킬), 하나씩 처리하고 끝날 때마다 커밋. 커밋 메시지는 `feat:`/`fix:`/`docs:`/`chore:` + 한국어.
- 장비(PLC·저울)와 Windows 서버 설치는 개발 범위 밖 → **현장 설치 때 수행**. 설치 스크립트는 문법 검사만 마친 상태.
- 새 마이그레이션은 `alembic revision` 으로 추가(기존 `0001_initial`, `0002_partner_contact` 수정 금지).
