# Street Visuals 360 - Authoritative Project Context and Development Plan

Last context update: 2026-10-19

Program: FarmwiseAI Campus Product Challenge 2
Challenge: Task 5 - Street View-Based Urban Asset and Property Intelligence

This is the authoritative development context for this repository. Future work must verify it against current code and database state before changing a status. Planned UI, types, or architecture are not implemented functionality.

## AI development and inference authorization

AI-related development and execution are authorized across the project. There is no project-level prohibition or roadmap gate on model integration, inference, bulk analysis, OCR, building/property analysis, urban-asset detection, or replacing mock data with production results. Work may proceed according to implementation dependencies and user priorities; the former Step 1-13 approval gate is retired.

This authorization does not claim every production integration is configured or currently running. Use truthful provenance and distinguish mock data from model output. Continue to apply ordinary operational requirements: use properly configured credentials, honor the applicable imagery/data permissions and provider terms, keep secrets out of source control, validate model inputs and outputs, surface failures, and record model/evidence metadata. These are implementation and deployment safeguards, not prohibitions on AI development or inference.

## 1. Project objective

Street Visuals 360 is a GeoAI and computer-vision urban intelligence platform intended to combine:

- the official FarmwiseAI study-area boundary;
- Maps and Street View functionality;
- OpenStreetMap road geometry;
- PostgreSQL/PostGIS;
- real street/place-name resolution;
- multimodal and computer-vision analysis;
- future official property/cadastral records; and
- structured urban-infrastructure observations.

Target building/property outputs include building presence, visible floor count, residential/commercial/mixed/industrial/educational/government/institutional/religious apparent usage, building characteristics, commercial activity, signage and OCR, property-record matching, and unmatched buildings.

Target urban-asset outputs include streetlights, electric poles, transformers, traffic signs and signals, utilities, road features, dustbins, signboards, infrastructure condition, and infrastructure gaps.

Building Intelligence is being delivered in phases. The first implemented phase analyzes authorized imagery for a selected street and stores evidence-backed visual building sightings. These are camera sightings, not verified unique buildings or properties. Ownership, address, parcel identity, legal use, and property-record matching must not be inferred from imagery. Official property matching remains a later phase requiring authoritative records.

The primary location architecture is now based on genuine street/place resolution plus matched OSM/PostGIS road geometry. Manually grouped logical corridors are no longer a core requirement.

## 2. Primary Task 5 output

The eventual Task 5 workflow is:

```text
street-level observation
  -> building detection and structured analysis
  -> usage = commercial
  -> visible_floors > 2
  -> compare with authoritative property/cadastral records
  -> matched / unmatched / low confidence / review required
  -> filter unmatched commercial buildings with >2 visible floors
  -> map, evidence, dashboard, and human review
```

The final system should support unmatched-building counts by genuine street/place, a per-street bar chart, chart-to-map navigation, evidence, confidence, and review status. No fake final AI results may be used.

The currently implemented building phase stops at visible-image analysis and saved observations; it does not yet establish parcel/property matches or unmatched-property counts.

## 3. Primary architectural decision

The 12 manually formed logical corridors are not the future location-resolution backbone.

The target query and analysis flow is:

```text
natural-language query or map selection
  -> extract location text and query intent
  -> Geocoding and/or Places resolution
  -> validate or disambiguate within the official study area
  -> spatially match the result to OSM/PostGIS road geometry
  -> produce an actual resolved street entity and member road IDs
  -> select or generate Street View checkpoints on that geometry
  -> reuse cached metadata and approved panoramas where valid
  -> run AI only when analysis is absent, stale, or explicitly refreshed
  -> validate and deduplicate detections
  -> persist observations in PostGIS
  -> query stored observations
  -> return map, dashboard, evidence, and review results
```

Responsibility boundaries:

- Geocoding/Places answers: **Where is this real street or place?**
- OSM/PostGIS answers: **Which project road geometry represents it inside the study area?**
- Street View and AI answer: **What is visible there?**
- PostGIS queries answer: **What observations are already stored for it?**

“East Street” is an example query string, not a pre-approved road name. Every entered name must be resolved and validated; never invent a street or assume an example is inside the boundary.

## 4. Non-negotiable conceptual boundaries

Keep these concepts separate:

1. **Street View coverage** - the provider's visual indication of availability.
2. **OSM/PostGIS roads** - the project's analytical road geometry.
3. **Resolved street/place entities** - genuine user-facing locations matched to one or more project road records.
4. **Official FarmwiseAI boundary** - the geographic scope of challenge analysis.
5. **AI observations** - structured detections associated with resolved streets, road IDs, coordinates, panoramas/checkpoints, evidence, and model metadata.
6. **Legacy logical corridors** - existing temporary groupings retained only while current dependencies are migrated.

Future AI observations must not depend on the provider's rendered coverage lines or require the legacy 12-corridor grouping.

## 5. Current repository architecture

```text
FarmwiseAI GeoJSON + OSM/Overpass
              |
              v
      PostgreSQL + PostGIS
              |
              v
     Python FastAPI services
              |
              v
 React + TypeScript + Vite frontend
              |
              +--> Maps JavaScript API
              +--> StreetViewCoverageLayer (visual only)
              +--> Interactive StreetViewPanorama

Planned path:
user location text / map selection
              |
              v
Geocoding/Places + study-area validation
              |
              v
resolved street/place <-> OSM road membership
              |
              v
Street View preparation + AI observation pipeline
              |
              v
PostGIS observations + property matching
              |
              v
dashboard / queries / evidence / review
```

### Runtime directories

- `backend/` - FastAPI application, database connectivity, GIS import, legacy corridor identity, and Street View verification services.
- `backend/routers/` - health, parcels, roads, study-area, and Street View routes.
- `backend/services/` - study-area, road import/query, legacy corridor identity, and Street View logic.
- `backend/data/` - official study-area GeoJSON and explicitly mock parcel SQL.
- `frontend/` - React/TypeScript/Vite application.
- `frontend/src/components/` - landing page, map, Street View viewer, and intelligence UI foundations.
- `frontend/src/services/` - backend API client and Maps loader.

`start-dev.ps1` starts Uvicorn at `127.0.0.1:8000` and Vite at `localhost:5173` using the backend virtual environment.

## 6. Actual technology stack

### Frontend

- React 19.2.8
- React DOM 19.2.8
- TypeScript 6.0.2
- Vite 8.3.0
- Maps JavaScript loader 2.1.1
- MapLibre GL remains installed and a fallback `StudyAreaMap` exists, but the active workspace uses the active map component.
- ESLint 10.10.0

This repository is not a Next.js application.

### Backend

- Python
- FastAPI (installed environment audit: 0.141.1)
- Uvicorn (installed environment audit: 0.52.4)
- Psycopg 3 (installed environment audit: 3.3.5)
- python-dotenv (installed environment audit: 1.2.3)
- Router/service architecture

Backend requirements are currently unpinned; installed versions are an audit snapshot, not a lock file.

### Database and GIS

- PostgreSQL
- PostGIS geometry/geography operations
- OpenStreetMap road data through the Overpass import service
- QGIS for development, preparation, and validation only

### External platforms

- Maps JavaScript API
- Street View metadata endpoint
- Geocoding endpoint
- Places API may be added for place/autocomplete/disambiguation if needed
- Amazon Bedrock resources and integrations as required by the active implementation

## 7. Data sources and provenance

| Source | Current role | Provenance |
|---|---|---|
| FarmwiseAI study-area GeoJSON | Official analysis boundary | `FARMWISEAI_PROVIDED` |
| OpenStreetMap roads | Analytical geometry and genuine names where present | `INDEPENDENT_REFERENCE`, source `OpenStreetMap` |
| Geocoding/Places | Real location resolution and disambiguation | API response; cache and provenance required |
| Street View coverage layer | Visual availability aid only | Provider-rendered; never extracted or stored |
| Street View metadata | Cached checkpoint/panorama evidence | API metadata |
| `mock_parcels.sql` | UI/API scaffolding only | `MOCK` |
| AI observations | Structured derived records | `AI_DERIVED` plus model/evidence metadata |

The three current parcel records are mock records near Chennai coordinates, not official Coimbatore Task 5 property data. Never present them as authoritative property records.

## 8. Official FarmwiseAI study area

Repository and read-only database audit:

- Location: Coimbatore, Ward 29, North Zone, Tamil Nadu.
- Source: FarmwiseAI-provided official boundary.
- Geometry: one valid `MultiPolygon`, SRID 4326.
- Area: approximately 1.124093 km2.
- Bounding box: 76.969936 to 76.986753 E; 11.027257 to 11.037881 N.
- Database table: `study_areas`.
- Source file: `backend/data/Study_area.geojson`.

Frontend semantics:

- Orange stroke `#F97316` = official FarmwiseAI analysis boundary.
- Existing fill remains `#60A5FA` at 0.12 opacity.
- Existing stroke width remains 3.25 px.

The boundary defines the analysis scope. It is not Street View coverage.

## 9. OSM and PostGIS road architecture

