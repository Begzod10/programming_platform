import pytest
from sqlalchemy.exc import IntegrityError

from app.models.fullstack import FullStackCertificate, REQUESTED, PASSED, FAILED
from tests.fullstack_helpers import make_student


def test_status_constants():
    assert (REQUESTED, PASSED, FAILED) == ("requested", "passed", "failed")


async def _cert(student_id, code):
    return FullStackCertificate(student_id=student_id, code=code, evidence_json="{}")


async def test_certificate_student_is_unique_and_code_is_unique(async_client, db_session):
    a = await make_student(async_client, "fsm_a")
    b = await make_student(async_client, "fsm_b")

    db_session.add(await _cert(a, "AAAAAAAAAA"))
    await db_session.commit()

    db_session.add(await _cert(a, "BBBBBBBBBB"))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    db_session.add(await _cert(b, "AAAAAAAAAA"))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
