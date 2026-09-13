# STREET VISUALS 360 — FARMWISE AI
## Project Context for Development

---

# 1. PROJECT IDENTITY

Project Title:
Street Visuals 360

Challenge:
FarmwiseAI Campus Product Challenge — Task 5
Google Street View-Based Urban Asset and Property Intelligence

Project Type:
Computer Vision + GeoAI + GIS + Street View Intelligence Platform

Primary Goal:
Build a computer-vision and GeoAI product that uses Google Street View 360-degree
panoramas to understand buildings, properties, streets and public infrastructure.

The system should convert visual observations into structured geospatial information,
compare them with property and infrastructure reference records, identify potential
matches and discrepancies, and present street-level findings through an interactive
map and dashboard.

---

# 2. PROBLEM UNDERSTANDING

The system is intended to support corporations and government departments by
providing street-level information about buildings, properties and public assets.

Street View imagery can provide visual information about the real-world environment,
while GIS and property/infrastructure records provide structured geographic and
administrative information.

The proposed platform connects these sources so that users can:

- Inspect buildings and properties from street level.
- Identify selected urban assets.
- Extract visible information from imagery.
- Associate observations with geographic locations.
- Compare AI observations with existing records.
- Identify matched, unmatched, discrepant or uncertain records.
- Investigate results through an interactive GIS interface.
- Use natural-language queries to obtain area-specific intelligence.

The system must clearly distinguish AI-derived estimates from official records.

---

# 3. PRIMARY OBJECTIVE

To build a computer vision and GeoAI product that uses Google Street View 360-degree
panoramas to understand:

- Buildings
- Properties
- Streets
- Public infrastructure
- Selected urban assets

The solution should demonstrate an innovative and compliant use of Google Street View
APIs, services or permitted embedded Street View experiences.

The system should:

1. Analyze approved Street View imagery from selected streets and corridors.
2. Identify buildings and selected urban assets.
3. Extract building characteristics such as building use and visible floor count.
4. Extract visible text using OCR.
5. Associate detected observations with geographic locations.
6. Match observations with property and infrastructure reference records.
7. Identify unmatched and potentially inconsistent records.
8. Route uncertain cases to a larger vision-language model where appropriate.
9. Use smaller models for routine detection and classification.
10. Present results through an interactive map and dashboard.
11. Allow users to investigate observations and supporting evidence.

---

# 4. SPECIFIC OBJECTIVES

The system should support:

- Street View imagery analysis.
- Building detection.
- Building-use estimation.
- Visible-floor estimation.
- Urban asset detection.
- OCR-based text extraction.
- Geographic association.
- Duplicate observation handling.
- Property-record matching.
- Infrastructure-record matching.
- Confidence scoring.
- Discrepancy detection.
- Human review.
- Natural-language queries.
- Interactive GIS visualization.
- Dashboard analytics.
- Processing cost and latency analysis.

---

# 5. MAIN SOLUTION APPROACH

The proposed solution is divided into four major stages:

## STEP 1 — Data Integration & User Interaction

Integrate GIS/cadastral information with Google Street View to create a unified
geographic interface.

The user can:

- Enter a natural-language query.
- Select a parcel.
- Select a building.
- Select a street.
- Select an area/location directly from the map.

Expected result:

- Unified GIS environment.
- Geographic connection between parcels and street-level imagery.
- Location-based access to relevant Street View context.

---

## STEP 2 — Query Processing & AI Analysis

Interpret the user's request and determine what information needs to be retrieved
or analyzed.

The system can process:

- Location conditions.
- Building attributes.
- Asset types.
- Property information.
- Match status.
- Confidence conditions.

Street View imagery is then analyzed for:

- Buildings.
- Building use.
- Visible floors.
- Streetlights.
- Electric/utility poles.
- Transformers.
- Traffic signs.
- Waste bins/dustbins.
- Signboards.
- Other selected urban assets.

OCR is used for visible text such as:

- Building names.
- Commercial signboards.
- Survey/property identifiers.
- Other visible property-related text.

---

## STEP 3 — GeoAI Matching & Discrepancy Detection

Detected observations are converted into structured geospatial information.

The system should:

- Associate observations with geographic locations.
- Associate observations with streets.
- Associate observations with building footprints where possible.
- Associate observations with parcels where possible.
- Handle duplicate observations.
- Compare observations against existing property records.
- Compare observations against infrastructure records.
- Determine whether records are matched.
- Identify unmatched records.
- Identify potentially inconsistent records.
- Identify uncertain observations.
- Assign confidence values.

Possible result statuses:

- MATCHED
- UNMATCHED
- DISCREPANCY
- REVIEW_REQUIRED

---

## STEP 4 — Interactive Intelligence & Analysis

The final results should be presented through:

- Interactive GIS map.
- Map layers.
- Filters.
- Legends.
- KPI cards.
- Charts.
- Tables.
- Evidence panels.
- Review queue.
- Natural-language query interface.

Users should be able to select an observation and investigate:

- Street View context.
- Detected attributes.
- OCR output.
- Geographic location.
- Confidence.
- Matching record.
- Verification/review status.

---

# 6. USER WORKFLOW

The proposed user workflow consists of seven steps.

## Step 1 — Build Urban Intelligence from Street View

Analyze Street View panoramas to identify:

- Buildings.
- Properties.
- Streets.
- Public assets.

## Step 2 — User Query or Location Selection

Users can ask questions such as:

- "Show unmatched buildings in R.K Nagar."
- "Show streets without detected streetlights."
- "Who owns more than 2 buildings in Pallavaram?"
- "How many commercial buildings are in Anna Nagar?"

Users can also directly select a parcel, street, building or location from the map.

## Step 3 — Query Interpretation

Convert the natural-language request into conditions that the system can understand.

Example:

"Show commercial buildings with more than two floors that have no matching
property record."

The system needs to understand conditions such as:

- Building
- Commercial
- More than two visible floors
- No matching property record
- Relevant geographic area

## Step 4 — Geospatial Search & Filtering

Filter observations based on:

- Location.
- Street.
- Building attributes.
- Asset type.
- Match status.
- Confidence.
- Other supported conditions.

## Step 5 — Property & Infrastructure Record Matching

Compare AI-generated observations with available:

- Property records.
- Infrastructure records.
- Reference datasets.

Possible outcomes:

- Matched.
- Unmatched.
- Discrepant.
- Uncertain/review required.

## Step 6 — Map-Based Result Visualization

Display the results directly on the interactive map.

Users should be able to see exactly where relevant buildings/assets are located.

## Step 7 — Evidence & Human Review

Provide:

- Street View context.
- Detected attributes.
- OCR output.
- Confidence.
- Reference-record information.
- Verification status.

Low-confidence observations should be available for human review.

---

# 7. CORE FEATURES

## 7.1 Google Street View Integration

Use approved Google Street View access methods.

The system should support:

- Street View coverage checks.
- Panorama metadata where permitted.
- Street View context.
- Location-based Street View access.
- Integration between GIS map and Street View.

IMPORTANT:
Only approved access methods, credentials and permitted Street View content may
be used.

Do not bypass access controls or use prohibited scraping.

---

## 7.2 360-Degree View Processing

The proposed workflow analyzes useful views from 360-degree panoramas.

The system should avoid unnecessarily processing every possible panorama view
with a large vision-language model.

Useful views/headings should be selected for analysis.

---

## 7.3 Building Detection

Detect visible buildings from Street View imagery.

Possible output attributes:

- Building location/approximate location.
- Detection region.
- Building size/shape information.
- Detection confidence.

---

## 7.4 Building Use Estimation

Estimate apparent building use based on visible characteristics.

Possible categories:

- Residential.
- Commercial.
- Mixed use.
- Unknown.

These are AI-based estimates and must not be represented as official classifications.

---

## 7.5 Visible Floor Estimation

Estimate the visible number of floors of buildings.

The result should include a confidence value.

Example:

Visible floors: 3
Confidence: 0.87

Low-confidence predictions can be routed for review or additional verification.

---

## 7.6 Urban Asset Detection

Detect selected public/urban assets.

Potential asset types include:

- Streetlights.
- Electric/utility poles.
- Transformers.
- Traffic signs.
- Traffic signals.
- Waste bins/dustbins.
- Signboards.
- Other selected infrastructure.

