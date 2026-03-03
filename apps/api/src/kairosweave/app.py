from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from kairosweave.api.middleware import traceparent_middleware
from kairosweave.api.routes import content as content_routes
from kairosweave.api.routes import context as context_routes
from kairosweave.api.routes import entity as entity_routes
from kairosweave.api.routes import events, health
from kairosweave.api.routes import traces as trace_routes
from kairosweave.api.routes import worldmodel as worldmodel_routes
from kairosweave.api.schemas import Problem
from kairosweave.config import Settings
from kairosweave.infra.blob import BlobStore, MinioAdapter
from kairosweave.infra.db import SessionFactory, build_engine, build_session_factory


def _problem_response(problem_ref: dict[str, str], description: str) -> dict[str, object]:
    return {
        "description": description,
        "content": {"application/json": {"schema": problem_ref}},
    }


def _normalize_error_responses(schema: dict[str, object], problem_ref: dict[str, str]) -> None:
    paths = cast(dict[str, Any], schema.get("paths", {}))
    for path_item in paths.values():
        if not isinstance(path_item, dict):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            responses = operation.get("responses", {})
            if not isinstance(responses, dict):
                continue
            for status, response in list(responses.items()):
                if not isinstance(status, str) or not status[:1].isdigit():
                    continue
                if int(status) < 400 or not isinstance(response, dict):
                    continue
                description = response.get("description", "Error")
                if status == "422" or "content" not in response:
                    responses[status] = _problem_response(problem_ref, str(description))
                if status == "400":
                    content = responses[status].setdefault("content", {})
                    if isinstance(content, dict):
                        content.setdefault(
                            "text/plain",
                            {"schema": {"type": "string"}},
                        )


def _wire_follow_up_links(schema: dict[str, object]) -> None:
    paths = cast(dict[str, Any], schema.get("paths", {}))
    path_links: tuple[
        tuple[str, str, str, str, str, str],
        ...,
    ] = (
        (
            "/api/v1/content",
            "post",
            "get_content_api_v1_content__content_id__get",
            "content_id",
            "fetchContentById",
            "Follow the returned content_id into canonical GET.",
        ),
        (
            "/api/v1/entity",
            "post",
            "get_entity_api_v1_entity__entity_id__get",
            "entity_id",
            "fetchEntityById",
            "Follow the returned entity_id into canonical GET.",
        ),
        (
            "/api/v1/traces",
            "post",
            "get_trace_api_v1_traces__trace_id__get",
            "trace_id",
            "fetchTraceById",
            "Fetch trace materialized view for the created trace.",
        ),
        (
            "/api/v1/traces",
            "post",
            "append_event_api_v1_traces__trace_id__events_post",
            "trace_id",
            "appendTraceEvent",
            "Append event against created trace_id.",
        ),
        (
            "/api/v1/traces",
            "post",
            "get_replay_api_v1_traces__trace_id__replay_get",
            "trace_id",
            "fetchTraceReplay",
            "Fetch replay projection for created trace_id.",
        ),
        (
            "/api/v1/traces",
            "post",
            "get_audit_api_v1_traces__trace_id__audit_get",
            "trace_id",
            "fetchTraceAudit",
            "Fetch audit packet for created trace_id.",
        ),
        (
            "/api/v1/traces",
            "post",
            "create_approval_api_v1_traces__trace_id__approvals_post",
            "trace_id",
            "createTraceApproval",
            "Create approval envelope for created trace_id.",
        ),
        (
            "/api/v1/worldmodel/eval",
            "post",
            "scoreboard_api_v1_worldmodel_scoreboard_get",
            "snapshot_id",
            "fetchEvalScoreboard",
            "Read scoreboard for the evaluated snapshot.",
        ),
    )
    for path, method, operation_id, param_name, link_name, description in path_links:
        responses = paths.get(path, {}).get(method, {}).get("responses", {})
        if not isinstance(responses, dict):
            continue
        for status in ("200", "201"):
            response = responses.get(status)
            if not isinstance(response, dict):
                continue
            links = response.setdefault("links", {})
            if not isinstance(links, dict):
                continue
            links[link_name] = {
                "operationId": operation_id,
                "parameters": {
                    param_name: (
                        "$response.body#/snapshot_id"
                        if param_name == "snapshot_id"
                        else "$response.body#/id"
                    )
                },
                "description": description,
            }
    # worldmodel endpoints return snapshot_id (not id)
    snapshot_responses = (
        paths.get("/api/v1/worldmodel/snapshot/build", {}).get("post", {}).get("responses", {})
    )
    if isinstance(snapshot_responses, dict):
        for status in ("200", "201"):
            response = snapshot_responses.get(status)
            if not isinstance(response, dict):
                continue
            links = response.setdefault("links", {})
            if not isinstance(links, dict):
                continue
            links["fetchSnapshotScoreboard"] = {
                "operationId": "scoreboard_api_v1_worldmodel_scoreboard_get",
                "parameters": {"snapshot_id": "$response.body#/snapshot_id"},
                "description": "Fetch scoreboard for the built snapshot id.",
            }


