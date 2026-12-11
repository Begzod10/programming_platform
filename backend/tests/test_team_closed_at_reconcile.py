"""Prod deploys do not run alembic: team_project_teams.closed_at (the teacher's «Jamoani yopish») reaches
existing prod tables through the idempotent ALTERs in app.db.database._reconcile_indexes."""
from app.db.database import _reconcile_indexes
from app.models.team_project import TeamProjectTeam


class _RecordingConn:
    def __init__(self):
        self.sql = []

    async def execute(self, stmt, *args, **kwargs):
        self.sql.append(str(stmt))

    def begin_nested(self):
        conn = self

        class _Nested:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False
        return _Nested()


async def test_startup_adds_the_closed_at_column_to_existing_teams():
    conn = _RecordingConn()
    await _reconcile_indexes(conn)
    assert "ALTER TABLE team_project_teams ADD COLUMN IF NOT EXISTS closed_at TIMESTAMP WITH TIME ZONE" in conn.sql


def test_team_model_has_nullable_closed_at():
    col = TeamProjectTeam.__table__.c.closed_at
    assert col.nullable is True
    assert col.type.timezone is True
