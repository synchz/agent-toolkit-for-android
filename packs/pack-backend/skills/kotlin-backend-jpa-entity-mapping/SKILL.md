---
name: kotlin-backend-jpa-entity-mapping
description: Map Kotlin backend entities to JPA tables and relationships with the kotlin-jpa and allopen compiler plugins, regular classes instead of data classes, id-based equals and hashCode, lazy relations, N+1 avoidance with fetch joins or entity graphs, schema migrations, and DTOs kept separate from the mobile API contract. Use when writing or reviewing Hibernate or Spring Data JPA entities in Kotlin, fixing LazyInitializationException or proxy problems, or exposing database data to an Android client. Part of the optional pack-backend.
argument-hint: "<entity-or-module>"
allowed-tools: Read Glob Grep
---

# Kotlin JPA entity mapping

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-backend` pack, which is off by
default and is enabled with `aat packs enable pack-backend --root .`. It maps
server-side entities with JPA. It does not cover Android Room (see the core
`room` skill) or the HTTP layer (see the `ktor-patterns` skill).

Covers: kotlin-backend-jpa-entity-mapping.

Pack isolation (W14): database URLs, users and passwords come only from the
server's environment (for example `SPRING_DATASOURCE_URL` or
`${?DATABASE_URL}` in configuration), never from source, never from the
Android app or its `BuildConfig`. Never touch Android signing material or
`local.properties`.

## Procedure

1. Read the server module's `build.gradle.kts`. Require the compiler plugins:
   - `kotlin("plugin.jpa")` - a no-arg constructor for `@Entity`,
     `@Embeddable` and `@MappedSuperclass`.
   - `kotlin("plugin.allopen")` (or `kotlin("plugin.spring")` plus
     `allOpen { annotation("jakarta.persistence.Entity"); annotation("jakarta.persistence.MappedSuperclass"); annotation("jakarta.persistence.Embeddable") }`)
     so Hibernate can create lazy proxies of final Kotlin classes.
   Use `jakarta.persistence` imports on current Spring Boot and Hibernate;
   check the current release notes when the project still uses `javax`.
2. Entities are regular classes, not `data class`:

   ```kotlin
   @Entity
   @Table(name = "<feature>_item")
   class <Feature>Item(
       @Column(nullable = false) var title: String,
       @ManyToOne(fetch = FetchType.LAZY, optional = false)
       @JoinColumn(name = "owner_id") var owner: Owner,
   ) {
       @Id @GeneratedValue(strategy = GenerationType.IDENTITY)
       var id: Long? = null

       override fun equals(other: Any?): Boolean {
           if (this === other) return true
           if (other == null || Hibernate.getClass(this) != Hibernate.getClass(other)) return false
           other as <Feature>Item
           return id != null && id == other.id
       }
       override fun hashCode(): Int = Hibernate.getClass(this).hashCode()
   }
   ```

   Data classes generate `equals`, `hashCode` and `toString` over all
   properties, which triggers lazy loading, breaks sets after an id is
   assigned and can recurse through bidirectional relations.
3. Relations: `@ManyToOne` and `@OneToOne` default to eager; set
   `fetch = FetchType.LAZY`. `@OneToMany(mappedBy = "<owner-field>")` on the inverse
   side, backed by a `MutableList` or `MutableSet` with helper methods that
   keep both sides in sync. Exclude relations from `toString`.
4. Loading: avoid N+1 with `JOIN FETCH` in JPQL or `@EntityGraph` on Spring
   Data repository methods. Disable open-session-in-view
   (`spring.jpa.open-in-view=false`) and load what the response needs
   inside the transaction (`@Transactional(readOnly = true)` on services).
5. Nullability: match Kotlin nullability to column nullability; generated ids
   are nullable until persisted. Use `@Column(nullable = false)` and database
   constraints, not only Kotlin types.
6. Schema: manage with Flyway or Liquibase migrations;
   `spring.jpa.hibernate.ddl-auto=validate` in every non-test environment.
   Never `create` or `update` against shared databases.
7. DTO separation from the mobile API: controllers and routes return DTOs
   that match the published contract, mapped from entities in the service
   layer. Never serialize entities directly: it exposes internal columns,
   triggers lazy loading during serialization and couples the Android
   client to the schema. Contract changes follow the
   `backend-contract-reviewer` agent's breaking-change rules.
8. Tests: repository tests with `@DataJpaTest` against the same database
   engine as production (Testcontainers when available) so migrations and
   constraints run; service tests assert DTO shapes.

## Checklist

- [ ] `plugin.jpa` and all-open configured for entity annotations.
- [ ] No `data class` entities; equals/hashCode based on id and class.
- [ ] To-one relations lazy; collections owned on one side.
- [ ] No N+1 on list endpoints; open-in-view disabled.
- [ ] Migrations versioned; `ddl-auto=validate` outside tests.
- [ ] Entities never returned to the mobile client.
- [ ] Database credentials only from the server environment.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<server-module>:test` - entity, repository and service tests.
- `./gradlew :<server-module>:flywayValidate` when Flyway's Gradle plugin is
  applied (otherwise migrations run in tests).
- `./gradlew :<module>:testDebugUnitTest` - Android client tests against
  contract samples still pass.
- `aat workflow-plan W14 --root .` - credentials stay in the server environment.

Keep structurally valid, exercised in Claude and verified in Android apart.

## Stop conditions

- Stop and ask before a migration that drops or rewrites a column with data.
- Never run migrations against production from a development session.
- Never put database URLs or passwords in source or the Android project.

## Report

1. Modules, plugins and persistence setup read.
2. Entity findings with `path:line` and fixes.
3. Query and loading findings.
4. DTO and contract separation status.
5. Commands run with exit codes, and what was not run.
