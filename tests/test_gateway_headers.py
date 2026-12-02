from invoice_extractor.extract import gateway_headers


def test_no_header_without_a_gateway_use_case(monkeypatch):
    monkeypatch.delenv("GOVKIT_USE_CASE", raising=False)
    assert gateway_headers() == {}


def test_names_the_approved_use_case_for_the_gateway(monkeypatch):
    monkeypatch.setenv("GOVKIT_USE_CASE", "invoice-reading")
    assert gateway_headers() == {"x-use-case": "invoice-reading"}
