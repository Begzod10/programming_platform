import io

from PyPDF2 import PdfReader

from app.utils import fullstack_certificate_pdf as fpdf
from tests.test_fullstack_certificate_defense import BASE
from tests.test_fullstack_certificate_public import _certified


def _text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    assert len(reader.pages) == 1
    w, h = (float(v) for v in reader.pages[0].mediabox[2:])
    assert w > h  # A4 landscape
    return reader.pages[0].extract_text()


async def test_pdf_is_public_and_contains_certificate_data(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fqa")
    r = await async_client.get(f"{BASE}/verify/{code.lower()}/pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store"
    assert f"fullstack-{code}.pdf" in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF")
    text = _text(r.content)
    assert "Full Stack Developer" in text
    assert code in text
    assert f"https://tech.gennis.uz/verify/{code}" in text
    assert "BEKOR QILINGAN" not in text
    assert username not in text


async def test_pdf_unknown_code_404(async_client, db_session):
    assert (await async_client.get(f"{BASE}/verify/NOPE234567/pdf")).status_code == 404


async def test_pdf_revoked_has_watermark(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fqb")
    await async_client.post(f"{BASE}/certificates/{cid}/revoke", headers=th, json={"reason": "cheating"})
    r = await async_client.get(f"{BASE}/verify/{code}/pdf")
    assert r.status_code == 200
    text = _text(r.content)
    assert "BEKOR QILINGAN" in text
    assert "cheating" not in text


async def test_pdf_qr_points_to_verify_page(async_client, db_session, monkeypatch):
    seen = []
    real = fpdf.QrCodeWidget

    def spy(value, *a, **kw):
        seen.append(value)
        return real(value, *a, **kw)

    monkeypatch.setattr(fpdf, "QrCodeWidget", spy)
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fqc")
    assert (await async_client.get(f"{BASE}/verify/{code}/pdf")).status_code == 200
    assert seen == [f"https://tech.gennis.uz/verify/{code}"]


async def test_pdf_russian_variant(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fqd")
    r = await async_client.get(f"{BASE}/verify/{code}/pdf?lang=ru")
    assert r.status_code == 200
    text = _text(r.content)
    assert "Фронтенд" in text and "Сертификат" in text


def test_render_handles_cyrillic_apostrophe_and_long_names():
    long_name = "Ozodbek Ғайратов Shoʻxratovich " * 4
    content = fpdf.render_certificate_pdf(
        code="FS7K2Q9M", full_name=long_name, issued_at=None, teacher_name="Begzod",
        evidence=[{"key": "frontend", "title_uz": "Frontend: 2 ta loyiha", "title_ru": "Фронтенд",
                   "evidence": [{"project_title": "Onlayn doʻkon"}, {"project_title": "Kutubxona"}]}],
        revoked=False)
    text = _text(content)
    assert "Ғайратов" in text and "Shoʻxratovich" in text
    assert "Onlayn doʻkon" in text
    assert fpdf.fit_font_size(long_name, "DejaVuSerif-Bold", 30, 500) < 30
    assert fpdf.fit_font_size("Ali", "DejaVuSerif-Bold", 30, 500) == 30
