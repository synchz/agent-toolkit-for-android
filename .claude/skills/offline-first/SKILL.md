---
name: offline-first
description: Make an Android app work offline with the local database as the single source of truth, a repository that reads from Room and refreshes from the network, background sync with WorkManager, conflict resolution, an idempotent upload queue, retry with exponential backoff, and paging of large datasets with Paging 3, PagingSource and RemoteMediator. Use when data must be visible without a connection, when local edits must reach the server later, when lists are long or endless, or when sync duplicates, loses or overwrites data.
argument-hint: "<feature-or-entity>"
allowed-tools: Read Glob Grep
---

# Offline-first data and paging

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Show local data first, change it locally, and synchronise with the server
reliably. This skill does not define the Room schema in depth (`room`), the
HTTP client (`networking`) or WorkManager internals
(`android-background-work`).

Covers: offline-first, pagination-patterns.

## Procedure

1. Make the local store the source of truth. The repository exposes
   `Flow<List<<Item>>>` from a Room DAO; the network only writes into the
   database. The UI never reads network responses directly.
2. Read path: on subscription, emit cached rows at once, then refresh:
   `fun items(): Flow<List<Item>> = dao.observeAll().map { it.map(::toDomain) }`
   plus `suspend fun refresh()` that fetches, maps and writes in
   `db.withTransaction { }`. Track freshness with a `lastSyncedAt` column or
   a sync metadata table, and expose sync state separately from data.
3. Write path: write the change locally first, with a `syncState` column
   (`SYNCED`, `PENDING_CREATE`, `PENDING_UPDATE`, `PENDING_DELETE`) or an
   outbox table of pending operations. Soft-delete rows that still need a
   server delete.
4. Idempotent upload queue: each outbox entry has a client-generated
   `requestId` (UUID) sent as an idempotency key, so a retried request cannot
   create duplicates. Process entries in order per entity; remove an entry
   only after the server confirms.
5. Sync with WorkManager: a `CoroutineWorker` (`@HiltWorker` with
   `@AssistedInject`) that pushes the outbox, then pulls changes. Enqueue it as
   unique work, `enqueueUniqueWork("<feature>-sync", ExistingWorkPolicy.KEEP, request)`,
   with `Constraints(requiredNetworkType = NetworkType.CONNECTED)`, and a
   `PeriodicWorkRequest` for background refresh if the product needs it.
6. Retry and backoff: return `Result.retry()` for transient failures
   (timeouts, 5xx, no network) with
   `setBackoffCriteria(BackoffPolicy.EXPONENTIAL, <delay>, TimeUnit.SECONDS)`;
   return `Result.failure()` for permanent errors (4xx validation) and mark
   the entry for user attention. Cap attempts with `runAttemptCount`.
7. Conflict resolution: choose one policy per entity and write it down:
   last-write-wins by server timestamp, server-wins, client-wins, or a field
   merge. Detect conflicts with a `version` or `updatedAt` sent with each
   update; on a 409, apply the policy and never silently discard a local
   edit the user would expect to keep.
8. Paging 3 for large lists:
   - Local only: the DAO returns `PagingSource<Int, <Entity>>`; build
     `Pager(PagingConfig(pageSize = 20, enablePlaceholders = false)) { dao.pagingSource() }.flow`.
   - Network plus cache: implement `RemoteMediator<Int, <Entity>>` with
     `load(loadType, state)` handling `REFRESH`, `PREPEND` and `APPEND`, a
     `remote_keys` table for next and previous keys, and writes inside
     `withTransaction`. Override `initialize()` to return
     `SKIP_INITIAL_REFRESH` when cached data is fresh.
   - Expose `flow.map { it.map(::toUi) }.cachedIn(viewModelScope)`; collect
     with `collectAsLazyPagingItems()` and give items a stable key
     (`itemKey { it.id }`). Render `loadState.refresh`, `append` and errors
     with retry.
9. Show connectivity and sync status in the UI (offline banner, pending
   count) without blocking reads.

## Checklist

- [ ] UI reads only from the local database.
- [ ] Local writes succeed offline and are queued.
- [ ] Every upload carries an idempotency key.
- [ ] Sync is unique work with a network constraint.
- [ ] Transient errors retry with exponential backoff; permanent errors stop.
- [ ] A conflict policy is written per entity and tested.
- [ ] Paged lists use `cachedIn`, stable keys and visible load states.
- [ ] `RemoteMediator` writes data and keys in one transaction.
- [ ] Deleting local data on logout is deliberate and confirmed.

## Verification

- `./gradlew :<module>:testDebugUnitTest` proves repository, conflict and
  queue logic with fakes; `androidx.paging:paging-testing`
  (`asSnapshot()`) proves paging output.
- `./gradlew :<module>:connectedDebugAndroidTest` proves the worker with
  `TestListenableWorkerBuilder` or `WorkManagerTestInitHelper`, and the
  `RemoteMediator` against an in-memory Room database.
- A manual airplane-mode run on an emulator or device proves the journey;
  report it as a manual check with the device named.

Unit tests prove logic only. Do not report offline behavior as verified on a
device without a device run.

## Stop conditions

- Stop and ask when the server has no idempotency or versioning support; the
  conflict policy depends on it.
- Never drop pending local edits to resolve a sync error.
- Never retry permanent errors forever or retry without backoff.

## Report

1. Entities, source of truth and sync direction.
2. Queue design, idempotency key and conflict policy.
3. WorkManager requests, constraints and backoff.
4. Paging setup, if any.
5. Verification commands with exit codes, manual checks and what was not run.
