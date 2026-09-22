# Database migrations

Run pre-AI schema migrations from the `backend` directory with:

```powershell
venv\Scripts\python.exe migrate_pre_ai.py
```

`001_pre_ai_street_resolution.sql` is idempotent and creates the persisted
resolved-street identity, street-to-road membership, and semantic location
resolution cache used by Steps 7-12. It does not create AI observation tables;
those remain part of Step 13 and require separate approval.

