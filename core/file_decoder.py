"""Universal binary & source-file decoder, syntax highlighter, and Markdown/text converter."""

from __future__ import annotations

import html
import json
import re
import sqlite3
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

_DEFAULT_EXPORTS_DIR = Path(__file__).resolve().parent.parent / "memory" / "lab_exports"
_SUPPORTED_FORMATS = frozenset({"md", "txt", "json", "html"})

_EXT_LANG_MAP = {
    ".py": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".jsx": "JSX",
    ".ts": "TypeScript",
    ".tsx": "TSX",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".java": "Java",
    ".rs": "Rust",
    ".go": "Go",
    ".rb": "Ruby",
    ".php": "PHP",
    ".ps1": "PowerShell",
    ".bat": "Batchfile",
    ".cmd": "Batchfile",
    ".sh": "Bash",
    ".sql": "SQL",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
    ".xml": "XML",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".md": "Markdown",
    ".ini": "INI",
}


def format_size(num_bytes: int) -> str:
    """Format a byte count cleanly for UI labels."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _detect_language(path: Path, text: str) -> str:
    ext = path.suffix.casefold()
    if ext in _EXT_LANG_MAP:
        return _EXT_LANG_MAP[ext]
    try:
        from pygments.lexers import guess_lexer_for_filename

        lexer = guess_lexer_for_filename(path.name, text[:4096])
        if lexer and getattr(lexer, "name", ""):
            return str(lexer.name)
    except Exception:
        pass
    return "Text"


def _detect_magic(raw: bytes) -> str:
    if raw.startswith(b"MZ"):
        return "PE/MZ Windows Executable"
    if raw.startswith(b"\x7fELF"):
        return "ELF Binary"
    if raw[:4] in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe"):
        return "Mach-O / Java Class Binary"
    if raw.startswith(b"\x00asm"):
        return "WebAssembly (WASM)"
    if raw.startswith(b"%PDF"):
        return "PDF Document"
    if raw.startswith(b"PK\x03\x04"):
        return "ZIP / Office OpenXML Archive"
    if raw.startswith(b"SQLite format 3\x00"):
        return "SQLite Database"
    return "Generic Binary"


def _extract_ascii_strings(raw: bytes, *, min_len: int = 5, limit: int = 160) -> list[str]:
    seen: set[str] = set()
    strings: list[str] = []
    pattern = re.compile(rf"[\x20-\x7e]{{{min_len},}}".encode("ascii"))
    for match in pattern.finditer(raw[: 2 * 1024 * 1024]):
        val = match.group(0).decode("ascii", errors="ignore").strip()
        if len(val) < min_len or val in seen:
            continue
        seen.add(val)
        strings.append(val)
        if len(strings) >= limit:
            break
    return strings


def _decode_pdf(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    parts: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            parts.append(f"## Pagina {idx}\n\n{txt}")
    text = "\n\n".join(parts) if parts else "[PDF senza testo estraibile (probabilmente scansionato)]"
    return "PDF Document", "Markdown", text, {"pages": len(reader.pages)}


def _decode_docx(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for t_idx, table in enumerate(doc.tables, start=1):
        rows: list[str] = []
        for r_idx, row in enumerate(table.rows[:100]):
            cells = [c.text.replace("\n", " ").strip() for c in row.cells]
            rows.append("| " + " | ".join(cells) + " |")
            if r_idx == 0:
                rows.append("| " + " | ".join("---" for _ in cells) + " |")
        if rows:
            parts.append(f"### Tabella {t_idx}\n\n" + "\n".join(rows))
    text = "\n\n".join(parts) if parts else "[Documento DOCX vuoto]"
    return "Word Document (DOCX)", "Markdown", text, {"paragraphs": len(doc.paragraphs), "tables": len(doc.tables)}


def _decode_xlsx(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    sections: list[str] = []
    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows_md: list[str] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= 200:
                    rows_md.append("... [righe successive omesse per anteprima]")
                    break
                cells = ["" if v is None else str(v).replace("\n", " ") for v in row]
                if not any(cells) and r_idx > 0:
                    continue
                rows_md.append("| " + " | ".join(cells) + " |")
                if r_idx == 0:
                    rows_md.append("| " + " | ".join("---" for _ in cells) + " |")
            if rows_md:
                sections.append(f"## Foglio: {name}\n\n" + "\n".join(rows_md))
    finally:
        wb.close()
    text = "\n\n".join(sections) if sections else "[Cartella Excel vuota]"
    return "Excel Workbook (XLSX)", "Markdown", text, {"sheets": len(sections)}


def _decode_pptx(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    from pptx import Presentation

    prs = Presentation(str(path))
    slides_md: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        lines: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                txt = shape.text_frame.text.strip()
                if txt:
                    lines.append(txt)
        body = "\n".join(lines) if lines else "[nessun testo]"
        slides_md.append(f"## Slide {idx}\n\n{body}")
    text = "\n\n".join(slides_md) if slides_md else "[Presentazione PPTX vuota]"
    return "PowerPoint Presentation (PPTX)", "Markdown", text, {"slides": len(prs.slides)}


def _decode_zip(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    with zipfile.ZipFile(str(path), "r") as zf:
        infos = zf.infolist()
    lines = [f"# Archivio ZIP: {path.name} ({len(infos)} elementi)\n"]
    for info in infos[:300]:
        kind = "DIR " if info.is_dir() else format_size(info.file_size)
        lines.append(f"- `{info.filename}` ({kind})")
    if len(infos) > 300:
        lines.append(f"\n... (+{len(infos) - 300} elementi)")
    return "ZIP Archive", "Markdown", "\n".join(lines), {"entries": len(infos)}


def _decode_tar(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    with tarfile.open(str(path), "r:*") as tf:
        members = tf.getmembers()
    lines = [f"# Archivio TAR: {path.name} ({len(members)} elementi)\n"]
    for m in members[:300]:
        kind = "DIR " if m.isdir() else format_size(m.size)
        lines.append(f"- `{m.name}` ({kind})")
    return "TAR Archive", "Markdown", "\n".join(lines), {"entries": len(members)}


def _decode_sqlite(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    sections: list[str] = []
    table_names: list[str] = []
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        table_names = [r[0] for r in cur.fetchall()]
        for tbl in table_names[:40]:
            quoted = '"' + tbl.replace('"', '""') + '"'
            cur.execute(f"PRAGMA table_info({quoted})")
            cols = [f"{c[1]} ({c[2] or 'ANY'})" for c in cur.fetchall()]
            cur.execute(f"SELECT * FROM {quoted} LIMIT 15")
            rows = cur.fetchall()
            block = [f"## Tabella `{tbl}`", "Colonne: " + ", ".join(cols)]
            for r in rows:
                block.append("- " + json.dumps(list(r), ensure_ascii=False))
            sections.append("\n".join(block))
    finally:
        conn.close()
    text = "\n\n".join(sections) if sections else "[Database SQLite vuoto]"
    return "SQLite Database", "Markdown", text, {"tables": table_names}


def _decode_image(path: Path, _raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    from PIL import Image

    with Image.open(str(path)) as img:
        width, height = img.size
        fmt = img.format or path.suffix.lstrip(".").upper()
        mode = img.mode
        exif_summary: list[str] = []
        try:
            exif = img.getexif()
            for tag_id, val in list(exif.items())[:20]:
                exif_summary.append(f"- EXIF {tag_id}: {val}")
        except Exception:
            pass
    lines = [
        f"# Immagine: {path.name}",
        f"- Formato: {fmt}",
        f"- Dimensioni: {width} x {height} px",
        f"- Modalità colore: {mode}",
    ]
    if exif_summary:
        lines.append("\n### Metadati EXIF\n" + "\n".join(exif_summary))
    return f"Image ({fmt})", "Markdown", "\n".join(lines), {"width": width, "height": height, "format": fmt}


def _decode_generic_binary(path: Path, raw: bytes) -> tuple[str, str, str, dict[str, Any]]:
    magic = _detect_magic(raw)
    hex_head = " ".join(f"{b:02x}" for b in raw[:64])
    strings = _extract_ascii_strings(raw)
    lines = [
        f"# Analisi Binaria: {path.name}",
        f"- Tipo rilevato: {magic}",
        f"- Dimensione: {format_size(len(raw))}",
        f"- Intestazione Hex (64 B): `{hex_head}`",
        "",
        f"## Stringhe ASCII estratte ({len(strings)})",
    ]
    lines.extend(strings if strings else ["[Nessuna stringa ASCII leggibile >= 5 caratteri]"])
    return magic, "Text", "\n".join(lines), {"magic": magic, "strings_count": len(strings)}


_BINARY_DECODERS: dict[str, Callable[[Path, bytes], tuple[str, str, str, dict[str, Any]]]] = {
    ".pdf": _decode_pdf,
    ".docx": _decode_docx,
    ".xlsx": _decode_xlsx,
    ".xlsm": _decode_xlsx,
    ".pptx": _decode_pptx,
    ".zip": _decode_zip,
    ".jar": _decode_zip,
    ".whl": _decode_zip,
    ".tar": _decode_tar,
    ".tgz": _decode_tar,
    ".gz": _decode_tar,
    ".sqlite": _decode_sqlite,
    ".sqlite3": _decode_sqlite,
    ".db": _decode_sqlite,
    ".png": _decode_image,
    ".jpg": _decode_image,
    ".jpeg": _decode_image,
    ".webp": _decode_image,
    ".bmp": _decode_image,
    ".gif": _decode_image,
}

_FORCE_BINARY_EXTS = frozenset({
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".wasm", ".class", ".pyc", ".o", ".obj",
})


def decode_file(path: str | Path, *, max_chars: int = 120_000) -> dict[str, Any]:
    """Decode any source, structured document, or binary file into structured text."""
    p = Path(path).expanduser().resolve()
    base: dict[str, Any] = {
        "ok": False,
        "path": str(p),
        "name": p.name,
        "extension": p.suffix.casefold(),
        "size_bytes": 0,
        "kind": "Unknown",
        "language": "Text",
        "is_binary": False,
        "text": "",
        "metadata": {},
        "truncated": False,
    }
    try:
        raw = p.read_bytes()
    except OSError as exc:
        base["text"] = f"[Errore lettura file {p.name}: {exc}]"
        return base

    base["size_bytes"] = len(raw)
    ext = p.suffix.casefold()
    decoder = _BINARY_DECODERS.get(ext)

    if decoder is not None:
        base["is_binary"] = True
        try:
            kind, lang, text, meta = decoder(p, raw)
            base["ok"] = True
            base["kind"] = kind
            base["language"] = lang
            base["metadata"] = meta
        except Exception as exc:
            kind, lang, text, meta = _decode_generic_binary(p, raw)
            base["ok"] = True
            base["kind"] = f"{kind} (fallback: {type(exc).__name__})"
            base["language"] = lang
            base["metadata"] = meta
    elif ext in _FORCE_BINARY_EXTS or b"\x00" in raw[:8192]:
        base["is_binary"] = True
        kind, lang, text, meta = _decode_generic_binary(p, raw)
        base["ok"] = True
        base["kind"] = kind
        base["language"] = lang
        base["metadata"] = meta
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", errors="replace")
        lang = _detect_language(p, text)
        base["ok"] = True
        base["kind"] = f"Source ({lang})" if lang != "Text" else "Plain Text"
        base["language"] = lang

    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n... [Troncato a {max_chars} caratteri]"
        base["truncated"] = True
    base["text"] = text
    return base


def highlight_code_html(text: str, language: str = "Text") -> str:
    """Render dark-mode syntax-highlighted HTML for source code via Pygments."""
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import TextLexer, get_lexer_by_name

        try:
            lexer = get_lexer_by_name(language) if language and language != "Text" else TextLexer()
        except Exception:
            lexer = TextLexer()

        formatter = HtmlFormatter(
            noclasses=True,
            style="monokai",
            prestyles=(
                "margin:0; padding:8px; background:#000000; color:#d8f6ff; "
                "font-family:'Consolas',monospace; font-size:12px; line-height:1.45;"
            ),
        )
        return str(highlight(text, lexer, formatter))
    except Exception:
        escaped = html.escape(text)
        return (
            "<pre style='margin:0;padding:8px;background:#000000;color:#d8f6ff;"
            f"font-family:Consolas,monospace;font-size:12px;'>{escaped}</pre>"
        )


def convert_file(
    path: str | Path,
    target_format: str,
    output_dir: str | Path | None = None,
) -> Path:
    """Convert any decoded file into `.md`, `.txt`, `.json`, or `.html`."""
    fmt = str(target_format or "md").strip().lstrip(".").casefold()
    if fmt not in _SUPPORTED_FORMATS:
        raise ValueError(f"Formato non supportato: {target_format!r}. Usa: {sorted(_SUPPORTED_FORMATS)}")

    decoded = decode_file(path)
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else _DEFAULT_EXPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(decoded["name"]).stem).strip("._") or "file"
    out_path = out_dir / f"{stem}_converted.{fmt}"

    if fmt == "json":
        content = json.dumps(decoded, indent=2, ensure_ascii=False)
    elif fmt == "md":
        header = (
            f"# {decoded['name']}\n\n"
            f"- **Percorso**: `{decoded['path']}`\n"
            f"- **Tipo**: {decoded['kind']}\n"
            f"- **Linguaggio**: {decoded['language']}\n"
            f"- **Dimensione**: {format_size(decoded['size_bytes'])}\n\n"
        )
        if not decoded["is_binary"] and decoded["language"] not in ("Text", "Markdown"):
            fence = decoded["language"].lower().replace(" ", "")
            body = f"```{fence}\n{decoded['text']}\n```\n"
        else:
            body = decoded["text"]
        content = header + body
    elif fmt == "txt":
        content = (
            f"FILE: {decoded['name']}\n"
            f"TIPO: {decoded['kind']} | LINGUAGGIO: {decoded['language']} | "
            f"DIMENSIONE: {format_size(decoded['size_bytes'])}\n"
            + ("=" * 60)
            + "\n\n"
            + decoded["text"]
        )
    else:  # html
        highlighted = (
            highlight_code_html(decoded["text"], decoded["language"])
            if not decoded["is_binary"]
            else f"<pre style='white-space:pre-wrap;color:#d8f6ff;'>{html.escape(decoded['text'])}</pre>"
        )
        content = (
            "<!DOCTYPE html><html lang='it'><head><meta charset='utf-8'>"
            f"<title>{html.escape(decoded['name'])}</title>"
            "<style>body{background:#000000;color:#d8f6ff;font-family:Consolas,monospace;padding:18px;}"
            "h1{color:#00e5ff;font-size:18px;} .meta{color:#7dc8e8;font-size:12px;margin-bottom:14px;}</style>"
            f"</head><body><h1>{html.escape(decoded['name'])}</h1>"
            f"<div class='meta'>{html.escape(decoded['kind'])} · {html.escape(decoded['language'])} · "
            f"{format_size(decoded['size_bytes'])}</div>{highlighted}</body></html>"
        )

    out_path.write_text(content, encoding="utf-8")
    return out_path
