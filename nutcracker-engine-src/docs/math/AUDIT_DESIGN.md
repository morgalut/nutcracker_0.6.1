# Design: the four audit fixes

Status: design only, no source changes. Work split: **step 6 = A + B, step 7 = C, step 8 = D**, in that order.

Line numbers were read on 2026-11-28. Other steps edit the tree, so find code by name if a line has moved.

Short paths:

| Short | Full path under `nutcracker-engine-src/` |
|---|---|
| `audit/` | `crates/infrastructure/context-audit/` |
| `memory/` | `crates/infrastructure/context-memory/` |
| `ports.rs` | `crates/application/context-application/src/ports.rs` |
| `manager/` | `crates/application/context-manager/` |
| `binding` | `crates/interfaces/context-python/src/lib.rs` |
| `py/` | `python/nutcracker_ai/` |

## How the causes were checked

Each cause was checked by reading the code. A temporary probe, linked to the unchanged `context-audit` crate and run on Linux, also reproduced these:

| Probe | Observed |
|---|---|
| Open `a.log` while `a.json` is open | `Some(Locked)` |
| Audit store `x.tmp` exists, then one write to `x.json` | `x.tmp` no longer exists |
| Open a new path `y.lock` | `Some(Corrupt)` |
| Open a symlink to a store that is already open | second owner opens; after one write the link is no longer a symlink |
| `alice` appends, then `bob` appends with the same key and digest | `bob` gets receipt `e1`; 1 record |
| Relative path `bare.json`, first append | `Err(Storage)`, 0 in memory, **record is on disk** |
| Same store, second append | `Err(Storage)`, **first record erased**, second on disk |

The probe was removed afterwards. It did not run on Windows or macOS. It did not exercise repository-level B, C retries or D; those verdicts come from reading. The existing test suite was not rerun.

---

## A. Audit file collisions

### Verdict: CONFIRMED

- `audit/src/store/mod.rs:41` takes the lock at `path.with_extension("lock")`. `:80` writes to `path.with_extension("tmp")`. Both **replace** the extension, so `a.json`, `a.log` and `a` all use `a.lock` and `a.tmp`.
- Siblings get a false `Locked`. The shared lock also stops two of them using `a.tmp` at once.
- `:81` removes the temp path without a check. If `a.tmp` is another store's data (not open now), a write to `a.json` **permanently deletes its history**.
- A store whose own data path is `a.tmp` has `tmp == path`. Every write first deletes the live file (`:81`), and a failed write deletes it again (`:97`). A crash or write error loses all history.
- A new data path `a.lock` is its own lock file. `:37-41` creates it empty, `:49-50` decodes the empty file, and the result is `Corrupt`. If such a file already holds a valid snapshot, the first rename (`:90`) moves the data to an unlocked inode, so a second owner can lock it.
- File symlinks: lock names come from the link's name, so the link and its target have different locks (two owners). `:90` then replaces the link with a regular file and the history forks.
- Directory aliases (`./`, absolute vs relative, symlinked directory) are safe today because they reach the same lock inode.
- Related: `:33` stores the path as given. A later `chdir` moves where a relative store writes, while the lock stays on the old directory. A bare file name also has parent `""`, which breaks `:91` (see C).

### Design

**1. Resolve the path once, in `open`**

1. Require a file name.
2. Reject a name ending in `.lock`, `.tmp`, `.ctxlock` or `.ctxtmp` (ASCII case-insensitive), or ending in `.` or a space (Windows treats those as aliases).
3. Treat an empty parent as `.`. Run `create_dir_all`, then `canonicalize` the parent.
4. Run `symlink_metadata` on `parent/name`. Reject a symlink (including a dangling one) or anything that is not a regular file.
5. If the file exists, canonicalize the full path as well, and derive side-file names from the result. This is meant to remove case and short-name aliases; the effect is platform-dependent and was not verified.
6. Store only the absolute result.

All rejections return a new `AuditError::InvalidPath`. They happen before any lock or data file is created. Parent directories may already exist by then.

**2. Side-file names: append to the full file name** (use `OsString`, so non-UTF-8 names work)

| File | Name for `a.json` | Mode |
|---|---|---|
| primary lock | `a.json.ctxlock` | exclusive (`try_lock`) |
| compatibility lock | `a.lock` (`with_extension("lock")`) | **shared** (`try_lock_shared`) |
| temp | `a.json.ctxtmp` | `create_new` |

A plain `.lock` suffix must **not** be used for the primary lock. For the extensionless store `a` it would be `a.lock`, the compatibility lock of `a.json`, and the two would block each other again. `.ctxlock` and `.ctxtmp` can never equal an old name, which always ends in `.lock` or `.tmp`. No accepted data path ends in any of the four. The full-name mapping is one-to-one, so two data files never share a primary lock or a temp file.

