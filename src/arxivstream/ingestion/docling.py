"""Async boundary around Docling's synchronous converter."""

from __future__ import annotations

import asyncio
import base64
import importlib
import io
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class Converter(Protocol):
    def convert(self, source: str | Path) -> Any: ...


@dataclass(frozen=True, slots=True)
class ExtractedChunk:
    text: str
    modality: str = "text"
    page_number: int | None = None
    section: str | None = None
    metadata: dict[str, Any] | None = None
    image_png: bytes | None = None


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    title: str
    chunks: tuple[ExtractedChunk, ...]
    metadata: dict[str, Any]


class DoclingAdapter:
    def __init__(
        self,
        converter: Converter,
        *,
        chunker: Any | None = None,
        max_concurrency: int = 2,
    ) -> None:
        self._converter = converter
        self._chunker = chunker
        self._semaphore = asyncio.Semaphore(max_concurrency)

    @classmethod
    def load(
        cls,
        *,
        max_concurrency: int = 2,
        images_scale: float = 2.0,
    ) -> DoclingAdapter:
        """Build a real Docling converter while keeping imports optional at startup."""
        converter_module = importlib.import_module("docling.document_converter")
        chunker_module = importlib.import_module("docling.chunking")
        options_module = importlib.import_module("docling.datamodel.pipeline_options")
        format_module = importlib.import_module("docling.datamodel.base_models")
        options = options_module.PdfPipelineOptions()
        options.generate_page_images = True
        options.generate_picture_images = True
        options.images_scale = images_scale
        pdf_option = converter_module.PdfFormatOption(pipeline_options=options)
        converter = converter_module.DocumentConverter(
            format_options={format_module.InputFormat.PDF: pdf_option}
        )
        return cls(
            converter,
            chunker=chunker_module.HybridChunker(),
            max_concurrency=max_concurrency,
        )

    async def extract_bytes(self, content: bytes, *, suffix: str = ".pdf") -> ExtractedDocument:
        async with self._semaphore:
            return await asyncio.to_thread(self._extract_sync, content, suffix)

    def _extract_sync(self, content: bytes, suffix: str) -> ExtractedDocument:
        with tempfile.TemporaryDirectory(prefix="arxivstream-docling-") as directory:
            path = Path(directory) / f"source{suffix}"
            path.write_bytes(content)
            result = self._converter.convert(path)
            document = getattr(result, "document", result)
            return self._normalize(document)

    def _normalize(self, document: Any) -> ExtractedDocument:
        title = str(getattr(document, "name", "") or getattr(document, "title", ""))
        metadata = dict(getattr(document, "metadata", {}) or {})
        chunks: list[ExtractedChunk] = []
        if self._chunker is not None:
            for chunk in self._chunker.chunk(document):
                text = str(
                    self._chunker.contextualize(chunk)
                    if hasattr(self._chunker, "contextualize")
                    else getattr(chunk, "text", "")
                ).strip()
                if text:
                    meta = getattr(chunk, "meta", None)
                    chunks.append(
                        ExtractedChunk(
                            text=text,
                            modality=_modality(str(getattr(meta, "doc_items", "text")).lower()),
                            metadata={"docling_chunk": True},
                        )
                    )
            if chunks:
                return ExtractedDocument(title=title, chunks=tuple(chunks), metadata=metadata)
        if hasattr(document, "iterate_items"):
            for item, level in document.iterate_items():
                text = str(getattr(item, "text", "")).strip()
                if not text and hasattr(item, "export_to_markdown"):
                    text = str(item.export_to_markdown()).strip()
                if not text:
                    continue
                provenance = list(getattr(item, "prov", []) or [])
                page_number = (
                    int(getattr(provenance[0], "page_no", 0)) or None if provenance else None
                )
                label = str(getattr(item, "label", "text")).lower()
                chunks.append(
                    ExtractedChunk(
                        text=text,
                        modality=_modality(label),
                        page_number=page_number,
                        section=getattr(item, "section", None),
                        metadata={"docling_level": level, "docling_label": label},
                        image_png=_png_bytes(getattr(item, "image", None)),
                    )
                )
        else:
            markdown = str(document.export_to_markdown())
            chunks = [ExtractedChunk(text=markdown)]
        return ExtractedDocument(title=title, chunks=tuple(chunks), metadata=metadata)


def _modality(label: str) -> str:
    if "table" in label:
        return "table"
    if "picture" in label or "figure" in label:
        return "image"
    if "formula" in label:
        return "formula"
    return "text"


def bounded_base64_png(data: bytes | None, *, max_bytes: int = 512 * 1024) -> str | None:
    """Return bounded base64 suitable for multimodal embedding payloads."""
    if not data or len(data) > max_bytes or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return base64.b64encode(data).decode("ascii")


def _png_bytes(image: Any) -> bytes | None:
    if image is None:
        return None
    candidate = getattr(image, "pil_image", image)
    if callable(candidate):
        candidate = candidate()
    if candidate is None or not hasattr(candidate, "save"):
        return None
    output = io.BytesIO()
    candidate.save(output, format="PNG", optimize=True)
    return output.getvalue()
