import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import HTTPException
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from daol_mes.config import Settings, load_settings
from daol_mes.db import make_engine, make_session_factory
from daol_mes.models import User
from daol_mes.web.realtime import Hub, listen_forever, to_dsn
from daol_mes.web import deps
from daol_mes.web.routes import auth, dashboard, events, items, partners, plans, quality, runs, users, weighing


def create_app(settings: Settings, session_factory: sessionmaker[Session] | None = None,
               start_listener: bool = True) -> FastAPI:
    hub = Hub()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(listen_forever(to_dsn(settings.db.url), hub)) if start_listener else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="쁘다마래 스마트 생산관리시스템", lifespan=lifespan)
    app.state.hub = hub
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

    app.include_router(dashboard.router)
    app.include_router(events.router)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        uid = websocket.session.get("user_id")
        db = websocket.app.state.session_factory()
        try:
            user = db.get(User, uid) if uid else None
            ok = user is not None and user.active
        finally:
            db.close()
        if not ok:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        q = hub.subscribe()
        try:
            while True:
                await websocket.send_json(await q.get())
        except Exception:  # 연결 종료 (WebSocketDisconnect 등)
            pass
        finally:
            hub.unsubscribe(q)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        from fastapi.exception_handlers import http_exception_handler

        if exc.status_code == 403:
            return deps.render(request, "error.html", None, 403, message=exc.detail)
        return await http_exception_handler(request, exc)

    return app


def app_factory() -> FastAPI:
    return create_app(load_settings())
