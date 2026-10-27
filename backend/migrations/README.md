# Database migrations

Run pre-AI schema migrations from the `backend` directory with:

```powershell
venv\Scripts\python.exe migrate_pre_ai.py
```

`001_pre_ai_street_resolution.sql` is idempotent and creates the persisted
resolved-street identity, street-to-road membership, and semantic location
resolution cache used by Steps 7-12.

Run the Step 13 unified observation migration from the `backend` directory with:

```powershell
venv\Scripts\python.exe migrate_ai_observations.py
```

`002_unified_ai_observation_schema.sql` is idempotent and creates the permanent
analysis-run, model-provenance, unified observation, domain-detail, OCR,
evidence, canonical-object, and review-state foundation. It creates no model,
observation, or inference data by itself and does not invoke any AI service.

## Urban asset analysis scheduler

The verified local database runtime is PostgreSQL 18.6 with PostGIS 3.6.2.

Migration `003_urban_asset_analysis_jobs.sql` was applied transactionally to
the `streetvisuals360` database on 2026-10-10 with:

```powershell
venv\Scripts\python.exe migrate_urban_asset_analysis.py
```

The migration creates the `urban_asset_analysis_jobs` table, its deterministic
job-identity constraint, lease and generation-fencing fields, foreign keys,
state checks, scheduler indexes, and an SRID 4326 camera-point spatial index.
It does not create jobs, start inference, or insert observations. The activation
was verified with zero scheduler jobs and unchanged pre-existing table counts.

### Backup and verification

Before applying scheduler schema changes, create a timestamped custom-format
backup outside the repository with PostgreSQL 18 `pg_dump`. Verify that the
archive is nonempty, inspect it with `pg_restore --list`, confirm the expected
application tables and table-data entries, and record a SHA-256 checksum.

The Stage 11B.5 activation backup is stored locally at:

```text
E:\StreetVisuals360_Backups\database\streetvisuals360_pre_migration_003_20261010_024732.dump
```

SHA-256:

```text
a8db65337c3d1c5e62d29a44796cb2c8a5c5bd2731ed27215659c8cc849350d4
```

After migration, verify the table constraints, five foreign keys, seven total
indexes, `geometry(Point, 4326)`, zero initial jobs, and unchanged row counts in
the existing road, resolved-street, Street View, parcel, model, run, observation,
and evidence tables.

### Rollback

Before any scheduler jobs exist, migration 003 can be rolled back with:

```sql
DROP TABLE IF EXISTS urban_asset_analysis_jobs;
```

Once jobs exist, export and review them before rollback. Use the verified full
database backup for broader recovery when necessary.

## Rooftop satellite detections

Migration `007_rooftop_satellite_detections.sql` extends saved Google Solar
building results with satellite-derived roof-segment count, area, and structured
segment metadata. The solar-potential schema initializer applies it
idempotently at backend startup. The migration does not call Google APIs or run
inference.
