import psycopg
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from services.road_service import (
    get_analysis_street_summary,
    get_logical_corridors_collection,
    get_nearby_parcels,
    get_road,
    get_road_report_labels,
    get_road_report_solar_counts,
    get_roads_collection,
    update_road_selection,
)
from services.corridor_identity_service import (
    get_corridor_identities,
    resolve_corridor_identities,
)

router = APIRouter(prefix="/roads", tags=["roads"])


class RoadSelectionUpdate(BaseModel):
    selected_for_analysis: bool


class RoadReportSolarBuilding(BaseModel):
    latitude: float
    longitude: float


class RoadReportDataRequest(BaseModel):
    road_ids: list[int]
    solar_buildings: list[RoadReportSolarBuilding] = Field(default_factory=list)


def _unavailable(error: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail="Road data is unavailable")


@router.get("")
def get_roads():
    try:
        return get_roads_collection()
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.get("/selected")
def get_selected_roads():
    try:
        return get_roads_collection(selected_only=True)
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.get("/summary")
def get_road_summary():
    try:
        return get_analysis_street_summary()
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.get("/corridors")
def get_logical_corridors():
    try:
        return get_logical_corridors_collection()
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.get("/corridor-identities")
def get_corridor_identity_records():
    try:
        return {"identities": list(get_corridor_identities().values())}
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.post("/report-data")
def get_road_report_data_records(request: RoadReportDataRequest):
    try:
        return {
            "labels": get_road_report_labels(request.road_ids),
            "solar_counts": get_road_report_solar_counts(
                request.road_ids,
                [
                    {
                        "latitude": building.latitude,
                        "longitude": building.longitude,
                    }
                    for building in request.solar_buildings
                ],
            ),
        }
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error


@router.post("/corridor-identities/resolve")
def resolve_corridor_identity_records():
    try:
        return resolve_corridor_identities()
    except (psycopg.Error, OSError, RuntimeError, ValueError) as error:
        raise _unavailable(error) from error


@router.get("/{road_id}")
def get_road_by_id(road_id: int):
    try:
        road = get_road(road_id)
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error
    if road is None:
        raise HTTPException(status_code=404, detail="Road not found")
    return road


@router.patch("/{road_id}/selection")
def set_road_selection(road_id: int, update: RoadSelectionUpdate):
    try:
        road = update_road_selection(road_id, update.selected_for_analysis)
        summary = get_analysis_street_summary() if road else None
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error
    if road is None:
        raise HTTPException(status_code=404, detail="Road not found")
    return {"road": road, "summary": summary}


@router.get("/{road_id}/nearby-parcels")
def get_road_parcels(
    road_id: int,
    distance_m: float = Query(default=50, gt=0, le=500),
):
    try:
        parcels = get_nearby_parcels(road_id, distance_m)
    except (psycopg.Error, OSError, ValueError) as error:
        raise _unavailable(error) from error
    if parcels is None:
        raise HTTPException(status_code=404, detail="Road not found")
    return parcels
