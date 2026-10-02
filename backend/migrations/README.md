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