The final implementation should prioritize the asset types required for the prototype.

---

## 7.7 OCR & Information Extraction

Extract visible text from Street View imagery.

Examples:

- Commercial names.
- Building names.
- Signboard text.
- Survey numbers.
- Property identifiers.

OCR output should be stored as structured information and associated with the
corresponding observation.

---

## 7.8 Geospatial Association

Convert AI observations into geospatial records.

Associate observations with:

- Latitude/longitude or approximate location.
- Streets.
- Building footprints.
- Parcels.
- Selected geographic areas.

The system should maintain spatial relationships between observations and GIS data.

---

## 7.9 Duplicate Handling

The same building or asset may appear from multiple:

- Panorama locations.
- Headings.
- Views.

The system should attempt to resolve repeated observations so that the same real-world
object is not incorrectly counted multiple times.

---

## 7.10 Record Matching

Match detected observations with existing records using multiple signals where
available.

Potential signals include:

- Geographic proximity.
- Location.
- Text/OCR.
- Building type.
- Building attributes.
- Other available reference attributes.

---

## 7.11 Discrepancy Detection

Identify cases where Street View observations and existing records may not agree.

Examples:

- Detected building without matching property record.
- Existing property record without corresponding observation.
- Inconsistent building attributes.
- Infrastructure record not visually observed.
- Low-confidence observation.

The system should flag such cases for investigation rather than automatically
declaring them as factual errors.

---

## 7.12 Small-Model-First AI Routing

Routine cases should be handled using smaller detection/classification/OCR models.

A larger vision-language model should be used selectively for:

- Low-confidence observations.
- Complex scenes.
- Difficult building-use classification.
- Difficult floor-count estimation.
- Other uncertain cases.

The application should expose the processing route where feasible.

---

## 7.13 Natural-Language Query System

Users should be able to ask questions in simple language.

Examples:

"How many streetlights are in this area?"

"Show commercial buildings with more than two floors."

"Show unmatched buildings in R.K Nagar."

"Show streets without detected streetlights."

"Who owns more than two buildings in Pallavaram?"

The query system should convert natural language into structured filters/conditions
that can be executed against the available data.

---

## 7.14 Interactive GIS Visualization

The interface should support:

- Interactive map.
- Parcel layers.
- Street layers.
- Building layers.
- Urban asset layers.
- Street View coverage/context.
- Match-status visualization.
- Confidence visualization.
- Filters.
- Legends.
- Map-based selection.

---

## 7.15 Dashboard & Analytics

The dashboard should provide KPI cards such as:

- Streets covered.
- Buildings analyzed.
- Unmatched properties.
- Streetlights detected.
- Poles detected.
- Low-confidence observations.

Charts can include:

- Building-use distribution.
- Floor distribution.
- Asset-type distribution.
- Database-match status.
- Street distribution.
- Unmatched buildings by street.

---

## 7.16 Evidence Panel

Selecting an observation should expose relevant evidence.

Possible information:

- Permitted Street View reference/context.
- Selected heading.
- Detected region.
- Detection/classification result.
- OCR result.
- Geographic location.
- Confidence.
- Model route.
- Matching record.
- Verification status.

---

## 7.17 Cost & Performance Monitoring

The proposed system should track where practical:

- Views processed by smaller models.
- Views escalated to a VLM.
- Processing latency.
- Estimated processing cost.
- Model route.

The purpose is to demonstrate the advantage of the cost-aware routed workflow.

---

# 8. EXPECTED STREET-LEVEL INFORMATION

The system may work with:

- Google Street View 360-degree panoramas.
- Panorama metadata.
- Street layers.
- Road layers.
- Building footprints.
- Property-reference layers.
- Streetlight inventories.
- Electric-pole inventories.
- Infrastructure inventories.
- Signboard records.
- Business records.
- Building/property records.

Potential detected information:

- Building use.
- Visible floors.
- Building condition where feasible.
- Frontage where feasible.
- Signboard text.
- Building names.
- Property identifiers.
- Streetlights.
- Electric poles.
- Transformers.
- Traffic signs.
- Waste bins.
- Other selected assets.

---

