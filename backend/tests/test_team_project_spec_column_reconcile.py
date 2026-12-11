"""Prod deploys do not run alembic: new columns reach existing prod tables through the idempotent ALTERs in
app.db.database._reconcile_indexes. team_projects.spec_json (teacher-written projects) must be in that list,
or every team-projects query fails on prod with "column spec_json does not exist"."""
from app.db.database import _reconcile_indexes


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


async def test_startup_adds_the_spec_json_column_to_existing_team_projects():
    conn = _RecordingConn()
    await _reconcile_indexes(conn)
    assert "ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS spec_json TEXT" in conn.sql
