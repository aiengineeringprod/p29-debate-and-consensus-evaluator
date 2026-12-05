"""Engine construction and schema. Created at startup with explicit SQL (no generated migrations)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# Each statement runs separately (asyncpg rejects multi-statement prepared SQL).
SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS comparisons_v1 (
      id uuid PRIMARY KEY, tenant_id varchar(80) NOT NULL, caller_id varchar(80) NOT NULL,
      purpose varchar(200) NOT NULL, idempotency_key varchar(128) NOT NULL, fingerprint char(64) NOT NULL,
      status varchar(16) NOT NULL CHECK (status IN ('queued','running','completed','failed')),
      report jsonb, error_code varchar(64), trace_id char(32) NOT NULL,
      created_at timestamptz NOT NULL, finished_at timestamptz, updated_at timestamptz NOT NULL,
      UNIQUE (tenant_id, idempotency_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS debates_v1 (
      id uuid PRIMARY KEY,
      tenant_id varchar(80) NOT NULL,
      caller_id varchar(80) NOT NULL,
      role varchar(16) NOT NULL CHECK (role IN ('reader','operator','steward')),
      purpose varchar(200) NOT NULL,
      scenario varchar(64) NOT NULL,
      question_hash char(64) NOT NULL,
      question_preview varchar(120) NOT NULL,
      options jsonb NOT NULL DEFAULT '[]',
      status varchar(16) NOT NULL CHECK (status IN ('queued','running','completed','failed')),
      termination_reason varchar(32),
      error_code varchar(64),
      error_message varchar(300),
      verdict varchar(24) CHECK (verdict IN ('consensus_reached','no_consensus')),
      verdict_option varchar(40),
      final_score double precision,
      rounds jsonb NOT NULL DEFAULT '[]',
      unresolved jsonb NOT NULL DEFAULT '[]',
      citations jsonb NOT NULL DEFAULT '[]',
      limits jsonb NOT NULL,
      usage jsonb NOT NULL DEFAULT '{}',
      estimated_cost_usd double precision NOT NULL DEFAULT 0,
      idempotency_key varchar(128),
      fingerprint char(64),
      correlation_id varchar(64) NOT NULL,
      trace_id char(32) NOT NULL,
      cancel_requested boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL,
      started_at timestamptz,
      finished_at timestamptz,
      updated_at timestamptz NOT NULL,
      CONSTRAINT uq_debate_idempotency UNIQUE (tenant_id, idempotency_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS debates_tenant_created_idx ON debates_v1 (tenant_id, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS debate_events_v1 (
      id bigserial PRIMARY KEY,
      debate_id uuid NOT NULL REFERENCES debates_v1(id) ON DELETE CASCADE,
      seq integer NOT NULL,
      span_id char(16) NOT NULL,
      kind varchar(16) NOT NULL,
      actor varchar(80) NOT NULL,
      subject varchar(120) NOT NULL,
      outcome varchar(16) NOT NULL,
      summary varchar(240) NOT NULL,
      detail jsonb NOT NULL DEFAULT '{}',
      offset_ms integer NOT NULL DEFAULT 0 CHECK (offset_ms >= 0),
      duration_ms integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
      created_at timestamptz NOT NULL,
      UNIQUE (debate_id, seq)
    )
    """,
)


def create_engine_for(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={"timeout": 5, "command_timeout": 10},
    )


async def initialize_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for statement in SCHEMA_STATEMENTS:
            await connection.execute(text(statement))


async def database_ready(engine: AsyncEngine) -> bool:
    async with engine.connect() as connection:
        return await connection.scalar(text("SELECT 1")) == 1
