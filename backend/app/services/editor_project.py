"""Files of a lesson project written in the in-browser editor: limits,
validation and the ZIP the server builds on submit (so the existing ZIP
pipeline — checks, AI review, teacher download — stays unchanged)."""
import io
import re
import zipfile

MAX_FILES = 10
MAX_FILE_BYTES = 100 * 1024
MAX_TOTAL_BYTES = 300 * 1024
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}\.(html|css|js)$")

DEFAULT_FILES = [
    {"name": "index.html", "content": (
        "<!DOCTYPE html>\n<html>\n<head>\n  <meta charset=\"utf-8\">\n"
        "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "  <title>Mening saytim</title>\n  <link rel=\"stylesheet\" href=\"style.css\">\n"
        "</head>\n<body>\n  <h1>Salom, dunyo!</h1>\n\n  <script src=\"script.js\"></script>\n"
        "</body>\n</html>\n")},
    {"name": "style.css", "content": "body {\n  font-family: sans-serif;\n}\n"},
    {"name": "script.js", "content": ""},
]


class EditorFilesError(ValueError):
    """The message is shown to the student as is (uz / ru)."""


def validate_files(files) -> list[dict]:
    """Return the files as a clean [{"name", "content"}] list or raise EditorFilesError."""
    clean, seen, total = [], set(), 0
    if len(files) > MAX_FILES:
        raise EditorFilesError(f"Ko'pi bilan {MAX_FILES} ta fayl / Не больше {MAX_FILES} файлов")
    for f in files:
        name, content = f["name"], f["content"]
        if not _NAME_RE.match(name):
            raise EditorFilesError(
                f"Fayl nomi noto'g'ri: {name} — faqat .html, .css, .js / "
                f"Недопустимое имя файла: {name} — только .html, .css, .js")
        if name.lower() in seen:
            raise EditorFilesError(f"Bu nomli fayl allaqachon bor: {name} / Файл уже есть: {name}")
        seen.add(name.lower())
        size = len(content.encode("utf-8"))
        if size > MAX_FILE_BYTES:
            raise EditorFilesError(f"{name} 100 KB dan katta / {name} больше 100 KB")
        total += size
        clean.append({"name": name, "content": content})
    if "index.html" not in {f["name"] for f in clean}:
        raise EditorFilesError("index.html fayli bo'lishi shart / Нужен файл index.html")
    if total > MAX_TOTAL_BYTES:
        raise EditorFilesError("Hamma fayllar jami 300 KB dan oshmasin / Всего не больше 300 KB")
    return clean


def is_blank(files: list[dict]) -> bool:
    return not any(f["content"].strip() for f in files)


def build_zip(files: list[dict]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.writestr(f["name"], f["content"])
    return buf.getvalue()
