# Google Solar API Existing-PV Investigation

Verified on 2026-10-28 for Google Cloud project `streetvisuals360`.
No real building was queried. One deliberately invalid request without a
location was used to validate endpoint/key acceptance; it returned HTTP 400
`INVALID_ARGUMENT` and was not a successful billable Building Insights event.

## Executive result

| Question | Result |
| --- | --- |
| Solar API enabled | **YES, operationally verified.** The configured backend key reached `solar.googleapis.com` and was accepted far enough to return an argument-validation error. Two existing completed project scans also contain 30 prior Building Insights attempts. Direct Service Usage inspection was unavailable because the authenticated Google identity lacks `serviceusage.services.get`. |
| Backend credentials configured | **YES.** A server-side key is present. It is not exposed to the frontend. The current implementation reuses `GOOGLE_STREETVIEW_API_KEY`; a separately restricted `GOOGLE_SOLAR_API_KEY` is recommended before production use. |
| Billing enabled | **Not independently confirmed in this investigation.** Cloud Billing metadata returned `PERMISSION_DENIED`. Prior successful scans strongly indicate billing was enabled on 2026-10-27, but an authorized Billing Viewer should confirm current status in Cloud Console. |
| Existing-array detection supported | **YES.** `additionalInsights=DETECTED_ARRAYS` is generally available and returns `detectedArrays.detectionStatus` plus `latestCaptureDate` when data is available. |
| Coimbatore Building Insights coverage | **YES at BASE quality, approximately.** The official 2026-05-06 BASE coverage GeoJSON intersects the complete official study area. HIGH and MEDIUM coverage do not intersect it. Exact building availability still depends on the endpoint response. |
| Coimbatore Detected Arrays coverage | **NO in the published coverage metadata.** The official 2026-05-06 Detected Arrays coverage GeoJSON does not intersect any part of the official study-area polygon. |
| Intended municipal PV-inventory use permitted | **Not confirmed and appears outside the current permitted-use clause.** Current Solar API terms limit use to energy-system feasibility, design/installation, or defined downstream transactions. |
| Five-building pilot performed | **NO.** It was stopped before billable calls because detected-array coverage is absent and intended-use permission is not established. |
| Actual cost from this investigation | **USD 0 expected.** No successful Building Insights request was made. |

## API behavior and correct interpretation

The request format is:

```text
GET https://solar.googleapis.com/v1/buildingInsights:findClosest
  ?location.latitude=...
  &location.longitude=...
  &additionalInsights=DETECTED_ARRAYS
  &requiredQuality=BASE
  &key=BACKEND_ONLY_KEY
```

The supported detection values are:

- `DETECTION_STATUS_ARRAYS_DETECTED`: classify as `DETECTED`.
- `DETECTION_STATUS_NO_ARRAYS_DETECTED`: classify as `NOT_DETECTED`, while
  preserving capture date and Google provenance.
- `DETECTION_STATUS_DATA_UNAVAILABLE`: classify as `COVERAGE_UNAVAILABLE`.
- `DETECTION_STATUS_UNSPECIFIED`, missing `detectedArrays`, or an inconclusive
  response: classify as `UNKNOWN`.
- No request: `NOT_ANALYZED`.
- Request failure: `API_ERROR`.

The ordinary `solarPotential.solarPanels` and `solarPanelConfigs` fields are
modeled possible panel placements. They are not existing installed panels and
must never be converted into `DETECTED` observations.

## Published coverage verification

The official coverage files were loaded in memory and spatially intersected
with the authoritative FarmWiseAI polygon, not its bounding box.

| Google coverage file, dated 2026-05-06 | Study-area intersection |
| --- | --- |
| BASE imagery quality | Yes |
| MEDIUM imagery quality | No |
| HIGH imagery quality | No |
| Detected Arrays | No |

Google states that coverage polygons are approximate and a request can still
return 404 near coverage boundaries. Here, however, the entire official study
area lies outside the published Detected Arrays polygon, so a five-call pilot
is not justified merely to reconfirm absent published coverage.

## Prepared pilot buildings - no Solar calls made

Five real Open Buildings records were selected deterministically from the
1,531 footprints of at least 100 square metres, using the existing spatial
farthest-point strategy. Point-on-surface coordinates were used so every query
point lies within its footprint.