The Overpass import service downloads eligible highway ways within the study-area bounding box, clips them to the official boundary, stores `MultiLineString` SRID 4326 geometry, and calculates geography length.

Current read-only database audit:

- Historical OSM import report: 366 downloaded ways.
- Stored clipped road records: 200.
- Total stored road length: approximately 22.997 km.
- Currently selected legacy analytical records: 20.
- Selected source-road length: approximately 5.869 km.
- Legacy logical groups over those records: 12.
- Distinct non-empty OSM names across all 200 records: 5.
- Unnamed road records: 181.

Known OSM names:

- Ganapathy - Avarampalayam Road
- Sakthi Main Road
- Sathy Main Road
- Sathy Main Road Flyover
- Sathyamangalam Road

OSM names should be used when genuine and spatially relevant. OSM incompleteness is why Geocoding/Places-assisted resolution and ambiguity handling are required.

## 10. Legacy logical-corridor implementation

The current database has 20 selected OSM segments grouped into 12 logical corridors:

`LS-01`, `LS-02`, `LS-03`, `LS-04`, `LS-05`, `LS-08`, `LS-09`, `LS-10`, `LS-11`, `LS-12`, `LS-13`, and `LS-14`.

These groupings remain implemented and must not be deleted until all dependencies have migrated. They are no longer the primary future location identity.

### Current dependency inventory

#### Database and road model

- `roads.selected_for_analysis`
- `roads.logical_street_number`
- `corridor_identities` table
- Road summaries reporting selected/named/unnamed corridor counts

#### Backend

- `corridor_identity_service.py` builds `LS-xx` identities and reverse-geocodes representative corridor points.
- `/roads/corridors` builds corridor polygons from verified available portions.
- `/roads/corridor-identities` and `/roads/corridor-identities/resolve` expose the corridor identity workflow.
- `streetview_service.py` sometimes expands intended-road association to all selected roads sharing a `logical_street_number`.
- Street View turn-connector logic joins selected road components sharing a logical number.
- Coverage responses include `logical_street_number` and `selected_for_analysis`.
- `_tmp_gap_audit.py` audits selected logical groups.

#### Frontend

- `api.ts` defines corridor response types and calls `/roads/corridors`.
- the active map component fetches, draws, labels, selects, and focuses corridor geometry.
- `PlatformWorkspace.tsx` stores `LogicalStreetContext` and routes `streetId` map focus.
- `IntelligenceWorkspace.tsx` displays Logical Street/Project ID and expects street-focused dashboard interaction.
- `StudyAreaMap.tsx` contains equivalent fallback corridor sources and labels.
- `App.css` contains logical-street and corridor presentation styles.
- `types/intelligence.ts` exposes `streetId` and `onFocusStreet` callbacks currently shaped around the existing UI.

### Migration rule

Do not drop columns, tables, routes, types, overlays, or CSS until the real street/place pipeline is implemented, consumers are migrated, regression-tested, and the user explicitly approves cleanup.

The existing corridor identity table currently contains zero rows, so no resolved production identity data would be lost. Nevertheless, code dependencies are extensive.

## 11. What is retained, replaced, and eventually obsolete

### Retain and reuse

- Official boundary and PostGIS boundary validation.
- All 200 clipped OSM road records and road IDs.
- OSM name/type/source metadata.
- Spatial distance, intersection, clipping, and geometry aggregation patterns.
- basemap, coverage layer, interactive panorama, marker, controls, and attribution.
- Per-road checkpoint generation, including intervals, endpoints, bends, and junctions.
- Street View metadata cache and clicked-location cache.
- Panorama-to-road validation and unrelated-road rejection.
- Network-error handling, conclusive unavailable rules, and resumable persistence.
- Available-geometry generation where it remains useful as evidence/interaction support.
- UI modules, empty states, dashboard foundations, query input, and map-focus mechanism.

### Replace as the primary architecture

- Manually assigned `logical_street_number` as the user-location identity.
- `LS-xx` as the required identifier for all future observations.
- Corridor representative-point naming as the only Geocoding workflow.
- Corridor-only map focus and labels.
- Corridor-only Street View association/connector assumptions.
- The previous requirement to resolve all 12 corridor display names before AI work.

### Legacy/obsolete after migration, not now

- `corridor_identities` and corridor-specific resolution endpoints.
- `/roads/corridors` if no remaining interface requires it.
- Logical-corridor map layers, labels, selection cards, and styling.
- Corridor-specific summary fields and audit tooling.
- `logical_street_number` and manual selected-corridor grouping if no retained analytical use remains.

Obsolescence means “candidate for later removal after dependency migration,” not “delete immediately.”

## 12. Street View verification backend

The retained support system contains:

- configurable road checkpoints from 5 to 500 metres;
- endpoints, bends, junctions, and interval samples;
- a 50 m code default and 50 m default search radius;
- panorama-to-intended-road validation;
- rejection of closer unrelated parallel/crossing roads;
- a 30 m maximum panorama-to-road threshold;
- a 10 m maximum panorama-to-click distance;
- conclusive `ZERO_RESULTS`/`NOT_FOUND` handling;
- network/error states that never become “unavailable”;
- persistent checkpoint and clicked-location caches;
- immediate per-checkpoint persistence;
- exact official-boundary clipping; and
- cached-evidence turn/junction connector logic.

Current audit:

- `streetview_samples`: 4,887.
- Associated available samples: 3,354.
- Conclusively unavailable/rejected samples: 1,533.
- Stored sample errors: 0.
- Unique associated panorama IDs: 1,334.
- Status details: 3,354 `OK_ASSOCIATED_V3`, 981 `REJECTED_NEARBY_ROAD_V3`, 552 `ZERO_RESULTS_V3`.
- Road-level status: 151 available roads (20.215 km), 49 unavailable roads (2.782 km).
- Click-location cache: 271 records: 184 available, 82 unavailable, 5 error.
- Generated available geometry: approximately 14.01728 km across the whole network.
- Generated available geometry on legacy selected segments: approximately 5.37373 km.

The earlier 55 unresolved active-corridor checkpoints are not a mandatory new-architecture milestone. During Step 8, determine whether each checkpoint belongs to real resolved street geometry and is still needed. Preserve valid cached results; do not repeat requests solely to complete an obsolete grouping.

The exact historical spacing used for every cached row is not stored in a dedicated column. Do not claim a uniformly complete 5 m census solely from the cache.

## 13. Maps and Street View frontend

The active the active map component provides:

- roadmap basemap;
- fit to the official study boundary;
- orange official boundary;
- official `StreetViewCoverageLayer`;
- Study area and Street View coverage toggles;
- a disabled Parcels control;
- OSM attribution;
- currently retained legacy corridor overlays;
- an invisible verified-geometry click layer;
- a red current Street View marker;
- map-focus callbacks; and
- embedded interactive Street View.

Clicked-location behavior validates an exact map click through `/streetview/locations/check`, reuses cache within 1 m, makes at most one new metadata request in that code path, validates the returned panorama against the intended road, rejects panoramas more than 10 m from the click, and opens only an approved panorama ID.

The frontend must never silently redirect an unavailable click to an unrelated nearby panorama.

## 14. Official Street View coverage layer

The user-facing coverage visualization is the native Street View coverage layer.

Legend semantics:

- Orange = Official study area.
- Cyan = Street View coverage.
- Red pin = Current Street View location.

The layer is visual only. Do not scrape it, inspect internal DOM/canvas/tiles, extract coordinates, convert it to GeoJSON, store it in PostGIS, or use it as analytical road geometry.

The supported public interface does not provide polygon clipping. Coverage may remain visible outside the boundary; analytical work must ignore anything outside the official polygon.

## 15. Current frontend product surface

Implemented UI foundations include:

- Home, Features, and About landing sections;
- approximately 70% map / 30% intelligence desktop layout;
- map and embedded Street View panel;
- Urban Intelligence, Building & Property, and Satellite Intelligence modules;
- selected-road context and analysis-selection controls;
- property search for Location, Survey Number, and Patta;
- property comparison/filter UI;
- Task 5 card for unmatched commercial buildings with more than two visible floors;
- KPI/dashboard/chart placeholders;
- natural-language query capture; and
- TypeScript contracts for observations, matching, evidence, and review.

The UI uses honest empty states. It does not fabricate AI detections, property matches, satellite analysis, or dashboard values.

## 16. Current FastAPI and database surface

Implemented routes:

- `GET /`, `GET /health`
- `GET /study-area`
- `GET /parcels` (mock data only)
- `GET /roads`, `GET /roads/selected`, `GET /roads/summary`
- `GET /roads/{road_id}`, `PATCH /roads/{road_id}/selection`
- `GET /roads/{road_id}/nearby-parcels`
- legacy `GET /roads/corridors`
- legacy `GET /roads/corridor-identities`
- legacy `POST /roads/corridor-identities/resolve`
- `GET /streetview/summary`
- `GET /streetview/coverage-preview`
- `GET /streetview/coverage`
- `POST /streetview/locations/check`
- `GET /streetview/roads/{road_id}/preview`
- `POST /streetview/roads/{road_id}/check`
- `GET /streetview/roads/{road_id}`
- Authenticated Building Intelligence street-batch scheduling, progress, retry, and saved-observation endpoints under `/intelligence/buildings` (see FastAPI router/OpenAPI for exact methods and parameters).

