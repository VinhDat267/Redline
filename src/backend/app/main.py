from contextlib import asynccontextmanager
import mimetypes

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api.dependencies import get_current_user
from app.api.router import api_router
from app.core.config import settings
from app.core.database import SessionLocal
from app.services.ai_batch_worker import AIBatchWorker
from app.services import upload_storage


def create_app(*, session_factory=SessionLocal, start_ai_worker: bool | None = None) -> FastAPI:
    worker_enabled = settings.ai_batch_worker_enabled if start_ai_worker is None else start_ai_worker

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        worker = None
        if worker_enabled:
            worker = AIBatchWorker(
                session_factory,
                concurrency=max(1, settings.ai_batch_concurrency),
                poll_interval_seconds=max(0.25, settings.ai_batch_poll_interval_ms / 1000),
            )
            application.state.ai_batch_worker = worker
            worker.start()
        else:
            application.state.ai_batch_worker = None

        try:
            yield
        finally:
            if worker is not None:
                worker.stop()

    is_production = settings.environment == "production"
    application = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
    )
    application.state.session_factory = session_factory
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    application.include_router(api_router)

    avatar_response_headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'",
        "Cache-Control": "private",
    }

    @application.get("/uploads/avatars/{avatar_path:path}", include_in_schema=False)
    def read_uploaded_avatar(
        avatar_path: str,
        _current_user=Depends(get_current_user),
    ):
        stored_path = f"avatars/{avatar_path}"
        if upload_storage.uses_object_storage():
            try:
                public_url = upload_storage.public_url_for_stored_upload(stored_path)
                if public_url is not None:
                    return RedirectResponse(public_url, headers=avatar_response_headers)
                payload = upload_storage.read_stored_upload_bytes(stored_path)
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found") from exc
            return Response(content=payload, media_type="image/webp", headers=avatar_response_headers)

        try:
            resolved_path = upload_storage.resolve_stored_upload_path(stored_path)
            avatars_root = (upload_storage.uploads_root() / "avatars").resolve()
            resolved_path.relative_to(avatars_root)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found") from exc

        if not resolved_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found")

        media_type = (
            "image/webp"
            if resolved_path.suffix.lower() == ".webp"
            else (mimetypes.guess_type(resolved_path.name)[0] or "application/octet-stream")
        )
        return Response(
            content=resolved_path.read_bytes(),
            media_type=media_type,
            headers=avatar_response_headers,
        )

    return application


app = create_app()
