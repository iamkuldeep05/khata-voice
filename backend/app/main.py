from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth_routes import router as auth_router
from app.api.rest_routes import router as rest_router
from app.api.ws_voice import router as voice_ws_router
from app.core.config import get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(debug=settings.debug)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "khata-voice",
            "model": settings.gemini_live_model,
            "voice": settings.gemini_voice,
        }

    app.include_router(auth_router)
    app.include_router(rest_router)
    app.include_router(voice_ws_router)
    return app


app = create_app()