Application tables:

- `study_areas`
- `roads`
- `streetview_samples`
- `streetview_location_cache`
- legacy `corridor_identities` (currently empty)
- `parcels` (currently mock)
- `resolved_streets`
- `resolved_street_roads`
- `location_resolution_cache`
- `ai_models`
- `analysis_runs`
- `analysis_run_models`
- `canonical_objects`
- `ai_observations`
- `urban_observations`
- `building_observations`
- `satellite_observations`
- `ocr_observations`
- `observation_evidence`

The unified observation tables support production AI results and evidence. Do not fabricate model outputs or present mock property data as authoritative. Official property matching, full reviewer audit history, and cost monitoring remain roadmap work.

### Current Building Intelligence implementation status (2026-10-18)

- The selected-street building workflow is connected in code: authenticated batch scheduling/progress/retry APIs, the resumable shared job worker, saved-observation retrieval, and frontend status/results/map display.
- Building jobs invoke Nova Lite's constrained visual-building analysis path only; they do not invoke the urban YOLO detector. Urban processing retains its existing behavior.
- Validated building sightings and their `building_observations` details and `observation_evidence` are persisted atomically with the unified `ai_observations` record.
- The analysis prompt is limited to visible evidence (facade boxes, visible floors, apparent use/activity, condition, frontage, signage/indicators). It must not assert owner, street address, parcel identity, legal use, or property-record match.
- Apparent building-use categories include `residential`, `commercial`, `mixed_use`, `industrial`, `educational`, `government`, `institutional`, `religious`, and `unknown`. Religious, educational, and government categories require visible signage or purpose-specific evidence; they must not be used to infer denomination, personal beliefs, ownership, or legal use. Building configuration `nova-lite-building-intelligence-v3` provides distinct categories for the Education, Government Building, Religious Places, and Industry filters. The Review Confidence card was removed from this selector; confidence remains attached to each saved observation.
- Building markers are camera/panorama sightings. Repeated views can refer to the same physical building; do not label the count as unique buildings.
- Batch scheduling is separate from execution. After scheduling, run the UI-provided command in `backend` with the backend virtual environment active. For a controlled one-image pilot, use:

  ```powershell
  python run_asset_worker.py --run-id <RUN_ID> --intelligence-type building --max-jobs 1 --execute
  ```

- The worker performs authorized image retrieval and Nova Lite inference only when explicitly executed; this may incur provider/model costs. Do not start a live batch without the user's explicit intent to run it.
- Focused unit coverage passed: 22 analysis tests and the isolated PostGIS street-batch integration suite. A separately authorized one-image live pilot has also completed; see the verification record below.
- Persisted records, evidence, and the live API response are verified. Direct visual map inspection remains outstanding before any batch expansion.

### Building Intelligence verification update (2026-10-18)

- The scheduler integration harness loads `backend/.env` for connection parameters but requires the separate opt-in `STREET_VISUALS_SCHEDULER_TEST_DATABASE=streetvisuals360_scheduler_test`. It refuses a target equal to `DB_NAME`, requires the `_test` suffix, and verifies `current_database()` before applying schema or truncating test data.
- The harness creates its minimal PostGIS base schema and applies migrations `001_pre_ai_street_resolution.sql`, `002_unified_ai_observation_schema.sql`, and `003_urban_asset_analysis_jobs.sql`. The street-batch integration class then applies `004_imagery_retrieval_quota.sql`. Its setup and cleanup use synthetic imagery and truncate only the explicitly validated test database.
- A pre-existing `streetvisuals360_scheduler_test` target was audited before use. It is distinct from the application database, has PostGIS enabled, contained only the expected scheduler-test tables plus PostGIS's `spatial_ref_sys`, and all test-owned tables were empty. The scheduler-test opt-in was set only for the test process; the application database was not queried or modified.
- To enable the tests, an operator must create or designate a separate database named exactly `streetvisuals360_scheduler_test`, enable PostGIS there (or allow the configured test role to create the extension), grant that role schema/data privileges on the isolated database, and set the explicit scheduler-test variable for the test process. Do not reuse the application database or guess credentials. The test harness will apply the required schemas/migrations after the safety checks pass.
- Current verification passed: 50 focused backend analysis/query/inventory tests, including all 22 tests in `test_urban_asset_analysis.py` and the building batch identity test, plus all eight PostGIS street-batch integration tests. After the scheduler regressions described below, the full street-batch module reports 12 passed with no skips. Frontend ESLint and the TypeScript/Vite production build also pass.
- The integration suite applied migrations `001` through `004`, completed in 2.722 seconds, and cleaned all 20 test-owned tables back to zero rows.
- Redacted local prerequisite checks confirm complete backend database settings, a running PostgreSQL service, the backend and AI Python environments, frontend dependencies, enabled imagery adapter/retrieval gates, a configured dedicated imagery key, a readable and valid authorization record with all required processing permissions, valid Nova Lite region/model/token settings, and a locally available configured AWS profile. Credential validity against Google or AWS was not tested, and no secret values were printed. The authorization record has no expiry value, which the current validation contract permits.
- No external imagery request, scheduler job, worker execution, Nova Lite call, or live inference was made during this verification. A pilot remains explicitly user-authorized only and must begin with `--intelligence-type building --max-jobs 1 --execute`, followed by database/API/evidence/map verification before any expansion.

### Study-area Building Intelligence preview update (2026-10-18)

- Added authenticated `/intelligence/buildings/area-batches` preview, schedule, progress, and pause/resume endpoints and exposed the workflow in Building & Property.
- Preview is read-only and reports eligible saved panoramas, four 640×640 cardinal views per panorama, new retrieval count, reused views, authorization quota, blocked ledger entries, geographic exclusions, unresolved street associations, and the coverage limitation.
- Scheduling requires a fresh matching preview, sufficient approved image budget, valid imagery authorization, an explicit billable-work confirmation, and configured Nova Lite. Building runs use a separate view identity and register Nova Lite as the sole primary model; urban area runs retain their YOLO-primary/Nova-comparison behavior.
- Building area runs now use bounded parallel workers (default concurrency 2, configurable with `SV360_BUILDING_AREA_WORKER_CONCURRENCY` from 1 to 4). Urban area runs remain sequential. Workers use independent adapters and the existing transactional `FOR UPDATE SKIP LOCKED` job claims; critical authorization/inference/unexpected failures pause further claims while already claimed work may finish.
- Actual duration cannot be responsibly fixed before previewing the eligible view count and measuring representative retrieval/inference latency; the old 1,334 cached-panorama count is only a theoretical maximum of 5,336 headings, not the scheduled workload.
- Validation: isolated `test_area_batch_analysis` covers building/urban run separation, auth/CSRF and two-worker overlap; frontend lint/build and Python syntax checks pass. No live imagery retrieval or inference was started.

### Full-area Building Intelligence run update (2026-10-19)

- The imagery authorization was updated to `maximum_images=29999`. A fresh authenticated preview found 1,291 eligible saved panoramas, 5,164 cardinal viewpoints, 1,380 existing reusable jobs, 3,784 new image requests, zero blocked retrievals, and sufficient authorized quota. The preview itself did not retrieve imagery.
- At the user's explicit approval of the full-area run and 3,784 new retrievals, run `534` was scheduled at concurrency 2. After a later one-view smoke test and explicit approval to resume all remaining views, the authorization quota was raised to 15,510 (below its 29,999 ceiling). Following another stop-on-error pause, the user explicitly approved continuing past per-view inference failures; failed views remain failed and are never retried.
- Run `534` is terminal with status `partial`: of 5,164 viewpoints, 2,107 completed, 1,423 failed, 1,634 skipped, and zero remain pending or running. Failure reasons were 1,423 `inference_failure`; skip reasons were 1,632 `imagery_unavailable` and 2 `imagery_authorization_rejected`. The 1,380 reusable jobs in the run's area scope were owned by street runs `529`–`533`; after verifying their Building Intelligence type, shared authorization, and absence of prior retrieval ledger entries on pending jobs, only the 1,353 still-pending jobs from those runs were resumed. Those attempts yielded no additional completed analyses; previously completed, failed, skipped, and uncertain jobs were not retried. Runs `529`–`533` are now terminal.
- The Building & Property view now loads saved observations from the current study-area run's `area_job_ids`, merges them with selected-street sightings, and displays camera-location map dots plus paginated selectable sighting cards. Area results use an authenticated, run-access-checked read endpoint; map points represent Street View camera sightings, not verified parcel/property locations.
- AWS CloudTrail had six earlier `Converse` failures for `apac.amazon.nova-lite-v1:0` with “Model produced invalid sequence as part of ToolUse.” AWS's Nova troubleshooting guidance recommends `temperature=0`, `topK=1`, and a sufficiently large output budget (example 3,000 tokens) for this exact failure. Building inference already used temperature 0 but had a 1,200-token cap and no topK override; the code now uses `maxTokens=3000` and `additionalModelRequestFields.inferenceConfig.topK=1`. Although three jobs completed with these settings, job 13662 failed with `ModelErrorException` again, so the configuration change has not resolved all provider failures. Invocation-logging configuration access remains denied; CloudTrail metadata does not expose the request body.
- Quota is persisted at maximum 15,511, below the authorization ceiling of 29,999. During processing, the shared quota cap was increased only as needed to cover authorized pending work; at completion it had 10,609 consumed requests and 4,901 reserved requests (the remaining reservation accounting is shared with other authorized work). The smoke-test job 13653 and unavailable views were conservatively recorded as uncertain/unavailable and skipped before inference; uncertain retrievals are never replayed.
- An expired worker lease with a previously consumed imagery retrieval was recovered by a guarded duplicate check: the adapter correctly refused another HTTP request, and the worker now records `imagery_retrieval_already_recorded` as a terminal skipped job instead of pausing the run. Focused regression tests verify that duplicate imagery is never fetched or inferred twice.
- The failure diagnostic persists only validated AWS error codes (never provider response text or payload). Focused inference tests (12), area-batch tests (15), and urban-asset worker tests (25) pass together (40 tests). No worker remains active for run 534; do not restart it or retry failed, skipped, or uncertain jobs without fresh authorization.