# 9. SYSTEM ARCHITECTURE

The proposed logical architecture is:

## PRESENTATION LAYER

React
TypeScript
GIS Map
Dashboard
User Query Interface
Street View Context
Charts
Tables
Evidence Panel
Review Queue

↓

## APPLICATION LAYER

FastAPI
Python
API Orchestration
Query Processing
Business Logic
Record Matching
Natural-Language Query Processing

↓

## AI / GEO-SPATIAL PROCESSING LAYER

Computer Vision
GeoAI
OCR
Building Detection
Building Classification
Floor Estimation
Urban Asset Detection
Geospatial Association
Duplicate Handling
Small-Model-First Routing
Selective VLM Verification

Potential libraries/tools:

- GeoPandas
- GDAL/OGR
- OpenCV
- Pandas
- NumPy

↓

## DATA / STORAGE LAYER

PostgreSQL
PostGIS

Store:

- Parcels.
- Roads.
- Building footprints.
- Property records.
- Infrastructure records.
- Street View metadata/reference information as permitted.
- AI observations.
- OCR results.
- Matching results.
- Confidence values.
- Review status.
- Analysis results.

↓

## EXTERNAL SERVICES

Google Maps Platform
Google Street View services/APIs
Approved cloud/model services
Other approved data sources provided for the prototype

---

# 10. FRONTEND

Primary frontend technology:

React.js
TypeScript
Vite

The frontend is responsible for:

- Interactive GIS map.
- User interaction.
- Location/parcel selection.
- Natural-language query interface.
- Street View context.
- Results visualization.
- Filters.
- Map layers.
- Dashboard.
- Charts.
- Tables.
- Evidence panel.
- Review queue.

The frontend should communicate with the FastAPI backend through HTTP APIs.

---

# 11. BACKEND

Primary backend technologies:

Python
FastAPI

The backend is responsible for:

- API endpoints.
- Query processing.
- Business logic.
- Database communication.
- GIS operations.
- Street View service integration.
- AI pipeline orchestration.
- Record matching.
- Confidence handling.
- Analysis result processing.
- Dashboard data aggregation.

Backend should be modular.

Suggested conceptual structure:

backend/
│
├── main.py
├── database.py
├── models.py
│
├── routers/
│   ├── parcels.py
│   ├── properties.py
│   └── analysis.py
│
├── services/
│   ├── gis_service.py
│   ├── streetview_service.py
│   └── matching_service.py
│
└── data/
    └── sample/

This structure may be adjusted during implementation if required.

---

# 12. DATABASE

Primary database:

PostgreSQL + PostGIS

Purpose:

- Store spatial data.
- Perform spatial queries.
- Perform proximity analysis.
- Store parcel geometry.
- Store roads.
- Store property records.
- Store infrastructure records.
- Store AI observations.
- Store matching results.
- Store analysis results.

The database should support spatial relationships between:

- Parcels.
- Buildings.
- Roads.
- Street View locations.
- Urban assets.
- Property records.

---

# 13. GIS PROCESSING

GeoPandas:

Use for:

- Reading GIS datasets.
- Processing spatial records.
- Parcel/road/building data processing.
- Geospatial transformations where appropriate.

GDAL/OGR:

Use for:

- GIS data format conversion.
- GIS data management.
- Import/export workflows.

PostGIS:

Use for:

- Spatial storage.
- Spatial filtering.
- Distance/proximity operations.
- Geographic relationships.
- Spatial querying.

---

# 14. IMAGE PROCESSING

OpenCV may be used for:

- Image preprocessing.
- Image quality checks.
- Visibility checks.
- Image preparation before AI inference.

The system may assess:

- Image clarity.
- Obstruction.
- Lighting.
- Visibility of relevant buildings/assets.

If a view is unsuitable, another permitted Street View perspective may be selected.

---

# 15. AI PIPELINE

Conceptual AI pipeline:

Street View Context
        ↓
Useful View Selection
        ↓
Image Quality / Visibility Assessment
        ↓
Small Vision Model
        ↓
Building / Asset Detection
        ↓
OCR
        ↓
Building Use / Floor Estimation
        ↓
Confidence Evaluation
        ↓
If uncertain
        ↓
