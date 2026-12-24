---
name: room
description: Choose Android local storage (Room, DataStore, files, SQLDelight for Kotlin Multiplatform) and implement durable data access with Room entities, DAOs, relations, transactions, Flow queries, exportSchema, schema migrations, AutoMigration and MigrationTestHelper tests, or typed SQL with SQLDelight, behind a repository. Use when adding a table or query, persisting user data or preferences, designing repository data flows, bumping a database version, fixing a migration crash or a main-thread database access error, or sharing a database across Android and other KMP targets.
argument-hint: "<entity-or-storage-need>"
allowed-tools: Read Glob Grep
---

# Room and local persistence

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Pick the right store and write data access that survives app updates. This
skill does not design sync with a server (`offline-first`) or encrypt data at
rest in depth (`security-and-hardening`).

Covers: room, android-data-persistence, data, room-patterns,
sqldelight-patterns.

## Choose the store

| Data | Store |
|---|---|
| Structured, queried, related records | Room (Android) or SQLDelight (KMP shared code) |
| Small key-value settings | Preferences DataStore |
| Small typed settings object | Proto DataStore or DataStore with a serializer |
| Large blobs, media, exports | Files in `filesDir` or `cacheDir`; store the path in the database |
| Shared with other apps | `MediaStore` or a `ContentProvider` |

Do not use `SharedPreferences` for new code; migrate it with
`SharedPreferencesMigration` when moving to DataStore.

## Procedure

1. Add Room through the catalog: `androidx.room:room-runtime`, `room-ktx`,
   the `room-compiler` processor with KSP (`ksp(libs.androidx.room.compiler)`),
   and the Room Gradle plugin with `room { schemaDirectory("$projectDir/schemas") }`
   so `exportSchema = true` writes JSON schemas that are committed.
2. Entities: `@Entity(tableName = "<items>", indices = [Index("<column>")])`
   with a stable `@PrimaryKey`, explicit `@ColumnInfo(name = "<column>")` for
   renamed fields, `@TypeConverter` for dates and enums. Keep entities in the
   data layer; map them to domain models.
3. DAOs: `@Dao interface` with `suspend` functions for one-shot reads and
   writes and `Flow<List<T>>` for observed queries. Use `@Upsert` or
   `@Insert(onConflict = OnConflictStrategy.REPLACE)` deliberately; REPLACE
   deletes and reinserts, which cascades foreign keys.
4. Relations: `@Relation` with `@Embedded` in a result class, `Junction` for
   many-to-many, and `@Transaction` on the DAO method that reads them.
5. Transactions: wrap multi-step writes in `db.withTransaction { }` or a
   `@Transaction` DAO method so readers never see partial state.
6. Threading: Room rejects main-thread queries; never call
   `allowMainThreadQueries()` outside tests.
7. Repository: expose `Flow` from the DAO as the read path, map to domain
   models, and keep write methods `suspend`. The database is the source of
   truth for anything the UI shows offline.
8. Migrations: every `version` bump has a `Migration(from, to)` with explicit
   SQL in `migrate(db)` or an
   `@AutoMigration(from = x, to = y, spec = <Spec>::class)` with
   `@RenameColumn` or `@DeleteColumn` where needed. Keep migrations for every
   version still installed in the field. Plan multi-version jumps with the
   `deprecation-and-migration` skill (W09, kind `room`).
9. Test migrations with `MigrationTestHelper(InstrumentationRegistry.getInstrumentation(), <AppDatabase>::class.java)`:
   create the old version, insert rows, `runMigrationsAndValidate(name, newVersion, true, MIGRATION_x_y)`
   and assert the data survived. Test DAOs with
   `Room.inMemoryDatabaseBuilder`.
10. SQLDelight for KMP: write `.sq` files under
    `src/commonMain/sqldelight/<package>/`, generate a typed `Database`,
    provide a driver per platform (`AndroidSqliteDriver`,
    `NativeSqliteDriver`) through expect and actual or DI, observe queries
    with `asFlow().mapToList(dispatcher)`, and write migrations as numbered
    `.sqm` files verified with `verifySqlDelightMigration`.
11. DataStore: one instance per file (`preferencesDataStore(name = "<settings>")`
    at top level), read with `data.map { }`, write with `edit { }`, handle
    `IOException` with `catch { emit(emptyPreferences()) }`.

## Checklist

- [ ] Store choice matches the data shape and platform.
- [ ] `exportSchema` on and schema JSON committed.
- [ ] Every version pair in the field has a migration and a test.
- [ ] No `fallbackToDestructiveMigration` without explicit approval.
- [ ] Multi-step writes run in a transaction.
- [ ] Observed reads return `Flow`; one-shot calls are `suspend`.
- [ ] No main-thread queries and no `allowMainThreadQueries` in production.
- [ ] Entities do not leak into UI or domain layers.
- [ ] No personal data or tokens in plain DataStore without a stated reason.

## Verification

- `./gradlew :<module>:kspDebugKotlin` proves entities and DAOs compile and
  the schema exports.
- `./gradlew :<module>:testDebugUnitTest` proves repository and mapping logic.
- `./gradlew :<module>:connectedDebugAndroidTest` proves DAOs and
  `MigrationTestHelper` migrations on a real SQLite, on an emulator or device.
- `./gradlew :shared:verifySqlDelightMigration` (task name per project)
  proves SQLDelight migrations.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  seals evidence.

Report success only with recorded exit codes. A migration that was only read
is unverified.

## Stop conditions

- Stop and ask before any change that drops a table, column or user rows.
- Never delete user data to make a migration pass.
- Never edit an exported schema JSON by hand or reuse a version number.

## Report

1. Store chosen and why.
2. Entities, DAOs and queries added or changed.
3. Database version change and migrations with their tests.
4. Verification commands with exit codes, and what was not run.
