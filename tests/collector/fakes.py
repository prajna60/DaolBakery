from daol_mes.devices.plc_logic import PlcReading


class FakePlcReader:
    """항목: (제품번호, 카운트) | 예외(발생시킴) | 콜러블(실행 후 다음 항목). 마지막 항목을 돌려주면 stop을 set한다."""

    def __init__(self, items, stop):
        self.items, self.stop, self.closed = list(items), stop, False

    def read(self):
        while True:
            item = self.items.pop(0)
            if not self.items:
                self.stop.set()
            if callable(item):
                item()
                continue
            if isinstance(item, Exception):
                raise item
            return PlcReading(*item)

    def close(self):
        self.closed = True


class FakeScaleReader:
    def __init__(self, lines, stop):
        self.lines, self.stop, self.closed = list(lines), stop, False

    def readline(self):
        line = self.lines.pop(0)
        if not self.lines:
            self.stop.set()
        if isinstance(line, Exception):
            raise line
        return line

    def close(self):
        self.closed = True


def factory_from(seq):
    """호출마다 seq의 다음 항목을 돌려주거나(예외면 발생) 한다."""
    it = iter(seq)

    def make():
        x = next(it)
        if isinstance(x, Exception):
            raise x
        return x

    return make
