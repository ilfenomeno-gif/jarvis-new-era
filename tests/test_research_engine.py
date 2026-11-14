import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from core.research_engine import (
    ResearchEngine,
    download_source,
    extract_html,
    extract_pdf,
    read_local_pdf,
)


def test_html_and_pdf_extraction(tmp_path):
    text = extract_html(b"<html><nav>menu</nav><main><p>Scientific result</p></main><script>noise</script></html>")
    assert "Scientific result" in text
    assert "menu" not in text and "noise" not in text
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    stream = io.BytesIO()
    writer.write(stream)
    assert extract_pdf(stream.getvalue()) == ""
    file = tmp_path / "paper.pdf"
    file.write_bytes(stream.getvalue())
    assert read_local_pdf(file) == ""


def test_extract_pdf_text():
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Scientific result) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    assert "Scientific result" in extract_pdf(data.getvalue())


def test_research_report_with_sources_and_failures(tmp_path):
    calls = []
    progress = []
    def search(topic):
        assert topic == "../LLM"
        return [{"href": f"https://example.org/{i}"} for i in range(7)]

    def download(url):
        calls.append(url)
        if url.endswith("/1"):
            raise ValueError("unavailable")
        return b"<main><p>Relevant scientific evidence.</p></main>"

    engine = ResearchEngine(search=search, download=download,
                            summarize=lambda prompt: "Sintesi verificabile [1].",
                            output_dir=tmp_path)
    path = engine.research("../LLM", progress.append)
    assert path.parent == tmp_path and path.name.startswith("llm_")
    report = path.read_text(encoding="utf-8")
    assert "[1] https://example.org/0" in report
    assert "Fonti non disponibili" in report
    assert len(calls) == 5 and len(progress) == 5


@pytest.mark.parametrize("summary", ["Risultato senza citazioni", "Risultato [2]", "Risultato [1] e [999]"])
def test_research_handles_missing_or_invalid_citations(tmp_path, summary):
    engine = ResearchEngine(search=lambda _: [{"url": "https://example.org"}],
                            download=lambda _: b"<p>Some evidence</p>",
                            summarize=lambda _: summary, output_dir=tmp_path)
    report = engine.research("test").read_text(encoding="utf-8")
    assert "[1] https://example.org" in report
    assert "controllare le fonti originali" in report
    assert "[2]" not in report and "[999]" not in report


def test_search_provider_failure_is_reported_clearly(monkeypatch):
    import ddgs
    from ddgs.exceptions import DDGSException

    from core.research_engine import search_web

    class FailedSearch:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def text(self, *args, **kwargs):
            raise DDGSException("No results found")

    monkeypatch.setattr(ddgs, "DDGS", FailedSearch)
    with pytest.raises(RuntimeError, match="Ricerca web non disponibile o senza risultati"):
        search_web("test")


def test_download_pins_dns_and_rechecks_redirect(monkeypatch):
    from core import research_engine
    addresses = {"example.org": "93.184.216.34", "private.test": "127.0.0.1"}
    monkeypatch.setattr(
        research_engine.socket, "getaddrinfo",
        lambda host, port, **kwargs: [(0, 0, 0, "", (addresses[host], port))],
    )
    calls = []

    class Response:
        status = 302
        headers = {"Location": "http://private.test/secret"}
        def close(self):
            pass

    class Pool:
        def __init__(self, address, **kwargs):
            calls.append((address, kwargs))
        def urlopen(self, method, path, **kwargs):
            assert kwargs["headers"]["Host"] == "example.org"
            return Response()
        def close(self):
            pass

    monkeypatch.setattr(research_engine.urllib3, "HTTPSConnectionPool", Pool)
    with pytest.raises(ValueError, match="indirizzo pubblico"):
        download_source("https://example.org/article")
    assert calls == [("93.184.216.34", {
        "port": 443, "server_hostname": "example.org", "assert_hostname": "example.org"
    })]


def test_download_tries_another_validated_address(monkeypatch):
    from core import research_engine
    monkeypatch.setattr(
        research_engine.socket, "getaddrinfo",
        lambda host, port, **kwargs: [
            (0, 0, 0, "", ("93.184.216.34", port)),
            (0, 0, 0, "", ("93.184.216.35", port)),
        ],
    )
    calls = []

    class Response:
        status = 200
        def read(self, size):
            return b"article"
        def close(self):
            pass

    class Pool:
        def __init__(self, address, **kwargs):
            self.address = address
        def urlopen(self, method, path, **kwargs):
            calls.append(self.address)
            if self.address.endswith("34"):
                raise research_engine.urllib3.exceptions.ConnectTimeoutError()
            return Response()
        def close(self):
            pass

    monkeypatch.setattr(research_engine.urllib3, "HTTPSConnectionPool", Pool)
    assert download_source("https://example.org/article") == b"article"
    assert calls == ["93.184.216.34", "93.184.216.35"]