**3. Mixed-version locking**

Old binaries take `a.lock` exclusively. New binaries hold it shared for the store's lifetime, after taking the primary lock. Both are non-blocking, so they cannot deadlock.

| Holder | Contender | Result |
|---|---|---|
| old `a.json` | new `a.json` | shared lock fails: `Locked` (correct) |
| new `a.json` | old `a.json` | exclusive lock fails: `Locked` (correct) |
| new `a.json` | new `a.log` | both hold `a.lock` shared: both open (fixed) |
| old `a.json` | new `a.log` | `Locked`; conservative, only while versions are mixed |

`WouldBlock` on either lock maps to `Locked`. Open `a.lock` with read and write access and without truncation. Never delete a lock file: deleting one breaks mutual exclusion. `try_lock_shared` is stable in the crate's declared Rust 1.89 (`audit/Cargo.toml:5`).

**4. Temp files.** Remove only this store's `<name>.ctxtmp`. Never touch an old `a.tmp`, which may be someone's data. A leftover one is harmless.

**5. Not covered** (state this in the `lib.rs` docs): hard links to the data file (each name gets its own lock, and rename splits them); a symlink or directory swapped in after `open` (anyone who can do that can already rewrite the file, see `audit/src/lib.rs:12`); network filesystems.

### Files (step 6)

- `audit/src/store/mod.rs`: path resolution, two lock handles in `Owned`, new temp name.
- `audit/src/error.rs`: `InvalidPath`.
- `audit/src/lib.rs`: lines 3-7 of the module docs.
- `audit/tests/audit_contract.rs`; new `audit/tests/relative_path.rs`.
- `manager/src/engine/mod.rs:66-67` needs no change: every open error still maps to `Storage`.

### Tests

`m5b3_015` (`audit_contract.rs:235-242`) writes `p.with_extension("tmp")`. It would still pass but would no longer test stale-temp recovery. Change it to write `<file name>.ctxtmp`. `m5b4_010` covers the old name.

| Test | Expected result |
|---|---|
| `m5b3_015_stale_temp_file_from_a_crash_does_not_wedge_the_store` (updated) | stale `.ctxtmp`: open and append succeed |
| `m5b4_001_sibling_data_files_do_not_share_side_files` | `a.json` and `a.log` open together; each reopens with its own 1 record |
| `m5b4_002_reserved_names_are_rejected_without_touching_files` | `x.tmp`, `X.TMP`, `x.lock`, `x.ctxlock`, `x.ctxtmp`, `x.` give `InvalidPath`; an existing `x.tmp` is byte-identical |
| `m5b4_003_legacy_exclusive_lock_blocks_the_new_store` | test holds `try_lock` on `a.lock`: `Locked`; after release: opens |
| `m5b4_004_new_store_blocks_a_legacy_exclusive_lock` | `try_lock` on `a.lock` is `WouldBlock` while either sibling is open; succeeds after both drop |
| `m5b4_005_extensionless_store_coexists_with_a_sibling` | `a` and `a.json` open together |
| `m5b4_006_directory_aliases_are_one_owner` | `dir/./a.json` and (Unix) a symlinked directory give `Locked` |
| `m5b4_007_symlinked_data_file_is_refused` (Unix) | live and dangling links give `InvalidPath`; link and target unchanged |
| `m5b4_008_bare_relative_path_commits_and_survives_chdir` | alone in `relative_path.rs`, because it changes the process directory: bare name, append succeeds; `chdir`, second append succeeds; reopening the original absolute path gives 2. Fails today |
| `m5b4_010_legacy_temp_name_is_never_deleted` | a pre-existing `a.tmp` is byte-identical after writes to `a.json` |

### Compatibility

- Data format unchanged. A store now leaves `a.json.ctxlock` and `a.lock`.
- **Breaking:** a deployment whose audit path ends in a reserved suffix, or is a file symlink, now fails to open. To migrate, stop every owner, then rename the file or configure the real path. A reserved-suffix path such as `audit.tmp` can work today, so put this in the release notes.
- `AuditError` gains a variant. Exhaustive matches in outside code must add it.
- Mixed-version exclusion is preserved when both versions derive the same legacy lock path. Before a mixed-version rollout, stop old owners using file symlinks or alternate file names (including Windows short names) and configure both versions with the same real path. A new binary cannot discover every legacy lock derived from another spelling. The compatibility lock does not make legacy alias access safe.

---

## B. Idempotency scope

### Verdict: CONFIRMED in the library. Not reachable through the shipped engine