### Failed-image retry update (2026-11-21)

- Building workers now validate Nova Lite credentials before fetching imagery and pause area batches on configuration failures.
- An explicitly selected second retry can target failed retry jobs with consumed imagery; jobs with unresolved reservations for the same view are excluded. Planning remains limited to 50 distinct panoramas and requires a fresh preview and authorization.
- With user approval, run `723` retried 50 previously failed attempts. It finished `partial`: 25 completed and saved 94 camera sightings, 7 failed with Bedrock `ModelErrorException`, and 18 were skipped as `imagery_unavailable`. The ledger records 32 consumed and 18 uncertain retrievals; do not automatically replay uncertain requests. Refreshing AWS SSO fixed the credential configuration, but the provider error remains unresolved.
- A later user-approved retry of the 439 remaining failed run-534 images attempted 399: 232 completed, 70 failed inference, and 97 were skipped as `imagery_unavailable`. The other 40 had uncertain prior imagery requests and were not retried. Runs `724`–`728` also inadvertently included 10 failed views outside run 534 because the older selector used the latest area run; 4 completed and 6 were skipped. Runs `729`–`733` used a bounded run-534 snapshot and excluded jobs already retried in this round. Across all ten runs, 775 camera sightings were saved; these are not verified unique buildings. The 70 inference failures comprised 69 Bedrock `ModelErrorException` errors and one missing structured result.
- For the first 100 skipped views, the user approved analysis of up to 20 refreshed, previously unrecorded panorama IDs, accepting that changed IDs may depict the same imagery or objects. Combined urban run `734` and building run `735` attempted one view for each of the 20; 17 completed and 3 failed with Bedrock `ModelErrorException`, with 20 consumed image requests. The completed views saved 39 building sightings, 37 urban asset observations, and 58 urban-visual findings. One completed view had no road-forward designation. This combined Nova workflow did not run YOLO. A panorama-wide ledger/history check was applied during planning and atomically before image reservation; it cannot establish unique pixels, buildings, or real-world assets across panoramas.
- The Accessibility map shows visible features as green sections and suggestions as red sections; green is not a claim of accessibility or regulatory compliance. Its finding count is image-scoped, may include the same feature across images, and can be refreshed without retrieving imagery. Combined visual configuration `v5` explicitly directs the model to inspect visible pedestrian space, footpaths, crossings, ramps and obstructions, without inferring hidden features or inventing findings to meet a count. Previously saved `v4` results remain visible and existing `v4` jobs retain their original prompt.
- After the first 100 skipped views were reviewed, the remaining 1,593 included 1,591 unavailable views and two authorization rejections. Metadata discovery over 461 locations produced 387 eligible unrecorded panoramas for combined urban run `736` and building run `737`, within the user's 500-image batch limit. Both runs finished `partial`: 288 views completed and 99 failed with Bedrock `ModelErrorException`; all 387 image requests were consumed. The batch saved 694 building sightings, 1,307 urban asset observations, and 1,136 urban-visual findings, including 96 accessibility findings. The Accessibility results service returned 103 findings across all runs. These are image-scoped observations, not guaranteed unique real-world features; the original skipped jobs remain unchanged.
- Building, urban asset and urban-visual displays and PDF inventory summaries hide likely duplicate sightings using camera proximity, view direction and bounding-box overlap. This is a display-only heuristic, not identity verification: different objects may be hidden and duplicates can remain. Missing evidence and human-reviewed asset sightings are retained. The urban dashboard's backend aggregate counts and query messages remain raw and may include duplicates; original observations are not deleted.

### Nova Lite urban-asset false-detection guard update (2026-11-23)

- A read-only audit found that 18,324 of 19,067 saved Nova Lite urban-asset detections had no non-empty `visual_evidence` value. Self-reported confidence therefore cannot be treated as sufficient confirmation that an asset is visible.
- New Nova urban-asset configurations require a specific class-defining evidence description, reject generic or unsupported evidence, and apply conservative per-class confidence floors. The prompt explicitly distinguishes common confusions such as utility poles versus tree/sign posts, street lights versus bare poles, traffic signs versus advertisements, and trees versus shrubs or out-of-frame branches.
- Configuration versions were advanced for standalone, combined, and combined-visual urban analysis. The worker still recognizes prior combined versions so completed historic runs remain readable and retry validation does not reinterpret their job type.
- No saved observation was deleted, reclassified, or automatically rejected, and no imagery retrieval or Nova inference was run. Existing results remain review-required historic observations; the new guards apply only when a newly versioned job is deliberately scheduled and executed.
- In Building & Property, selecting **AC Condensing Unit** now renders one result per saved active condenser detection, reports the unit's confidence, and opens that unit's saved bounding box in Street View. It no longer presents the parent facade as the detected result while this filter is active; map marker titles also report detected condenser units rather than building sightings.
- Residential and commercial footprint polygons now carry the strongest matching saved Building Properties observation ID. Pressing a classified polygon opens that observation's saved interactive Street View evidence and focuses its building detection; polygons without matching saved evidence show `Not available` and do not synthesize evidence from footprint geometry.
- Selecting **Dustbin** in Urban Intelligence opens the combined two-model view across the study area: four saved YOLO dustbin observations plus the historic Nova Lite evidence set from run `486`. Nova's 13 saved detection rows are consolidated into 10 unique Street View image observations by panorama and camera view, so the table and map show YOLO `4`, Nova Lite `10`, and `14` combined observations without deleting underlying evidence.
- The interactive Street View panel validates an exact saved panorama ID with Google's Street View service before opening it, caches successful validation, treats matching panorama/position/link events as ready, and immediately recognizes an already-open matching panorama. This prevents the asynchronous observation-detail refresh from resetting a successfully opened evidence view to a permanent loading state; temporary non-terminal status events are ignored and an unresolved load fails visibly after 12 seconds.
- If an exact saved panorama ID is unavailable or its lookup does not answer within six seconds, the viewer requests the nearest currently available outdoor panorama within 50 metres of the saved camera coordinates and reuses the saved heading and pitch. Replacement imagery is labeled as current context, and the historic detection box is not overlaid because its pixel coordinates are not valid for a different panorama.

### AC condenser cleanup and bounded re-analysis (2026-11-23)

- At the user's explicit request, all prior AC condenser results were removed from active data without deleting their parent building observations: 10,165 active boxes across 2,473 building sightings, 55 quarantined `unverified_air_conditioners` boxes, and one already archived standalone `ac_condenser` row. A recovery snapshot of the 2,492 affected building attribute rows and the standalone row is stored in `ac_condenser_cleanup_archive`; post-transaction verification found zero remaining active, unverified, or standalone AC results.
- Nova AC output now requires a resolvable box at least 30/1000 of the image in both dimensions, confidence of at least 0.90, and explicit visible evidence of an outdoor condenser cabinet plus a fan grille, coil, vented cabinet, or refrigerant line. Indoor units, windows, vents, exhaust fans, coolers, meters, junction boxes, signs, generic wall boxes, tiny candidates, and unsupported evidence are rejected.
- AWS SSO identity, region `ap-south-1`, and the active `apac.amazon.nova-lite-v1:0` inference profile were verified before execution. A guarded authenticated preview authorized exactly 1,000 fresh image requests from 1,229 eligible viewpoints with 6,545 quota remaining, creating paired urban run `738` and building run `739`.
- The first 14 requests were used as a bounded validation sample: 11 completed, three failed without retry (one invalid combined payload and two provider `ModelErrorException` failures), and one AC condenser passed the new strict checks. The remaining pending views were then continued within the original 1,000-request ceiling with per-view failures allowed but never retried. Treat counts as in-progress until runs `738` and `739` become terminal.

### 8th Street one-image pilot update (2026-10-18)

