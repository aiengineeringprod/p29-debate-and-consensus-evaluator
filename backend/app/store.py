"""Durable state: debates, ordered events and cancellation. Every debate query is tenant-scoped."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

JSON_COLUMNS = ("options", "limits", "usage", "rounds", "unresolved", "citations", "detail", "report")


def _decode(row: Any) -> dict[str, Any]:
    data = dict(row._mapping)
    for key in JSON_COLUMNS:
        if isinstance(data.get(key), str):
            data[key] = json.loads(data[key])
    for key in ("id", "debate_id"):
        if isinstance(data.get(key), UUID):
            data[key] = str(data[key])
    return data


class DebateStore:
    def __init__(self, engine: AsyncEngine):
        self.engine = engine

    async def insert_comparison(self, row: dict[str, Any]) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO comparisons_v1 (id, tenant_id, caller_id, purpose, idempotency_key, fingerprint, "
                "status, trace_id, created_at, updated_at) VALUES "
                "(:id, :tenant_id, :caller_id, :purpose, :idempotency_key, :fingerprint, :status, "
                ":trace_id, :created_at, :created_at)"
            ), row)

    async def find_comparison(self, tenant_id: str, key: str) -> dict[str, Any] | None:
        async with self.engine.connect() as connection:
            row = (await connection.execute(text(
                "SELECT * FROM comparisons_v1 WHERE tenant_id = :tenant AND idempotency_key = :key"
            ), {"tenant": tenant_id, "key": key})).first()
        return _decode(row) if row else None

    async def get_comparison(self, tenant_id: str, comparison_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as connection:
            row = (await connection.execute(text(
                "SELECT * FROM comparisons_v1 WHERE tenant_id = :tenant AND id = CAST(:id AS uuid)"
            ), {"tenant": tenant_id, "id": comparison_id})).first()
        return _decode(row) if row else None

    async def list_comparisons(self, tenant_id: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as connection:
            rows = (await connection.execute(text(
                "SELECT * FROM comparisons_v1 WHERE tenant_id = :tenant ORDER BY created_at DESC LIMIT :limit"
            ), {"tenant": tenant_id, "limit": limit})).all()
        return [_decode(row) for row in rows]

    async def update_comparison(
        self, comparison_id: str, *, status: str, report: dict[str, Any] | None = None,
        error_code: str | None = None, finished_at: datetime | None = None,
    ) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(text(
                "UPDATE comparisons_v1 SET status = :status, report = CAST(:report AS jsonb), "
                "error_code = :error, finished_at = :finished, updated_at = :now WHERE id = CAST(:id AS uuid)"
            ), {"id": comparison_id, "status": status, "report": json.dumps(report) if report is not None else None,
                "error": error_code, "finished": finished_at, "now": datetime.now(UTC)})

    async def insert_debate(self, row: dict[str, Any]) -> None:
        values = dict(row)
        for key in ("options", "limits", "usage", "rounds", "unresolved", "citations"):
            values[key] = json.dumps(values.get(key, {} if key in {"limits", "usage"} else []))
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO debates_v1 (id, tenant_id, caller_id, role, purpose, scenario, question_hash,
                      question_preview, options, status, limits, usage, rounds, unresolved, citations,
                      idempotency_key, fingerprint, correlation_id, trace_id, created_at, updated_at)
                    VALUES (:id, :tenant_id, :caller_id, :role, :purpose, :scenario, :question_hash,
                      :question_preview, CAST(:options AS jsonb), :status, CAST(:limits AS jsonb),
                      CAST(:usage AS jsonb), CAST(:rounds AS jsonb), CAST(:unresolved AS jsonb),
                      CAST(:citations AS jsonb), :idempotency_key, :fingerprint, :correlation_id, :trace_id,
                      :created_at, :updated_at)
                    """
                ),
                values,
            )

    async def find_by_idempotency(self, tenant_id: str, key: str) -> dict[str, Any] | None:
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT * FROM debates_v1 WHERE tenant_id = :tenant AND idempotency_key = :key"),
                    {"tenant": tenant_id, "key": key},
                )
            ).first()
        return _decode(row) if row else None

    async def get_debate(self, tenant_id: str, debate_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT * FROM debates_v1 WHERE tenant_id = :tenant AND id = CAST(:id AS uuid)"),
                    {"tenant": tenant_id, "id": debate_id},
                )
            ).first()
        return _decode(row) if row else None

    async def list_debates(self, tenant_id: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as connection:
            rows = (
                await connection.execute(
                    text("SELECT * FROM debates_v1 WHERE tenant_id = :tenant ORDER BY created_at DESC LIMIT :limit"),
                    {"tenant": tenant_id, "limit": limit},
                )
            ).all()
        return [_decode(row) for row in rows]

    async def update_debate(self, debate_id: str, **fields: Any) -> None:
        encoded = dict(fields)
        assignments = []
        for key in list(encoded):
            if key in JSON_COLUMNS:
                encoded[key] = json.dumps(encoded[key])
                assignments.append(f"{key} = CAST(:{key} AS jsonb)")
            else:
                assignments.append(f"{key} = :{key}")
        encoded["updated_at"] = datetime.now(UTC)
        assignments.append("updated_at = :updated_at")
        encoded["debate_id"] = debate_id
        async with self.engine.begin() as connection:
            await connection.execute(
                text(f"UPDATE debates_v1 SET {', '.join(assignments)} WHERE id = CAST(:debate_id AS uuid)"),
                encoded,
            )

    async def request_cancel(self, tenant_id: str, debate_id: str) -> dict[str, Any] | None:
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE debates_v1 SET cancel_requested = true, updated_at = :now "
                    "WHERE tenant_id = :tenant AND id = CAST(:id AS uuid)"
                ),
                {"tenant": tenant_id, "id": debate_id, "now": datetime.now(UTC)},
            )
        return await self.get_debate(tenant_id, debate_id)

    async def is_cancel_requested(self, debate_id: str) -> bool:
        async with self.engine.connect() as connection:
            value = await connection.scalar(
                text("SELECT cancel_requested FROM debates_v1 WHERE id = CAST(:id AS uuid)"), {"id": debate_id}
            )
        return bool(value)

    async def add_event(self, debate_id: str, event: dict[str, Any]) -> None:
        values = {**event, "debate_id": debate_id, "detail": json.dumps(event.get("detail", {}))}
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO debate_events_v1 (debate_id, seq, span_id, kind, actor, subject, outcome, summary,
                      detail, offset_ms, duration_ms, created_at)
                    VALUES (CAST(:debate_id AS uuid), :seq, :span_id, :kind, :actor, :subject, :outcome, :summary,
                      CAST(:detail AS jsonb), :offset_ms, :duration_ms, :created_at)
                    """
                ),
                values,
            )

    async def list_events(self, debate_id: str) -> list[dict[str, Any]]:
        async with self.engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT seq, span_id, kind, actor, subject, outcome, summary, detail, offset_ms, "
                        "duration_ms, created_at FROM debate_events_v1 WHERE debate_id = CAST(:id AS uuid) ORDER BY seq"
                    ),
                    {"id": debate_id},
                )
            ).all()
        return [_decode(row) for row in rows]

    async def reconcile_interrupted(self) -> int:
        """Debates that were queued or running when the process stopped cannot be resumed safely."""
        async with self.engine.begin() as connection:
            await connection.execute(text(
                "UPDATE comparisons_v1 SET status = 'failed', error_code = 'RUN_INTERRUPTED', "
                "finished_at = :now, updated_at = :now WHERE status IN ('queued','running')"
            ), {"now": datetime.now(UTC)})
            result = await connection.execute(
                text(
                    "UPDATE debates_v1 SET status = 'failed', termination_reason = 'internal_failure', "
                    "error_code = 'RUN_INTERRUPTED', error_message = 'Debate was interrupted by a restart', "
                    "finished_at = :now, updated_at = :now WHERE status IN ('queued','running')"
                ),
                {"now": datetime.now(UTC)},
            )
        return result.rowcount or 0

    async def debates_since(self, tenant_id: str, hours: int) -> list[dict[str, Any]]:
        since = datetime.now(UTC) - timedelta(hours=hours)
        async with self.engine.connect() as connection:
            rows = (
                await connection.execute(
                    text("SELECT * FROM debates_v1 WHERE tenant_id = :tenant AND created_at >= :since"),
                    {"tenant": tenant_id, "since": since},
                )
            ).all()
        return [_decode(row) for row in rows]

    async def round_limit_stops_since(self, tenant_id: str, hours: int) -> int:
        """Debates that ended at the round limit, counted from the guard events of one tenant."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        async with self.engine.connect() as connection:
            value = await connection.scalar(
                text(
                    "SELECT count(*) FROM debate_events_v1 e JOIN debates_v1 d ON d.id = e.debate_id "
                    "WHERE d.tenant_id = :tenant AND e.created_at >= :since AND e.subject = 'ROUND_LIMIT'"
                ),
                {"tenant": tenant_id, "since": since},
            )
        return int(value or 0)
