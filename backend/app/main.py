from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .config import settings
from . import discovery
from .routers import auth, candidates, jobs, resumes
from .security import SAFE_METHODS


@asynccontextmanager
async def lifespan(_: FastAPI):
    discovery.start_scheduler()
    yield
    discovery.stop_scheduler()


app = FastAPI(title="JobPilot AI", lifespan=lifespan, docs_url=None if settings.is_production else "/docs", redoc_url=None,
              openapi_url=None if settings.is_production else "/openapi.json")


MAX_BODY_BYTES = settings.max_upload_mb * 1024 * 1024 + 64 * 1024  # room for form overhead


@app.middleware("http")
async def guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method not in SAFE_METHODS and origin and origin not in settings.allowed_origins:
        return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
    # Checked here because form bodies are read before route dependencies, including authentication.
    if "chunked" in request.headers.get("transfer-encoding", "").lower():
        return JSONResponse({"detail": "Content-Length is required"}, status_code=411)
    if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
        return JSONResponse({"detail": f"Files can be at most {settings.max_upload_mb} MB"}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(candidates.router)
app.include_router(resumes.router)
app.include_router(jobs.router)
