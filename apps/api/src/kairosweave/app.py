from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from kairosweave.api.routes import events, health
from kairosweave.api.schemas import Problem
from kairosweave.config import Settings
from kairosweave.infra.db import SessionFactory, build_engine, build_session_factory


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: SessionFactory | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_session_factory = session_factory
    if resolved_session_factory is None:
        engine = build_engine(resolved_settings.database_url)
        resolved_session_factory = build_session_factory(engine)

    app = FastAPI(
        title="Kairosweave API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.state.settings = resolved_settings
    app.state.session_factory = resolved_session_factory

    # memoize OpenAPI schema – second call returns cached dict, no regen
    def custom_openapi() -> dict:  # type: ignore[type-arg]
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title="Kairosweave API",
            version="0.1.0",
            routes=app.routes,
        )
        # Inject Problem shape and replace all FastAPI 422 stubs so schema
        # matches what our exception handler actually returns (D8 + TK02).
        components = schema.setdefault("components", {})
        schemas = components.setdefault("schemas", {})
        schemas["Problem"] = Problem.model_json_schema()
        problem_ref = {"$ref": "#/components/schemas/Problem"}
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if isinstance(operation, dict):
                    resp = operation.get("responses", {})
                    if "422" in resp:
                        resp["422"] = {
                            "description": "Unprocessable Entity",
                            "content": {"application/json": {"schema": problem_ref}},
                        }
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]

    # root-level liveness/readiness (not versioned – k8s/LB probes)
    app.include_router(health.router)

    # versioned API surface
    api = APIRouter(prefix="/api/v1")
    api.include_router(events.router)
    app.include_router(api)

    # Problem shape for all 4xx/5xx – single error contract (TK02)
    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=Problem(title="Unprocessable Entity", status=422, detail=str(exc)).model_dump(),
        )

    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=Problem(title=str(exc.detail), status=exc.status_code).model_dump(),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:  # noqa: BLE001
        return JSONResponse(
            status_code=500,
            content=Problem(title="Internal Server Error", status=500).model_dump(),
        )

    return app
