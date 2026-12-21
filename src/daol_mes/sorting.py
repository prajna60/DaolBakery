"""코드 문자열의 자연 정렬 키: 숫자 부분은 크기로, 문자 부분은 대소문자 구분 없이 비교한다."""
import re

_SPLIT = re.compile(r"([0-9]+)")


def natural_key(text: str | None) -> list[tuple[int, int, str]]:
    """1, 2, 10 순서가 되도록 한다(문자열 정렬의 1, 10, 2 가 아님). 숫자로 시작하는 코드가 문자 코드보다 먼저 온다."""
    out: list[tuple[int, int, str]] = []
    for part in _SPLIT.split(text or ""):
        if not part:
            continue
        out.append((0, int(part), "") if part.isascii() and part.isdigit() else (1, 0, part.casefold()))
    return out
