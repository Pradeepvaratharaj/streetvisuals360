# STREET VISUALS 360 — FARMWISE AI

## MASTER PROJECT CONTEXT FOR DEVELOPMENT

This document is the source of truth for development of Street Visuals 360.

Codex and any development assistant working on this repository must read this
document before making major architectural or implementation changes.

This document combines:

- The official FarmwiseAI Task 5 challenge.
- The official Task 5 resource clarification.
- The FarmwiseAI-provided study-area boundary.
- The submitted Street Visuals 360 proposal.
- The proposed system architecture and workflow.
- Project innovations.
- Current implementation decisions.
- Current verified development status.
- The ordered development roadmap.

When this document conflicts with an older development assumption, this document
takes precedence unless a newer official FarmwiseAI requirement is received.

---

# 1. PROJECT IDENTITY

Project Title:

Street Visuals 360

Challenge:

FarmwiseAI Campus Product Challenge — Task 5

Official Challenge:

Google Street View-Based Urban Asset and Property Intelligence /
Street View Urban Intelligence

Project Type:

Computer Vision + GeoAI + GIS + Street View Intelligence Platform

Primary Users:

- Government departments.
- Municipal/corporation officials.
- Urban planners.
- Property/infrastructure verification users.
- Authorized administrative users.

---

# 2. CORE PROJECT OBJECTIVE

Build a computer-vision and GeoAI product that uses approved Google Street View
360-degree imagery/context to understand buildings, properties, streets and public
infrastructure.

Street Visuals 360 should convert visual Street View observations into structured
geospatial intelligence.

The platform should be capable of:

- Understanding buildings.
- Estimating visible building characteristics.
- Detecting urban assets.
- Extracting visible information using OCR.
- Associating observations geographically.
- Connecting observations with streets and available geographic/reference data.
- Comparing observations with relevant property/infrastructure records where
  reference datasets are available.
- Identifying matched, unmatched, potentially discrepant and uncertain observations.
- Presenting findings through an interactive GIS map.
- Providing dashboard analytics.
- Providing supporting evidence.
- Supporting human review.
- Supporting natural-language querying.

The application must clearly distinguish AI-derived observations from official or
reference records.

---

# 3. OFFICIAL FARMWISEAI TASK 5 REQUIREMENT

FarmwiseAI provides the designated geographic study area/boundary within which the
Street View analysis must be performed.

The official Task 5 resource requirement specifies approximately:

- 10 streets.
- Minimum 2 km total road/street coverage.
- A mix of residential and commercial areas.

Participants are responsible for:

- Selecting the detailed analysis area inside the supplied boundary.
- Selecting useful Street View imagery/views.
- Using approved/authorized Street View access.
- Selecting/developing detection methods.
- Selecting/developing OCR methods.
- Performing geospatial association.
- Integrating relevant data.
- Presenting the resulting urban intelligence.

The analysis must provide broad street-level urban intelligence and must NOT be
limited only to residential/commercial classification.

Relevant analysis may include:

- Buildings.
- Property characteristics.
- Traffic signals.
- Electric poles.
- Streetlights.
- Utility infrastructure.
- Road features.
- Signboards/signage.
- Other useful visible urban assets.

---

# 4. STREET VISUALS 360 PROJECT TARGET

Street Visuals 360 will intentionally exceed the official minimum study coverage.

OFFICIAL FARMWISEAI MINIMUM:

Approximately 10 streets
>= 2 km total road/street coverage

STREET VISUALS 360 DEVELOPMENT TARGET:

Approximately 20 streets
>= 3 km total road/street coverage
Residential + commercial mix
Inside the official FarmwiseAI study-area boundary

Throughout implementation, use the following working target:

~20 streets + >= 3 km total coverage + residential/commercial mix

IMPORTANT:

The ~20 streets / >=3 km target is the Street Visuals 360 project target.

It must NOT be incorrectly described as FarmwiseAI's official minimum requirement.

---

# 5. OFFICIAL STUDY AREA

Official FarmwiseAI resource received:

Study_area.geojson

The supplied GeoJSON represents the designated Task 5 study-area boundary.

Known attributes:

- Town/City: Coimbatore
- Ward: 29
- Zone: North Zone
- State: Tamil Nadu
- Geometry Type: MultiPolygon
- GeoJSON Type: FeatureCollection
- Number of Features: 1

This file is an official FarmwiseAI-provided resource.

The original file must be preserved.

Recommended project location:

backend/data/Study_area.geojson

The official boundary must become the primary geographic constraint for subsequent
Task 5 processing.

Required geographic workflow:

Official Study_area.geojson
        ↓
PostGIS
        ↓
FastAPI
        ↓
GIS Map
        ↓
Identify roads/streets inside boundary
        ↓
Select approximately 20 streets
        ↓
Verify >= 3 km total coverage
        ↓
Verify residential + commercial mix
        ↓
Street View analysis

Do NOT replace the official boundary with invented/mock geography.

---

# 6. PROBLEM UNDERSTANDING

Google Street View contains valuable visual information about the real-world urban
environment.

Potential visible information includes:

- Buildings.
- Multi-storey structures.
- Residential-looking buildings.
- Commercial-looking buildings.
- Mixed-use buildings.
- Visible floors.
- Shopfronts.
- Entrances.
- Commercial signboards.
- Building names.
- Building/property identifiers.
- Electric poles.
- Overhead utility infrastructure.
- Streetlights.
- Transformers.
- Traffic signs.
- Traffic signals.
- Waste bins/dustbins.
- Road features.
- Other visible infrastructure.

However, Street View visual information by itself is not structured GIS intelligence.

Street Visuals 360 converts relevant visual observations into structured geographic
records that can be searched, filtered, analyzed and compared with reference data.

The platform can therefore help government/corporation users investigate:

- What exists on a street.
- What buildings appear to be used for.
- How many visible floors a building appears to have.
- What public assets are visible.
- Whether infrastructure appears present or absent.
- What text/signage is visible.
- Whether AI observations correspond with available records.
- Which observations require verification.

---

# 7. PROJECT DIFFERENTIATION

The proposal explored Google ALTOSTRAT as a comparable Street View-based urban
intelligence example.

The proposal observation was that the explored demonstration primarily emphasized
utility poles and street signs.

Street Visuals 360 expands the intended scope by combining:

- Building detection.
- Building-use estimation.
- Visible-floor estimation.
- Urban asset detection.
- OCR.
- GIS.
- Record matching.
- Discrepancy analysis.
- Natural-language querying.
- Evidence.
- Human review.
- Cost-aware AI routing.

This comparison is a proposal observation and should not be treated as a permanent
claim about all current capabilities of another product.

---

# 8. PRIMARY SYSTEM CAPABILITIES

Street Visuals 360 should eventually support:

1. Official study-area visualization.
2. Road/street integration.
3. Study-street selection.
4. Street View availability/coverage checking.
5. Street View context.
6. Automated useful-view selection.
7. Image quality/visibility assessment.
8. Building detection.
9. Building-use estimation.
10. Visible-floor estimation.
11. Urban asset detection.
12. OCR.
13. Geospatial association.
14. Duplicate observation handling.
15. Reference-data integration.
16. Property/infrastructure record matching where supported.
17. Discrepancy identification.
18. Confidence scoring.
19. Small-model-first processing.
20. Selective VLM verification.
21. Natural-language querying.
22. Interactive GIS visualization.
23. Dashboard analytics.
24. Evidence panel.
25. Human review queue.
26. Geo-tagged-photo appeal/verification workflow.
27. Voice-enabled assistance as an innovation.
28. Cost/latency/performance monitoring.

---

# 9. FOUR-STAGE PROPOSED SOLUTION

The proposal divides the overall product into four conceptual stages.

## STAGE 1 — DATA INTEGRATION & USER INTERACTION

Create a unified geographic environment connecting:

- GIS.
- Study-area information.
- Streets.
- Available parcel/property layers.
- Available building/reference layers.
- Google Street View context.

Users may eventually interact by:

- Natural-language query.
- Street selection.
- Building selection.
- Parcel selection where parcel data exists.
- Location selection.
- Area selection.
- Search by supported identifiers when corresponding datasets exist.

Original proposal concepts include search using:

- Survey Number.
- Patta Number.
- Location.

These search types must only be enabled with real results when suitable reference
data has actually been integrated.

Outcome:

A query-ready GIS environment connecting geographic data and street-level visual
context.

---

## STAGE 2 — QUERY PROCESSING & AI ANALYSIS

Interpret the user's request.

Retrieve relevant:

- Geographic area.
- Street.
- Available reference records.
- Existing AI observations.
- Relevant Street View context.

Analyze relevant permitted Street View views for:

- Buildings.
- Building use.
- Visible floors.
- Building/property characteristics.
- Streetlights.
- Electric/utility poles.
- Transformers.
- Traffic signs.
- Traffic signals.
- Waste bins where feasible.
- Signboards.
- Utility infrastructure.
- Road features.
- Other selected urban attributes.

Run OCR for:

- Commercial names.
- Building names.
- Signboard information.
- Visible identifiers.
- Other useful visible text.

Outcome:

Structured AI observations containing:

- Attributes.
- Geographic information.
- OCR.
- Confidence.
- Source/evidence information.
- Model-processing route.

---

## STAGE 3 — GEOAI MATCHING & DISCREPANCY DETECTION

Convert observations into geospatial intelligence.

Associate observations with:

- Coordinates.
- Study area.
- Streets.
- Building footprints where available.
- Parcels where available.
- Property/reference records where available.

Resolve repeated observations.

Compare AI observations with available property/infrastructure/reference records.

Potential statuses:

MATCHED
UNMATCHED
DISCREPANCY
REVIEW_REQUIRED

The system must not automatically declare an official record wrong simply because an
AI observation disagrees with it.

Potential discrepancies should be presented for investigation.

---

## STAGE 4 — INTERACTIVE INTELLIGENCE & ANALYSIS

Provide:

- Interactive GIS map.
- Street View context.
- Building/asset layers.
- Filters.
- Legends.
- KPI cards.
- Charts.
- Tables.
- Evidence panel.
- Review queue.
- Natural-language query interface.
- Area-level analysis.
- Confidence information.
- Matching information.
- Cost/performance information.

Map, charts, evidence and tables should be synchronized where practical.

---

# 10. USER WORKFLOW

Conceptual user workflow:

## Step 1 — Build Urban Intelligence

Analyze selected Street View observations and create structured information about:

- Buildings.
- Properties/property characteristics.
- Streets.
- Public assets.

## Step 2 — User Query / Selection

Government/authorized users can:

- Ask natural-language questions.
- Select a street.
- Select a location.
- Select a building.
- Select a parcel where parcel data is available.
- Select an area.

## Step 3 — Query Interpretation

Translate natural language into structured conditions.

Example:

"Show commercial buildings with more than two visible floors that do not have a
matching property record."

Conditions:

building
+
commercial
+
visible floors > 2
+
unmatched property record
+
selected geographic area

## Step 4 — Geospatial Search & Filtering

Filter by:

- Location.
- Street.
- Building attributes.
- Asset type.
- Match status.
- Confidence.
- Other supported attributes.

## Step 5 — Reference Record Matching

Where reference datasets exist:

Compare observations with:

- Property records.
- Building records.
- Infrastructure records.
- Other reference datasets.

## Step 6 — Map-Based Visualization

Display resulting buildings/assets geographically.

## Step 7 — Evidence & Human Review

Display:

- Permitted Street View context.
- Detected attributes.
- OCR.
- Geographic information.
- Confidence.
- Reference information.
- Match status.
- Review status.

---

# 11. IMPORTANT EXAMPLE QUERIES

The official challenge and proposal include queries such as:

"Show commercial buildings with more than two visible floors that do not have a
matching property record."

"Show selected streets where no streetlight is detected within the specified
interval."

"Display only low-confidence floor-count predictions and create a review queue."

"Add a chart showing unmatched buildings by street and zoom the map when a bar is
selected."

Additional proposal examples include:

"Show unmatched buildings in R.K Nagar."

"Show streets without detected streetlights."

"Who owns more than 2 buildings in Pallavaram?"

"How many commercial buildings are in Anna Nagar?"

"How many streetlights are in this area?"

IMPORTANT:

Location/ownership/property queries are examples of intended product behaviour.

They can only return actual results when corresponding geographic/property/ownership
data has been integrated.

Never fabricate unavailable ownership/property data.

---

# 12. GOOGLE STREET VIEW INTEGRATION

Street View is the core visual source.

Potential approved integration methods described by the challenge/proposal include:

- Street View Static API.
- Street View metadata services/API as applicable.
- Maps JavaScript Street View services.
- Permitted embedded Street View experiences.

The system should support where permitted:

- Street View availability checking.
- Panorama metadata.
- Panorama/location context.
- Heading/view information.
- GIS-to-Street-View interaction.

IMPORTANT:

MapLibre may be used as the primary GIS map.

Google Maps Platform does NOT have to replace the entire GIS map merely because
Google Street View services are being used.

Conceptual frontend architecture:

MapLibre
    → GIS layers, study area, roads, buildings, assets and analytical results

Google Street View
    → permitted street-level visual context

The exact Street View access/AI-processing workflow must be checked against the
applicable Google Maps Platform terms before implementation.

---

# 13. STREET VIEW COMPLIANCE

Use only:

- Approved access methods.
- Authorized credentials.
- Permitted Street View content.
- Permitted APIs/services.

Respect:

- Google Maps Platform terms.
- Attribution requirements.
- Content-display requirements.
- Applicable storage restrictions.
- Applicable processing restrictions.

Never:

- Scrape Google Street View.
- Bypass access controls.
- Circumvent API restrictions.
- Download content through prohibited methods.
- Store prohibited Street View content.

Do not implement the AI Street View pipeline until the selected access and processing
method has been verified as permitted.

---

# 14. 360-DEGREE PROCESSING STRATEGY

The official challenge requires useful-view selection rather than unnecessarily
processing every possible panorama view with an expensive VLM.

The proposal includes an automated directional-analysis concept.

Preferred prototype concept where technically and legally appropriate:

Analyze useful directional views around the panorama, potentially using approximately:

0°
90°
180°
270°

This corresponds to four directional perspectives:

front / right / back / left relative to the selected reference orientation.

IMPORTANT:

The four-direction strategy is a proposed implementation strategy, not an official
FarmwiseAI requirement.

It may be refined based on:

- Panorama geometry.
- Street orientation.
- Building visibility.
- Street View access limitations.
- Cost.
- Model performance.

The final implementation should automatically select useful views rather than forcing
users to manually select every view.

---

# 15. IMAGE QUALITY & VISIBILITY

Before AI inference, evaluate where practical:

- Image clarity.
- Occlusion.
- Lighting.
- Building visibility.
- Asset visibility.
- View usefulness.

If a selected perspective is unsuitable, another permitted perspective/view may be
selected.

OpenCV may be used for relevant preprocessing and image-quality operations.

---

# 16. BUILDING DETECTION

Detect visible buildings.

Potential information:

- Detection region.
- Approximate geographic relationship.
- Building visual features.
- Detection confidence.

Building detection forms the foundation for:

- Building-use estimation.
- Floor estimation.
- OCR association.
- Record matching.
- GIS representation.

---

# 17. BUILDING-USE ESTIMATION

Estimate apparent visible use.

Potential categories:

- Residential.
- Commercial.
- Mixed use.
- Unknown.

Potential visual signals:

- Shopfronts.
- Signage.
- Entrances.
- Facade characteristics.
- Building structure.

IMPORTANT:

These are AI estimates.

Never display them as official government building classifications without supporting
official data.

---

# 18. VISIBLE-FLOOR ESTIMATION

Estimate visible floors.

Example:

visible_floor_count: 3
confidence: 0.87

The system should maintain confidence.

Uncertain results may be:

- Reprocessed.
- Verified by a larger model.
- Added to human review.

The output means visible/estimated floors, not an official sanctioned floor count.

---

# 19. URBAN ASSET DETECTION

Potential asset categories include:

- Streetlights.
- Electric/utility poles.
- Transformers.
- Traffic signs.
- Traffic signals.
- Waste bins/dustbins.
- Signboards.
- Utility infrastructure.
- Bus stops where useful.
- Parking-related visible features where useful.
- Other selected visible assets.

The official final prototype should prioritize meaningful asset types rather than
attempting to detect every possible object.

At least two meaningful urban-asset types should be successfully demonstrated.

---

# 20. OCR & INFORMATION EXTRACTION

OCR should convert visible text into structured observations.

Potential information:

- Commercial signboard names.
- Building names.
- Business names.
- Visible survey/property identifiers where actually visible.
- Other useful signage.

OCR results should include where practical:

- Extracted text.
- Confidence.
- Observation reference.
- Geographic association.
- Source-view reference.

OCR output must not automatically be interpreted as an official property identifier
without verification.

---

# 21. GEOSPATIAL ASSOCIATION

Detected objects must not remain only image bounding boxes.

Convert observations into geospatial information.

Potential associations:

- Latitude.
- Longitude.
- Approximate asset location.
- Street.
- Study area.
- Building footprint.
- Parcel where available.
- Reference feature.

PostGIS should support spatial relationships.

---

# 22. DUPLICATE OBSERVATION HANDLING

The same building/asset may appear from:

- Multiple panorama positions.
- Multiple headings.
- Multiple selected views.

The system should attempt to prevent double counting.

Possible signals:

- Spatial proximity.
- Street relationship.
- Object type.
- Building attributes.
- OCR similarity.
- View geometry.
- Other justified matching signals.

Preserve supporting observations/evidence even when multiple detections are resolved
to one real-world entity.

---

# 23. REFERENCE DATA MATCHING

Where suitable reference datasets are available, compare AI observations against
existing records.

Potential signals:

- Geographic proximity.
- Street/location.
- OCR text.
- Building use.
- Building attributes.
- Asset type.
- Other reference attributes.

At least one meaningful property OR infrastructure reference dataset should be used
for the final matching demonstration.

Do not invent an official reference dataset simply to produce MATCHED/UNMATCHED
results.

---

# 24. DISCREPANCY DETECTION

Potential cases:

- Detected building without matching reference record.
- Reference property without corresponding observation where meaningful.
- Building attribute difference.
- Infrastructure record not visually observed.
- Detected infrastructure without corresponding reference.
- Low-confidence observation.

Potential statuses:

MATCHED
UNMATCHED
DISCREPANCY
REVIEW_REQUIRED

A discrepancy is an investigation signal, not automatic proof that the reference
record is incorrect.

---

# 25. SMALL-MODEL-FIRST AI ROUTING

The official challenge emphasizes a cost-aware workflow.

Do NOT process every selected view with a large VLM by default.

Preferred flow:

Street View View
      ↓
Small/Efficient Model
      ↓
Detection / Classification / OCR
      ↓
Confidence Check
      ↓
High confidence → Accept structured observation

Low confidence / complex
      ↓
Selective VLM verification
      ↓
Updated result / review

The application should record where practical:

- Model route.
- Confidence.
- Processing latency.
- Estimated processing cost.
- Whether VLM escalation occurred.

---

# 26. PROPOSED AI MODELS

The submitted proposal contains the following candidate models.

These are proposed models, NOT permanently fixed requirements.

## Object Detection

Proposal candidate:

YOLO-family / proposed YOLO26 implementation

Use:

- Buildings.
- Streetlights.
- Electric poles.
- Transformers.
- Dustbins.
- Traffic signs.
- Signboards.
- Other selected assets.

The exact YOLO/version should be selected based on actual availability, feasibility,
licensing and performance during implementation.

## Building Classification

Proposal candidate:

EfficientNet-B0

Use:

Residential / Commercial / Mixed-use estimation.

## Floor Estimation

Proposal candidates:

- ResNet-101-based approach.
- YOLO/computer-vision-based approach.
- Another validated visible-floor estimation approach.

The final approach should be selected experimentally.

## OCR

Proposal candidate:

PaddleOCR

Use:

- Signboards.
- Building names.
- Commercial names.
- Visible identifiers.

## VLM

Use:

Selective deeper verification for:

- Low-confidence scenes.
- Difficult building-use cases.
- Difficult floor estimation.
- Complex scenes.

## LLM

Use:

Natural-language query understanding.

Translate supported user queries into structured filters/GIS/database operations.

## PostGIS

Use:

- Spatial querying.
- Distance.
- Proximity.
- Location filtering.
- Geographic association.
- Street relationships.
- Area/coverage calculations.

IMPORTANT:

Do not hard-code an unconfirmed model into the architecture merely because it was
listed in the proposal.

Model choices may change while preserving the project capability.

---

# 27. TOOLS & TECHNOLOGY STACK

## Frontend

React
TypeScript
Vite

## GIS Map

MapLibre GL JS is the planned primary GIS visualization library.

## Backend

Python
FastAPI
Uvicorn

## Database

PostgreSQL
PostGIS

## Google Services

Google Maps Platform
Approved Google Street View services/APIs

## Geospatial Processing

GeoPandas
GDAL/OGR where required
PostGIS

## Computer Vision

OpenCV

## Data Processing

Pandas
NumPy

## OCR

PaddleOCR is the proposed OCR solution.

## AI

Appropriate detection/classification models.
Selective VLM.
LLM for query interpretation.

## Optional Background Processing

Proposal includes:

Celery + Redis

These should only be introduced if asynchronous/heavy processing actually requires
them.

Do NOT introduce infrastructure merely because it appears in the proposal.

## Deployment

Docker may be used later.

Cloud deployment/AWS was proposed for hosting and processing.

Do not assume FarmwiseAI AWS credits/tokens until they are actually provided.

## Development

VS Code
Git
GitHub
Postman where useful
QGIS for GIS inspection/validation
pgAdmin for PostgreSQL/PostGIS administration

---

# 28. SYSTEM ARCHITECTURE

## PRESENTATION LAYER

React
TypeScript
MapLibre GIS Map
Street View Context
Search
Natural-Language Query Interface
Dashboard
Charts
Tables
Evidence Panel
Review Queue
Voice Interface (innovation)

↓

## APPLICATION LAYER

FastAPI
Python
API Orchestration
Business Logic
Query Processing
GIS Services
Street View Service Adapter
Matching Logic
Review Logic
Dashboard Aggregation

↓

## AI / GEOAI LAYER

Useful View Selection
Image Quality Assessment
Building Detection
Building Classification
Visible-Floor Estimation
Urban Asset Detection
OCR
Confidence Evaluation
Selective VLM Verification
Geospatial Association
Duplicate Handling

↓

## DATA / SPATIAL LAYER

PostgreSQL
PostGIS

Potential storage:

Official study area
Selected streets
Roads
Building footprints
Available parcel/property references
Infrastructure references
Street View metadata/reference where permitted
AI observations
OCR
Confidence
Matching results
Review status
Analysis metrics

↓

## EXTERNAL SERVICES / SOURCES

FarmwiseAI-provided resources
Google Maps Platform / Street View
Permitted public/reference datasets
Approved AI/model services
Approved cloud services

---

# 29. DATA PROVENANCE CATEGORIES

All important data must be traceable.

Use conceptual provenance categories:

## FARMWISEAI_PROVIDED

Currently:

Study_area.geojson

## INDEPENDENT_REFERENCE

Data independently sourced from permitted sources.

Potential examples:

- Roads.
- Building footprints.
- Infrastructure references.
- Property references.

## MOCK

Development/test data.

Currently:

Three mock parcel polygons.

## AI_DERIVED

Generated by Street Visuals 360.

Examples:

- Building detections.
- Building-use estimates.
- Visible-floor estimates.
- Asset detections.
- OCR.
- Confidence.

Never silently convert one category into another.

---

# 30. CURRENT DATA/RESOURCE STATUS

## RECEIVED FROM FARMWISEAI

- Official Task 5 challenge/resource clarification.
- Official designated study-area boundary:
  Study_area.geojson.

## NOT CURRENTLY ASSUMED AVAILABLE

Do NOT assume FarmwiseAI has provided:

- Complete parcel/cadastral database for Task 5.
- Complete ownership database.
- Complete property database.
- Complete infrastructure inventory.
- Private FarmwiseAI APIs.
- Street View credentials.
- AWS/cloud credentials.

unless those resources are separately provided later.

FarmwiseAI resources are starting resources.

Participants are responsible for independently sourcing, verifying, processing and
integrating additional permitted data required by the solution.

---

# 31. EXISTING MOCK PARCELS

Three MOCK parcel polygons were created before the official study-area resource
arrived.

They were useful for validating:

PostGIS
    ↓
FastAPI
    ↓
GeoJSON

The mock parcel API remains useful for development/testing.

However:

- The parcels are NOT FarmwiseAI data.
- They are NOT government records.
- They are NOT official cadastral parcels.
- They are NOT the geographic basis of Task 5.

The existing mock parcel coordinates are not assumed to correspond to the official
Coimbatore study area.

Do not silently move/modify them to pretend they are official data.

---

# 32. OFFICIAL DATA INTEGRATION RULE

When new FarmwiseAI data arrives:

1. Preserve the original file.
2. Inspect its schema.
3. Inspect metadata.
4. Inspect geometry.
5. Check coordinate reference information.
6. Validate data quality.
7. Determine how it maps to the current database.
8. Create explicit import/adaptor logic.
9. Preserve provenance.
10. Document transformations.
11. Do not invent missing fields.
12. Do not overwrite official source data.
13. Prefer official data over an equivalent mock representation.
14. Avoid unnecessary architectural rewrites.

---

# 33. NATURAL-LANGUAGE QUERY SYSTEM

Users should eventually interact in simple language.

The LLM/query layer should convert supported requests into structured application
conditions.

Example:

"Show commercial buildings with more than two floors."

↓

building_use = commercial
visible_floor_count > 2

The query engine should execute against structured observations/reference data rather
than ask an LLM to invent the answer.

Unsupported/unavailable information should return a clear limitation instead of
fabricated data.

---

# 34. INTERACTIVE GIS

The final map should support relevant layers such as:

- Official study boundary.
- Selected streets.
- Roads.
- Street View availability/context.
- Panorama/observation locations where permitted.
- Buildings.
- Urban assets.
- Building/reference layers.
- Parcel/property layers where available.
- Match status.
- Confidence.

Interactions:

- Zoom.
- Pan.
- Select.
- Filter.
- Toggle layers.
- Click observation.
- Click street.
- Synchronize chart/map selection.

---

# 35. DASHBOARD

Potential KPI cards:

- Streets selected.
- Streets analyzed.
- Total road coverage.
- Buildings analyzed.
- Commercial-building estimates.
- Residential-building estimates.
- Mixed-use estimates.
- Streetlights detected.
- Poles detected.
- Other selected assets.
- Unmatched observations.
- Low-confidence observations.

Potential charts:

- Building-use distribution.
- Visible-floor distribution.
- Asset-type distribution.
- Match-status distribution.
- Street-level distribution.
- Unmatched buildings by street.
- Confidence distribution.

Important official interaction example:

Clicking a bar representing unmatched buildings on a street should zoom/filter the
map to that street.

---

# 36. EVIDENCE PANEL