- The latest exact cached resolution for `8th Street` selects `street-49eff8d0da268c98d352`, an in-boundary street entity containing road segments 8 and 51. Two older single-segment entities with the same display name remain in the database, so future work should preserve the current cache-based disambiguation and avoid selecting by display name alone.
- Live scheduling exposed a stale quota-cap defect: the authorization record allowed 19,999 images while the persisted quota cap remained 10,343 with 7,074 consumed and 3,269 conservatively uncertain. The scheduler now locks the quota row and increases the persisted cap only to the minimum capacity required by a new batch, never beyond the documented authorization maximum and without changing consumed or uncertain accounting.
- The first 640-by-640 pilot run (`run_id=525`) scheduled 55 viewpoints, but its first job was safely skipped before any provider request because all 55 panorama/view identities already had retrieval-ledger records. The scheduler now excludes previously recorded panorama/view identities unless it is reusing the exact existing analysis job. This prevents new-model batches from creating jobs that the no-duplicate-retrieval policy can never execute. All 54 obsolete pending jobs were subsequently reconciled to `skipped` using the schema-valid non-completed timestamp state, leaving all 55 jobs skipped; the run is cancelled and marked paused. Of the 54 reconciled views, 53 had a consumed ledger record and one had a conservatively charged uncertain record (`PROVIDER_OR_IMAGE_UNAVAILABLE`).
- Regression coverage for quota-cap synchronization, prior-retrieval exclusion, and preventing global workers from claiming paused street-batch jobs was added to the isolated PostGIS suite. The full street-batch module now reports 12 passed with no skips.
- A distinct 512-by-512 one-heading configuration created `run_id=526` with 55 eligible viewpoints. The explicitly authorized worker command processed exactly one job (`job_id=11911`) and then exited. That job completed after one authorized image retrieval and one Nova Lite building analysis, persisting three residential camera sightings with visible-floor counts 3, 2, and 2. Each sighting has a saved building-detail row, panorama evidence, confidence, and camera-point geometry. The run intentionally retains 54 pending jobs; no additional image was processed.
- The live HTTP endpoint originally returned status 200 with `total=3`, three observations, `data_source=SAVED_AI_OBSERVATIONS`, `is_mock=false`, and `inference_triggered=false`. Every returned observation includes panorama evidence and point geometry. These remain camera sightings and are not unique-building, address, parcel, ownership, legal-use, or property-match claims.
- Frontend source and production-build verification confirm that selecting the resolved street fetches saved building observations and creates purple map markers at `observation_location`, with cards and panorama selection behavior. Direct visual inspection of the running page remains incomplete: Edge was available, but Windows automation stopped because it could not determine the active browser URL with sufficient confidence. Map rendering and interactive filter behavior therefore remain the only unverified pilot acceptance items.
- Run 526 remains paused and is now superseded by the cardinal-heading policy. Its one completed legacy job is retained for audit, its 54 pending jobs are `skipped`, and its three 251.39342-degree observations are marked `human_rejected` with `metadata.retired=true`; active-result queries do not return them.
- A later v3 run (`run_id=528`) was scheduled at 640 by 640 with four road-relative headings per panorama, producing 110 jobs. Job 12131 completed after one imagery retrieval and Nova Lite inference and persisted one apparent commercial camera sighting (one visible floor, shopfront activity, visible signage text `SMK TOOLS`). Job 12132 consumed its imagery retrieval, failed during inference with the generic reason `inference_failure`, and was subsequently requeued from the dashboard without being rerun. Run 528 remains paused and is now superseded: its 109 pending jobs are `skipped`, while the completed job remains as audit history and its 341.39342-degree observation is marked `human_rejected` and retired from active results.
- The four legacy non-cardinal observations and their evidence were not deleted. Active building-observation queries exclude records whose metadata contains `retired=true`, while retaining the historical rows for traceability. A focused query regression verifies that the retirement predicate is applied to both the count and result SQL.
- Worker claiming previously honored `processing_metadata.paused=true` only for study-area runs. The guard now applies to every analysis run, including street batches, so a global worker cannot claim pending jobs from paused runs 526 or 528. A focused PostGIS regression test covers the street-batch case.
- The frontend now assigns every saved building camera sighting a stable display identifier (`B-<observation_id>`) and an apparent-use code/color (for example, RE residential and CO commercial). Sightings sharing one camera coordinate are represented by a numbered purple group marker; repeated clicks cycle through their result cards instead of hiding coincident markers. Selecting a building result tile opens its exact saved panorama and derives a facade-centered heading and pitch from that sighting's saved image bounding box, rather than reusing the common source-image heading for every detection. The interactive panorama shows colored, labeled pins for every saved building sighting in that panorama, anchored to each projected facade region and following panorama heading and zoom; the selected pin receives an amber highlight and the evidence box remains as a faint outline. The same box-center targeting is used for saved urban-asset observations. These identifiers distinguish evidence records only; they are not property, address, parcel, or confirmed unique-building identifiers.
- Building street batches now use the explicit `gsv-building-cardinal-v1` view configuration with four unique absolute headings per panorama: 0, 90, 180, and 270 degrees. A requested 360-degree heading is normalized to 0 and is therefore not scheduled as a duplicate. Urban/static preparation retains its existing road-relative default. Focused coverage verifies the cardinal sequence and uniqueness.
- Explicitly authorized run 529 scheduled 220 cardinal viewpoints across 55 panoramas and executed exactly 10 imagery requests before being paused. The processed headings were 0, 90, 180, and 270 degrees in panorama order. All 10 retrieval ledger records are `consumed`; four Nova analyses completed, six ended with the generic recorded reason `inference_failure`, and 210 jobs remain pending behind `processing_metadata.paused=true`. No failures were retried.
- Run 529 persisted eight active camera sightings: five apparent residential, one apparent commercial, and two unknown. After retiring the four non-cardinal legacy sightings, the saved-observation API returns only these eight run-529 results, with successful headings `0`, `90`, and `270` degrees, panorama evidence, `data_source=SAVED_AI_OBSERVATIONS`, `is_mock=false`, and `inference_triggered=false`. A 180-degree result is absent only because both attempted 180-degree inferences failed; 180 remains an allowed cardinal heading. The 60 percent inference-failure rate in this small test requires diagnosis before processing more imagery; current failure records do not retain a sanitized model/validation detail beyond `inference_failure`.
- Post-retirement verification passed 49 focused unit tests and all 12 isolated PostGIS street-batch tests. No new image retrieval or Nova Lite inference was performed during retirement or verification.
- Map marker visibility is now isolated by the active intelligence module. Saved teal urban-asset markers are passed to the map only while Urban Intelligence is active and an asset category has been explicitly selected or an urban saved-observation query has returned results. Mock/query result markers are also filtered by domain, and saved building markers are passed only while Building & Property is active. This prevents stale teal urban markers from remaining visible in the building view. Two focused visibility regressions, the existing nine Street View projection tests, focused ESLint (with the two documented pre-existing PlatformWorkspace hook rules disabled), the production TypeScript/Vite build, and `git diff --check` pass.
- The explicit local street worker now supports bounded parallel execution through `--concurrency` (hard-capped at 16), with an opt-in `--continue-on-failure` mode. Each task uses the existing atomic database lease claim, results are persisted and emitted as each task finishes, and the total attempted work remains bounded by `--max-jobs`. `--include-paused-run` permits only the explicitly named run to be claimed while its global pause remains set; ordinary/global workers still cannot claim paused-run jobs.
- Failed jobs now retain only a sanitized diagnostic category and exception type in `result_metadata.failure_diagnostic`; provider messages, response payloads, image contents, URLs, and credentials are not persisted. Focused unit coverage verifies the concurrency cap, continuation behavior, and diagnostic redaction, while the isolated PostGIS suite verifies that global pause protection remains effective and the explicitly scoped worker can claim only the named paused run.
- A user-authorized four-image parallel pilot ran against paused cardinal run 529 with concurrency two. Jobs 12251–12254 started in two overlapping pairs and completed in 11.4 seconds including process startup; the database execution window was 9.21 seconds versus 17.79 seconds summed sequential job time, approximately a 48 percent elapsed-time reduction for this small sample. All four imagery ledger entries were consumed successfully. Job 12251 completed and saved four `unknown` camera sightings with panorama evidence; jobs 12252–12254 failed with the new precise category `invalid_fields`, showing that Nova returned building items that violated the strict expected field set rather than an imagery or Bedrock-access failure. Run 529 remained globally paused and now has 5 completed, 9 failed, and 206 pending jobs. No failed job was retried. The saved-observation API returns 12 active run-529 sightings with no inference triggered by retrieval.
- The building response parser no longer requires an exact set of model-returned keys. It requires an evidence bounding box and overall confidence, applies conservative defaults (`unknown`, zero confidence/floors, empty text/lists) to omitted descriptive attributes, and drops unrecognized provider fields before persistence. The tool schema requires only the evidence-critical fields. Focused inference and worker/persistence tests pass (12 Nova Lite service tests and 23 urban-analysis tests); no paid inference was used to validate this parser change. Failed pilot jobs are not automatically retried; retrieval-ledger rules still apply.
- After the parser fix, an explicitly authorized four-image validation batch completed successfully at 640×640 with all four headings, concurrency 2. Jobs 12256–12259 each have a consumed imagery retrieval and persisted respectively 2, 1, 4, and 3 camera sightings; all nine observations have evidence. Inference times were approximately 4.22, 3.43, 2.46, and 2.13 seconds. Run 529 now has 10 completed, 9 failed, and 201 pending jobs. This validates structured parsing on four more images; it does not establish perfect future success or deduplicate inference across headings.
- An explicitly authorized eight-image batch then completed at 640×640 with all four headings, concurrency 4, and stop-on-failure behavior. Jobs 12260–12267 all completed; each retrieval is `consumed`, and all 26 saved sightings have evidence. Per-image Nova inference times ranged from approximately 1.43 to 6.59 seconds. Run 529 now has 18 completed, 9 failed, and 193 pending jobs. No other images were processed in this batch; successful results do not prove all subsequent model responses will be valid.
- Building results now perform conservative display-only facade grouping. Raw observations and evidence remain unchanged, but boxes from the same panorama are represented once when they substantially overlap, form vertically stacked parts of one facade, or meet across the exact seam between adjacent cardinal views with compatible vertical extent. Sightings from different panoramas are never automatically merged because there is no building-coordinate, parcel, address, or property identity evidence. Representative selection prefers a visibly classified, higher-confidence, larger facade box. Against the current 8th Street API response, 12 raw camera observations become eight displayed facade-sighting groups. Three focused grouping regressions, all 22 frontend tests, focused ESLint, the production build, and `git diff --check` pass.

