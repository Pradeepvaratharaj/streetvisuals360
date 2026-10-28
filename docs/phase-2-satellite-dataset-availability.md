# Phase 2 - Satellite Dataset Availability Verification

Verified on 2026-10-28 using Google Earth Engine project
`streetvisuals360`. The verification used metadata, collection counts, and
aggregate properties only. It did not download imagery, export assets, create
tasks, or start a large-scale analysis.

## Earth Engine and study area

- Backend connection probe: `connected`.
- Authentication and project configuration: present.
- Authoritative boundary: `backend/data/Study_area.geojson`.
- Declared CRS: OGC CRS84, longitude/latitude axis order; equivalent spatial
  reference used by the database is EPSG:4326.
- Geometry: valid `MultiPolygon`.
- Bounds: 76.9699357393911, 11.0272567508565 to
  76.9867534456764, 11.0378806771859.
- PostGIS geodesic area: 1,124,093.45 square metres.

## Live availability results

| Dataset | Verified study-area result | Resolution and dates | Access and license | Rooftop identification | Existing solar panels | Potential empty space | Detailed land use |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Sentinel-2 Level-2A Surface Reflectance (`COPERNICUS/S2_SR_HARMONIZED`) | 611 intersecting images | 10 m RGB/NIR, 20 m and 60 m auxiliary bands. Local image dates 2016-12-25 to 2026-10-24. The catalog describes harmonized L2A availability from 2017-03-28 and warns that early L2 coverage was not global. | Copernicus Sentinel Data Terms; source attribution is required for distributed or modified products. | No. Individual Coimbatore rooftops are commonly smaller than, or span only a few, 10 m pixels. | No. Individual panels cannot be resolved reliably. | Yes, as supporting 10 m evidence with buildings and roads removed and uncertainty retained. | Supporting evidence only. It cannot independently distinguish residential, commercial, institutional, or mixed use. |
| Dynamic World V1 (`GOOGLE/DYNAMICWORLD/V1`) | 316 intersecting images | 10 m class probabilities. Local image dates 2015-09-22 to 2026-09-29. | CC BY 4.0 with Dynamic World attribution; contains modified Copernicus data. | No. | No. | Yes. Use class probabilities and temporal compositing; do not convert every 10 m pixel into a legal-vacancy claim. | Supporting land-cover evidence only. Its classes are not the requested municipal land-use classes. |
| Open Buildings V3 (`GOOGLE/Research/open-buildings/v3/polygons`) | 3,691 footprints, confidence 0.6501 to 0.9471, aggregate source area 446,213.32 m2 | May 2023 inference snapshot. Footprints were derived by the publisher from 50 cm imagery, but that source imagery is not supplied by this Earth Engine collection. | CC BY 4.0. | Yes, as approximate rooftop locations only. The polygons are building footprints, not verified roof boundaries. | No. The collection contains no pixels or installed-panel labels. | Yes, as an occupied-area exclusion mask. | No building type or land-use attributes are supplied. |
| Existing PostGIS Open Buildings import | Exact match to the Earth Engine result: 3,691 valid footprints, the same area and confidence range, and zero exact duplicate geometries | Imported 2026-10-26 from `open-buildings-3bb`. | Preserve Open Buildings attribution and source metadata. | Same approximate-footprint use as above. | No. | Occupied-area exclusion mask. | No independent land-use evidence. |
| Existing PostGIS OSM snapshot | 2,183 valid, uniquely identified building features | Snapshot 2026-10-26. | OpenStreetMap data is ODbL and requires attribution. | Approximate footprint support; completeness varies. | No. | Occupied-area exclusion mask. | OSM tags may support classifications where present, but missing tags must remain unknown. |
| Planet SkySat Public Ortho RGB | Zero intersecting images | Approximately 0.8 m; public collection dates 2014-07-03 to 2016-12-24. | CC BY 4.0. Event/project-specific public coverage. | No local coverage. | No local coverage. At this scale, only sufficiently large and clear arrays would be candidates even where imagery exists. | No local coverage. | No local coverage. |
| Planet SkySat Public Ortho Multispectral | Zero intersecting images | 2 m multispectral and 0.8 m panchromatic; 2014-07-03 to 2016-12-24. | CC BY 4.0. Event/project-specific public coverage. | No local coverage. | No local coverage. | No local coverage. | No local coverage. |
| USDA NAIP | Zero intersecting images | 1 m; catalog dates 2002-06-15 to 2023-11-17. | US public aerial program; appropriate credit requested. | Not applicable: United States coverage only. | Not applicable. | Not applicable. | Not applicable. |
| Planet NICFI Asia basemaps | The current Earth Engine identity cannot access the collection. | 4.77 m monthly/biannual mosaics; catalog dates 2015-12-01 onward. | Separate sign-up; restricted to eligible non-commercial tropical-forest purposes under the Planet/NICFI agreement. | Too coarse for reliable rooftop boundaries. | Too coarse for individual panel detection. | Could only be supporting evidence if access and intended use were authorized. | Supporting broad land-cover evidence only. |

## High-resolution imagery conclusion

No Earth Engine imagery that is both accessible to the current project, covers
the official Coimbatore study area, has suitable spatial resolution, and has
verified permissions for rooftop solar-panel detection was found.

The 50 cm source imagery used to create Open Buildings is not exposed through
the Open Buildings FeatureCollection. Google Maps satellite basemap tiles must
not be extracted for model training or inference. Therefore the truthful solar
status for an Earth Engine-only workflow is `imagery_unavailable` or
`not_analyzed`; no positive or negative panel detections should be generated.

Google Solar API is a separate integration. Its documentation describes
0.1-0.25 m imagery-derived products and a detected-arrays coverage layer, but
coverage at a specific building is approximate until an authorized Solar API
request succeeds. The existing Street Visuals 360 Solar API workflow models
rooftop potential and explicitly does not confirm installed panels.

## Recommended next phase

Proceed with Phase 3, building rooftop identification, using the already
verified Open Buildings and OSM footprints as approximate rooftop locations.
Reconcile the two sources, retain both source geometries, associate the unified
inventory with nearby streets, and expose reviewable matched/open-only/OSM-only
records. Do not wait for panel imagery to implement this evidence-backed
inventory.

After the rooftop inventory is stable, Phase 4 can use Dynamic World and
Sentinel-2 only for conservative potential-open-space candidates at 10 m scale,
subtracting buildings and roads and preserving uncertainty. Solar-panel
detection should remain deferred until suitable licensed high-resolution
imagery or verified Solar API detected-array coverage is explicitly authorized.

## Authoritative references

- Earth Engine authentication: https://developers.google.com/earth-engine/guides/auth
- Sentinel-2 L2A Harmonized: https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED
- Dynamic World V1: https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_DYNAMICWORLD_V1
- Open Buildings V3: https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_Research_open-buildings_v3_polygons
- SkySat public RGB: https://developers.google.com/earth-engine/datasets/catalog/SKYSAT_GEN-A_PUBLIC_ORTHO_RGB
- SkySat public multispectral: https://developers.google.com/earth-engine/datasets/catalog/SKYSAT_GEN-A_PUBLIC_ORTHO_MULTISPECTRAL
- Planet NICFI Asia: https://developers.google.com/earth-engine/datasets/catalog/projects_planet-nicfi_assets_basemaps_asia
- NAIP: https://developers.google.com/earth-engine/datasets/catalog/USDA_NAIP_DOQQ
- OpenStreetMap license: https://www.openstreetmap.org/copyright
- Google Solar API coverage: https://developers.google.com/maps/documentation/solar/coverage
