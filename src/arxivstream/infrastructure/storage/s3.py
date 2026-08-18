"""Async S3 source-of-truth adapter."""

from __future__ import annotations

import builtins
import hashlib
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

import aioboto3  # type: ignore[import-untyped]


@dataclass(frozen=True, slots=True)
class StoredObject:
    bucket: str
    key: str
    etag: str
    content_hash: str
    size_bytes: int
    media_type: str


class S3Storage:
    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None = None,
        region_name: str | None = None,
        max_bytes: int = 100 * 1024 * 1024,
        allowed_media_types: frozenset[str] | None = None,
        session: aioboto3.Session | None = None,
    ) -> None:
        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.region_name = region_name
        self.max_bytes = max_bytes
        self.allowed_media_types = allowed_media_types or frozenset(
            {
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "image/png",
                "image/jpeg",
            }
        )
        self._session = session or aioboto3.Session()

    def _client(self) -> Any:
        return self._session.client(
            "s3", endpoint_url=self.endpoint_url, region_name=self.region_name
        )

    async def upload(
        self, key: str, body: bytes, media_type: str, *, metadata: dict[str, str] | None = None
    ) -> StoredObject:
        self._validate(media_type, len(body))
        digest = hashlib.sha256(body).hexdigest()
        async with self._client() as client:
            response = await client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=body,
                ContentType=media_type,
                Metadata={"sha256": digest, **(metadata or {})},
            )
        return StoredObject(
            bucket=self.bucket,
            key=key,
            etag=str(response["ETag"]).strip('"'),
            content_hash=digest,
            size_bytes=len(body),
            media_type=media_type,
        )

    async def upload_if_changed(
        self, key: str, body: bytes, media_type: str, *, metadata: dict[str, str] | None = None
    ) -> StoredObject:
        digest = hashlib.sha256(body).hexdigest()
        existing = await self.stat(key)
        if existing is not None and existing.content_hash == digest:
            return existing
        return await self.upload(key, body, media_type, metadata=metadata)

    async def stat(self, key: str) -> StoredObject | None:
        async with self._client() as client:
            try:
                response = await client.head_object(Bucket=self.bucket, Key=key)
            except client.exceptions.ClientError as error:
                if error.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                    return None
                raise
        metadata = response.get("Metadata", {})
        return StoredObject(
            bucket=self.bucket,
            key=key,
            etag=str(response.get("ETag", "")).strip('"'),
            content_hash=str(metadata.get("sha256", "")),
            size_bytes=int(response.get("ContentLength", 0)),
            media_type=str(response.get("ContentType", "application/octet-stream")),
        )

    async def list(self, prefix: str = "") -> builtins.list[StoredObject]:
        objects: builtins.list[StoredObject] = []
        continuation: str | None = None
        async with self._client() as client:
            while True:
                arguments: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
                if continuation is not None:
                    arguments["ContinuationToken"] = continuation
                response = await client.list_objects_v2(**arguments)
                for item in response.get("Contents", []):
                    stored = await self.stat(str(item["Key"]))
                    if stored is not None:
                        objects.append(stored)
                if not response.get("IsTruncated"):
                    break
                continuation = str(response["NextContinuationToken"])
        return objects

    async def delete_many(self, keys: builtins.list[str]) -> None:
        if not keys:
            return
        async with self._client() as client:
            for offset in range(0, len(keys), 1000):
                await client.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": key} for key in keys[offset : offset + 1000]]},
                )

    async def download(self, key: str) -> bytes:
        chunks = bytearray()
        async for chunk in self.stream(key):
            chunks.extend(chunk)
            if len(chunks) > self.max_bytes:
                raise ValueError(f"S3 object exceeds {self.max_bytes} bytes")
        return bytes(chunks)

    async def stream(self, key: str, chunk_size: int = 1024 * 1024) -> AsyncIterator[bytes]:
        async with AsyncExitStack() as stack:
            client = await stack.enter_async_context(self._client())
            response = await client.get_object(Bucket=self.bucket, Key=key)
            body = await stack.enter_async_context(response["Body"])
            total = 0
            while chunk := await body.read(chunk_size):
                total += len(chunk)
                if total > self.max_bytes:
                    raise ValueError(f"S3 object exceeds {self.max_bytes} bytes")
                yield chunk

    async def delete(self, key: str) -> None:
        async with self._client() as client:
            await client.delete_object(Bucket=self.bucket, Key=key)

    def _validate(self, media_type: str, size: int) -> None:
        if media_type not in self.allowed_media_types:
            raise ValueError(f"Unsupported media type: {media_type}")
        if size <= 0 or size > self.max_bytes:
            raise ValueError(f"Object size must be between 1 and {self.max_bytes} bytes")
