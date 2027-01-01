# JARVIS-B05: Persistent Memory & Knowledge Store

## 1. Overview
The Jarvis Persistent Memory & Knowledge Store provides structured, privacy-preserving, durable context for the Jarvis Personal Intelligence Agent. It enables context retention across sessions while strictly enforcing privacy, explicit user consent, credential scrubbing, and the human-authorized trading boundary.

---

## 2. Storage Backend & Configuration

- **Backend**: Embedded SQLite (`sqlite3`) with Write-Ahead Logging (`WAL`) mode and normal synchronous I/O.
- **Transactions**: Atomic `INSERT ... ON CONFLICT DO UPDATE` transactions managed via thread-safe `RLock`.
- **Location Configuration**:
  - Configurable path via `MemoryStore(db_path=...)` or `MemoryService(db_path=...)`.
  - Default production target: `.stock_bot_runtime/jarvis_memory.db`.
  - Ephemeral / test target: `:memory:` (isolated in-memory database).
- **Zero External Dependencies**: Operates 100% locally with standard library Python 3.14 SQLite; zero network or third-party cloud database requirements.

---

## 3. Record Categories & Schema

### Categories (`MemoryCategory`)
1. **`USER_PREFERENCE`**: Explicit user-approved operating preferences (default timeframes, watchlist selections). Requires `user_approved=True`.
2. **`PROJECT_CONTEXT`**: Confirmed architecture specifications, boundary invariants, and completed module milestones.
3. **`TASK_HISTORY`**: Structured task execution outcomes, timing telemetry, and plan lineages.
4. **`SESSION_CONTEXT`**: Short-lived dialogue context. Requires an explicit `expires_at` deadline (maximum TTL: 24 hours).
5. **`KNOWLEDGE_REFERENCE`**: Source-linked facts, exchange rules, and research references with traceable provenance.

### Record Schema (`MemoryRecord`)
| Field | Type | Description |
|---|---|---|
| `memory_id` | `str` | Unique primary key identifier |
| `category` | `MemoryCategory` | Validated category enum |
| `summary` | `str` | Concise human-readable title / description |
| `content` | `Mapping[str, Any]` | Structured JSON payload ($\le 64$ KB) |
| `created_at` | `datetime` (UTC) | Immutable creation timestamp |
| `updated_at` | `datetime` (UTC) | Timestamp of last modification |
| `source` | `str` | Originator (e.g. `user_settings`, `jarvis_planner`) |
| `provenance` | `Mapping[str, Any]` | Traceable lineage (request ID, file source, URL) |
| `tags` | `tuple[str, ...]` | Categorization tags for indexed filtering |
| `expires_at` | `datetime \| None` | Optional expiration deadline (UTC) |
| `user_approved` | `bool` | Explicit user confirmation flag |
| `is_tombstoned` | `bool` | Soft-deletion flag |
| `confidence` | `float` | Verification confidence ($0.0 \le c \le 1.0$) |
| `schema_version` | `str` | Version tag (defaults to `"1.0"`) |

---

## 4. Privacy, Consent & Safety Policies

- **Credential Rejection**: Any key or string matching credential patterns (`api_key`, `secret`, `token`, `password`, `passwd`, `private_key`, `auth`, `bearer`, `credential`, `upstox_token`) is strictly rejected with `MemoryPolicyViolationError`.
- **Financial Identifier Scrubbing**: Prohibits storage of PAN card numbers or credit card number patterns.
- **Explicit Consent**: `USER_PREFERENCE` records fail closed if `user_approved=False`.
- **Payload Size Bound**: Enforces a 64 KB cap per record payload to prevent resource exhaustion.
- **Untrusted Stored Content**: Stored memories are strictly passive context. The system never executes instructions or tool calls found inside retrieved memory records.
- **Manual Trading Boundary**: Memory storage has no code path to broker order endpoints.

---

## 5. Retrieval Behavior & Lifecycle

- **Bounded Queries**: `MemoryRetriever.retrieve()` enforces a configurable result limit capped at $\le 100$ records.
- **Automatic Exclusions**: Tombstoned (soft-deleted) and expired records are filtered out by default.
- **Deterministic Ordering**: Sorts results deterministically by `(updated_at DESC, memory_id ASC)`.
- **Keyword Filtering**: Case-insensitive substring matching across record summaries and serialized JSON payloads.
- **Lifecycle Expiration**: `MemoryService.expire(now)` scans active records, identifies those past their `expires_at` timestamp, and tombstones them while writing an audit event.

---

## 6. Recovery & Backup Considerations

- SQLite database files can be safely backed up using standard SQLite online backup APIs or file copy when idle.
- File writes use SQLite ACID transactions, preventing partial-write corruption during unexpected process termination.
- Database re-initialization detects existing tables and preserves all existing records without overwriting.

---

## 7. Known Limitations & Deferred Capabilities

- **Semantic Search**: Current retrieval uses deterministic keyword and metadata matching. Vector embeddings and similarity search are intentionally deferred to avoid heavy external dependencies.
- **Distributed Replication**: Designed exclusively for local single-node Ubuntu desktop execution.