Selecting an observation should expose relevant supporting information.

Potential fields:

- Observation ID.
- Street.
- Geographic location.
- Permitted Street View context/reference.
- Panorama/view information.
- Selected heading.
- Detection region where appropriate.
- Detected attributes.
- OCR.
- Confidence.
- Model route.
- Matching reference.
- Match status.
- Review status.
- Data provenance.

The evidence panel is important for explainability and government/user verification.

---

# 37. HUMAN REVIEW

Low-confidence or potentially discrepant observations should be reviewable.

Potential review statuses:

PENDING
VERIFIED
REJECTED
NEEDS_MORE_EVIDENCE

Human review should not modify official source data automatically.

Verified corrections should be stored separately with traceability.

---

# 38. INNOVATION — GEO-TAGGED PHOTO APPEAL

Proposal innovation:

Google Street View imagery may sometimes be outdated.

Example situation:

Street View
    ↓
AI detects observation
    ↓
Reference comparison
    ↓
UNMATCHED

If the user believes the result is outdated/incorrect, they may appeal.

Proposed workflow:

Flagged observation
        ↓
User selects Appeal / Verify
        ↓
User submits recent geo-tagged photograph
        ↓
Validate location/time metadata where feasible
        ↓
Human verification
        ↓
Review decision

The new photograph should be treated as user-submitted verification evidence.

It must NOT silently replace Google Street View or official government records.

The purpose is to handle situations where Street View may not reflect recent
real-world changes.

---

# 39. INNOVATION — VOICE-ENABLED ASSISTANCE

Proposal innovation:

Allow users to interact with the GIS intelligence platform through voice.

Potential functions:

- Voice query.
- Hands-free search.
- Ask about buildings/assets.
- Ask for counts.
- Ask for street-level summaries.
- Receive voice-based summaries of analytical results.

Example:

"Show streets with fewer detected streetlights."

Voice
   ↓
Speech-to-text
   ↓
Natural-language query engine
   ↓
Structured GIS query
   ↓
Map/dashboard result

Voice is an enhancement.

It should be implemented after the core query/GIS pipeline is operational.

---

# 40. GOVERNMENT USE CASE — COMMERCIAL PROPERTY & TAX VALIDATION

Potential use:

Identify buildings that appear to have commercial use.

Compare them with available property/reference records.

Flag potential mismatches for investigation.

Example:

Street View
    ↓
Commercial-use estimate
    ↓
Visible floors
    ↓
OCR/signboard
    ↓
Geographic association
    ↓
Reference matching
    ↓
Potential mismatch
    ↓
Government verification

Purpose:

Support property-record verification and potential tax-record validation.

IMPORTANT:

Street Visuals 360 provides decision-support observations.

AI output itself must not automatically determine tax liability or official property
classification.

---

# 41. GOVERNMENT USE CASE — URBAN ASSET TRACKING

Detect and geographically associate visible urban assets such as:

- Streetlights.
- Electric poles.
- Transformers.
- Dustbins.
- Signboards.
- Traffic infrastructure.
- Other selected assets.

Potential applications:

- Asset inventory.
- Infrastructure verification.
- Detecting areas with fewer observed assets.
- Street-level planning.
- Maintenance prioritization.
- Comparing observed assets with infrastructure records.

Example:

Street without detected dustbin
        ↓
Flag for investigation
        ↓
Human/department verification
        ↓
Potential planning action

Absence in Street View should not automatically be treated as proof that an asset does
not exist.

---

# 42. AREA-LEVEL URBAN ANALYSIS

The proposal also supports analysis beyond a single object.

Potential analysis areas:

- Street.
- Group of streets.
- Group of parcels where available.
- Selected area.
- Custom polygon where implemented.
- Defined radius where implemented.

Potential analytics:

- Asset counts.
- Building density.
- Residential/commercial distribution.
- Infrastructure density.
- Street-level differences.
- Proximity relationships.
- Discrepancies by street.
- Low-confidence cases.

---

# 43. PERFORMANCE / COST MONITORING

Where practical record:

- Number of views processed.
- Number processed by smaller models.
- Number escalated to VLM.
- Processing latency.
- Estimated cost.
- Model route.
- Confidence.
- Accuracy/performance metrics.

The official challenge expects comparison between:

Processing every selected view with a VLM

VERSUS

Small-model-first routed workflow with selective VLM escalation.

The prototype should demonstrate why routing can reduce cost/latency while preserving
useful accuracy.

---

# 44. FRONTEND TECHNOLOGY & RESPONSIBILITY

Frontend:

React
TypeScript
Vite

GIS:

MapLibre GL JS

Current frontend already contains:

- Street Visuals 360 branding.
- HOME.
- FEATURES.
- ABOUT.
- Launch workspace.
- Search/query UI placeholders.
- GIS workspace placeholder.
- Evidence/status placeholders.

Future frontend responsibilities:

- Official boundary visualization.
- Streets.
- Street selection.
- Street View context.
- AI observation layers.
- Building/asset details.
- Filters.
- Legends.
- Natural-language queries.
- Charts.
- KPI cards.
- Evidence.
- Review queue.
- Geo-tagged-photo appeal.
- Voice interaction later.

---

# 45. BACKEND TECHNOLOGY & RESPONSIBILITY

Backend:

Python
FastAPI

Responsibilities:

- API endpoints.
- Database access.
- GIS operations.
- Study-area management.
- Street management.
- Street View adapter.
- Analysis orchestration.
- AI integration.
- OCR integration.
- Observation storage.
- Geospatial association.
- Duplicate handling.
- Reference matching.
- Confidence/review logic.
- Query processing.
- Dashboard aggregation.
- Verification workflow.

Keep backend modular.

---

# 46. CURRENT BACKEND STRUCTURE

Current conceptual/implemented structure includes:

backend/
├── main.py
├── database.py
├── requirements.txt
├── .env
├── .env.example
├── routers/
│   ├── __init__.py
│   ├── health.py
│   └── parcels.py
├── services/
├── data/
│   └── mock_parcels.sql
└── venv/

The structure should evolve incrementally.

Do not create every future router/service/table before it is needed.

---

# 47. DATABASE

Database:

PostgreSQL + PostGIS

Database name:

streetvisuals360

Current capabilities:

- PostgreSQL operational.
- PostGIS enabled.
- FastAPI database connection operational.
- Spatial parcel test data operational.

Future database responsibilities:

- Official study area.
- Roads.
- Selected streets.
- Building footprints.
- Available parcel/property references.
- Infrastructure references.
- AI observations.
- OCR.
- Street View metadata/reference where permitted.
- Confidence.
- Match results.
- Review status.
- Performance metrics.

---

# 48. CURRENT VERIFIED APIs

Implemented:

GET /

Purpose:

Backend status/root response.

Implemented:

GET /health

Verified response includes:

- application healthy.
- database connected.
- PostGIS enabled.

Implemented:

GET /parcels

Purpose:

Development/testing GeoJSON parcel endpoint.

Contains exactly three clearly labelled MOCK parcels.

Future next endpoint:

GET /study-area

Future conceptual APIs may include:

GET /streets
GET /streets/{street_id}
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

Do NOT implement all endpoints immediately.

---

# 49. LOCAL PROJECT STRUCTURE

Project root:

E:\FAIPROJECT

Current high-level structure:

E:\FAIPROJECT\
├── PROJECT_CONTEXT.md
├── .gitignore
├── backend\
└── frontend\

Backend virtual environment:

E:\FAIPROJECT\backend\venv

There is no required root .venv.

Frontend:

E:\FAIPROJECT\frontend

Backend:

E:\FAIPROJECT\backend

---

# 50. VERSION CONTROL

Git repository is configured.

GitHub repository:

Pradeepvaratharaj/streetvisuals360

Repository is private.

Normal development workflow:

git status
git add .
git commit -m "meaningful message"
git push

Do NOT repeat:

git init
git remote add
git branch -M main

because the repository is already configured.

Never commit:

- backend/.env
- passwords
- API keys
- backend/venv/
- frontend/node_modules/
- unnecessary generated build files
- restricted FarmwiseAI resources where redistribution is prohibited

---

# 51. ENVIRONMENT VARIABLES

Secrets belong in environment variables.

Current database configuration is stored locally in:

backend/.env

Never place real secret values in PROJECT_CONTEXT.md.

Potential environment variables:

DB_HOST
DB_PORT
DB_NAME
DB_USER
DB_PASSWORD
GOOGLE_MAPS_API_KEY
GOOGLE_STREET_VIEW_API_KEY where applicable
AI_MODEL_API_KEY

Never request, print or commit the database password/API keys unnecessarily.

---

# 52. COMPLETE FIXED DEVELOPMENT SEQUENCE

This is the ordered development sequence for Street Visuals 360.

Completed steps must NOT be rebuilt unless a verified technical problem requires a
change.

---

## STEP 1 — BACKEND FOUNDATION

STATUS: COMPLETED

Implemented:

- Python backend.
- FastAPI.
- Uvicorn.
- Root API.
- Health router.
- CORS.
- requirements.txt.
- Modular backend foundation.
- Environment-variable handling.

Outcome:

Street Visuals 360 backend is operational.

---

## STEP 2 — POSTGRESQL + POSTGIS FOUNDATION

STATUS: COMPLETED

Implemented:

- PostgreSQL.
- streetvisuals360 database.
- PostGIS extension.
- FastAPI database connection.
- Database health verification.

Outcome:

FastAPI → PostgreSQL/PostGIS connection works.

---

## STEP 3 — MOCK SPATIAL DATA + PARCEL API

STATUS: COMPLETED

Implemented:

- parcels development table.
- Three MOCK polygon records.
- SRID 4326 geometry.
- GET /parcels.
- GeoJSON FeatureCollection response.

Outcome:

PostGIS → FastAPI → GeoJSON flow verified.

IMPORTANT:

Mock parcels remain test data only.

---

## STEP 4 — FRONTEND FOUNDATION

STATUS: COMPLETED

Implemented:

- React.
- TypeScript.
- Vite.
- Branding/logo.
- HOME.
- FEATURES.
- ABOUT.
- Launch workspace.
- GIS placeholder.
- Search/query placeholders.
- Evidence/result placeholders.
- Responsive frontend foundation.

Outcome:

Street Visuals 360 frontend/workspace is operational.

---

## STEP 5 — OFFICIAL STUDY AREA INTEGRATION

STATUS: CURRENT / NEXT

Input:

Study_area.geojson

Tasks:

1. Preserve original FarmwiseAI GeoJSON.
2. Place source file in project data location.
3. Inspect geometry/properties.
4. Validate geometry.
5. Import/store boundary appropriately in PostGIS.
6. Maintain FARMWISEAI_PROVIDED provenance.
7. Create study-area backend router/service.
8. Implement GET /study-area.
9. Install/use MapLibre GL JS.
10. Replace GIS placeholder with interactive map.
11. Fetch official boundary through FastAPI.
12. Render boundary.
13. Fit map to boundary.
14. Display appropriate study-area metadata.
15. Verify PostGIS → FastAPI → React → MapLibre.
16. Keep /parcels intact as mock/test functionality.

Outcome:

Official FarmwiseAI study area becomes the geographic foundation.

---

## STEP 6 — ROAD/STREET DATA INTEGRATION

STATUS: PENDING

Tasks:

1. Obtain permitted road/street data.
2. Verify source/provenance/licence.
3. Inspect schema and CRS.
4. Import road network.
5. Clip/filter roads to official study area.
6. Store road/street geometry.
7. Preserve street names/IDs where available.
8. Expose street API.
9. Display roads/streets on GIS map.

Outcome:

Usable road/street network inside official study area.

---

## STEP 7 — FINAL STUDY-STREET SELECTION

STATUS: PENDING

Street Visuals 360 target:

~20 streets
>= 3 km total road/street coverage
Residential + commercial mix

Tasks:

1. Identify candidate streets.
2. Calculate lengths correctly.
3. Select approximately 20 streets.
4. Verify >=3 km total coverage.
5. Verify residential representation.
6. Verify commercial representation.
7. Ensure selected analysis area is inside official boundary.
8. Store selected streets.
9. Highlight selected streets on map.
10. Record selection criteria.

Outcome:

Final Street View analysis corridor/network established.

---

## STEP 8 — STREET VIEW INTEGRATION

STATUS: PENDING

Tasks:

1. Verify approved Google Street View workflow.
2. Configure authorized credentials.
3. Implement Street View service adapter.
4. Check availability/coverage.
5. Retrieve permitted metadata/context.
6. Connect selected streets/map locations to Street View.
7. Display permitted Street View context.
8. Maintain attribution/compliance.

Outcome:

GIS and Street View are connected.

---

## STEP 9 — STREET VIEW SAMPLING & AUTOMATED USEFUL-VIEW SELECTION

STATUS: PENDING

Tasks:

1. Determine observation/sample locations.
2. Avoid unnecessary panorama processing.
3. Select useful headings/views.
4. Implement proposed automatic directional processing where appropriate.
5. Consider four directional views such as 0/90/180/270 degrees where suitable.
6. Perform image quality/visibility checks.
7. Preserve relevant metadata.
8. Establish reproducible analysis coverage.

Outcome:

Useful Street View observations ready for AI.

---

## STEP 10 — BUILDING DETECTION

STATUS: PENDING

Tasks:

1. Select/validate detection model.
2. Detect visible buildings.
3. Store detections.
4. Store confidence.
5. Associate detection with source view.

Outcome:

Visible buildings detected.

---

## STEP 11 — BUILDING USE + VISIBLE FLOOR INTELLIGENCE

STATUS: PENDING

Tasks:

1. Estimate residential/commercial/mixed/unknown.
2. Estimate visible floors.
3. Maintain confidence.
4. Identify uncertain cases.
5. Store structured attributes.

Outcome:

Building-level AI intelligence available.

---

## STEP 12 — URBAN ASSET DETECTION

STATUS: PENDING

Prioritize meaningful prototype assets.

Potential:

- Streetlights.
- Electric poles.
- Transformers.
- Traffic signs.
- Traffic signals.
- Dustbins.
- Signboards.
- Utility infrastructure.

Tasks:

1. Detect selected asset types.
2. Store confidence.
3. Store source-view relationship.
4. Prepare for geographic association.

Outcome:

Street-level asset observations generated.

---

## STEP 13 — OCR

STATUS: PENDING

Tasks:

1. Identify useful text regions.
2. Run OCR.
3. Extract useful visible text.
4. Store OCR confidence.
5. Associate text with observations.

Outcome:

Visible signage/information becomes structured data.

---

## STEP 14 — GEOSPATIAL ASSOCIATION

STATUS: PENDING

Tasks:

1. Associate observations with coordinates.
2. Associate with selected streets.
3. Associate with buildings where possible.
4. Associate with footprints where available.
5. Associate with parcels/reference records where available.
6. Store spatial relationships in PostGIS.

Outcome:

AI observations become GeoAI records.

---

## STEP 15 — DUPLICATE HANDLING

STATUS: PENDING

Tasks:

1. Identify repeated observations.
2. Compare spatial/attribute evidence.
3. Link/merge duplicates where justified.
4. Preserve contributing evidence.
5. Avoid double counting.

Outcome:

Reliable object inventory.

---

## STEP 16 — REFERENCE DATASET INTEGRATION

STATUS: PENDING

Tasks:

1. Identify at least one useful property or infrastructure reference dataset.
2. Verify permission/source.
3. Inspect schema.
4. Import/integrate.
5. Preserve provenance.
6. Connect with observations.

Outcome:

Real reference information available for matching.

---

## STEP 17 — RECORD MATCHING + DISCREPANCY DETECTION

STATUS: PENDING

Tasks:

1. Match observations with reference records.
2. Use multiple available signals.
3. Calculate confidence.
4. Assign:

MATCHED
UNMATCHED
DISCREPANCY
REVIEW_REQUIRED

5. Flag uncertainty appropriately.

Outcome:

Record-comparison intelligence available.

---

## STEP 18 — SMALL-MODEL-FIRST + SELECTIVE VLM ROUTING

STATUS: PENDING

Tasks:

1. Establish confidence thresholds.
2. Run efficient models first.
3. Detect uncertain/complex cases.
4. Selectively escalate.
5. Record processing route.
6. Record confidence.
7. Record latency/cost where practical.

Outcome:

Cost-aware AI pipeline.

---

## STEP 19 — NATURAL-LANGUAGE QUERY SYSTEM

STATUS: PENDING

Tasks:

1. Accept user query.
2. Interpret intent.
3. Convert into structured conditions.
4. Execute against available structured data/PostGIS.
5. Return geographic results.
6. Do not fabricate unsupported information.

Outcome:

Users can query urban intelligence conversationally.

---

## STEP 20 — COMPLETE INTERACTIVE GIS INTELLIGENCE

STATUS: PENDING

Integrate:

- Study boundary.
- Selected streets.
- Street View context.
- Buildings.
- Assets.
- Observations.
- Reference data.
- Match status.
- Confidence.
- Filters.
- Legends.

Outcome:

Full map-based intelligence workspace.

---

## STEP 21 — DASHBOARD & ANALYTICS

STATUS: PENDING

Implement:

- KPI cards.
- Building charts.
- Floor charts.
- Asset charts.
- Match-status charts.
- Street-level charts.
- Unmatched buildings by street.
- Map/chart synchronization.

Outcome:

Quantitative urban intelligence dashboard.

---

## STEP 22 — EVIDENCE + HUMAN REVIEW

STATUS: PENDING

Implement:

- Evidence panel.
- Confidence.
- Street View context.
- OCR.
- Matching reference.
- Model route.
- Review queue.
- Verification status.

Outcome:

Explainable/reviewable AI observations.

---

## STEP 23 — GEO-TAGGED PHOTO APPEAL WORKFLOW

STATUS: PENDING / INNOVATION

Implement after review workflow works.

Flow:

Potentially outdated/unmatched result
        ↓
User appeal
        ↓
Recent geo-tagged photograph
        ↓
Human verification
        ↓
Review decision

Outcome:

Mechanism for handling potentially outdated Street View evidence.

---

## STEP 24 — VOICE ASSISTANT

STATUS: PENDING / INNOVATION

Implement after natural-language query system works.

Tasks:

1. Voice input.
2. Speech-to-text.
3. Query engine integration.
4. GIS result.
5. Optional voice summary.

Outcome:

Hands-free GIS intelligence querying.

---

## STEP 25 — PERFORMANCE / COST / ACCURACY EVALUATION

STATUS: PENDING

Measure where practical:

- Detection/classification performance.
- OCR performance.
- Confidence.
- Processing latency.
- Views processed.
- VLM escalation rate.
- Estimated cost.
- Routed workflow vs VLM-heavy workflow.

Outcome:

Evidence that architecture is practical and cost-aware.

---

## STEP 26 — END-TO-END INTEGRATION & VALIDATION

STATUS: PENDING

Validate:

Official Study Area
        ↓
~20 Streets / >=3 km
        ↓
Street View
        ↓
Useful Views
        ↓
Building + Asset AI
        ↓
OCR
        ↓
GeoAI
        ↓
Duplicate Handling
        ↓
Reference Matching
        ↓
Query
        ↓
GIS + Dashboard + Evidence + Review

Perform:

- Database testing.
- API testing.
- Frontend testing.
- GIS validation.
- AI validation.
- Error handling.
- Provenance validation.
- Integration testing.

---

## STEP 27 — FINAL PROTOTYPE & DEMONSTRATION

STATUS: PENDING

Final prototype should demonstrate as many required/implemented capabilities as
possible, prioritizing official Task 5 requirements.

Target demonstration:

- Official FarmwiseAI study area.
- ~20 selected streets.
- >=3 km coverage.
- Residential + commercial mix.
- Approved Street View integration.
- Useful-view selection.
- Building intelligence.
- At least two urban-asset types.
- OCR.
- Geospatial association.
- Duplicate handling.
- At least one meaningful reference-data matching workflow.
- Confidence.
- Small-model-first routing.
- Selective VLM verification.
- GIS map.
- Dashboard.
- Charts.
- Table.
- Evidence.
- Review queue.
- Cost/latency/performance comparison.

Innovation demonstration where completed:

- Geo-tagged-photo appeal.
- Voice-enabled querying.

---

# 53. CURRENT DEVELOPMENT PRIORITY

COMPLETED:

