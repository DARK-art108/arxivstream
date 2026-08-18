"""GLiNER-backed enrichment and deterministic descending-span redaction."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
from dataclasses import dataclass
from typing import Any, Protocol

PII_LABELS = (
    "person",
    "username",
    "email",
    "phone number",
    "physical address",
    "postal code",
    "date of birth",
    "age",
    "social security number",
    "national identity number",
    "passport number",
    "driver license number",
    "tax identification number",
    "credit card number",
    "bank account number",
    "iban",
    "swift code",
    "ip address",
    "mac address",
    "device identifier",
    "url",
    "license plate",
    "medical record number",
    "health insurance number",
    "biometric identifier",
    "precise location",
    "password",
    "api key",
    "authentication token",
)
METADATA_LABELS = (
    "organization",
    "research field",
    "method",
    "dataset",
    "software",
)


class EntityModel(Protocol):
    def predict_entities(
        self, text: str, labels: list[str], threshold: float = 0.5
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class Finding:
    label: str
    start: int
    end: int
    score: float
    value_hash: str


@dataclass(frozen=True, slots=True)
class RedactionResult:
    text: str
    findings: tuple[Finding, ...]


def redact_spans(text: str, entities: list[dict[str, Any]]) -> RedactionResult:
    """Replace non-overlapping entities from right to left so offsets stay valid."""
    candidates: list[tuple[int, int, str, float]] = []
    for entity in entities:
        start, end = int(entity["start"]), int(entity["end"])
        if start < 0 or end > len(text) or start >= end:
            continue
        candidates.append(
            (start, end, str(entity.get("label", "pii")).upper(), float(entity.get("score", 0)))
        )

    # Prefer high-confidence/long spans, then restore source order.
    selected: list[tuple[int, int, str, float]] = []
    for candidate in sorted(candidates, key=lambda item: (-item[3], -(item[1] - item[0]), item[0])):
        if not any(candidate[0] < old[1] and old[0] < candidate[1] for old in selected):
            selected.append(candidate)

    findings: list[Finding] = []
    redacted = text
    for start, end, label, score in sorted(selected, key=lambda item: item[0], reverse=True):
        raw = text[start:end]
        findings.append(
            Finding(
                label=label,
                start=start,
                end=end,
                score=score,
                value_hash=hashlib.sha256(raw.encode()).hexdigest(),
            )
        )
        redacted = f"{redacted[:start]}[REDACTED_{label.replace(' ', '_')}]{redacted[end:]}"
    findings.sort(key=lambda item: item.start)
    return RedactionResult(redacted, tuple(findings))


class GLiNEREnricher:
    def __init__(
        self,
        model: EntityModel,
        *,
        threshold: float = 0.5,
        model_name: str = "urchade/gliner_multi-v2.1",
        model_version: str = "2.1",
    ) -> None:
        self._model = model
        self._threshold = threshold
        self.model_name = model_name
        self.model_version = model_version

    @classmethod
    def load(
        cls,
        model_name: str = "urchade/gliner_multi-v2.1",
        *,
        model_version: str = "2.1",
        threshold: float = 0.5,
    ) -> GLiNEREnricher:
        """Load GLiNER/GLiNER2 only when model-backed ingestion is requested."""
        module = importlib.import_module("gliner")
        model = module.GLiNER.from_pretrained(model_name)
        return cls(
            model,
            threshold=threshold,
            model_name=model_name,
            model_version=model_version,
        )

    async def redact(self, text: str) -> RedactionResult:
        entities = await asyncio.to_thread(
            self._model.predict_entities, text, list(PII_LABELS), self._threshold
        )
        return redact_spans(text, entities)

    async def metadata(self, text: str) -> dict[str, list[str]]:
        entities = await asyncio.to_thread(
            self._model.predict_entities, text, list(METADATA_LABELS), self._threshold
        )
        grouped: dict[str, list[str]] = {}
        for entity in entities:
            label = str(entity["label"]).lower()
            value = str(entity.get("text", text[int(entity["start"]) : int(entity["end"])]))
            values = grouped.setdefault(label, [])
            if value not in values:
                values.append(value)
        return grouped

    async def enrich(self, text: str) -> tuple[dict[str, list[str]], RedactionResult]:
        metadata, redaction = await asyncio.gather(self.metadata(text), self.redact(text))
        metadata["_model"] = [self.model_name]
        metadata["_model_version"] = [self.model_version]
        return metadata, redaction