- `memory/src/repository/mod.rs:33` and `transaction/mod.rs:42-48` scope keys by `(tenant, principal, key)`.
- `audit/src/snapshot.rs:10` and `store/mod.rs:130` scope them by `(tenant, key)`. `audit/src/sink.rs:15` passes the principal only inside the event, which the lookup ignores.
- A second principal with the same key misses in the repository (`transaction/mod.rs:162`). The sink gets the first principal's receipt and returns `Ok` (`store/mod.rs:131-132`, `sink.rs:16`). The repository then publishes (`transaction/mod.rs:200-215`) **with no audit record for that commit**.
- With a different digest, the second principal instead gets `Conflict`, then `AuditRejected` (`sink.rs:18`). One principal's key blocks another's.
- Shipped engine: `manager/src/engine/store.rs:46-49` creates a fresh tenant per instance and uses the single principal `engine`. This affects users of `MemoryRepository` + `AuditStore` with several actors.

### Design

The effective key is `(tenant, principal, key)`. The `keys` map keeps its JSON shape, `tenant -> string -> [digest, receipt]`, with two kinds of inner string:

- **bare** `key`: the first claimant of `key` in that tenant;
- **scoped** `principal\0key`: every later principal that uses the same `key`.

Keys and principals cannot contain control characters (`store/mod.rs:112-124`), so NUL is unambiguous. A bare string never contains it.

The owner of a bare entry is **derived**, not stored: `audit[composite(tenant, receipt.event_id)].principal_id`.

Lookup in `append`, for principal `p`:

1. If scoped `p\0key` exists: same digest replays its receipt, a different digest is `Conflict`.
2. Else, if bare `key` exists, resolve its owner. If the owner is `p`, apply the same digest rule. If the audit event is missing, return `Corrupt` (fail closed; nothing compacts records today).
3. Else this is a new request. Keep the per-tenant event-id check (`:137-139`). Insert at bare `key` if it is vacant, otherwise at `p\0key`.

An event with an empty principal (old events default to `""`, `audit/src/record.rs:10-11`) belongs only to principal `""`. A named principal gets a new record. Matching anyone would keep the hole open for old data; this choice can only record too much, never too little.

Update the contract text at `ports.rs:96-97` and `store/mod.rs:102-105` to `(tenant, principal, key, digest)`.

### Format version and fixture: neither changes

- With one principal, only bare entries are written, so the output is byte-identical. The fixture and `m5b2_001` stay as they are. **Do not regenerate the fixture.**
- Existing v2 files are read as they are. Their principal comes from the event each receipt names.
- Legacy plain JSON works the same way: `codec.rs:40-47` re-keys events by `(tenant, event_id)` before any lookup.
- The header stays `ctxaudit.v2`, and `codec.rs` and `snapshot.rs` need no logic change (update the comment on `keys` only).
- Rejected: always writing a composite key (changes the pinned bytes for no gain). Rejected: a new optional field (serde ignores unknown fields here, so an old binary would silently drop it on rewrite).

### Files (step 6)

- `audit/src/store/mod.rs` (`append`), `audit/src/snapshot.rs` (comment), `ports.rs` (doc), `audit/tests/audit_contract.rs`.

### Tests

| Test | Expected result |
|---|---|
| `m5b4_011_second_principal_same_key_same_digest_is_recorded` | 2 records, different receipts |
| `m5b4_012_second_principal_other_digest_is_not_a_conflict` | `Ok`, 2 records |
| `m5b4_013_each_principal_replays_its_own_receipt_after_reopen` | each gets its own receipt; each changed digest is `Conflict`; count stays 2 |
| `m5b4_014_existing_v2_snapshot_is_scoped_by_event_principal` | load the fixture bytes: `alice` replays `a`; `alice` with a new digest gets `Conflict`; `bob` adds record 2 |
| `m5b4_015_legacy_event_without_principal_is_not_claimed_by_a_named_one` | on legacy JSON, `""` replays; `alice` adds a record |
| `m5b4_016_receipt_without_its_event_is_corrupt` | legacy JSON with a dangling receipt: `append` on that key returns `Corrupt` |
| `m5b4_017_repository_audits_both_principals` | two actors, same key and digest: both items readable; 2 durable records with matching principal and subject. Fails today |
| existing `m5b2_001/002/003/009`, `m5b3_017` | pass unchanged |

### Compatibility

- No format, fixture or signature change.
- A downgraded binary reads and preserves scoped entries but does not look them up. A later principal's retry then adds a second record (fresh event id) or gets `Conflict` (same event id). No record is lost. It also has the original bug again. Treat this as read-only downgrade compatibility once scoped entries exist. Stop old writers before enabling multi-principal writes and keep them stopped for that file until upgraded.
- Commits already published without a record **cannot be rebuilt**.

