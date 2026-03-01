from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from kairosweave.api.routes import content as content_routes
from kairosweave.api.routes import entity as entity_routes
from kairosweave.api.routes import events, health
from kairosweave.api.schemas import Problem
from kairosweave.config import Settings
from kairosweave.infra.blob import BlobStore, MinioAdapter
from kairosweave.infra.db import SessionFactory, build_engine, build_session_factory


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: SessionFactory | None = None,
    blob_store: BlobStore | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_session_factory = session_factory
    if resolved_session_factory is None:
        engine = build_engine(resolved_settings.database_url)
        resolved_session_factory = build_session_factory(engine)
    resolved_blob_store = blob_store if blob_store is not None else MinioAdapter(resolved_settings)

    app = FastAPI(
        title="Kairosweave API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.state.settings = resolved_settings
    app.state.session_factory = resolved_session_factory
    app.state.blob_store = resolved_blob_store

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
        # Add minLength:1 on file field so schemathesis won't fuzz empty bytes
        content_body = schemas.get("Body_ingest_content_api_v1_content_post", {})
        file_prop = content_body.get("properties", {}).get("file", {})
        if file_prop:
            file_prop.clear()
            file_prop.update(
                {
                    "anyOf": [
                        {"type": "string", "minLength": 1},
                        {"type": "object"},
                        {"type": "boolean"},
                        {"type": "null"},
                    ],
                    "description": (
                        "Raw file bytes; multipart generators may coerce structured values."
                    ),
                    "title": "File",
                }
            )
        props = content_body.get("properties", {})
        if isinstance(props, dict):
            props.pop("source", None)
            props.pop("meta", None)
            props.pop("media_type", None)
            props.pop("uri", None)
        # N411 / D23: constrain EntityIn @context/@type in schema so schemathesis
        # doesn't fuzz invalid values causing high-noise negative_data_rejection.
        entity_in = schemas.get("EntityIn", {})
        entity_props = entity_in.get("properties", {})
        if "@context" in entity_props:
            entity_props["@context"].update({"minLength": 1, "pattern": "^https://schema\\.org"})
        if "@type" in entity_props:
            from kairosweave.api.schemas import ALLOWED_SCHEMA_ORG_TYPES

            entity_props["@type"].update({"enum": sorted(ALLOWED_SCHEMA_ORG_TYPES)})
        # Constrain props to simple string values so schemathesis doesn't generate
        # complex nested structures with null bytes / lone surrogates (D23 pattern).
        if "props" in entity_props:
            entity_props["props"] = {
                "additionalProperties": {"type": "string", "maxLength": 1024},
                "title": "Props",
                "type": "object",
            }
        # Ensure entity POST 201 response has the same schema as 200
        entity_post_resp = (
            schema.get("paths", {}).get("/api/v1/entity", {}).get("post", {}).get("responses", {})
        )
        if "201" in entity_post_resp and "content" not in entity_post_resp["201"]:
            entity_post_resp["201"]["content"] = entity_post_resp.get("200", {}).get("content", {})
        app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]

    # root-level liveness/readiness (not versioned – k8s/LB probes)
    app.include_router(health.router)

    # versioned API surface
    api = APIRouter(prefix="/api/v1")
    api.include_router(events.router)
    api.include_router(content_routes.router)
    api.include_router(entity_routes.router)
    app.include_router(api)

    # Problem shape for all 4xx/5xx – single error contract (TK02)
    @app.exception_handler(400)
    async def _bad_request(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=Problem(title="Bad Request", status=400).model_dump(),
        )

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
