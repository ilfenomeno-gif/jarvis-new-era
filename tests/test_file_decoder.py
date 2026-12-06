from __future__ import annotations

import json
import sqlite3
import zipfile

from PIL import Image

from core.file_decoder import convert_file, decode_file


def test_decode_python_source(tmp_path):
    p = tmp_path / "sample.py"
    p.write_text("def hello(name: str) -> str:\n    return f'Ciao {name}'\n", encoding="utf-8")

    dec = decode_file(p)
    assert dec["ok"] is True
    assert dec["is_binary"] is False
    assert dec["language"] == "Python"
    assert "def hello" in dec["text"]


def test_decode_office_zip_sqlite_image_and_pe_binary(tmp_path):
    from docx import Document
    from openpyxl import Workbook

    # 1. DOCX
    docx_p = tmp_path / "doc.docx"
    doc = Document()
    doc.add_paragraph("Rapporto tecnico JARVIS")
    doc.save(str(docx_p))
    dec_docx = decode_file(docx_p)
    assert dec_docx["ok"] is True and dec_docx["is_binary"] is True
    assert "Rapporto tecnico JARVIS" in dec_docx["text"]

    # 2. XLSX
    xlsx_p = tmp_path / "sheet.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Metriche"
    ws.append(["Modulo", "Stato"])
    ws.append(["Radar", "OK"])
    wb.save(str(xlsx_p))
    dec_xlsx = decode_file(xlsx_p)
    assert dec_xlsx["ok"] is True and "Metriche" in dec_xlsx["text"]
    assert "Radar" in dec_xlsx["text"]

    # 3. ZIP
    zip_p = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zip_p, "w") as zf:
        zf.writestr("sub/readme.txt", "hello zip")
    dec_zip = decode_file(zip_p)
    assert dec_zip["ok"] is True and "sub/readme.txt" in dec_zip["text"]

    # 4. SQLite
    db_p = tmp_path / "data.sqlite"
    conn = sqlite3.connect(str(db_p))
    conn.execute("CREATE TABLE items (id INTEGER, label TEXT)")
    conn.execute("INSERT INTO items VALUES (1, 'core')")
    conn.commit()
    conn.close()
    dec_db = decode_file(db_p)
    assert dec_db["ok"] is True and "items" in dec_db["text"] and "core" in dec_db["text"]

    # 5. PNG Image
    img_p = tmp_path / "img.png"
    Image.new("RGB", (64, 32), color=(0, 229, 255)).save(str(img_p))
    dec_img = decode_file(img_p)
    assert dec_img["ok"] is True and "64 x 32" in dec_img["text"]

    # 6. PE/MZ generic binary strings
    bin_p = tmp_path / "mod.exe"
    bin_p.write_bytes(b"MZ\x90\x00\x03\x00\x00\x00SECRET_API_ENDPOINT\x00other\x00")
    dec_bin = decode_file(bin_p)
    assert dec_bin["ok"] is True and dec_bin["is_binary"] is True
    assert "PE/MZ Windows Executable" in dec_bin["text"]
    assert "SECRET_API_ENDPOINT" in dec_bin["text"]


def test_convert_file_outputs_md_txt_json_and_html(tmp_path):
    src = tmp_path / "calc.py"
    src.write_text("VALUE = 42\n", encoding="utf-8")
    out_dir = tmp_path / "exports"

    md_p = convert_file(src, "md", output_dir=out_dir)
    txt_p = convert_file(src, ".txt", output_dir=out_dir)
    json_p = convert_file(src, "json", output_dir=out_dir)
    html_p = convert_file(src, "html", output_dir=out_dir)

    assert md_p.exists() and "```python" in md_p.read_text(encoding="utf-8")
    assert txt_p.exists() and "VALUE = 42" in txt_p.read_text(encoding="utf-8")
    parsed = json.loads(json_p.read_text(encoding="utf-8"))
    assert parsed["language"] == "Python" and "VALUE = 42" in parsed["text"]
    assert html_p.exists() and "calc.py" in html_p.read_text(encoding="utf-8")