---

## C. Commit uncertainty

### Verdict: CONFIRMED, and a bare relative path triggers it on every write

- `audit/src/store/mod.rs:90` renames, then `:91-93` can still return `Err(Storage)`. `:70-71` then leaves memory on the **old** snapshot while the path holds the **new** one.
- The next `change` clones the old snapshot (`:68`) and renames it over the file. The uncertain record is **silently erased**. This covers every mutator: `append`, `lease`, `ack`, `fail`, `requeue_dead_letter` (`store/outbox.rs:19,55,69`).
- Deterministic today: for `audit.json`, `parent()` is `Some("")`. `create_dir_all("")` succeeds (`:35`), but `File::open("")` fails (`:91`). Every write reports failure, and each one erases the one before (reproduced above). A directory that can be written and searched but not read would also fail after the rename (by reading; not run).
- **Windows (from documented Win32 and Rust std behaviour; NOT run).** `File::open` does not pass `FILE_FLAG_BACKUP_SEMANTICS`, which `CreateFileW` needs to open a directory. So `:91` should fail with access denied on every write. Even with that flag, flushing needs write access and is not a dependable way to sync a directory. Windows wheels are released (`.github/workflows/engine-release.yml:44,90`), and the wheel tests (`:103-111`) include an audited write (`python/tests/test_engine.py:236-238`). **Prediction:** that test fails on `windows-latest`. A manual `engine-release` run, which does not publish without a tag, would confirm or refute this.
- The sink maps `Storage` to `Unavailable` (`sink.rs:17-20`) and the engine reports "the change was not applied" (`manager/src/error.rs:32-33`). The context really is unchanged, but the audit file may not be.

### Why adopting the new snapshot is not enough

Suppose the store adopts `next` but still returns `Err`. The repository publishes nothing (`transaction/mod.rs:188-215`), so the engine counters do not move. The next add computes the same id (`manager/src/engine/apply/entries.rs:108`), hence the same key `add-{id}` (`engine/store.rs:80`). Its digest covers the operation kind, the journal length and the content (`engine/store.rs:35-42`, `entries.rs:109-112`).

- **Different content:** same key, new digest, so `Conflict`. Every later add and compact (they share this key form) conflicts the same way. The user sees "audit unavailable" (`engine/store.rs:25`). **The engine is wedged.**
- **Same content, same journal length:** the old receipt replays as `Ok`. A **new random item id** (`engine/store.rs:63`) is published, while the only record names a `subject_id` that was never published.
- **Same content after any other journaled operation** (such as a pin): the journal length differs, so the result is `Conflict` again.

`correct-{sequence}` (`engine/store.rs:117`) has the same trap.

Returning `Ok` instead is also wrong: it breaks "`Ok` only once the record is durable" (`ports.rs:96-98`). Retrying the failed sync is wrong too: after a failed `fsync`, a later success does not prove the data reached storage.

### Design

**1. Order `persist` so that only one step can be uncertain**

| Step | Action | On failure |
|---|---|---|
| 1 | encode | `Storage`, definite |
| 2 | Unix: open the parent directory handle (**moved before the rename**) | `Storage`, definite |
| 3 | create, write and sync the temp file | `Storage`, definite |
| 4 | rename | `Storage`, definite (local filesystems only) |
| 5 | Unix: `sync_all` on the handle from step 2 | **`Uncertain`** |

"Definite" means the data file is unchanged and the store stays usable, which keeps `m5b3_020` valid. Only remove the temp file on failures before a successful rename.

**2. State after `Uncertain`: poisoned until reopen**

- The mutex holds `{ snapshot, poisoned }`.
- `change` checks `poisoned` **first**, before the closure and therefore before any idempotency lookup. If set, it returns `Uncertain` without touching disk. Perform mutator input validation after this check so even malformed requests cannot mask the poisoned state.
- Set `poisoned` just before the rename. Clear it only on a definite rename failure or after step 5 succeeds and the confirmed in-memory snapshot has been installed, while still holding the mutex. A panic between those points then also leaves the store poisoned, although `:67` recovers a poisoned Rust mutex.
- Never adopt `next` and never retry the sync.
- Reads (`audit_count`, `status`, `events_for_tenant`, ...) keep returning the **last confirmed** snapshot, which may lack the record on disk. Add `pub fn needs_reopen(&self) -> bool` and document this.
- All clones share the state. Locks stay held until the last clone drops.