| Building ID | Latitude | Longitude | Approx. footprint area m2 | Open Buildings confidence |
| --- | ---: | ---: | ---: | ---: |
| 2612 | 11.0326579 | 76.9785518 | 220.2 | 0.7398 |
| 3552 | 11.0373236 | 76.9838836 | 899.0 | 0.9016 |
| 1637 | 11.0280633 | 76.9734050 | 156.8 | 0.7735 |
| 1732 | 11.0346331 | 76.9713312 | 169.7 | 0.8060 |
| 2411 | 11.0329371 | 76.9862402 | 165.2 | 0.8257 |

These candidates are outside the published Detected Arrays coverage polygon.
They remain `NOT_ANALYZED`; they have not been assigned negative solar status.

## Building association requirements

If a future, contractually permitted pilot is run, each response must be
matched conservatively:

1. Preserve the requested Open Buildings ID and input point.
2. Store the returned `buildings/{place_id}` identifier separately.
3. Compare the response `center` and `boundingBox` with the requested polygon.
4. Require the returned bounding box to intersect the intended footprint and
   the returned center to be spatially reasonable for it.
5. Check whether the returned bounding box intersects multiple local
   footprints; if so, mark the association for review.
6. Never substitute the Solar API building identity for the original Open
   Buildings or OSM identifier.

The endpoint returns the closest Google-classified building and can choose
arbitrarily when two buildings are equally distant, so input proximity alone
is not sufficient proof of identity.

## Pricing and quotas

Building Insights charges only for successful requests. `NOT_FOUND` responses
are not billed, although they count against usage limits.

- Global pricing: first 10,000 monthly events at no cost; next tier USD 10 per
  1,000 events. Five successful calls after exhausting the free cap would be
  approximately USD 0.05.
- India pricing: first 70,000 monthly events at no cost; next tier USD 4 per
  1,000 events. Five successful calls after exhausting the free cap would be
  approximately USD 0.02.
- The applicable schedule depends on the billing-account address and current
  monthly usage. Both are unavailable to the current OAuth identity.
- Documented maximum quota is 600 queries per minute. A five-call pilot needs
  no quota increase.

## Terms, caching, and display findings

The current non-EEA Service Specific Terms permit Solar API use only for:

1. determining feasibility of installing energy systems for a particular
   address or geographic area;
2. designing or installing an energy system; or
3. a defined downstream transaction.

A general municipal inventory of already-installed PV arrays is not listed.
Written confirmation from Google or applicable contract counsel is required
before using Detected Arrays for that purpose.

Solar Building Insights and Data Layers may be cached for no more than 30
consecutive calendar days unless incorporated into fixed media for an allowed
downstream transaction. The existing persistent Solar Potential tables do not
currently implement a 30-day deletion policy, so they should not be extended
to Detected Arrays without a retention design.

If Solar data is displayed, current documentation requires visible Google Maps
attribution and the relevant Solar attribution. Solar data shown on a map must
follow the Google Maps display requirements. The Satellite Intelligence module
already forces the Google map renderer, but its final attribution and retention
behavior still need a compliance review.

## Recommendation

Do not run the five-building Detected Arrays pilot now.

Proceed only if both conditions become true:

1. Google confirms that municipal existing-PV inventory is permitted for this
   project; and
2. the official Detected Arrays coverage expands to Coimbatore, or Google
   confirms usable building-level coverage despite the published polygon.

Until then, retain every building as `NOT_ANALYZED`. Keep the existing modeled
Solar Potential feature conceptually separate from installed-PV detection.

## Official references

- Building Insights and Detected Arrays:
  https://developers.google.com/maps/documentation/solar/building-insights
- REST schema and detection statuses:
  https://developers.google.com/maps/documentation/solar/reference/rest/v1/buildingInsights/findClosest
- Coverage and coverage GeoJSON files:
  https://developers.google.com/maps/documentation/solar/coverage
- Usage, billing, and quotas:
  https://developers.google.com/maps/documentation/solar/usage-and-billing
- Global pricing:
  https://developers.google.com/maps/billing-and-pricing/pricing
- India pricing:
  https://developers.google.com/maps/billing-and-pricing/pricing-india
- Solar policies and attribution:
  https://developers.google.com/maps/documentation/solar/policies
- Current Service Specific Terms, Solar API section:
  https://cloud.google.com/maps-platform/terms/maps-service-terms
