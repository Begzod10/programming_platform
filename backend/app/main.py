import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.api.v1.router import api_router
from app.db.database import init_db
from app.core.exceptions import register_exception_handlers
from app.core.log_redaction import install_log_redaction
from app.scheduler import start_scheduler, scheduler
from app.utils import certificate as cert_utils
from app.db import base  # noqa: F401  ensures all models register on Base.metadata
from app.db.database import AsyncSessionLocal
from fastapi.staticfiles import StaticFiles

# WS endpoints auth via ?token=<jwt>; mask it before uvicorn logs the path.
install_log_redaction()

UPLOAD_ROOT = Path(settings.UPLOAD_DIR)
STATIC_ROOT = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):

    print("Student Programming Platform started!")
    await init_db()
    start_scheduler()

    # Warm the in-memory translation-read cache (local DB only, fast — the
    # app genuinely needs this before serving translated content). The
    # course title/description AI-translation BACKFILL that used to run
    # right here, synchronously, before the server accepted any requests,
    # now runs via the scheduler instead (see translation_backfill.py) —
    # startup must succeed even with OPENAI_API_KEY empty or OpenAI down.
    try:
        from app.services import translation_store as ts

        async with AsyncSessionLocal() as db:
            await ts.load(db)
    except Exception as e:
        print(f"Translation store load failed (non-fatal): {e}")

    # Shablon faylni xotiraga olish
    base_dir = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base_dir, "static", "web_certificate.pdf")
    abs_path = os.path.abspath(path)
    print(f"File path: {abs_path}")
    print(f"Exists: {os.path.exists(abs_path)}")
    try:
        with open(abs_path, "rb") as f:
            cert_utils._COURSE_TEMPLATE_BYTES = f.read()
            print(f"Template loaded: {len(cert_utils._COURSE_TEMPLATE_BYTES)} bytes")
    except Exception as e:
        print(f"Template not loaded: {e}")

    yield

    # Shutdown
    scheduler.shutdown()
    print("Student Programming Platform suspended...")


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


async def security_headers_middleware(request, call_next):
    response = await call_next(request)
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    return response


def create_application() -> FastAPI:
    # Anchor upload dirs to settings.UPLOAD_DIR (absolute, derived from this
    # file). Relative paths break depending on uvicorn CWD.
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    (UPLOAD_ROOT / "courses").mkdir(parents=True, exist_ok=True)
    (UPLOAD_ROOT / "projects").mkdir(parents=True, exist_ok=True)

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if settings.DEBUG else None,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
        lifespan=lifespan,
        swagger_ui_parameters={"docExpansion": "none"},
    )

    # allow_credentials stays False (auth is a Bearer header, not cookies) —
    # a wildcard origin would be tolerable under that alone, but explicit
    # origins from settings.cors_origins_list are still required so an
    # unrelated site can't silently ride along on every API response's
    # CORS headers; see docs/PROJECT_KNOWLEDGE.md §12 for the env var.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.middleware("http")(security_headers_middleware)

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    app.mount("/uploads", StaticFiles(directory=str(UPLOAD_ROOT)), name="uploads")
    if STATIC_ROOT.exists():
        # Serve badges, certificate templates, and other small bundled assets
        # the FE references via `/static/...` (e.g. achievement badge images).
        app.mount("/static", StaticFiles(directory=str(STATIC_ROOT)), name="static")
    register_exception_handlers(app)

    return app


app = create_application()


@app.get("/")
async def root():
    return {
        "status": "ok",
        "message": "Student Platform API ishlayapti!",
        "version": settings.APP_VERSION
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
