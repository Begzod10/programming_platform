"""Printable Full Stack Developer certificate (A4 landscape PDF).

Drawn from scratch with reportlab (the course-certificate template has
"COURSE CERTIFICATE" baked in). DejaVu TTF fonts are embedded so Cyrillic
and the Uzbek ʻ/ʼ letters render. The QR code points at the public verify page.
"""
import io
from datetime import datetime
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

VERIFY_BASE_URL = "https://tech.gennis.uz/verify/"

_STATIC = Path(__file__).resolve().parent.parent / "static"
_FONTS = ("DejaVuSans", "DejaVuSans-Bold", "DejaVuSerif-Bold")
SANS, SANS_B, SERIF_B = _FONTS
_LOGO = _STATIC / "logos" / "gennis_tech.png"

BLUE, DARK, GREY, GOLD = HexColor("#1565c0"), HexColor("#0d2747"), HexColor("#5f6b7a"), HexColor("#c9a227")

TEXTS = {
    "uz": {
        "certifies": "Ushbu sertifikat tasdiqlaydiki",
        "body1": "frontend va backend bo'yicha real jamoaviy loyihalarni muvaffaqiyatli bajarib,",
        "body2": "Full Stack Developer dasturini himoya qildi.",
        "evidence": "Asosiy dalillar",
        "scan": "Tekshirish: skanerlang",
        "date": "Berilgan sana",
        "teacher": "O'qituvchi",
        "code": "Sertifikat kodi",
        "verify": "Haqiqiyligini tekshirish:",
        "revoked": "BEKOR QILINGAN",
        "months": ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
                   "sentabr", "oktabr", "noyabr", "dekabr"],
    },
    "ru": {
        "certifies": "Настоящий сертификат подтверждает, что",
        "body1": "успешно выполнил(а) реальные командные проекты по frontend и backend",
        "body2": "и защитил(а) программу Full Stack Developer.",
        "evidence": "Ключевые достижения",
        "scan": "Проверка: отсканируйте",
        "date": "Дата выдачи",
        "teacher": "Преподаватель",
        "code": "Сертификат №",
        "verify": "Проверить подлинность:",
        "revoked": "ОТОЗВАН",
        "months": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
                   "сентября", "октября", "ноября", "декабря"],
    },
}

_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if not _fonts_ready:
        for name in _FONTS:
            pdfmetrics.registerFont(TTFont(name, str(_STATIC / "fonts" / f"{name}.ttf")))
        _fonts_ready = True


def fit_font_size(text: str, font: str, size: float, max_width: float, min_size: float = 12) -> float:
    """Largest size <= `size` at which `text` fits in `max_width` (never below min_size)."""
    _register_fonts()
    while size > min_size and stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def _ellipsize(text: str, font: str, size: float, max_width: float) -> str:
    if stringWidth(text, font, size) <= max_width:
        return text
    while text and stringWidth(text + "…", font, size) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def evidence_lines(evidence: list, lang: str = "uz", limit: int = 8) -> list[str]:
    """One line per requirement: its title plus the distinct project titles behind it."""
    lines = []
    for req in evidence or []:
        if not isinstance(req, dict):
            continue
        if req.get("key") == "capstone":   # the solo capstone: its name and live link, always the first line
            cap = next((e for e in req.get("evidence") or [] if isinstance(e, dict)), None)
            if cap and cap.get("project_title"):
                link = (cap.get("live_url") or cap.get("github_url") or "").replace("https://", "")
                lines.insert(0, f"Capstone: {cap['project_title']}" + (f" — {link}" if link else ""))
            continue
        title = (req.get("title_ru") if lang == "ru" else None) or req.get("title_uz") or req.get("key") or ""
        projects = []
        for ev in req.get("evidence") or []:
            p = ev.get("project_title") if isinstance(ev, dict) else None
            if p and p not in projects:
                projects.append(p)
        line = f"{title} — {', '.join(projects)}" if projects else title
        if line:
            lines.append(line)
    return lines[:limit]


def _format_date(dt, months) -> str:
    if not isinstance(dt, datetime):
        return "—"
    return f"{dt.day} {months[dt.month - 1]} {dt.year}"