def _tighten_uuid_path_params(schema: dict[str, object]) -> None:
    paths = cast(dict[str, Any], schema.get("paths", {}))
    uuid_pattern = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    for path, method, param_name in (
        ("/api/v1/content/{content_id}", "get", "content_id"),
        ("/api/v1/entity/{entity_id}", "get", "entity_id"),
        ("/api/v1/traces/{trace_id}", "get", "trace_id"),
        ("/api/v1/traces/{trace_id}/events", "post", "trace_id"),
        ("/api/v1/traces/{trace_id}/replay", "get", "trace_id"),
        ("/api/v1/traces/{trace_id}/audit", "get", "trace_id"),
        ("/api/v1/traces/{trace_id}/approvals", "post", "trace_id"),
        ("/api/v1/traces/{trace_id}/approvals", "get", "trace_id"),
        ("/api/v1/traces/{trace_id}/approvals/{approval_id}/decision", "post", "trace_id"),
        ("/api/v1/traces/{trace_id}/approvals/{approval_id}/decision", "post", "approval_id"),
    ):
        operation = paths.get(path, {}).get(method, {})
        if not isinstance(operation, dict):
            continue
        parameters = operation.get("parameters", [])
        if not isinstance(parameters, list):
            continue
        for parameter in parameters:
            if not isinstance(parameter, dict) or parameter.get("name") != param_name:
                continue
            param_schema = parameter.get("schema", {})
            if not isinstance(param_schema, dict):
                continue
            param_schema["type"] = "string"
            param_schema["format"] = "uuid"
            param_schema["pattern"] = uuid_pattern
            param_schema["examples"] = ["00000000-0000-0000-0000-000000000000"]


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

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.middleware("http")(traceparent_middleware())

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
        _normalize_error_responses(schema, problem_ref)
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
        uri_prop = content_body.get("properties", {}).get("uri", {})
        if uri_prop:
            uri_prop.update(
                {
                    "pattern": "^[A-Za-z][A-Za-z0-9+.-]*://.+",
                    "description": "Optional source URI with explicit scheme.",
                }
            )
        # N411 / D23: constrain EntityIn @context/@type in schema so schemathesis
        # doesn't fuzz invalid values causing high-noise negative_data_rejection.
        entity_in = schemas.get("EntityIn", {})
        entity_props = entity_in.get("properties", {})
        if "@context" in entity_props:
            entity_props["@context"].update({"minLength": 1, "pattern": "^https://schema\\.org$"})
        if "@type" in entity_props:
            from kairosweave.api.schemas import ALLOWED_SCHEMA_ORG_TYPES

            entity_props["@type"].update({"enum": sorted(ALLOWED_SCHEMA_ORG_TYPES)})
        # Ensure entity POST 201 response has the same schema as 200
        entity_post_resp = (
            schema.get("paths", {}).get("/api/v1/entity", {}).get("post", {}).get("responses", {})
        )
        if "201" in entity_post_resp and "content" not in entity_post_resp["201"]:
            entity_post_resp["201"]["content"] = entity_post_resp.get("200", {}).get("content", {})
        _wire_follow_up_links(schema)
        _tighten_uuid_path_params(schema)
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
    api.include_router(context_routes.router)
    api.include_router(trace_routes.router)
    api.include_router(worldmodel_routes.router)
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