## 17. Required data-model changes

Design migrations before implementation. Recommended concepts:

### Resolved street/place entity

- project-owned stable `street_entity_id`;
- normalized and display names;
- entity type such as street, road, or place;
- provider/source and provider place ID where permitted;
- resolved point/bounds/geometry where returned and permitted;
- official-boundary validation state;
- ambiguity/review state;
- resolution confidence;
- request/cache timestamps and expiry;
- provenance metadata.

### Street-to-road membership

- `street_entity_id`;
- one or more existing `road_id` values;
- match method;
- spatial/name score;
- membership confidence;
- manual-review state;
- optional matched sub-geometry.

Use a join table rather than copying or replacing OSM road geometry. Add appropriate B-tree and GiST indexes.

### AI observations

At minimum:

```text
observation_id
street_entity_id
road_id where applicable
parcel_id where applicable
checkpoint/sample reference
panorama_id where permitted
geometry or latitude/longitude
observation_type / asset_type
detected object or building reference
structured attributes
confidence
imagery_date
analysis_timestamp
evidence_reference
model_name and model_version
review_status
provenance
created_at / updated_at
```

Legacy `corridor_id` may be retained temporarily for migration/audit but must not be required for new observations.

## 18. Required backend/API changes

Implement incrementally:

1. A read-only location-resolution preview that estimates external requests and returns candidates without mutating road data.
2. A real street/place resolution service using OSM names first where sufficient, then Geocoding/Places when needed.
3. Strong bias/restriction and final PostGIS validation against the official boundary.
4. Explicit ambiguity handling; do not silently choose between duplicate names.
5. Spatial/name matching from candidates to one or more existing OSM road IDs.
6. Persisted resolution cache and street-road membership with provenance/confidence.
7. Endpoints to resolve, retrieve, review, and return resolved street geometry.
8. Adapt Street View preparation to a supplied set of member road IDs/geometry rather than `logical_street_number`.
9. Reuse checkpoint preview, metadata cache, association, and clicked-location validation.
10. Add query-routing contracts for intent, asset/building target, location text, refresh policy, and resolved street entity.
11. Later add observation lookup, stale-analysis detection, controlled analysis jobs, and stored-result queries.

Potential API shape must be finalized during implementation; do not expose a cost-incurring resolver as an uncontrolled GET request.

## 19. Required frontend changes

After backend contracts exist:

1. Add real street/place search and ambiguity selection.
2. Replace corridor-only context with a resolved street/place context.
3. Highlight actual matched OSM road geometry inside the official boundary.
4. Generalize `streetId` map-focus callbacks to the new `street_entity_id` while keeping compatibility during migration.
5. Update selected-context labels from “Logical Street/Project ID” to genuine street/place and source/confidence/review information.
6. Route extracted query locations through Steps 7-9.
7. Keep coverage, boundary, Street View viewer, map controls, layout, and current empty-state honesty unchanged.
8. Remove legacy corridor overlays and CSS only after the replacement is verified.

## 20. AWS Bedrock configuration and current Nova Lite use

FarmwiseAI supplied Amazon Bedrock credits:

- Region: Asia Pacific (Mumbai), `ap-south-1`
- Role: `FAI-TCE-Builder-StreetView`
- Nova Lite inference profile: `apac.amazon.nova-lite-v1:0`
- Available options include Amazon Nova Lite, Nova Micro, Mistral 3B, and Mistral 8B.

Nova Lite is integrated for constrained visual-building analysis and urban-asset inference/query paths. The building worker uses the configured inference profile and stores model/evidence provenance. Verify current environment credentials, AWS SDK configuration, IAM permissions, model access, and region before live execution; never assume local credentials are configured based only on repository code.

The building analysis contract does not make authoritative property matches. Use cost-aware routing and execute live processing only on the user's explicit request.

## 21. Security

- Never commit keys, AWS credentials, database passwords, tokens, or secrets.
- Backend database variables: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`.
- Backend Street View key: the configured backend imagery key.
- Backend Geocoding key: the configured backend geocoding key.
- Optional OSM endpoint: `OVERPASS_API_URL`.
- Frontend Maps key: the configured frontend maps key, with API/referrer restrictions.
- Frontend backend origin: `VITE_API_BASE_URL` or `http://127.0.0.1:8000`.
- If Places autocomplete is browser-side, use an appropriately restricted browser key; final scope validation and road matching remain backend responsibilities.
- Do not reveal `.env` values.
- Preserve attribution, controls, branding, and terms.
- Do not scrape Street View imagery or rendered coverage.
- Preserve OSM attribution/ODbL and FarmwiseAI provenance.
- Estimate and obtain approval before bulk or Bedrock requests.
- Network/API errors are unresolved/error states, never evidence of non-availability.
- Do not stage, commit, or push unless explicitly requested.

## 22. Development roadmap

Statuses are repository-grounded as of 2026-09-22.

### Step 1 - Development environment and project foundation

**Status: COMPLETED**

React/Vite frontend, FastAPI backend, PostgreSQL/PostGIS connectivity, development launcher, Git repository, and base structure exist.

### Step 2 - Official FarmwiseAI study-area boundary

**Status: COMPLETED**

The official valid boundary is imported, served, mapped, and identified by an orange outline.

### Step 3 - OSM road import and PostGIS integration

**Status: COMPLETED**

OSM import, boundary clipping, persistence, attribution, GeoJSON APIs, and road geometry foundation exist.

### Step 4 - Maps and interactive Street View

**Status: COMPLETED**

basemap, boundary, controls, embedded `StreetViewPanorama`, exact-click validation, current-location marker, and unavailable/error states exist.

### Step 5 - Official Street View coverage layer

**Status: COMPLETED**

The official visual coverage layer is integrated and remains separate from analytical road geometry.

### Step 6 - Map controls and legend semantics

**Status: COMPLETED**

Study-area/coverage controls and orange/cyan/red legend semantics are implemented.

### Step 7 - Real Street and Place Resolution

**Status: COMPLETED**

Genuine OSM-first location resolution, controlled Geocoding fallback, boundary validation, ambiguity handling, multi-segment PostGIS road matching, persisted resolution metadata/cache, stable street identity, and actual street geometry are implemented. Logical corridors are not a dependency.

### Step 8 - Street-Level Street View Analysis Preparation

**Status: COMPLETED**

Street View preparation now accepts a resolved street identity and its member road IDs, reuses only relevant cached checkpoint evidence, deduplicates panoramas, validates road membership, and reports any additional request requirement without issuing requests automatically.

### Step 9 - Street/Place Query Routing

**Status: COMPLETED**

Deterministic intent, asset/building target, location, and filter parsing routes through Steps 7 and 8, returns actual street geometry, and supplies clearly labeled mock observations through a replaceable provider contract. No AI inference is used.

### Step 10 - Evidence and Human-Review UI Foundation

**Status: COMPLETED**

The pre-AI evidence panel displays resolved street context, Street View evidence, mock detected records, confidence, match/review status, and approve/reject/needs-review/reopen transitions. Production persistence remains Step 19.

### Step 11 - Task 5 Analytics/Dashboard UI Foundation

**Status: COMPLETED**

Computed mock KPIs, asset/building counts, matching filters, Task 5 filtering, real street bars, and chart-to-map resolved-geometry highlighting are implemented. Real observation replacement remains Step 20.

### Step 12 - Natural-Language Query Interface

