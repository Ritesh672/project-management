"""Application factory."""

import logging

from fastapi import FastAPI

from app.api.openapi import add_access
from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.request_id import request_id_middleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app: request ids, error handlers, routes, interactive docs at /docs.

    No CORS middleware: the Vite dev proxy and nginx in production serve the app and the API
    from one origin. `settings` defaults to the server's own (the generated API reference passes
    the defaults, so it doesn't depend on the machine that made it).
    """
    settings = settings or get_settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        description="Projects, tasks, people, AI planning and deadline follow-up.",
        # operation ids are the route function names (list_tasks), not list_tasks_api_tasks_get
        generate_unique_id_function=lambda route: route.name,
    )
    app.middleware("http")(request_id_middleware)
    register_error_handlers(app)
    app.include_router(api_router)
    add_access(app)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        """Port 8000 is only the API. In production nginx serves the app at / instead."""
        return {
            "message": f"This is the {settings.app_name} API. Open the app instead.",
            "app": settings.app_base_url,
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_app()
