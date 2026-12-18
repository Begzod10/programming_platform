"""The pages a teacher's description asks for, for a frontend-only ("Backend yo'q") team project.

Team 30 «Avtosalon sayti» (2026-12-18): the description listed five pages (bosh sahifa, mashinalar katalogi,
mashina sahifasi, kredit va to'lov shartlari, aloqa) and the plan built three others. The pages are read here by
code, without an AI call, so every listed page reaches the contract and exactly one member's task:

- the items of a list under a heading that names pages ("Sahifalar:", "Страницы:", "Pages:"),
- any other list item that names a page ("Mashina sahifasi — ..."),
- an inline list after such a heading ("Sahifalar: bosh sahifa, katalog, aloqa"),
- plain lines "Name: explanation" with a short name (1-5 words), the way teachers type it in the form (prod
  project 18) — only when at least two such lines are there (a page list), and not for names like
  "Texnologiyalar" or "Muddat" that label something else.

Items about every page (shared header/footer, mobile layout) are not pages. The home page ("bosh sahifa",
"главная") always comes first: it is index.html, owned by the lead. Nothing found -> [] (the AI contract's pages
stand)."""
import re
from typing import Optional

MAX_PAGES = 8
HOME_STEM = "bosh_sahifa"

_BULLET_RE = re.compile(r"^\s*(?:[-*•–—]|\d{1,2}[.)])\s+(.+?)\s*$")
_HEADING_RE = re.compile(r"^\s*(?:sahifalar|sahifalari|страницы|pages)\b[^:]*:\s*(.*)$", re.I)
_PAGE_WORD_RE = re.compile(r"(?<![\w'’ʻʼ])(?:sahifa|sahifasi|sahifalari|страница|страницы|page)(?![\w'’ʻʼ])", re.I)
# A line about all pages (shared parts, layout), not a page of its own.
_NOT_A_PAGE_RE = re.compile(r"header|footer|navbar|navigats|навигац|mobil|мобил|responsive|adaptiv|адаптив|"
                            r"barcha|hamma|har\s+bir|всех|каждой|все\s|umumiy|общ", re.I)
_HOME_RE = re.compile(r"^(?:bosh|asosiy)\s+sahifa|главная|^home\b|^asosiy$", re.I)
# "Mashinalar katalogi: kartochkalar ..." — a short name, then ":" and the explanation.
_NAME_LINE_RE = re.compile(r"^\s*([^\W\d_][\w'’ʻʼ‘`-]*(?:\s+[\w'’ʻʼ‘`-]+){0,4})\s*:\s+\S")
# Names of a "Name: ..." line that are not pages (the project's technologies, deadline, design ...).
_NOT_A_PAGE_NAME_RE = re.compile(r"^(?:texnolog|технолог|stack|стек|muddat|срок|deadline|dizayn|дизайн|design|"
                                 r"rang|цвет|shrift|шрифт|maqsad|цель|talab|требован|eslatma|примеч|izoh|"
                                 r"loyiha|проект|jamoa|команд|til|язык|kurs|курс|vazifa|задач|baholash|оценк)",
                                 re.I)
_MIN_NAME_LINES = 2
_SPLIT_RE = re.compile(r"\s+[—–-]\s+|:\s|\(|\s+—|,")
_APOSTROPHES_RE = re.compile(r"[’‘ʻʼ`´']")
_DROP_WORDS = {"va", "hamda", "bilan", "uchun", "и", "с", "для", "and", "the", "of",
               "sahifa", "sahifasi", "sahifalari", "страница", "page"}
_RESERVED = {"index", "api", "auth", "login", "styles", "app"}
_CYR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяўқғҳ",
                ["a", "b", "v", "g", "d", "e", "yo", "j", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                 "u", "f", "x", "ts", "ch", "sh", "sh", "", "y", "", "e", "yu", "ya", "o", "q", "g", "h"]))


def _latin(text: str) -> str:
    text = _APOSTROPHES_RE.sub("", text.lower())
    return "".join(_CYR.get(ch, ch) for ch in text)


def page_stem(name: str) -> Optional[str]:
    """'Kredit va to'lov shartlari' -> 'kredit_tolov_shartlari'; 'Mashina sahifasi' -> 'mashina'."""
    if _HOME_RE.search(name.strip()):
        return HOME_STEM
    words = [w for w in re.findall(r"[a-z0-9]+", _latin(name)) if w not in _DROP_WORDS]
    if not words:
        return None
    stem = ""
    for w in words[:3]:
        candidate = f"{stem}_{w}" if stem else w
        if len(candidate) > 24:
            break
        stem = candidate
    stem = stem or words[0][:24]
    if not stem[0].isalpha():
        stem = f"p_{stem}"[:24]
    if len(stem) < 2:
        return None
    return f"{stem}_sahifa" if stem in _RESERVED else stem


def _name_of(item: str) -> str:
    """The page's name: the item up to its explanation ("Aloqa — manzil, telefon" -> "Aloqa")."""
    return _SPLIT_RE.split(item, maxsplit=1)[0].strip(" .;:")


def extract_pages(description: Optional[str]) -> list[str]:
    """Page stems in the teacher's order, the home page first; [] when the description lists no pages."""
    names: list[str] = []
    name_lines: list[str] = []      # plain "Name: explanation" lines, kept only when they form a list
    under_heading = False
    for line in (description or "").splitlines():
        if not line.strip():
            under_heading = False
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            under_heading = True
            inline = heading.group(1).strip()
            if inline:
                names += [p.strip(" .;") for p in inline.split(",") if p.strip(" .;")]
            continue
        m = _BULLET_RE.match(line)
        if not m:
            under_heading = False
            named = _NAME_LINE_RE.match(line)
            if named:
                name = named.group(1).strip()
                if not _NOT_A_PAGE_RE.search(name) and not _NOT_A_PAGE_NAME_RE.search(name):
                    name_lines.append(name)
            continue
        item = m.group(1).strip()
        name = _name_of(item)
        if _NOT_A_PAGE_RE.search(name):
            continue
        if under_heading or _PAGE_WORD_RE.search(name) or _HOME_RE.search(name):
            names.append(name)
    if len(name_lines) >= _MIN_NAME_LINES:
        names += name_lines
    stems: list[str] = []
    for name in names:
        stem = page_stem(name)
        if stem and stem not in stems:
            stems.append(stem)
    if not stems or stems == [HOME_STEM]:
        return []
    if HOME_STEM in stems:
        stems.remove(HOME_STEM)
    return [HOME_STEM] + stems[:MAX_PAGES - 1]


def with_requested_pages(blueprint: dict, pages: list[str]) -> dict:
    """The static contract with the teacher's pages instead of the AI's (or the code fallback's); `requested_pages`
    tells the validator to hold the plan to them. Anything but a static blueprint, or no pages, is unchanged."""
    if blueprint.get("kind") != "static" or not pages:
        return blueprint
    return {**blueprint, "pages": list(pages), "requested_pages": list(pages)}