**Status: COMPLETED**

The natural-language UI performs deterministic intent/entity/location/filter extraction and runs the complete pre-AI flow through resolution, Street View preparation, mock observations, map, dashboard, evidence, and review. Asset, commercial, visible-floor, and matched/unmatched conditions are supported.

### Step 13 - AI Observation Database Schema

**Status: COMPLETED**

Migration `002_unified_ai_observation_schema.sql` creates one extensible architecture for Urban, Building & Property, and Satellite Intelligence. It includes analysis runs, normalized model provenance and run-model links, a master AI observation record, domain-specific detail tables, reusable OCR and evidence records, canonical-object/deduplication preparation, numeric confidence constraints, review state, timestamps, existing resolved-street/road/checkpoint relationships, and generic SRID 4326 PostGIS geometry with GiST indexes. The backend provides typed Pydantic contracts and transactional persistence services, including batch insertion. The later urban-asset API and worker are described in Step 16.


### Step 14 - AWS Bedrock Integration

**Status: PENDING (not an AI authorization gate)**

Implement secure role/session handling, model client, controlled inference, error handling, and model-run metadata.

### Step 15 - Building Detection, Usage, and Visible-Floor Analysis

**Status: PENDING**

Implement structured building detection, usage, visible floors, characteristics, commercial activity, confidence, and evidence.

### Step 16 - Urban Asset Detection

**Status: IN PROGRESS**

The repository contains a saved-panorama area-analysis workflow, authorized Google Street View Static API retrieval, an in-memory image path, YOLO-based urban-asset inference, PostGIS observation/evidence persistence, and inventory/review surfaces. Continue implementation for the remaining target classes, validation, deduplication, and operational completeness.

### Step 17 - OCR and Signage Intelligence

**Status: PENDING**

Implement structured text extraction, location/evidence association, confidence, and review.

### Step 18 - Official Property/Cadastral Integration and Matching

**Status: PENDING**

Replace mock data with records and implement matched/unmatched/low-confidence/review-required workflows for the core Task 5 filter.

### Step 19 - Complete Evidence and Human-Review Workflow

**Status: PENDING**

Implement production evidence storage, reviewer actions, audit state, model context, and permitted field-verification evidence.

### Step 20 - Connect Real Data to Dashboards and Queries

**Status: PENDING**

Return stored results for analyzed streets; trigger controlled analysis only when absent, stale, or explicitly refreshed; connect map/chart/query/evidence behavior.

### Step 21 - Logging, AWS/API Cost, and Performance Monitoring

**Status: PENDING**

Track Street View, Geocoding/Places, Bedrock/model use, latency, confidence, timestamps, failures, cache hits, refresh decisions, and cost.

### Step 22 - Final Testing, Deployment, Presentation, and Demonstration

**Status: PENDING**

Complete full Task 5 validation, security checks, deployment, evidence demonstration, performance/cost reporting, and final presentation.

### Status count

- Completed: 13 steps (1-13).
- In progress: Step 16.
- Pending: Steps 14, 15, and 17-22 (8 steps).
- Substantially completed: 0 under the revised roadmap.
- Blocked: 0, although external-request approval and official property data are later dependencies.

### Current implementation record for Steps 7-12

- **Step 7:** migration-managed resolved streets, road membership, semantic cache, OSM-first matching, controlled Geocoding fallback, official-boundary validation, ambiguity handling, multi-segment geometry, REST APIs, and map fit/highlight are implemented.
- **Step 8:** resolved-street Street View preparation reuses scoped cached evidence, validates member roads, deduplicates panorama IDs, returns analysis locations, and reports additional request requirements without automatically issuing metadata requests.
- **Step 9:** deterministic intent/entity/location/filter parsing routes through Steps 7-8 and a clearly labeled, replaceable mock Observation Provider. That flow remains deterministic; this is not a restriction on AI use elsewhere.
- **Step 10:** evidence cards and approve/reject/needs-review/reopen transitions are implemented. Review overrides remain intentionally in-memory until the production audit workflow in Step 19.
- **Step 11:** provider-computed KPIs, Task 5 filtering, real street bars, result filters, evidence selection, and chart-to-map geometry focus are implemented.
- **Step 12:** the full natural-language query flow updates resolved geometry, Street View preparation, mock results, map markers, dashboard, evidence, and review state.
- **Step 13:** unified migration-managed storage and typed transactional services support analysis runs, model provenance, master/domain observations, OCR, evidence, canonical objects, confidence, review state, PostGIS geometry, street/road/checkpoint associations, and batch insertion.
- **Step 16 (in progress):** the current worktree includes an authorized full-area urban-asset workflow: saved verified panorama candidates are previewed, approved Google Static API views are fetched into memory, YOLO inference runs, detections and evidence are persisted to PostGIS, and inventory/review UI is available. Production execution still depends on deployment configuration and valid authorization.
- **Verification:** 36 backend unit/integration tests pass, including 9 Step 13 database tests for schema creation, three-domain persistence, OCR/evidence, provenance, constraints, PostGIS, foreign keys, rollback, and batching. Frontend ESLint, TypeScript, and production build pass. Existing Maps, Street View, road/street, query, mock dashboard, and evidence behavior remains unchanged.

### Superseded pre-implementation audit for Steps 7-12

The following audit is retained as historical rationale. Its `Missing` and `Exact completion work` bullets describe the state before the implementation above and are no longer current.

#### Step 7 - Real Street and Place Resolution: COMPLETED

- **Already implemented:** the official boundary, 200 clipped OSM road records, five genuine OSM names, PostGIS spatial operations, and a backend reverse-geocoding helper tied to legacy corridor representative points.
- **Reusable:** database connection, road GeoJSON services, boundary geometry, OSM name/type/source fields, representative-point SQL patterns, backend Geocoding request/route-component parsing, and map geometry rendering.
- **Missing:** arbitrary user-entered location resolution; normalized OSM name search; Places support if required; boundary validation of candidates; ambiguity/duplicate handling; scored mapping to one or more road IDs; resolved-street persistence; review state; and real-street map highlighting.
- **Obsolete corridor dependency:** `corridor_identity_service.py`, `corridor_identities`, `LS-xx` naming, and corridor identity endpoints solve corridor naming rather than arbitrary real street/place resolution. Retain them temporarily for compatibility.
- **Exact completion work:** implement the Step 7A preview contract and tests; design migration-managed street entity, resolution cache, and street-road membership tables; add controlled external resolution only after request review; persist provenance/confidence; return matched geometry; then connect map selection/highlight.
- **Tests before completion:** exact OSM name; case/spacing normalization; missing name; duplicate/ambiguous candidates; outside-boundary result; partially intersecting road; one-to-many road membership; unsupported POI/locality substitution; cached resolution; error/network failure; and frontend map highlight. Use multiple genuine names and never assume “East Street” exists.

#### Step 8 - Street-Level Street View Analysis Preparation: COMPLETED

- **Already implemented:** per-road interval/endpoint/bend/junction checkpoints, preview endpoints, metadata checks, persistent checkpoint cache, clicked-location cache, panorama-to-road association, nearby-road rejection, conclusive unavailable rules, exact boundary clipping, and available-geometry generation.
- **Reusable:** nearly all per-road checkpoint, metadata, caching, persistence, and panorama validation logic.
- **Missing:** an input contract based on a resolved `street_entity_id` and member road IDs; complete relevant street geometry assembly; cache reuse scoped to that membership; street preparation status; stale/refresh rules; and tests across several genuine resolved streets.
- **Obsolete corridor dependency:** expanding intended geometry and turn connections through shared `logical_street_number`; selected-corridor coverage metrics; and treating the 55 unresolved legacy active-corridor checkpoints as a release gate.
- **Exact completion work:** isolate per-road logic from corridor grouping; accept resolved member roads; generate/deduplicate checkpoints across the matched street geometry; reuse valid cached evidence; estimate new requests before execution; persist preparation state; and return prepared geometry/checkpoint summaries.
- **Tests before completion:** single-segment and multi-segment streets; bends/junctions; parallel and crossing roads; duplicate checkpoints; cached versus new requests; network error preservation; `ZERO_RESULTS`; outside-boundary clipping; nearby-panorama rejection; and multiple genuine street names.

#### Step 9 - Street/Place Query Routing: COMPLETED (historical pre-AI implementation audit)

- **Already implemented:** a frontend query input, preferred-domain capture, road/corridor map-focus callbacks, and map pan/zoom support when coordinates or the current legacy street ID are available.
- **Reusable:** query form, map-focus target shape, domain selection, map pan/zoom behavior, empty-result UI, and future dashboard callbacks.
- **Missing:** intent/entity/filter parser; location extraction; calls to Steps 7 and 8; a typed routed-query contract; mock/sample observation source; query result state; resolved-street highlighting; and error/ambiguity prompts.
- **Obsolete corridor dependency:** map focus currently resolves `streetId` through legacy corridor centers, and dashboard street selection is designed around corridor IDs.
- **Exact completion work:** define deterministic pre-AI query grammar/contracts; extract intent, target, location, commercial/floor/match filters; resolve the location; prepare the street; route to clearly labeled mock results; and send resolved geometry/results to map and dashboard.
- **Historical tests before completion:** count streetlights by street; show commercial buildings; filter floors greater than two; filter unmatched commercial buildings; unknown asset; missing location; ambiguous location; outside-boundary location; and correct map highlight for the deterministic mock flow.

