"""Read one invoice (PDF or photo) into fixed fields with Claude structured outputs.

The schema forces every field to be present (null when not printed), so the rules always see the same shape.
Copying, not judging: the model records printed values; `rules.py` decides whether they add up.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")  # e.g. "anthropic/claude-haiku-5-5" through 9router
PRICE = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}  # $ per million tokens in / out


def price(model: str) -> tuple[float, float]:
    """Strip a router prefix; an unknown model is priced like Opus so costs are never under-reported."""
    return PRICE.get(model.split("/")[-1], PRICE["claude-opus-5-5"])

S = {"type": ["string", "null"]}
N = {"type": ["number", "null"]}
STR = {"type": "string"}  # the API allows at most 16 nullable fields per schema, so two fields use "" instead of null
PARTY = {"type": "object", "additionalProperties": False, "required": ["name", "address", "vat_number"],
         "properties": {"name": S, "address": S, "vat_number": S}}
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["document_label", "supplier", "recipient", "invoice_number", "issue_date", "currency", "line_items",
                 "amounts_include_vat", "discount_excl_vat", "subtotal_excl_vat", "vat_amount", "total_incl_vat"],
    "properties": {
        "document_label": S,
        "supplier": PARTY,
        "recipient": PARTY,
        "invoice_number": S,
        "issue_date": S,
        "currency": STR,
        "line_items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["description", "quantity", "unit_price", "amount", "zero_rated"],
            "properties": {"description": STR, "quantity": N, "unit_price": N, "amount": N, "zero_rated": {"type": "boolean"}}}},
        "amounts_include_vat": {"type": "boolean"},
        "discount_excl_vat": N,  # 16th nullable field: the API's limit
        "subtotal_excl_vat": N,
        "vat_amount": N,
        "total_incl_vat": N,
    },
}

MEDIA = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def content_block(path: Path) -> dict:
    media = MEDIA.get(path.suffix.lower())
    if not media:
        raise ValueError(f"unsupported file type: {path.name}")
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    kind = "document" if media == "application/pdf" else "image"
    return {"type": kind, "source": {"type": "base64", "media_type": media, "data": data}}


def request(path: Path, model: str = MODEL) -> dict:
    return {
        "model": model,
        "max_tokens": 4000,
        "system": (ROOT / "prompt" / "extract.md").read_text(),
        "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": [content_block(path), {"type": "text", "text": "Extract this document."}]}],
    }


@dataclass
class Extraction:
    fields: dict | None  # None when the model refused or the output couldn't be read
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str
    error: str = ""

    @property
    def cost(self) -> float:
        p_in, p_out = price(self.model)
        return (self.input_tokens * p_in + self.output_tokens * p_out) / 1e6


def parse(response, model: str = MODEL) -> Extraction:
    u = response.usage
    text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
    stop = getattr(response, "stop_reason", "")
    if stop == "refusal":
        return Extraction(None, u.input_tokens, u.output_tokens, model, stop, "model refused")
    try:
        return Extraction(json.loads(text), u.input_tokens, u.output_tokens, model, stop)
    except json.JSONDecodeError as e:  # e.g. cut off at max_tokens
        return Extraction(None, u.input_tokens, u.output_tokens, model, stop, f"unreadable output: {e}")


def gateway_headers() -> dict[str, str]:
    """When requests go through a data-protection gateway (ANTHROPIC_BASE_URL), name the approved use case it checks.

    The ai-governance-kit gateway blocks PDFs and images, which it can't scan, unless the request names a use case
    with an owner, an impact assessment and an expiry date (policy.yaml: invoice-reading)."""
    uc = os.environ.get("GOVKIT_USE_CASE")
    return {"x-use-case": uc} if uc else {}


def extract(path: Path, client=None, model: str = MODEL) -> Extraction:
    import anthropic

    client = client or anthropic.Anthropic(default_headers=gateway_headers())
    return parse(client.messages.create(**request(path, model)), model)