Larger VLM Verification
        ↓
Geospatial Association
        ↓
Duplicate Handling
        ↓
Record Matching
        ↓
Discrepancy Detection
        ↓
Structured Results
        ↓
Map + Dashboard + Review

The exact AI models may change during implementation depending on feasibility,
availability, performance and approved resources.

Do not hard-code an unconfirmed model as a project requirement.

---

# 16. DATA AND API STATUS

IMPORTANT CURRENT STATUS:

Official FarmwiseAI dataset, API access, credentials and other prototype resources
have not yet been provided at the current development stage.

Therefore:

- Do NOT invent official datasets.
- Do NOT invent API credentials.
- Do NOT assume access to private FarmwiseAI systems.
- Do NOT scrape Google Street View.
- Do NOT bypass API restrictions.
- Use mock/sample data while official data is unavailable.
- Design interfaces so sample data can later be replaced by official data.
- Keep production/API integrations modular.

The official challenge indicates that shortlisted teams receive the required data package,
technical inputs and approved cloud/model credits during the prototype-development
stage.

---

# 17. MOCK DATA STRATEGY

Until official datasets are provided, create clearly labelled sample data for:

- Parcels.
- Roads.
- Properties.
- Buildings.
- Infrastructure assets.
- AI observations.
- OCR results.
- Match results.

Example statuses:

MATCHED
UNMATCHED
DISCREPANCY
REVIEW_REQUIRED

Mock data must never be presented as real FarmwiseAI data.

The database schema and API response structure should be designed so that mock data
can later be replaced by official data with minimal frontend changes.

---

# 18. GOOGLE STREET VIEW COMPLIANCE

This project must use only approved Google Street View access methods.

Potential approved approaches include:

- Street View Static API.
- Maps JavaScript Street View services.
- Permitted embedded Street View experiences.
- Approved Street View metadata/access methods.

The implementation must comply with applicable Google Maps Platform terms,
attribution requirements and content-display requirements.

Do not:

- Scrape Street View imagery.
- Bypass access controls.
- Download imagery through prohibited methods.
- Circumvent API restrictions.
- Store prohibited Street View content.

When implementing Street View functionality, verify the applicable API/service rules
and use the approved credentials provided for the project.

---

# 19. SAMPLE API CONCEPT

The backend should eventually expose APIs conceptually similar to:

GET /health

GET /parcels

GET /parcels/{parcel_id}

GET /properties

GET /properties/{property_id}

GET /streets

GET /streetview/coverage

GET /streetview/context

POST /analysis

GET /analysis/{analysis_id}

GET /observations

GET /observations/{observation_id}

GET /matches

GET /discrepancies

POST /query

GET /dashboard/summary

These are conceptual endpoints.

Do not implement every endpoint immediately.

Build incrementally based on the actual development sequence.

---

# 20. CURRENT DEVELOPMENT STRUCTURE

Current local project:

E:\FAIPROJECT

Expected structure:

E:\FAIPROJECT\
│
├── PROJECT_CONTEXT.md
├── .venv\
│
├── backend\
│
└── frontend\

Frontend:

React + TypeScript + Vite

Backend:

Python + FastAPI

Virtual environment:

.venv

---

# 21. CURRENT DEVELOPMENT STATUS

Completed / prepared:

- Project root created.
- Frontend project created using Vite.
- React selected.
- TypeScript selected.
- ESLint selected.
- Backend directory created.
- Python virtual environment created.
- FastAPI installed.
- Uvicorn installed.
- Basic FastAPI environment tested.

Current next development area:

Backend foundation.

Next major steps:

1. Create FastAPI project structure.
2. Create health/root endpoints.
3. Set up PostgreSQL/PostGIS.
4. Design database schema.
5. Create sample GIS/property data.
6. Build parcel/property APIs.
7. Connect frontend to backend.
8. Add Street View integration after approved access is available.
9. Add AI processing pipeline.
10. Add OCR.
11. Add matching.
12. Add discrepancy detection.
13. Add natural-language query processing.
14. Add dashboard and review workflow.
15. Perform end-to-end testing.

---

# 22. PROPOSED DEVELOPMENT SEQUENCE