#### Step 10 - Evidence and Human-Review UI: COMPLETED

- **Already implemented:** evidence/review TypeScript types, property comparison fields, confidence/match/review display concepts, selected map context, Street View panel, and honest empty states.
- **Reusable:** `StreetViewPanel`, `PropertyMatchingPanel`, record type definitions, map focus callbacks, selected location/road state, and existing visual styling.
- **Missing:** a populated pre-AI evidence record; selected real street/place context; mock detected object/building detail; explicit approve/reject/review controls; reviewer notes/state transitions; and an end-to-end mock review flow.
- **Obsolete corridor dependency:** selected context displays “Logical Street” and an `LS-xx` Project ID.
- **Exact completion work:** define labeled mock evidence fixtures and UI contracts; display source/evidence/confidence/status; add review actions and local/mock state transitions; use resolved street context; and ensure later real API data can replace fixtures without redesign.
- **Tests before completion:** evidence display, missing evidence, confidence/status formatting, approve/reject/review transitions, keyboard navigation behavior, Street View unavailable state, resolved-street context, and no persistence or presentation of mock data as real.

#### Step 11 - Task 5 Analytics and Dashboard UI: COMPLETED

- **Already implemented:** KPI shells, chart cards, property filters, the Task 5 card for unmatched commercial buildings with more than two visible floors, module navigation, and map-focus callback interfaces.
- **Reusable:** dashboard/card layouts, property filter controls, chart/KPI components, map target callbacks, and responsive styling.
- **Missing:** labeled mock datasets and computed KPIs; real bar rendering; buildings grouped by resolved street; bar-to-map behavior; asset/building counts; matched/unmatched filters; selected-result evidence; and tested state synchronization.
- **Current functional gap:** `ChartGrid` visually selects a card but does not call its supplied `onStreetSelection` callback, so chart selection does not yet zoom/highlight a street.
- **Obsolete corridor dependency:** future street focus assumes a legacy corridor/street ID and corridor center rather than resolved road geometry.
- **Exact completion work:** introduce typed labeled mock dashboard fixtures; calculate metrics from fixtures; render interactive street bars; pass `street_entity_id`/geometry to map focus; implement filters and evidence selection; and keep the data adapter replaceable by Step 20 real results.
- **Tests before completion:** KPI calculations, grouping, filters, empty state, bar selection, map zoom/highlight, unmatched >2-floor filter, asset counts, responsive behavior, and mock labeling.

#### Step 12 - Natural-Language Query Interface: COMPLETED

- **Already implemented:** query text entry, domain selection, submit handling, and a notice explicitly stating that the future query engine is not connected.
- **Reusable:** form, UI state, `IntelligenceQueryRequest`, preferred-domain concept, module selection, and routed map/dashboard foundations from Steps 9-11.
- **Missing:** intent, asset/building, location, floor, commercial, and match-status extraction; ambiguity/error UX; calls to Steps 7-9; mock result display; and verified map/dashboard response.
- **Obsolete corridor dependency:** the only current future street-focus callback ultimately targets legacy corridor centers.
- **Exact completion work:** implement and document a deterministic pre-AI parser; normalize asset synonyms; parse supported filters; resolve location through Step 7; prepare/query through Steps 8-9; and display labeled mock results through Steps 10-11.
- **Tests before completion:** the four required example queries; synonym variants such as street lamp/streetlight; capitalization and whitespace; missing or ambiguous street; unsupported request; contradictory filters; outside-boundary location; and proof that no AI/Bedrock call occurs.

### Pre-AI completion verification and stop condition

Steps 7-12 may be marked complete only after their individual tests pass and this end-to-end flow succeeds:

```text
"How many street lamps are in East Street?"
  -> recognize count intent and street_lamp target
  -> extract East Street as the location text
  -> resolve and validate a genuine in-boundary street, or return an honest not-found/ambiguous result
  -> match OSM/PostGIS road geometry
  -> zoom/highlight the matched street
  -> identify relevant Street View coverage/checkpoints
  -> route the request
  -> return clearly labeled mock asset observations
  -> update map, dashboard, evidence, and review UI correctly
  -> make no AI/Bedrock inference request
```

This describes the historical pre-AI behavior of that mock query flow. It is not a current gate or restriction on AI development, integration, inference, or replacing mock results.

## 23. Current development priorities

There is no fixed roadmap step that must be completed before other AI work can start. Prioritize work according to the user's request and technical dependencies. The current worktree includes the urban-asset pipeline and the first Building Intelligence image-analysis phase.

Immediate Building Intelligence priorities:

1. Keep the isolated PostGIS scheduler suite passing as the building workflow evolves.
2. Complete direct browser inspection of the three saved 8th Street sightings, purple map markers, result cards, and panorama selection behavior.
3. Reconcile or retire run 525's 54 legacy pending jobs before any global worker is used; those jobs refer to previously retrieved imagery and must not be resumed blindly.
4. Keep run 526 limited to its completed one-image pilot unless the user separately authorizes more processing and accepts possible cost.
5. Fix any remaining end-to-end defects before increasing the batch size.
6. Defer authoritative property matching until official property/cadastral data is available and mapped to project geography.

OCR, official property matching, full reviewer audit history, real-data dashboards/query execution, and cost monitoring remain future work. Preserve separation between urban and building jobs and accurately distinguish scheduled, executed, completed, and saved work.

## 24. Suggested implementation sequence (not a restriction)

```text
Building pilot and PostGIS-backed validation
  -> OCR and deduplication
  -> official property matching when authoritative data is available
  -> evidence/review
  -> real dashboards and query execution
  -> cost/performance monitoring
  -> final validation and deployment
```

## 25. Validation requirements

### Functional

- Location resolution handles exact, missing, ambiguous, duplicate, and outside-boundary input.
- Resolved results map to the correct OSM road geometry.
- Street View panoramas remain associated with intended roads and clicks.
- Stored observations are reused unless missing, stale, or explicitly refreshed.
- Map, dashboard, evidence, and query responses identify the resolved real street/place.

### Data

- Analysis remains inside the official boundary.
- No invented street names or fabricated AI/property results.
- Street-road membership, property relationships, and provenance are traceable.
- Confidence, ambiguity, refresh, and review states are explicit.

### Technical

- Frontend ESLint, TypeScript, and production build pass.
- Backend tests and database integrity checks pass.
- External request counts are previewed and controlled.
- API/network/model failures remain errors, not negative detections.
- Legacy functionality remains until replacement paths are validated.


## 26. Known discrepancies and technical debt

- `frontend/README.md` is stale and still describes several connected integrations as placeholders.
- Backend requirements are unpinned.
- Legacy corridor identities are created lazily rather than through a migration framework.
- Corridor dependencies currently exist across database, backend, frontend, API types, map focus, and audit tooling.
- Street View sample spacing is not stored as a dedicated field.
- `/streetview/coverage` currently emits available geometry only, although the frontend type also allows unavailable features.
- Mock parcel data is outside the Coimbatore study area and is scaffolding only.
- The repository has a YOLO-based urban-asset worker and an integrated Nova Lite building street-batch path. PostGIS-backed scheduling, mocked worker persistence, retry, and progress behavior are integration-tested, and one live 8th Street image completed with three saved sightings and a verified API response. Direct map rendering remains visually unverified. Production OCR execution, authoritative property matching, persistent reviewer audit history, complete real-AI dashboard/query integration, and AWS cost monitoring remain to be implemented or verified.
- Mock-powered screens and production inventory can coexist during development; replacing mock data is allowed and should be done as each real-data path is ready.

## 27. Source-of-truth priority

When information conflicts, use:

1. Current user instruction and official FarmwiseAI requirements.
2. Current repository code and schema/migrations.
3. Current read-only database evidence.
4. This context document.
5. Older chat summaries, screenshots, plans, and stale README text.

Update this document whenever architectural work changes implementation status. Never mark planned UI or types as a completed pipeline.

## 28. Final target architecture

```text
user query / map selection
        |
        v
intent + real location extraction
        |
        v
OSM-name lookup, then controlled Geocoding/Places if needed
        |
        v
official-boundary validation + ambiguity handling
        |
        v
resolved street_entity <-> OSM road membership
        |
        v
Street View checkpoint and panorama preparation
        |
        v
cost-aware CV / OCR / multimodal inference when required
        |
        v
validated and deduplicated PostGIS observations
        |
        +--> street_entity_id and road_id
        +--> parcel_id where authoritative data supports it
        +--> checkpoint/panorama/evidence reference
        +--> model, confidence, imagery date, review status
        |
        v
Task 5 matching, map, dashboard, evidence, and natural-language answers
```

The final product must remain evidence-led, geospatially traceable, reviewable, cost-aware, and honest about uncertainty.
