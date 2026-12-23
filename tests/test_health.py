"""The built-in self-test passes when all is well and says what to do when it isn't."""
from splitter import convert, health
from splitter.workspace import data_dir


def test_full_diagnostics_pass():
    seen = []
    results = health.run(full=True, report=lambda r: seen.append([x["state"] for x in r]))
    assert {r["key"]: r["state"] for r in results} == {key: "ok" for key, _, _ in health.CHECKS}, [r["detail"] for r in results if r["state"] != "ok"]
    assert seen[0][0] == "running" and list((data_dir() / "work").iterdir()) == []


def test_broken_parts_give_advice(monkeypatch):
    monkeypatch.setattr(convert, "find_soffice", lambda: None)
    monkeypatch.setattr(health.sample, "KNOWN_FILENAME", "Something Else")
    results = {r["key"]: r for r in health.run()}
    assert results["docx"]["state"] == "failed" and "PDFs still work" in results["docx"]["detail"]
    assert results["known_text"]["state"] == "failed" and "installer again" in results["known_text"]["detail"]
    assert results["pdf"]["state"] == results["catches_errors"]["state"] == "ok"