## Phase 1 — Project & GIS Setup

Frontend:

- React.
- TypeScript.
- Vite.
- GIS map interface.

Backend:

- Python.
- FastAPI.
- PostgreSQL/PostGIS.
- Sample GIS data.

Expected outcome:

Basic GIS application and database foundation.

---

## Phase 2 — GIS/Backend Integration

Frontend:

- Parcel display.
- Property information.
- Search/filter.
- Parcel selection.

Backend:

- APIs for parcel information.
- APIs for coordinates.
- APIs for existing records.
- PostGIS spatial queries.

Expected outcome:

User selects a parcel and retrieves stored GIS information.

---

## Phase 3 — Google Street View Integration

Frontend:

- Street View panel/context.
- Map-to-Street View interaction.

Backend:

- Street View availability/coverage logic.
- Metadata handling.
- Location-based requests.

Expected outcome:

Selected parcel/location can show available Street View context.

---

## Phase 4 — Street View Processing & AI

Frontend:

- Analysis results.
- Detected objects.
- Map markers.

Backend:

- Multi-view processing.
- Building detection.
- Asset detection.
- Building-use estimation.
- Floor estimation.

Expected outcome:

Buildings and selected urban assets are detected and associated with locations.

---

## Phase 5 — OCR & Geospatial Intelligence

Frontend:

- Building information.
- OCR text.
- Asset markers.
- Legends.
- Evidence panels.

Backend:

- OCR extraction.
- Geospatial association.
- Duplicate handling.
- Structured result storage.

Expected outcome:

Building names, signboard text, property identifiers and asset locations become
structured information.

---

## Phase 6 — Record Matching & Query System

Frontend:

- Matched/unmatched filters.
- Review queue.
- Charts.
- Natural-language query interface.

Backend:

- Property/infrastructure record matching.
- Confidence checking.
- Selective VLM verification.
- Query interpretation.

Expected outcome:

Validated matched, unmatched and review-required records.

---

## Phase 7 — Final Integration & Demonstration

Integrate:

- Map.
- Street View evidence.
- Tables.
- Charts.
- Legends.
- KPIs.
- Review queue.
- Cost metrics.
- Latency metrics.

Perform:

- API testing.
- Integration testing.
- End-to-end validation.
- Demo preparation.

Expected outcome:

Complete working prototype.

---

# 23. IMPORTANT PRODUCT BEHAVIOUR

The system should support queries such as:

## Query 1

"Show commercial buildings with more than two visible floors that do not have a
matching property record."

Expected processing:

- Identify commercial buildings.
- Filter visible floor count > 2.
- Check property-record matching.
- Select unmatched buildings.
- Display results on map.
- Show supporting information.

---

## Query 2

"Show selected streets where no streetlight is detected within the specified interval."

Expected processing:

- Identify selected streets.
- Analyze available observations.
- Determine detected streetlights.
- Apply the requested interval.
- Identify streets/segments meeting the condition.
- Display results on map/dashboard.

---

## Query 3

"Display only low-confidence floor-count predictions and create a review queue."

Expected processing:

- Retrieve floor-count observations.
- Filter by confidence.
- Display low-confidence observations.
- Add them to review queue.
- Allow human inspection.

---

## Query 4

"Add a chart showing unmatched buildings by street and zoom the map when a bar is
selected."

Expected processing:

- Group unmatched buildings by street.
- Generate chart.
- Allow chart selection.
- Filter/zoom map to selected street.

---

# 24. RESULT DATA CONCEPT

A building observation may conceptually contain:

- observation_id
- building/location reference
- latitude
- longitude
- street
- parcel_id
- building_use
- visible_floor_count
- detection_confidence
- OCR_text
- matched_property_id
- match_status
- review_status
- Street View reference/context
- model_route

An urban asset observation may contain:

- observation_id
- asset_type
- latitude
- longitude
- street
- parcel/location reference
- detection_confidence
- matched_record_id
- match_status
- review_status
- Street View reference/context

These fields are conceptual and may be modified when the official dataset and
technical specifications are received.

---

# 25. IMPORTANT DISTINCTION BETWEEN DATA TYPES

The application must distinguish:

## Official / Reference Data

Examples:

- Property records.
- Infrastructure records.
- GIS boundaries.
- Building footprints.
- Other official datasets provided for the prototype.

## AI-Derived Data

Examples:

- Estimated building use.
- Estimated visible floors.
- Detected assets.
- OCR results.
- AI confidence.
- AI-generated observations.

AI-derived information must not automatically be represented as official fact.

---

# 26. DEVELOPMENT RULES FOR CODEX

When working on this project:

1. Read PROJECT_CONTEXT.md before making major changes.
2. Follow the project objective and proposed architecture.
3. Do not invent official FarmwiseAI datasets.
4. Do not invent API credentials.
5. Use sample/mock data until official data is available.
6. Clearly separate mock data from production integrations.
7. Keep Google Street View integration compliant.
8. Do not use prohibited scraping.
9. Keep frontend and backend modular.
10. Keep API interfaces stable where possible.
11. Avoid unnecessary rewrites.
12. Explain significant architectural changes before implementing them.
13. Do not remove a core project feature without discussion.
14. Prefer incremental implementation.
15. Test each component before moving to the next stage.
16. Do not assume a specific AI model unless it has been confirmed.
17. Keep AI-derived estimates separate from official/reference records.
18. Add proper error handling.
19. Keep configuration/secrets out of source code.
20. Use environment variables for API keys and database credentials.
21. Never commit API keys or passwords to Git.
22. Maintain clear documentation.
23. Keep the project runnable locally.
24. When a dependency is unavailable, create a clean interface/adapter rather than
hard-coding fake production behaviour.
25. When official FarmwiseAI resources arrive, integrate them without unnecessarily
changing the overall architecture.

---

# 27. GIT DEVELOPMENT RULES

Use Git for version control.

Repository root:

E:\FAIPROJECT

Do not commit:

- .venv/
- node_modules/
- API keys.
- Passwords.
- .env files containing secrets.
- Temporary generated files.

Use .gitignore appropriately.

Recommended development pattern:

Feature/change
    ↓
Code
    ↓
Test
    ↓
Git status
    ↓
Commit
    ↓
Continue

Commit messages should clearly describe the change.

Examples:

feat: add parcel API

feat: add PostGIS database connection

feat: add Street View service interface

fix: correct parcel geometry query

---

# 28. ENVIRONMENT VARIABLES

Sensitive configuration should eventually be stored in environment variables.

Examples:

DATABASE_URL
GOOGLE_MAPS_API_KEY
GOOGLE_STREET_VIEW_API_KEY
AI_MODEL_API_KEY

Do not put actual secret values in PROJECT_CONTEXT.md.

Do not hard-code secrets inside Python or React source files.

---

# 29. CURRENT PRIORITY

The immediate priority is NOT to implement the entire system at once.

Current priority:

BACKEND FOUNDATION

Order:

1. FastAPI application.
2. Database configuration.
3. PostgreSQL/PostGIS connection.
4. Database models.
5. Sample data.
6. Parcel API.
7. Property API.
8. Spatial query API.
9. Frontend connection.

After this foundation is stable:

- Street View integration.
- AI processing.
- OCR.
- Matching.
- Discrepancy detection.
- Query system.
- Dashboard.

---

# 30. IMPORTANT FINAL PRINCIPLE

The project should be developed as a real modular application, not as a collection
of disconnected demonstrations.

The intended final flow is:

USER
  ↓
REACT FRONTEND
  ↓
FASTAPI BACKEND
  ↓
QUERY / APPLICATION LOGIC
  ↓
GIS + AI PROCESSING
  ↓
POSTGIS / REFERENCE DATA
  ↓
STREET VIEW / APPROVED EXTERNAL SERVICES
  ↓
AI OBSERVATIONS
  ↓
GEOSPATIAL ASSOCIATION
  ↓
RECORD MATCHING
  ↓
DISCREPANCY / CONFIDENCE ANALYSIS
  ↓
FASTAPI RESPONSE
  ↓
INTERACTIVE MAP + DASHBOARD + EVIDENCE + REVIEW

The system must remain modular so that unavailable external datasets/APIs can be
integrated later without rebuilding the entire application.

END OF PROJECT CONTEXT