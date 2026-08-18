"""Rate-limited, retrying arXiv Atom and PDF client."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import datetime
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree as ET

ATOM = {"atom": "http://www.w3.org/2005/Atom"}
ARXIV_ID_RE = re.compile(r"(?:abs/|pdf/)?([^/]+?)(?:\.pdf)?$")


@dataclass(frozen=True, slots=True)
class ArxivPaper:
    arxiv_id: str
    title: str
    abstract: str
    authors: tuple[str, ...]
    categories: tuple[str, ...]
    published_at: datetime | None
    updated_at: datetime | None
    pdf_url: str


type QueryParameter = str | int | float | bool | None


class RateLimiter:
    def __init__(self, requests_per_second: float = 1 / 3) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self._interval = 1 / requests_per_second
        self._lock = asyncio.Lock()
        self._next_at = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next_at - now)
            if delay:
                await asyncio.sleep(delay)
            self._next_at = time.monotonic() + self._interval


class ArxivClient:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        requests_per_second: float = 1 / 3,
        max_retries: int = 3,
        timeout: float = 30,
        user_agent: str = "arxivstream/1.0 (contact: admin@example.invalid)",
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=timeout, follow_redirects=True, headers={"User-Agent": user_agent}
        )
        self._limiter = RateLimiter(requests_per_second)
        self._max_retries = max_retries
        self._cache: dict[str, bytes] = {}

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> ArxivClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def discover(
        self,
        query: str,
        *,
        start: int = 0,
        max_results: int = 100,
    ) -> list[ArxivPaper]:
        response = await self._get(
            "https://export.arxiv.org/api/query",
            params={
                "search_query": query,
                "start": start,
                "max_results": min(max_results, 2000),
                "sortBy": "lastUpdatedDate",
                "sortOrder": "descending",
            },
        )
        return parse_atom(response)

    async def by_ids(self, ids: list[str]) -> list[ArxivPaper]:
        if not ids:
            return []
        response = await self._get(
            "https://export.arxiv.org/api/query", params={"id_list": ",".join(ids)}
        )
        return parse_atom(response)

    async def download_pdf(self, paper_or_id: ArxivPaper | str) -> bytes:
        if isinstance(paper_or_id, ArxivPaper):
            url = paper_or_id.pdf_url
        else:
            arxiv_id = normalize_arxiv_id(paper_or_id)
            url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        if url in self._cache:
            return self._cache[url]
        data = await self._get(url)
        if not data.startswith(b"%PDF"):
            raise ValueError("arXiv response is not a PDF")
        self._cache[url] = data
        return data

    async def _get(
        self,
        url: str,
        *,
        params: dict[str, QueryParameter] | None = None,
    ) -> bytes:
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            await self._limiter.wait()
            try:
                response = await self._client.get(url, params=params)
                response.raise_for_status()
                return response.content
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                retryable = not isinstance(exc, httpx.HTTPStatusError) or (
                    exc.response.status_code == 429 or exc.response.status_code >= 500
                )
                if not retryable or attempt == self._max_retries:
                    raise
                retry_after = (
                    float(exc.response.headers.get("Retry-After", 0))
                    if isinstance(exc, httpx.HTTPStatusError)
                    else 0
                )
                await asyncio.sleep(max(retry_after, min(2**attempt, 30)))
        raise RuntimeError("unreachable") from last_error


def normalize_arxiv_id(value: str) -> str:
    match = ARXIV_ID_RE.search(value.strip())
    if match is None:
        raise ValueError(f"Invalid arXiv ID: {value}")
    return match.group(1)


def parse_atom(payload: bytes | str) -> list[ArxivPaper]:
    root = ET.fromstring(payload)
    papers: list[ArxivPaper] = []
    for entry in root.findall("atom:entry", ATOM):
        id_text = _text(entry, "atom:id")
        pdf_url = next(
            (
                str(link.attrib["href"])
                for link in entry.findall("atom:link", ATOM)
                if link.attrib.get("type") == "application/pdf"
            ),
            f"https://arxiv.org/pdf/{normalize_arxiv_id(id_text)}.pdf",
        )
        papers.append(
            ArxivPaper(
                arxiv_id=normalize_arxiv_id(id_text),
                title=" ".join(_text(entry, "atom:title").split()),
                abstract=" ".join(_text(entry, "atom:summary").split()),
                authors=tuple(
                    _text(author, "atom:name") for author in entry.findall("atom:author", ATOM)
                ),
                categories=tuple(
                    category.attrib["term"]
                    for category in entry.findall("atom:category", ATOM)
                    if "term" in category.attrib
                ),
                published_at=_datetime(_text(entry, "atom:published")),
                updated_at=_datetime(_text(entry, "atom:updated")),
                pdf_url=pdf_url,
            )
        )
    return papers


def _text(element: Element, path: str) -> str:
    child = element.find(path, ATOM)
    return child.text.strip() if child is not None and child.text else ""


def _datetime(value: str) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