**3. Reopen is the reconciliation.** The file at the path is authoritative. The atomic rename means it is the whole old or whole new snapshot, and the digest is checked. On Unix, `open` must also open and sync the parent directory after taking the locks, for new and existing stores, and return `Storage` if that fails. File contents were synced before the rename (`:89`), so the directory entry is the unconfirmed part. **Limit:** after a real I/O error, a later successful sync in the same boot cannot prove the data would survive power loss. Tell operators to check the storage.

**4. Windows and other non-Unix systems.** Fail closed before creating locks or data files unless the target has a verified durable replacement implementation. Return `AuditError::Storage` and document platform support. Skipping the directory sync would let an engine publish after an unconfirmed rename, contrary to the durable-sink contract. Keep ordinary unaudited operation available. On Windows, reopening audit support requires verifying a native replacement and durability mechanism (decision P1). [Microsoft directory-handle requirements](https://learn.microsoft.com/en-us/windows/win32/fileio/obtaining-a-handle-to-a-directory)

**5. Error propagation** (one new variant at each layer)

| Layer | New item | Maps from |
|---|---|---|
| `AuditError` | `Uncertain`: "audit commit outcome unknown; reopen the store" | step 5, and every later mutation |
| `AuditSinkError` (`ports.rs:88-94`) | `Uncertain` | explicit arm in `sink.rs:17-20`, not the `_` arm |
| `RepoError` (`ports.rs:10-26`) | `AuditUncertain` | `transaction/mod.rs:188-191` |
| `Error` (`manager/src/error.rs`) | `AuditUncertain`, code `AUDIT_UNCERTAIN` | `engine/store.rs:23-31` |
| binding | none | `binding:21-23` already forwards the code and message |
| Python | `AuditUncertainError(AuditUnavailableError)` | `_BY_CODE` (`py/errors.py:87-103`); export in `py/__init__.py` |

Engine message: "the change was not applied, but the audit file may already record it; save the session, close this engine and reload it". It includes no ids or content. The first failure and later refusals use the same code, because both need the same action. Until step 8 ships, the message must say to close the engine and reopen the audit store for reconciliation. Loading the session with the step-7 API would resume without audit.

**The engine stays consistent.** The store call comes before any engine change in add (`entries.rs:110-113`), correct (`:168-171`) and compact (`:233-238`). A failed op is not journaled (`apply/mod.rs:107,124`). Reads, `build`, `save` and `restore` keep working. Operations that are not audited today (quarantine, release, pin, unpin, supersede, add_keys; `apply/metadata.rs`) also keep working, so an uncertain audit file never blocks a quarantine. For `add_many`, the item at `failed_index` was **not** added. After reload, resume at `entries[failed_index:]`; the `+ 1` advice at `py/engine.py:218-220` is for rejected entries. Say so in that docstring.

**6. Defence in depth: never publish against another commit's record.** In `sink.rs`, after `AuditStore::append` returns, look up the event named by the receipt. If its `subject_id` or `kind` differs from the incoming record, return `Rejected`. A fresh append always matches. `AuditStore::append` itself keeps its replay behaviour, so `m5b3_017` is unchanged (decision P3). This does not tell apart two corrections of the same item: both are described by "`correct` on item X", which is all a record says.

### Retry behaviour

| Where | Same content | Different content |
|---|---|---|
| **Same engine or same store handle** | `AUDIT_UNCERTAIN`. Nothing written, nothing published, **no receipt replay** | `AUDIT_UNCERTAIN`. **Never `Conflict`**. Nothing written or published |
| **Shipped engine, reloaded or new, same audit file** | Succeeds with a **new record**. The fresh tenant (`engine/store.rs:46`) means old keys cannot match, so the new record names the item actually published | Succeeds with a new record. No conflict, no wedge |
| **Direct `AuditStore` caller, reopened, same scope and key** | Same digest returns the original receipt (the record is visible in the reopened snapshot and the open-time sync has succeeded, subject to the I/O error limit above) | `Conflict` |
| **`MemoryRepository` rebuilt, same tenant, principal and key** | Same digest and same subject and kind: allowed. Fresh item id: `AuditRejected` through rule 6, nothing published; use a new key | `AuditRejected`, nothing published; use a new key |

The last two rows assume the record reached the disk. If it did not, both retries are ordinary new appends.

**Invariant:** the second row depends on a new tenant for each `ContextManager`. Anyone who makes the tenant persistent must redesign these keys first. `cm_audit_02` below pins the behaviour.

**What an orphan record means.** After reconciliation, the file may hold a record for a change that was never published. It stays `Pending` and will be delivered. A record means "this change was durably recorded **before** publication", not "it was published". A crash between `sink.append` and publication already causes this today. Do not delete such records or invent compensating ones (decision P5). If `lease` or `ack` was uncertain, no deliveries are returned. After reopen, the item may be redelivered when its lease expires, so consumers must de-duplicate by `(tenant_id, event_id)`.

### Deterministic failure injection

No production feature flag and no new public API.

1. **Store:** a `#[cfg(test)] fail_next_dir_sync: AtomicBool` in `Owned`, read by the step-5 helper on supported platforms. Tests are unit tests in new `audit/src/store/tests.rs`. The injected path runs after a real rename, so the disk state is real.
2. **Repository:** a fake `AuditSink` that returns `Uncertain` (like `RecordingSink`, `memory/tests/transaction_contract.rs:340`).
3. **Engine:** a `#[cfg(test)]` module in `manager/src/engine/` that uses the existing private `with_repo` (`engine/mod.rs:74`) with a switchable fake sink. The `cfg(test)` flag in `context-audit` is not visible from this crate, which is why a fake is used.

### Files (step 7)

- `audit/src/{error.rs, sink.rs, lib.rs, store/mod.rs}`, new `store/tests.rs`; `audit/tests/audit_contract.rs`.
- `ports.rs`; `memory/src/repository/transaction/mod.rs`; `memory/tests/transaction_contract.rs`.
- `manager/src/{error.rs, engine/store.rs, engine/mod.rs}` plus the new test module; `manager/tests/manager.rs`.
- `py/errors.py`, `py/__init__.py`, the `add_many` docstring in `py/engine.py`, `python/tests/test_engine.py`; `docs/contracts/security.md`.

### Tests

| Test | Expected result |
|---|---|
| `c01_dir_sync_failure_is_uncertain_and_poisons` | `Uncertain`; `needs_reopen()` true; `audit_count()` is the old value |
| `c02_poisoned_store_never_overwrites_the_uncertain_record` | all five mutators return `Uncertain`; file bytes unchanged and contain the record |
| `c03_poisoned_retry_never_replays_or_conflicts` | same digest and different digest both `Uncertain` |
| `c04_reopen_reconciles_from_disk` | 1 record; same digest replays; different digest `Conflict` |
| `c05_clones_share_poison_and_keep_the_lock` | clone is poisoned; a second `open` is `Locked` until all drop |
| `c06_uncertain_lease_is_redelivered_after_reopen` | no batch returned; after reopen and expiry the same event is leased once |
| `m5b4_020_sink_refuses_a_replay_naming_another_subject` | rebuilt repository, same actor and key, fresh item: `AuditRejected` for the same and a different digest; unreadable; 1 record |
| `m5b4_021_unreadable_directory_fails_before_the_rename` (Unix; skip if the directory can still be opened) | `Storage`; file unchanged; succeeds after permissions return |
| `m5b4_022_uncertain_sink_publishes_nothing` (memory) | `AuditUncertain`; `repo.audit_count() == 0`; item unreadable |
| `cm_audit_01_uncertain_commit_leaves_the_engine_consistent` (unit) | for add, correct and compact: `AUDIT_UNCERTAIN`; `len`, revisions and history unchanged; same and different retries give that code; a tool-call id is not consumed; quarantine and build work; `save` then `load` works |
| `cm_audit_02_new_engine_on_an_existing_audit_file_never_replays_or_conflicts` | engine 1 adds and drops; later engines on the same file add the same, then different content: both succeed, each adding one record |
| `test_audit_uncertain_error_is_an_audit_unavailable_error` (Python) | `translate("AUDIT_UNCERTAIN", ...)` is an `AuditUncertainError` and an `AuditUnavailableError` |
| existing `m5b3_020`, `test_audit_file_is_written_and_locked` | pass on supported platforms; gate file-backed success tests in A–D to those platforms |
| `test_audit_file_unsupported_platform_fails_closed` | audited construction and audited load (after D) raise `StorageError` before any side files are created; unaudited operation works |

### Compatibility

- `AuditError`, `AuditSinkError`, `RepoError` and `Error` gain variants; exhaustive matches in outside code must add them. In the workspace, `engine/store.rs:24-31` and `transaction/mod.rs:188-191` need new arms.
- Python `except AuditUnavailableError` still catches the new error. Code that compares `.code == "AUDIT_UNAVAILABLE"` will see `AUDIT_UNCERTAIN`.
- `open` now fails on a filesystem that rejects directory sync (before, every write failed there).
- No data-format change. Windows and other unsupported targets reject audited construction explicitly; previous writes could report failure after changing the file.

---

## D. Audit lost after reload

### Verdict: CONFIRMED

- `manager/src/engine/session.rs:61` calls `Self::new`, which builds `MemoryRepository::new()` with no sink (`engine/mod.rs:59-61`).
- `binding:195-204` (`Core.load`) has no `audit_path`. `py/_engine/persistence.py:37-47` and `py/engine.py:625-641` offer none, and `py/aio.py:115-119` only forwards to them.
- So an audited session that is saved and reloaded accepts changes **without auditing them and without any signal**.
- `py/engine.py:639` first builds a throwaway core and `:640` replaces it. `audit_path` must therefore go **only** to `Core.load`. Passing it to `cls(...)` would open the audit file twice.
- `py/outputs/sessions.py:100-105` never uses audit, so it stays as it is.

### Design

**API**

| Layer | Signature |
|---|---|
| Rust | `ContextManager::load_with_audit_file(json: &str, path: impl AsRef<Path>) -> Result<Self, Error>` |
| binding | `Core.load(session_json, audit_path=None)` |
| Python helper | `load_session(source, audit_path=None)`, using `os.fspath` |
| Python | `NutCracker.load(source, *, ..., audit_path=None)` |
| async | `AsyncNutCracker.load(source, audit_path=...)`, through the existing `**kwargs` (`aio.py:115-116`) |

**Order. The sink is attached last.**

1. Parse, check the format and verify the checksum (`session.rs:45-60`).
2. Replay every op into an engine **with no sink**. Historical ops therefore cannot be recorded as new changes. Do not add a "suppress audit" flag.
3. Open the `AuditStore`. A rejected session therefore never creates or locks an audit file.
4. Append and sync one **session-loaded** record.
5. Attach the sink, then return the engine.

To attach, add an `EntryStore` method that does `std::mem::take(&mut self.repo).with_audit_sink(sink)`. `MemoryRepository` implements `Default` (`memory/.../mod.rs:69-77`), and the taken value keeps its state and clock. No `context-memory` change is needed. Replayed keys stay in the repository, and later ids and journal sequences continue from them, so they do not collide.

**Session-loaded record: yes, write it.** It marks where auditing resumed and which state was carried in. Without it, an auditor cannot tell a reload from a new session. Write it directly with `AuditSink::append`:

| Field | Value |
|---|---|
| `kind` | `context.session_loaded`, or `context.session_loaded_unverified` if the file had no checksum |
| `subject_id` | the ops checksum, 64 hex characters (computed in both cases, `session.rs:28-32`) |
| `principal_id`, `tenant_id` | the new engine's actor and tenant |
| `idempotency_key` | `session-load` (one per instance; the tenant is fresh) |
| `request_digest` | `DigestBuilder("context.session_loaded")` over the checksum and op count |
| `event_id`, `occurred_at_ms` | new `ContextEventId`, `SystemClock` |

The checksum goes in `subject_id` because `AuditEvent` has no digest field (`audit/src/record.rs:4-14`), so no format change is needed. Limits to document: it covers **ops only, not the policy**; it detects corruption, not tampering, since whoever edits the file can recompute it; and for an unverified file it shows only what was loaded. Each load adds one record, even if nothing changes afterwards. A new engine from `with_audit_file` writes none.

**Fail closed.** No path returns an unaudited or partly audited engine when `audit_path` was given.

| Failure | Result |
|---|---|
| bad session | `BAD_SESSION`; the audit path is not touched |
| open fails (locked, corrupt, invalid path, directory sync) | `STORAGE`, "could not open the audit file", as at `engine/mod.rs:66-67` |
| record append fails | `AUDIT_UNAVAILABLE` or `AUDIT_UNCERTAIN`, **not** wrapped in `BAD_SESSION`; engine and store are dropped, releasing the locks |

**Releasing the lock for recovery.** C asks the user to reload on the same audit file, but the old engine holds its lock. In Python, each `View` holds a closure over the engine (`py/engine.py:463-471`), so `del ctx` is not enough while any view is alive. Add `close_audit()` to Rust, the binding and `NutCracker` (`AsyncNutCracker` reaches it through `__getattr__`, `aio.py:43-44`). If audit is attached, replace the sink with one that always returns `Unavailable`. This drops the `AuditStore` and releases its locks. Later audited changes then fail with `AUDIT_UNAVAILABLE`; reads, `build` and `save` still work. It is idempotent, does nothing on an engine that was never audited, and **never** turns an audited engine into an unaudited writer. Recovery: `data = ctx.save(); ctx.close_audit(); ctx = NutCracker.load(data, audit_path=p)`. Pass any non-default `model`, `tokenizer`, `token_counter` or `embedder` again.

**Silent unaudited loading stays the default** (`audit_path=None`, and Rust `load` unchanged), for compatibility. A session file does not say whether it was audited, so the engine cannot warn accurately. State in the docstrings and `docs/contracts/security.md` that **audit configuration is not saved** and must be passed on every load (decision P2).

**Known limit: records cannot be joined across a reload.** Replay creates new item ids (`engine/store.rs:63`) and a new tenant (`:46`). A later `correct` names an item id that no earlier record contains. Its `correlation_id` is `correct-{journal sequence}` (`sink.rs:10`, `engine/store.rs:117`), which the saved journal can resolve, but the audit file alone cannot. Stable ids would change the session format and the invariant in C. That is outside this fix (decision P6).

### Files (step 8)

- `manager/src/engine/{session.rs, store.rs, mod.rs}`; `manager/tests/manager.rs` and the unit-test module from step 7.
- `binding`; `py/_engine/persistence.py`; `py/engine.py` (`load`, `close_audit`, docs); `py/aio.py` (docs).
- `python/tests/test_engine.py`, `python/tests/test_nutcracker.py`.
- `docs/contracts/security.md`; `docs/ARCHITECTURE.md` (repository root).

### Tests

Rust tests drop the engine, then read the audit file's JSON body (the text after the header line). `serde_json` is already a dependency. The tenant is private, so `events_for_tenant` cannot be used.

| Test | Expected result |
|---|---|
| `cm_audit_03_loaded_engine_audits_later_changes` | add, correct and compact after load each add one record |
| `cm_audit_04_replay_is_not_recorded_as_new_changes` | load a session with several ops into an empty file: exactly 1 record, the loaded one |
| `cm_audit_05_session_loaded_record_binds_the_checksum` | verified kind; `subject_id` equals the saved checksum; a session without one gets the `_unverified` kind |
| `cm_audit_06_bad_session_never_touches_the_audit_file` | tampered, malformed and replay-rejected sessions: `BAD_SESSION`; no data or lock file created |
| `cm_audit_07_load_fails_closed_when_the_audit_file_cannot_open` | locked, corrupt and invalid paths give `STORAGE` |
| `cm_audit_08_load_fails_closed_when_the_loaded_record_cannot_be_written` (unit, fake sink) | `AUDIT_UNAVAILABLE` and `AUDIT_UNCERTAIN` returned; no engine |
| `cm_audit_09_plain_load_stays_unaudited` | `load` works and no audit file changes |
| `cm_audit_10_close_audit_releases_the_lock_and_fails_closed` | same path reopens; old engine `add` gives `AUDIT_UNAVAILABLE`; `build` and `save` work; no-op on an unaudited engine |
| `cm_audit_11_two_reloads_append_to_one_history` | two loads on one file add two loaded records without conflict |
| `test_load_with_audit_path_audits_later_changes` (Python; path source and JSON source) | file gains the loaded record and then one record per change |
| `test_load_with_locked_audit_path_raises` | `StorageError` |
| `test_async_load_forwards_audit_path` | same records through `AsyncNutCracker.load` |
| `test_close_audit_allows_reload_while_a_view_is_alive` | reload succeeds while an old view is still referenced |

The Python tests need a freshly built extension. `docs/math/BASELINE.md` section (e) records that this was not possible, and warns that the installed copy is stale and that `test_async_why_missing` stalled there. Report Python results as not verified unless a fresh build succeeds.

### Compatibility

- Additive: new Rust methods and an optional Python argument. Existing calls behave as before.
- The session format is unchanged. The audit format is unchanged; there are two new `kind` values, which outbox consumers must tolerate.

---

## Product-owner decisions

None of these blocks steps 6-8: build the default unless the owner says otherwise.

| # | Decision | Recommended default |
|---|---|---|
| P1 | Is Windows audit support a release requirement? | Fail closed initially. If required, verify a native durable replacement path before enabling audit. Accepting weaker durability would require an explicit change to the public audit contract |
| P2 | Should loading without `audit_path` stay silent? | Yes, keep it and document it. Requiring it would need a format flag or break every audited-or-not caller |
| P3 | Refuse a replay that names a different subject or kind (C, rule 6)? A library user who retries with a fresh item id after a restart must then use a new key | Yes. An explicit refusal is better than an unaudited publication |
| P4 | Refuse symlinked audit files and reserved suffixes, or resolve and accept symlinks? | Refuse. Resolving would also need the old lock name for the alias |
| P5 | Is it acceptable for the audit log to record intent, with orphan records after uncertainty or a crash? | Yes, document it. Proof of publication needs a two-phase record, which is new scope |
| P6 | Stable item ids across reload, so records can be joined? | Defer |
| P7 | When can the shared compatibility lock be removed? | Keep it until a major release that declares pre-fix binaries unsupported |

`close_audit()` is a small API addition beyond the reported defect. It is part of step 8 because the recovery in C is unreliable in Python without it.
