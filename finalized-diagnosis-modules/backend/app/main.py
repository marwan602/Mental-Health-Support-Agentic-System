"""hawen backend: FastAPI app. One process serves the API and, when built, the frontend."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, core, db, monitoring_service, security
from .ports import EngineError
from .routers import assessments, auth, care, plans, review, therapy
from .routers.deps import STATUS, err_response

# Backwards-compatible re-export for tests that reset login rate-limit state directly.
_fails = auth._fails


def seed() -> None:
    db.init()
    c = config.DEMO_CLINICIAN
    if not db.one("SELECT 1 FROM users WHERE email=?", c["email"]):
        db.run(
            "INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
            db.new_id(),
            c["name"],
            c["email"],
            security.hash_password(c["password"]),
            "clinician",
            None,
            db.now(),
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    core.recover_jobs()
    monitoring_service.maybe_auto_trigger_weekly_batch()
    try:
        yield
    finally:
        db.close_pool()


app = FastAPI(title="hawen", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.exception_handler(EngineError)
async def _engine_error(_: Request, exc: EngineError):
    return err_response(exc.code, exc.message, retryable=exc.retryable)


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, exc: RequestValidationError):
    return err_response("INVALID_INPUT", "Check the details and try again.", 422)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    if (
        request.url.path.startswith("/api")
        and request.url.path != "/api/internal/monitoring/weekly"
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and request.headers.get("x-requested-with") != "hawen"
    ):
        return err_response("CSRF", "Missing request header.", 403)
    return await call_next(request)


app.include_router(auth.router)
app.include_router(assessments.router)
app.include_router(plans.router)
app.include_router(therapy.router)
app.include_router(care.router)
app.include_router(review.router)


# ------------------------------------------------------------------ frontend ---

if config.FRONTEND_DIST.is_dir():
    assets_dir = config.FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return err_response("NONE", "Not found.", 404)
        target = config.FRONTEND_DIST / path
        return FileResponse(target if path and target.is_file() else config.FRONTEND_DIST / "index.html")
