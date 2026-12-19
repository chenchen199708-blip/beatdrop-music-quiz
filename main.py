"""FastAPI application entrypoint for local dev and Vercel Serverless deployment."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import STATIC_DIR
from app.routes import router as quiz_router

app = FastAPI(
    title="BeatDrop Music Quiz",
    description="單人聽音猜歌網站後端 API（FastAPI + YouTube IFrame + Stateless HMAC）",
    version="1.0.0",
)


@app.middleware("http")
async def add_referrer_policy_header(request: Request, call_next):
    response = await call_next(request)
    # YouTube IFrame API requires strict-origin-when-cross-origin to avoid Error 150/153
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.include_router(quiz_router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
