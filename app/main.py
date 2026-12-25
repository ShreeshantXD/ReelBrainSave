import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import store as db
from .config import get_settings
from .media import normalize_url
from .pipeline import Pipeline
from .supabase_db import CloudError
from .telegram_bot import TelegramBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs full URLs, Telegram token included
log = logging.getLogger("reelbrainsave")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class ReelIn(BaseModel):
    url: str


def create_app(start_worker: bool = True) -> FastAPI:
    settings = get_settings()
    media_dir = settings.media_dir
    media_dir.mkdir(parents=True, exist_ok=True)
    pipeline = Pipeline()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db()
        if not settings.cloud:  # the worker polls Supabase itself, so starting offline is fine
            for reel_id in db.recover_pending():
                pipeline.enqueue(reel_id)
        if start_worker:
            pipeline.start()
        bot = None
        if start_worker and get_settings().telegram_token:
            bot = TelegramBot(pipeline)
            bot.start()
        yield
        if bot:
            bot.stop()
        if start_worker:
            pipeline.stop()

    app = FastAPI(title="ReelBrainSave", lifespan=lifespan)
    app.state.pipeline = pipeline
    app.mount("/media", StaticFiles(directory=str(media_dir)), name="media")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.exception_handler(CloudError)
    def cloud_unavailable(request, exc: CloudError):
        log.warning("%s", exc)
        return JSONResponse(status_code=503, content={"detail": "Could not reach Supabase. Try again shortly."})

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/reels")
    def list_reels(
        category: str | None = None,
        subcategory: str | None = None,
        q: str | None = None,
        status: str | None = None,
    ):
        return {"reels": db.list_reels(category=category, subcategory=subcategory, q=q, status=status)}

    @app.post("/api/reels")
    def add_reel(payload: ReelIn):
        try:
            url = normalize_url(payload.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        reel, created = db.get_or_create_reel(url)
        requeued = False
        if created:
            pipeline.enqueue(reel["id"])
        elif reel["status"] == "error":
            reel = db.requeue_reel(reel["id"])
            pipeline.enqueue(reel["id"])
            requeued = True
        return {"reel": reel, "created": created, "requeued": requeued}

    @app.get("/api/reels/{reel_id}")
    def get_reel(reel_id: int):
        reel = db.get_reel(reel_id)
        if reel is None:
            raise HTTPException(status_code=404, detail="Reel not found")
        return {"reel": reel}

    @app.post("/api/reels/{reel_id}/retry")
    def retry_reel(reel_id: int):
        existing = db.get_reel(reel_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Reel not found")
        reel = db.requeue_reel(reel_id)
        if existing["status"] not in db.ACTIVE_STATUSES:
            pipeline.enqueue(reel_id)
        return {"reel": reel}

    @app.get("/api/categories")
    def categories():
        return {"categories": db.list_categories(), "total": db.count_reels()}

    return app


app = create_app()
