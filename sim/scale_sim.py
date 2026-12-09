"""CAS 저울 시뮬레이터 (TCP 서버). 0.2초마다 "ST,GS,+0.0321kg\\r\\n" 형식으로 송신한다.

사용: python sim/scale_sim.py --port 7001 --std 32 --sd 0.8 [--script "add 32.0; add 32.4"]
"""
from __future__ import annotations

import argparse
import random
import socketserver
import sys
import threading
import time

INTERVAL_S = 0.2
UNSTABLE_LINES = 3
RESOLUTION_G = 0.2

HELP = """\
저울 시뮬레이터 명령:
  add [g]       g 만큼 올림 (생략하면 정규분포 N(std, sd) 한 개, 0.2g 단위)
  double        정규분포 두 개를 한꺼번에 올림
  clear         저울을 비움 (0)
  auto <초>     <초>마다 한 개씩 자동 추가 (0 이면 중지)
  help          도움말
  quit          종료 (Ctrl+C 도 가능)
"""


class ScaleState:
    def __init__(self, std: float, sd: float) -> None:
        self.std, self.sd = std, sd
        self.total_g = 0.0
        self.unstable_left = 0
        self._lock = threading.Lock()
        self._auto_stop: threading.Event | None = None

    def draw(self) -> float:
        g = random.gauss(self.std, self.sd)
        return max(RESOLUTION_G, round(g / RESOLUTION_G) * RESOLUTION_G)

    def change(self, new_total_g: float) -> None:
        with self._lock:
            self.total_g = max(0.0, round(new_total_g, 1))
            self.unstable_left = UNSTABLE_LINES

    def add(self, g: float) -> None:
        self.change(self.total_g + g)

    def next_line(self) -> bytes:
        """다음 송신 라인. 변경 직후 3줄은 US."""
        with self._lock:
            state = "US" if self.unstable_left > 0 else "ST"
            if self.unstable_left > 0:
                self.unstable_left -= 1
            return f"{state},GS,{self.total_g / 1000:+.4f}kg\r\n".encode()

    def auto(self, sec: float) -> None:
        if self._auto_stop:
            self._auto_stop.set()
            self._auto_stop = None
        if sec <= 0:
            return
        ev = threading.Event()
        self._auto_stop = ev

        def loop() -> None:
            while not ev.wait(sec):
                self.add(self.draw())

        threading.Thread(target=loop, daemon=True).start()


def run_command(st: ScaleState, line: str) -> bool:
    parts = line.split()
    if not parts:
        return True
    cmd, args = parts[0].lower(), parts[1:]
    try:
        if cmd == "add":
            st.add(float(args[0]) if args else st.draw())
        elif cmd == "double":
            st.add(st.draw() + st.draw())
        elif cmd == "clear":
            st.change(0.0)
        elif cmd == "auto":
            st.auto(float(args[0]))
        elif cmd == "help":
            print(HELP, flush=True)
        elif cmd in ("quit", "exit"):
            return False
        else:
            print(f"알 수 없는 명령: {line}", flush=True)
            return True
    except (IndexError, ValueError) as e:
        print(f"명령 오류 ({line}): {e}", flush=True)
        return True
    print(f"현재 {st.total_g:.1f} g", flush=True)
    return True


class Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        st: ScaleState = self.server.state  # type: ignore[attr-defined]
        try:
            while not self.server.done.is_set():  # type: ignore[attr-defined]
                self.request.sendall(st.next_line())
                time.sleep(INTERVAL_S)
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def stdin_loop(st: ScaleState, script: str | None, server: Server) -> None:
    if script:
        for c in script.split(";"):
            if not run_command(st, c.strip()):
                server.done.set()
                server.shutdown()
                return
    for line in sys.stdin:
        if not run_command(st, line.strip()):
            server.done.set()
            server.shutdown()
            return


def main() -> None:
    ap = argparse.ArgumentParser(description="CAS 저울 시뮬레이터")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7001)
    ap.add_argument("--std", type=float, default=32.0, help="정규분포 평균(g)")
    ap.add_argument("--sd", type=float, default=0.8, help="정규분포 표준편차(g)")
    ap.add_argument("--script", help='시작 시 실행할 명령 (세미콜론 구분). 예: "add 32.0; add 32.4"')
    args = ap.parse_args()
    st = ScaleState(args.std, args.sd)
    server = Server((args.host, args.port), Handler)
    server.state, server.done = st, threading.Event()  # type: ignore[attr-defined]
    print(f"저울 시뮬레이터 시작: {args.host}:{args.port} (평균 {args.std} g, 편차 {args.sd} g)", flush=True)
    print(HELP, flush=True)
    threading.Thread(target=stdin_loop, args=(st, args.script, server), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("종료합니다.", flush=True)
    finally:
        server.done.set()
        server.server_close()


if __name__ == "__main__":
    main()
