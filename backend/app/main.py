"""FastAPI application factory and entry point."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.status import HTTP_404_NOT_FOUND

from . import __version__, constants as C
from .api import files, health, jobs, projects, segments, voices
from .config import PROJECT_ROOT, Settings
from .database import Base, make_engine, make_session_factory
from .errors import AppError, error_payload
from .logging_config import configure_logging, get_logger
from .models import DialogueSegment, GenerationJob
from .services.cleanup_service import cleanup_temp_files
from .services.task_runner import build_task_runner
from .services.voice_service import seed_presets

logger = get_logger(__name__)


def _recover_interrupted_jobs(Session) -> None:
    """Inline workers die with the process; mark orphaned active jobs failed on startup."""
    with Session() as db:
        active = list(
            db.scalars(select(GenerationJob).where(GenerationJob.status.in_(list(C.ACTIVE_JOB_STATUSES)))).all()
        )
        if not active:
            return
        now = datetime.now(timezone.utc)
        for job in active:
            job.status = C.JOB_FAILED
            job.current_step = "失败"
            job.error_message = "服务重启导致任务中断，请重试。"
            job.finished_at = now
            job.current_segment_id = None
            for seg in db.scalars(
                select(DialogueSegment).where(DialogueSegment.id.in_(job.target_segment_ids or []))
            ).all():
                if seg.status in C.ACTIVE_SEGMENT_STATUSES:
                    seg.status = C.SEGMENT_FAILED
                    seg.error_message = "服务重启导致生成中断，请重试。"
        db.commit()
        logger.warning("Recovered %d interrupted inline job(s) on startup", len(active))


def _cleanup_loop(settings: Settings, stop_event: threading.Event) -> None:
    interval = max(0.05, float(settings.cleanup_interval_minutes) * 60.0)
    while not stop_event.wait(interval):
        try:
            cleanup_temp_files(settings)
        except Exception:  # noqa: BLE001
            logger.exception("Periodic temp cleanup failed")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(settings.log_level)
        settings.ensure_dirs()
        engine = make_engine(settings)
        Base.metadata.create_all(engine)
        Session = make_session_factory(engine)
        app.state.engine = engine
        app.state.session_factory = Session
        with Session() as db:
            seed_presets(db, settings)
        if settings.task_backend == "inline":
            _recover_interrupted_jobs(Session)
        runner = build_task_runner(settings)
        app.state.task_runner = runner
        try:
            cleanup_temp_files(settings)
        except Exception:  # noqa: BLE001
            logger.exception("Startup temp cleanup failed")
        stop_event = threading.Event()
        app.state.cleanup_stop = stop_event
        cleanup_thread = threading.Thread(
            target=_cleanup_loop, args=(settings, stop_event), name="temp-cleanup", daemon=True
        )
        cleanup_thread.start()
        app.state.cleanup_thread = cleanup_thread
        logger.info(
            "Backend started | provider=%s | task_backend=%s | data_dir=%s",
            settings.tts_provider,
            settings.task_backend,
            settings.resolved_data_dir,
        )
        try:
            yield
        finally:
            stop_event.set()
            try:
                runner.shutdown()
            except Exception:  # noqa: BLE001
                pass
            engine.dispose()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.app_version or __version__,
        description=(
            "本地优先的 AI 声音模仿器后端：对话导入、时间轴排布、预设/克隆音色、"
            "异步语音生成、波形混音与 MP3/WAV/SRT 导出。当前引擎模式请查看 /api/health。"
        ),
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings

    # ------------------------------------------------------------------ middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins or ["http://localhost:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    # ------------------------------------------------------------------ exception handlers
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError):
        details: list[dict] = []
        first_message = "请求参数不合法，请检查输入。"
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", []) if part not in ("body", "query", "path")]
            field = ".".join(loc)
            raw = str(err.get("msg") or "参数不合法")
            if raw.startswith("Value error, "):
                raw = raw[len("Value error, ") :]
            err_type = err.get("type", "")
            ctx = err.get("ctx") or {}
            if err_type == "missing":
                raw = "缺少必填项"
            elif err_type in ("float_parsing", "int_parsing", "float_type", "int_type"):
                raw = "需要填写有效数字"
            elif err_type == "bool_parsing":
                raw = "需要布尔值"
            elif err_type == "string_too_short":
                min_len = ctx.get("min_length")
                raw = "不能为空" if min_len in (1, None) else f"至少需要 {min_len} 个字符"
            elif err_type == "string_too_long":
                raw = f"不能超过 {ctx.get('max_length')} 个字符"
            elif err_type == "json_invalid":
                raw = "请求体不是有效的 JSON"
            elif err_type == "literal_error":
                raw = "取值不在允许范围内"
            elif err_type == "greater_than_equal" and "ge" in ctx:
                raw = f"不能小于 {ctx['ge']}"
            elif err_type == "greater_than" and "gt" in ctx:
                raw = f"必须大于 {ctx['gt']}"
            elif err_type == "less_than_equal" and "le" in ctx:
                raw = f"不能大于 {ctx['le']}"
            elif err_type == "less_than" and "lt" in ctx:
                raw = f"必须小于 {ctx['lt']}"
            if field:
                message = f"{field}：{raw}"
            else:
                message = raw
            details.append({"field": field, "message": raw})
            if len(details) == 1:
                first_message = message
        return JSONResponse(status_code=422, content=error_payload("validation_error", first_message, details))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException):
        code_map = {404: "not_found", 405: "method_not_allowed", 401: "unauthorized", 403: "forbidden"}
        detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
        if exc.status_code == 404 and detail == "Not Found":
            detail = "接口不存在"
        elif exc.status_code == 405 and detail == "Method Not Allowed":
            detail = "请求方法不被支持"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code_map.get(exc.status_code, "http_error"), detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content=error_payload("internal_error", "服务器内部错误，请稍后重试或查看后端日志。"),
        )

    # ------------------------------------------------------------------ routers
    api = settings.api_prefix.rstrip("/")
    app.include_router(health.router, prefix=api)
    app.include_router(projects.router, prefix=api)
    app.include_router(segments.router, prefix=api)
    app.include_router(voices.router, prefix=api)
    app.include_router(jobs.router, prefix=api)
    app.include_router(files.router, prefix=api)

    # ------------------------------------------------------------------ optional static SPA
    dist = PROJECT_ROOT / "frontend" / "dist"
    assets_dir = dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    if (dist / "index.html").is_file():

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise StarletteHTTPException(status_code=HTTP_404_NOT_FOUND, detail="接口不存在")
            dist_root = dist.resolve()
            candidate = (dist_root / full_path).resolve() if full_path else dist_root / "index.html"
            if (
                full_path
                and dist_root in candidate.parents
                and candidate.is_file()
                and candidate.name != "index.html"
            ):
                return FileResponse(candidate)
            return FileResponse(dist_root / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
