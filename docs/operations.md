# Operations, security, and economics

## Security

- Use workload identity or short-lived credentials; never commit tokens, AWS keys, auth headers, provider keys, or downloaded papers with restricted terms.
- Separate control-plane and data-plane roles. Ingest workers need write access to their own prefixes; retrieval and API roles should normally be read-only.
- Encrypt object storage, databases, indexes, queues, backups, and transport. Restrict KMS key administration separately from usage.
- Validate arXiv identifiers and URLs, enforce response-size and decompression limits, scan parsed content, and sandbox document converters. Do not allow arbitrary fetch URLs.
- Apply tenant filters before retrieval, cache lookup, and citation rendering. Include authorization scope in cache keys.
- Rate-limit ingest, generation, SSE connections, MCP calls, and A2A tasks independently.
- Redact authorization headers, prompts containing private content, document bodies, and model responses from logs/traces by default. Store correlation IDs instead.
- Pin dependencies, produce an SBOM, scan images and IaC, sign release artifacts, and patch base images on a defined cadence.
- Treat MCP tool output, A2A messages, paper text, and metadata as untrusted input; prevent prompt content from authorizing tools or changing system policy.

## Retention and deletion

Document owners must define retention by data class:

- Raw public arXiv source/PDF: retain only while needed and re-check upstream license/withdrawal status.
- Parsed text, chunks, embeddings, and index entries: delete with the source and rebuild from the authoritative object.
- Request logs and traces: short operational window, sampled, with document text disabled.
- Security audit logs: longer immutable window according to policy.
- Cache: bounded TTL plus explicit invalidation on source revision, authorization change, or deletion.
- Test data: tag with run ID and expiration; automated cleanup should be idempotent.

A deletion workflow must cover metadata, blobs, index/chunks, embeddings, caches, queues/DLQs, replicas, and backups according to documented backup expiry. Record a tombstone or audit event without retaining deleted content.

## Failure recovery

| Failure | Detection | Recovery |
|---|---|---|
| arXiv/provider timeout | retry/latency metric | bounded exponential backoff with jitter; resume from durable cursor |
| parser failure | task error and quarantine count | quarantine object, retain error metadata, replay after parser fix |
| duplicate delivery | idempotency conflict metric | return existing resource; no new chunks |
| vector/database outage | health and queue age | stop consuming before unbounded retry, recover service, replay durable queue |
| model outage/rate limit | provider status and 429s | circuit-break, honor retry headers, optionally return retrieval-only result |
| cache outage | cache errors | fail open for reads only when safe; never bypass authorization |
| partial indexing | reconciliation mismatch | mark revision incomplete, remove partial index, replay atomically |
| region loss | synthetic checks | restore tested backups in declared RTO/RPO order; invalidate stale DNS/cache |

Run restore drills, DLQ replays, and source-to-index reconciliation regularly. A replay must preserve idempotency keys and original correlation IDs.

## Cost controls

Primary variables are paper bytes, parser CPU/memory, embedding tokens, vector count/dimensions, model input/output tokens, orchestration/runtime hours, NAT egress, telemetry volume, and backup retention.

- Budget and alarm separately for model providers and AWS.
- Prefer batch embeddings, content/revision hashes, incremental indexing, bounded chunk counts, lifecycle storage tiers, telemetry sampling, and VPC endpoints where they reduce NAT cost.
- Put token, concurrency, result-count, SSE-duration, and document-size ceilings in service configuration.
- Attribute every request and orchestration run by environment and workload tags; avoid high-cardinality identifiers in metric labels.
- Load-test with a fixed ceiling and estimate cost before scaling duration or concurrency.

## Licensing

arXiv hosts works under licenses selected by authors; availability does not imply unrestricted redistribution or model-training rights. Preserve source attribution and canonical links, record the license when available, honor withdrawals/corrections, and obtain legal review before redistributing full text or derived corpora. Metadata, APIs, libraries, models, embedding providers, and generated fixture sources each have separate terms. Maintain a third-party notice/SBOM and verify commercial-use, attribution, copyleft, data residency, and retention obligations before production use.
