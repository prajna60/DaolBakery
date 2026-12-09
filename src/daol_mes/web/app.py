from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from daol_mes.config import Settings, load_settings
from daol_mes.db import make_engine, make_session_factory
from daol_mes.models import User
from daol_mes.web import deps
from daol_mes.web.routes import auth, items, partners, plans, quality, runs, users, weighing


def create_app(settings: Settings, session_factory: sessionmaker[Session] | None = None) -> FastAPI:
    app = FastAPI(title="다올 베이커리 MES")
    if session_factory is None:
        session_factory = make_session_factory(make_engine(settings.db.url))
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.add_middleware(SessionMiddleware, secret_key=settings.web.secret_key, same_site="lax")
    app.mount("/static", StaticFiles(directory=deps.WEB_DIR / "static"), name="static")
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(items.router)
    app.include_router(partners.router)
    app.include_router(plans.router)
    app.include_router(runs.router)
    app.include_router(weighing.router)
    app.include_router(quality.router)

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, user: User = Depends(deps.current_user)):
        # 임시 현황 화면 (Task 12에서 대체)
        return deps.render(request, "home.html", user)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        from fastapi.exception_handlers import http_exception_handler

        if exc.status_code == 403:
            return deps.render(request, "error.html", None, 403, message=exc.detail)
        return await http_exception_handler(request, exc)

    return app


def app_factory() -> FastAPI:
    return create_app(load_settings())
