# 다올 베이커리 경량 MES

반죽 작업 실적(PLC 수량)과 원료 계량(저울)을 자동 수집해 보여 주는 현장용 생산 관리 시스템입니다.
Python(FastAPI) 웹 서버 + 장비 수집 서비스 + PostgreSQL 17 로 구성되며, Windows 11 서버에 설치해 운영합니다.

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `src/daol_mes/` | 웹(`web/`), 수집기(`collector/`), 설정·DB 코드 |
| `migrations/`, `alembic.ini` | 데이터베이스 마이그레이션 |
| `sim/` | PLC·저울 시뮬레이터(개발용) |
| `tests/` | 자동 테스트 |
| `scripts/windows/` | 설치(`install.ps1`), 서비스 등록(`register-services.ps1`), 백업(`backup.ps1`) |
| `config.example.toml` | 설정 예시 (`config.toml` 로 복사해 사용) |
| `requirements.lock.txt` | 시험 완료된 패키지 버전 고정 목록 |
| `docs/` | 문서 |

## 문서

- 개발 환경: [docs/개발환경.md](docs/개발환경.md)
- 현장 설치·운영: [docs/운영매뉴얼.md](docs/운영매뉴얼.md)
- 설계서: `docs/superpowers/specs/2026-12-09-daol-mes-design.md`

## 참고

실제 장비(PLC, 저울)와 Windows 서버에서의 설치 시험은 이 저장소의 개발 범위 밖이며, **현장 설치 때 수행**합니다.
설치 스크립트는 문법 검사만 마친 상태입니다.
