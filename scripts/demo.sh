#!/usr/bin/env bash
# 다올베이커리 MES 시연: PLC·저울 시뮬레이터, collector, 웹을 한 번에 띄운다.
# 사용: scripts/demo.sh        (종료: quit 입력 또는 Ctrl+C)
# 실행 중 명령: plc <명령> / scale <명령> / logs / help / quit
set -uo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

PY=.venv/bin/python
LOG=.demo
export DAOL_MES_CONFIG=config.dev.toml
export PYTHONUNBUFFERED=1

die() { echo "오류: $*" >&2; exit 1; }

[ -x "$PY" ] || die ".venv 가 없습니다. docs/개발환경.md 의 '준비'를 먼저 하세요."
pg_isready -q -h localhost 2>/dev/null || die "PostgreSQL 이 꺼져 있습니다. 다른 터미널에서: sudo service postgresql start"
for port in 5020 7001 8000; do
  if ss -ltn 2>/dev/null | grep -q ":$port "; then
    die "포트 $port 이(가) 이미 사용 중입니다. 이전 시연이 아직 실행 중인지 확인하세요."
  fi
done

mkdir -p "$LOG"
# 명령 파이프(FIFO)는 Windows 드라이브(/mnt/c, /mnt/d)에 만들 수 없으므로 리눅스 임시 폴더에 둔다.
FIFO=$(mktemp -d /tmp/daol-demo.XXXXXX) || die "임시 폴더를 만들 수 없습니다."
mkfifo "$FIFO"/plc.in "$FIFO"/scale.in || die "명령 파이프를 만들 수 없습니다."

PIDS=()
cleanup() {
  trap - INT TERM EXIT
  echo
  echo "시연을 종료합니다..."
  [ -n "${PIDS[*]-}" ] && kill "${PIDS[@]}" 2>/dev/null
  sleep 1
  [ -n "${PIDS[*]-}" ] && kill -9 "${PIDS[@]}" 2>/dev/null
  exec 3>&- 4>&- 2>/dev/null
  rm -rf "$FIFO"
  echo "모두 종료했습니다."
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "DB 마이그레이션 확인..."
.venv/bin/alembic upgrade head >"$LOG"/alembic.log 2>&1 || die "alembic 실패 ($LOG/alembic.log 확인)"

# 명령 파이프는 읽기·쓰기로 열어 두어야 시뮬레이터가 EOF 를 받지 않는다.
"$PY" sim/plc_sim.py --port 5020 --framer ascii <"$FIFO"/plc.in >"$LOG"/plc.log 2>&1 &
PIDS+=($!)
"$PY" sim/scale_sim.py --port 7001 --std 32 --sd 0.8 <"$FIFO"/scale.in >"$LOG"/scale.log 2>&1 &
PIDS+=($!)
exec 3<>"$FIFO"/plc.in 4<>"$FIFO"/scale.in

sleep 2
"$PY" -m daol_mes.collector >"$LOG"/collector.log 2>&1 &
PIDS+=($!)
.venv/bin/uvicorn daol_mes.web.app:app_factory --factory --host 127.0.0.1 --port 8000 >"$LOG"/web.log 2>&1 &
PIDS+=($!)

echo -n "웹 서버 시작 대기"
for _ in $(seq 1 30); do
  curl -s -o /dev/null --max-time 1 http://127.0.0.1:8000/login && break
  echo -n "."
  sleep 1
done
echo
curl -s -o /dev/null --max-time 1 http://127.0.0.1:8000/login || die "웹 서버가 시작되지 않았습니다 ($LOG/web.log 확인)"

show_help() {
  cat <<'EOF'

==================== 다올베이커리 MES 시연 ====================
 브라우저: http://localhost:8000   (데모 계정 admin / daol1234)

 PLC  : plc p 1203   제품번호 설정      plc go 2   초당 2회 생산
        plc stop     생산 중지          plc r      카운트 0
 저울 : (먼저 웹의 '중량 계량'에서 계량 시작)
        scale add    1개 올림           scale add 35.0   지정 중량
        scale double 2개 동시           scale auto 3     3초마다 1개 (auto 0: 중지)
        scale clear  비움
 기타 : logs   최근 로그      help   도움말      quit   종료 (Ctrl+C 도 가능)
================================================================
EOF
}
show_help

while true; do
  read -r -e -p "demo> " target rest || break
  case "$target" in
    plc)   echo "$rest" >&3 ;;
    scale) echo "$rest" >&4 ;;
    logs)  for f in plc scale collector web; do echo "--- $f"; tail -n 5 "$LOG/$f.log"; done ;;
    help|"?") show_help ;;
    quit|exit|q) break ;;
    "") ;;
    *) echo "알 수 없는 명령입니다. help 를 입력하세요." ;;
  esac
done
