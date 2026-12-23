"""Word documents, alone and mixed with PDFs."""
import zipfile

from conftest import filename, finish, row, write_pdf
from make_assets import word_letters

from splitter import convert
from splitter.validate import VERIFIED


def test_word_and_pdf_in_one_batch(batch, tmp_path):
    word_rows = [row("Kettering", 20), row("Langford", 21, pledged=3000000.0, due=1423476.25)]
    pdf_rows = [row("Merriman", 22)]
    word_letters(tmp_path / "Letters.docx", word_rows)
    write_pdf(tmp_path / "Others.pdf", pdf_rows)
    before = (tmp_path / "Letters.docx").read_bytes()
    assert batch.add([tmp_path / "Letters.docx", tmp_path / "Others.pdf"]) == []
    found = finish(batch)
    assert [r["final_name"] for r in found] == [filename(r) for r in word_rows + pdf_rows]
    assert all(r["status"] == VERIFIED for r in found), [r["problems"] for r in found]
    assert [batch.docs[0]["name"] in r["where"] for r in found] == [True, True, False]
    assert (tmp_path / "Letters.docx").read_bytes() == before


def test_bad_word_files_are_explained(batch, tmp_path):
    (tmp_path / "Old.doc").write_bytes(b"x")
    (tmp_path / "Locked.docx").write_bytes(b"\xd0\xcf\x11\xe0" + b"0" * 600)
    (tmp_path / "Torn.docx").write_bytes(b"PK not really")
    with zipfile.ZipFile(tmp_path / "Sheet.docx", "w") as z:
        z.writestr("xl/workbook.xml", "<x/>")
    messages = batch.add([tmp_path / "Old.doc", tmp_path / "Locked.docx", tmp_path / "Torn.docx", tmp_path / "Sheet.docx"])
    assert "save it as .docx" in messages[0]["message"]
    assert [d["state"] for d in batch.docs] == ["failed"] * 3
    assert "password-protected" in batch.docs[0]["problem"] and "damaged" in batch.docs[1]["problem"] and "not a Word document" in batch.docs[2]["problem"]


def test_missing_converter_is_explained(batch, tmp_path, monkeypatch):
    word_letters(tmp_path / "Letter.docx", [row("Ashford")])
    monkeypatch.setattr(convert, "find_soffice", lambda: None)
    batch.add([tmp_path / "Letter.docx"])
    finish(batch)
    assert batch.docs[0]["state"] == "failed" and "Reinstall" in batch.docs[0]["problem"]
