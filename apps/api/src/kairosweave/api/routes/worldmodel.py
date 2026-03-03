"""World-model API routes (Cycle-6)."""

# ruff: noqa: B008

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from kairosweave.api.deps import get_session, get_worldmodel_service
from kairosweave.api.schemas import (
    EmbeddingBuildIn,
    EmbeddingBuildOut,
    EvalRunIn,
    OutcomeIn,
    OutcomeOut,
    PrecedentItem,
    PrecedentOut,
    PrecedentPersistIn,
    ScoreboardOut,
    SimilarItem,
    SimilarOut,
    SimilarSpec,
    SimulateIn,
    SimulateOut,
    SnapshotBuildIn,
    SnapshotBuildOut,
)
from kairosweave.services.worldmodel import WorldModelService
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/worldmodel", tags=["worldmodel"])


def _parse_optional_snapshot_id(snapshot_id: str | None) -> UUID | None:
    if not snapshot_id or snapshot_id.lower() == "null":
        return None
    try:
        return UUID(snapshot_id)
    except ValueError:
        return None


@router.post(
    "/snapshot/build",
    response_model=SnapshotBuildOut,
    responses={
        200: {"description": "Snapshot built (idempotent by graph_hash)"},
        400: {"description": "Malformed request body"},
        422: {"description": "Snapshot build rejected"},
    },
)
def build_snapshot(
    body: SnapshotBuildIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> SnapshotBuildOut:
    try:
        out = svc.build_snapshot(as_of=body.as_of)
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel snapshot build failed")
        raise HTTPException(status_code=422, detail="snapshot build rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel snapshot build unexpected error")
        raise
    return SnapshotBuildOut(**out)


@router.post(
    "/embedding/build",
    response_model=EmbeddingBuildOut,
    responses={
        200: {"description": "Embeddings built/upserted"},
        400: {"description": "Malformed request body"},
        404: {"description": "Snapshot not found"},
        422: {"description": "Embedding build rejected"},
    },
)
def build_embeddings(
    body: EmbeddingBuildIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> EmbeddingBuildOut:
    try:
        out = svc.train_embeddings(snapshot_id=body.snapshot_id)
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel embedding build failed")
        raise HTTPException(status_code=422, detail="embedding build rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel embedding build unexpected error")
        raise
    return EmbeddingBuildOut(**out)


@router.post(
    "/similar",
    response_model=SimilarOut,
    responses={
        200: {"description": "Hybrid world-model similarity"},
        400: {"description": "Malformed request body"},
        404: {"description": "Snapshot or embedding not found"},
        422: {"description": "Similarity query rejected"},
    },
)
def similar(
    body: SimilarSpec,
    svc: WorldModelService = Depends(get_worldmodel_service),
) -> SimilarOut:
    try:
        items, snapshot, explain = svc.similar(
            node_type=body.node_type,
            node_id=body.node_id,
            snapshot_id=body.snapshot_id,
            k=body.k,
            as_of=body.as_of,
            debug=body.debug,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        log.exception("worldmodel similarity failed")
        raise HTTPException(status_code=422, detail="similarity query rejected") from exc
    except Exception:
        log.exception("worldmodel similarity unexpected error")
        raise
    return SimilarOut(
        snapshot_id=snapshot.id,
        items=[SimilarItem(**item) for item in items],
        planner=explain,
    )


@router.post(
    "/precedents",
    response_model=PrecedentOut,
    responses={
        200: {"description": "Precedents persisted/retrieved"},
        400: {"description": "Malformed request body"},
        404: {"description": "Trace/snapshot/embedding not found"},
        422: {"description": "Precedent persistence rejected"},
    },
)
def precedents(
    body: PrecedentPersistIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> PrecedentOut:
    try:
        rows, snapshot = svc.persist_precedents(
            trace_id=body.trace_id,
            as_of=body.as_of,
            snapshot_id=body.snapshot_id,
            k=body.k,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel precedent persistence failed")
        raise HTTPException(status_code=422, detail="precedent persistence rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel precedent persistence unexpected error")
        raise

    as_of_out = rows[0].as_of if rows else (body.as_of or snapshot.as_of or datetime.now(tz=UTC))
    return PrecedentOut(
        trace_id=body.trace_id,
        as_of=as_of_out,
        snapshot_id=snapshot.id,
        items=[
            PrecedentItem(
                ord=row.ord,
                node_type=row.node_type,
                node_id=row.node_id,
                score=row.score,
                details=row.details,
            )
            for row in rows
        ],
    )


@router.post(
    "/outcomes",
    response_model=OutcomeOut,
    responses={
        200: {"description": "Outcome recorded"},
        400: {"description": "Malformed request body"},
        404: {"description": "Trace not found"},
        422: {"description": "Outcome write rejected"},
    },
)
def outcomes(
    body: OutcomeIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> OutcomeOut:
    try:
        row = svc.record_outcome(
            trace_id=body.trace_id,
            metric=body.metric,
            value=body.value,
            observed_at=body.observed_at,
            linked_fact_id=body.linked_fact_id,
            meta=body.meta,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel outcome write failed")
        raise HTTPException(status_code=422, detail="outcome write rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel outcome write unexpected error")
        raise
    return OutcomeOut(
        id=row.id,
        trace_id=row.trace_id,
        metric=row.metric,
        value=row.value,
        observed_at=row.observed_at,
        linked_fact_id=row.linked_fact_id,
        meta=row.meta,
    )


@router.post(
    "/simulate",
    response_model=SimulateOut,
    responses={
        200: {"description": "Counterfactual stub response"},
        400: {"description": "Malformed request body"},
        404: {"description": "Trace/snapshot/embedding not found"},
        422: {"description": "Simulation rejected"},
    },
)
def simulate(
    body: SimulateIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> SimulateOut:
    try:
        out = svc.simulate(
            trace_id=body.trace_id,
            metric=body.metric,
            as_of=body.as_of,
            snapshot_id=body.snapshot_id,
            k=body.k,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel simulate failed")
        raise HTTPException(status_code=422, detail="simulate rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel simulate unexpected error")
        raise
    return SimulateOut(**out)


@router.post(
    "/eval",
    response_model=ScoreboardOut,
    responses={
        200: {"description": "Offline eval completed"},
        400: {"description": "Malformed request body"},
        404: {"description": "Snapshot not found"},
        422: {"description": "Eval run rejected"},
    },
)
def eval_run(
    body: EvalRunIn,
    svc: WorldModelService = Depends(get_worldmodel_service),
    session: Session = Depends(get_session),
) -> ScoreboardOut:
    try:
        board, _snapshot = svc.run_eval(snapshot_id=body.snapshot_id)
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("worldmodel eval failed")
        raise HTTPException(status_code=422, detail="eval rejected") from exc
    except Exception:
        session.rollback()
        log.exception("worldmodel eval unexpected error")
        raise
    return ScoreboardOut(
        snapshot_id=board.snapshot_id,
        evaluated_at=board.evaluated_at,
        case_count=board.case_count,
        hit_at_10=board.hit_at_10,
        avg_lift=board.avg_lift,
        payload=board.payload,
    )


@router.get(
    "/scoreboard",
    response_model=ScoreboardOut,
    responses={
        200: {"description": "Latest (or selected) eval scoreboard"},
        404: {"description": "No scoreboard found"},
        422: {"description": "Scoreboard query rejected"},
    },
)
def scoreboard(
    snapshot_id: str | None = Query(
        None,
        description="Optional snapshot id (UUID); invalid/null strings treated as latest.",
    ),
    svc: WorldModelService = Depends(get_worldmodel_service),
) -> ScoreboardOut:
    parsed_snapshot_id = _parse_optional_snapshot_id(snapshot_id)
    try:
        board = svc.get_scoreboard(snapshot_id=parsed_snapshot_id)
    except SQLAlchemyError as exc:
        log.exception("worldmodel scoreboard query failed")
        raise HTTPException(status_code=422, detail="scoreboard query rejected") from exc
    if board is None:
        raise HTTPException(status_code=404, detail="scoreboard not found")
    return ScoreboardOut(
        snapshot_id=board.snapshot_id,
        evaluated_at=board.evaluated_at,
        case_count=board.case_count,
        hit_at_10=board.hit_at_10,
        avg_lift=board.avg_lift,
        payload=board.payload,
    )
