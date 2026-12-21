"""목록 화면 공통 페이지 나누기(15줄 고정)."""
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urlencode

from starlette.requests import Request

PAGE_SIZE = 15


@dataclass(frozen=True)
class Page:
    rows: list
    page: int
    pages: int
    total: int

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def show_numbers(self) -> bool:
        return self.pages > 3


def paginate(rows: Sequence, page: int | str | None, size: int = PAGE_SIZE) -> Page:
    try:
        n = int(page)
    except (TypeError, ValueError):
        n = 1
    total = len(rows)
    pages = max(1, -(-total // size))
    n = min(max(n, 1), pages)
    return Page(list(rows[(n - 1) * size:n * size]), n, pages, total)


def make_page_url(request: Request) -> Callable[[int], str]:
    """현재 경로·쿼리를 유지한 채 page 만 바꾼 상대 URL 을 만드는 함수."""
    def page_url(n: int) -> str:
        params = [(k, v) for k, v in request.query_params.multi_items() if k != "page"]
        params.append(("page", str(n)))
        return f"{request.url.path}?{urlencode(params)}"
    return page_url