STEP 1 — Backend Foundation
STEP 2 — PostgreSQL/PostGIS Foundation
STEP 3 — Mock Spatial Data + Parcel API
STEP 4 — Frontend Foundation

CURRENT:

STEP 5 — OFFICIAL STUDY AREA INTEGRATION

Do NOT rebuild Steps 1–4.

Immediate tasks:

Study_area.geojson
        ↓
Preserve source
        ↓
PostGIS
        ↓
GET /study-area
        ↓
MapLibre
        ↓
Render official boundary
        ↓
Verify complete flow
        ↓
Commit to Git
        ↓
Proceed to Step 6

Do NOT jump to Street View or AI before completing the GIS/street foundation.

---

# 54. CODEX DEVELOPMENT RULES

Codex must:

1. Read PROJECT_CONTEXT.md before major work.
2. Inspect current repository before editing.
3. Follow the ordered development sequence.
4. Recognize completed steps and avoid rebuilding them.
5. Work on only the requested/current step unless dependencies require otherwise.
6. Explain significant architectural changes.
7. Avoid unnecessary rewrites.
8. Preserve working functionality.
9. Keep frontend/backend modular.
10. Preserve official source files.
11. Preserve data provenance.
12. Never treat MOCK data as official.
13. Never treat AI-derived data as official.
14. Never invent FarmwiseAI datasets.
15. Never invent API credentials.
16. Never fabricate unavailable property/ownership information.
17. Use permitted data sources.
18. Keep Google Street View integration compliant.
19. Never scrape Street View.
20. Never bypass access controls.
21. Never circumvent API restrictions.
22. Verify Street View terms before implementing processing.
23. Do not hard-code unconfirmed AI model choices.
24. Test each development step.
25. Run appropriate lint/build/backend tests.
26. Add loading/error/no-data handling.
27. Keep secrets in environment variables.
28. Never commit passwords/API keys.
29. Do not expose backend/.env.
30. Keep the application runnable locally.
31. Avoid adding unnecessary dependencies.
32. Do not introduce Celery/Redis/Docker merely because they appear in the proposal.
33. Add infrastructure only when technically justified.
34. Maintain stable API interfaces where practical.
35. Document important new data sources.
36. Validate new official resources before importing.
37. Do not create unnecessary future database tables prematurely.
38. Keep AI estimates labelled as estimates.
39. Preserve confidence/evidence where applicable.
40. Commit completed stable milestones to Git.

---

# 55. GIT RULES

Repository root:

E:\FAIPROJECT

Repository already initialized and connected to GitHub.

Normal workflow:

git status
git add .
git commit -m "Describe completed change"
git push

Example future commits:

feat: integrate official FarmwiseAI study area

feat: add study street network

feat: integrate Street View context

feat: add building intelligence pipeline

feat: add urban asset detection

feat: add OCR observations

feat: add geospatial observation matching

Do not commit:

- backend/.env
- API credentials
- passwords
- backend/venv/
- frontend/node_modules/
- restricted datasets
- unnecessary generated files

---

# 56. FINAL PRODUCT BEHAVIOUR

Street Visuals 360 should behave as one connected application.

It must NOT become a set of disconnected AI demonstrations.

Final conceptual flow:

USER
        ↓
STREET VISUALS 360 FRONTEND
        ↓
OFFICIAL FARMWISEAI STUDY AREA
        ↓
~20 SELECTED STREETS / >=3 KM
        ↓
GIS + QUERY INTERACTION
        ↓
FASTAPI
        ↓
APPROVED STREET VIEW ACCESS
        ↓
USEFUL VIEW SELECTION
        ↓
SMALL VISION MODELS + OCR
        ↓
SELECTIVE VLM VERIFICATION
        ↓
BUILDING + URBAN ASSET OBSERVATIONS
        ↓
GEOSPATIAL ASSOCIATION
        ↓
DUPLICATE HANDLING
        ↓
POSTGIS
        ↓
REFERENCE DATA
        ↓
MATCHING / DISCREPANCY / CONFIDENCE
        ↓
NATURAL-LANGUAGE QUERY + ANALYTICS
        ↓
INTERACTIVE GIS
        ↓
DASHBOARD + CHARTS + TABLE
        ↓
EVIDENCE + HUMAN REVIEW
        ↓
OPTIONAL GEO-TAGGED PHOTO APPEAL
        ↓
OPTIONAL VOICE ASSISTANCE

---

# 57. FINAL PRODUCT PRINCIPLES

Street Visuals 360 must remain:

MODULAR

Official resources and independently sourced data can be integrated without rebuilding
the entire application.

TRACEABLE

Every important observation should retain provenance/evidence where practical.

COMPLIANT

Street View and external data must be used through permitted methods.

COST-AWARE

Use efficient models first and expensive models selectively.

CONFIDENCE-AWARE

Uncertain observations should be flagged rather than forced into confident results.

GEOSPATIAL

AI detections should become geographically meaningful observations.

INTERACTIVE

Map, queries, evidence, charts and results should work together.

REVIEWABLE

Government/authorized users should be able to inspect evidence before acting.

DATA-AWARE

Official/reference, FarmwiseAI-provided, independently sourced, mock and AI-derived
data must remain clearly distinguishable.

REALISTIC

Implement and validate the core Task 5 requirements before optional enhancements.

---

# 58. SOURCE-OF-TRUTH PRIORITY

When making development decisions, use this priority:

1. Latest official FarmwiseAI Task 5 requirements.
2. Official FarmwiseAI-provided resources.
3. Street Visuals 360 accepted proposal/objectives.
4. This PROJECT_CONTEXT.md.
5. Current verified implementation.
6. Technical implementation decisions made during development.

If a new official FarmwiseAI requirement conflicts with this document:

Do NOT silently change the project.

First:

- Inspect the new requirement.
- Identify the affected development steps.
- Preserve completed work where possible.
- Update PROJECT_CONTEXT.md.
- Then implement the required modification.

---

# 59. CURRENT SOURCE-OF-TRUTH SUMMARY

Official geographic source:

Study_area.geojson

Official study area:

Coimbatore
Ward 29
North Zone
Tamil Nadu

Official FarmwiseAI minimum:

~10 streets
>=2 km

Street Visuals 360 project target:

~20 streets
>=3 km
Residential + commercial mix

Completed:

Steps 1–4

Current:

Step 5 — Official Study Area Integration

Next after Step 5:

Step 6 — Road/Street Data Integration

Then:

Step 7 — ~20 Street / >=3 km Selection

Only after the geographic foundation is verified should Street View integration and
AI development proceed.

---

# 60. FINAL DEVELOPMENT INSTRUCTION

Do not attempt to implement the entire project in one change.

Development must proceed incrementally:

IMPLEMENT
    ↓
TEST
    ↓
VERIFY
    ↓
COMMIT
    ↓
MOVE TO NEXT STEP

The immediate next development task is:

STEP 5 — OFFICIAL STUDY AREA INTEGRATION

END OF PROJECT CONTEXT