def render_certificate_pdf(*, code: str, full_name: str, issued_at, teacher_name: str,
                           evidence: list, revoked: bool, lang: str = "uz") -> bytes:
    _register_fonts()
    t = TEXTS.get(lang, TEXTS["uz"])
    W, H = landscape(A4)
    url = VERIFY_BASE_URL + code
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Full Stack Developer — {full_name}")
    c.setAuthor("Gennis Tech")

    # frame
    c.setFillColor(HexColor("#ffffff")); c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setStrokeColor(BLUE); c.setLineWidth(6); c.rect(18, 18, W - 36, H - 36)
    c.setStrokeColor(GOLD); c.setLineWidth(1.2); c.rect(30, 30, W - 60, H - 60)

    # header
    if _LOGO.exists():
        c.drawImage(str(_LOGO), 48, H - 128, 88, 88, mask="auto")
    c.setFillColor(GREY); c.setFont(SANS, 10)
    c.drawRightString(W - 50, H - 60, "tech.gennis.uz")
    c.setFillColor(BLUE); c.setFont(SANS_B, 13)
    c.drawCentredString(W / 2, H - 80, "GENNIS TECH")
    c.setFillColor(DARK); c.setFont(SERIF_B, 40)
    c.drawCentredString(W / 2, H - 128, "Full Stack Developer")
    c.setFillColor(GOLD); c.rect(W / 2 - 90, H - 142, 180, 2, fill=1, stroke=0)
    c.setFillColor(GREY); c.setFont(SANS, 12)
    c.drawCentredString(W / 2, H - 168, t["certifies"])

    name = (full_name or "—").strip()
    max_name_w = W - 220
    size = fit_font_size(name, SERIF_B, 30, max_name_w, min_size=14)
    name = _ellipsize(name, SERIF_B, size, max_name_w)
    c.setFillColor(BLUE); c.setFont(SERIF_B, size)
    c.drawCentredString(W / 2, H - 208, name)

    c.setFillColor(DARK); c.setFont(SANS, 12)
    c.drawCentredString(W / 2, H - 234, t["body1"])
    c.drawCentredString(W / 2, H - 250, t["body2"])

    # evidence
    x0, y = 70, H - 280
    c.setFillColor(DARK); c.setFont(SANS_B, 11); c.drawString(x0, y, t["evidence"])
    y -= 18
    c.setFont(SANS, 10)
    for line in evidence_lines(evidence, lang):
        c.setFillColor(BLUE); c.circle(x0 + 3, y + 3.5, 2, fill=1, stroke=0)
        c.setFillColor(DARK); c.drawString(x0 + 12, y, _ellipsize(line, SANS, 10, W - 360))
        y -= 15

    # QR → public verify page
    qr = QrCodeWidget(url)
    b = qr.getBounds()
    s = 120
    d = Drawing(s, s, transform=[s / (b[2] - b[0]), 0, 0, s / (b[3] - b[1]), 0, 0])
    d.add(qr)
    qx, qy = W - 200, 118
    renderPDF.draw(d, c, qx, qy)
    c.setFillColor(GREY); c.setFont(SANS, 8)
    c.drawCentredString(qx + s / 2, qy - 6, t["scan"])

    # footer
    fy = 78
    c.setStrokeColor(GREY); c.setLineWidth(0.6)
    for fx, label, val in ((70, t["date"], _format_date(issued_at, t["months"])),
                           (270, t["teacher"], teacher_name or "—"),
                           (470, t["code"], code)):
        c.setFillColor(DARK); c.setFont(SANS_B, 12)
        c.drawString(fx, fy + 8, _ellipsize(val, SANS_B, 12, 170))
        c.line(fx, fy, fx + 170, fy)
        c.setFillColor(GREY); c.setFont(SANS, 9); c.drawString(fx, fy - 13, label)
    c.setFont(SANS, 7.5); c.setFillColor(GREY)
    c.drawString(70, 42, f"{t['verify']} {url}")

    if revoked:
        c.saveState()
        c.setFillColor(Color(0.85, 0.1, 0.1, alpha=0.28)); c.setFont(SANS_B, 84)
        c.translate(W / 2, H / 2); c.rotate(28)
        c.drawCentredString(0, -20, t["revoked"])
        c.restoreState()

    c.showPage()
    c.save()
    return buf.getvalue()
