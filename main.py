"""
EVSE Load Calculator – FastAPI Server
Endpoints for NEC 220.82 calculations, wire sizing, and building analysis.

Run:
    pip install fastapi uvicorn
    uvicorn main:app --reload --port 8000
"""

from __future__ import annotations
from typing import Optional, List
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from nec_220_82 import (
    DwellingUnit, DwellingType, Panel, BreakerSlot, Appliance,
    MultifamilyBuilding,
    calc_unit_demand_va, calc_available_capacity, size_evse,
    size_wire, calc_building_demand, analyze_upgrade_pathways,
)

app = FastAPI(
    title="EVSE Load Calculator API",
    description="NEC 220.82 dwelling load calculations and EVSE sizing",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class ApplianceIn(BaseModel):
    name: str
    watts: float
    is_electric_heat: bool = False
    is_ac: bool = False
    is_motor: bool = False


class BreakerIn(BaseModel):
    label: str
    amps: int
    voltage: int = 240
    in_use: bool = True
    is_spare: bool = False
    is_tandem: bool = False


class PanelIn(BaseModel):
    main_breaker_amps: int = Field(..., ge=60, le=1200)
    voltage: int = Field(240, description="Service voltage")
    slots_total: int = Field(40, ge=10, le=200)
    breakers: List[BreakerIn] = Field(default_factory=list)


class UnitIn(BaseModel):
    sq_ft: float = Field(..., gt=0)
    panel: PanelIn
    appliances: List[ApplianceIn] = Field(default_factory=list)
    has_electric_heat: bool = False
    has_ac: bool = False
    ac_watts: float = 0
    heat_watts: float = 0
    unit_id: Optional[str] = None
    dwelling_type: str = "single_family"


class SingleFamilyCalcRequest(BaseModel):
    unit: UnitIn


class WireSizeRequest(BaseModel):
    evse_amps: int = Field(..., ge=8, le=200)
    run_length_ft: float = Field(..., gt=0)
    max_resistance_mohm: float = Field(150.0, gt=0)
    voltage: int = Field(240, description="Circuit voltage")


class MultifamilyBuildingIn(BaseModel):
    units: List[UnitIn]
    main_panel: PanelIn
    house_load_kva: float = Field(0, ge=0)


class UpgradePathwayRequest(BaseModel):
    building: MultifamilyBuildingIn
    evse_amps_per_unit: int = Field(..., ge=16, le=80)
    units_to_serve: int = Field(..., ge=1)
    voltage: int = 240


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _panel_from_in(p: PanelIn) -> Panel:
    breakers = [
        BreakerSlot(
            label=b.label, amps=b.amps, voltage=b.voltage,
            in_use=b.in_use, is_spare=b.is_spare, is_tandem=b.is_tandem
        )
        for b in p.breakers
    ]
    return Panel(
        main_breaker_amps=p.main_breaker_amps,
        voltage=p.voltage,
        slots_total=p.slots_total,
        breakers=breakers,
    )


def _unit_from_in(u: UnitIn) -> DwellingUnit:
    panel = _panel_from_in(u.panel)
    appliances = [
        Appliance(
            name=a.name, watts=a.watts,
            is_electric_heat=a.is_electric_heat,
            is_ac=a.is_ac, is_motor=a.is_motor
        )
        for a in u.appliances
    ]
    return DwellingUnit(
        sq_ft=u.sq_ft,
        panel=panel,
        appliances=appliances,
        has_electric_heat=u.has_electric_heat,
        has_ac=u.has_ac,
        ac_watts=u.ac_watts,
        heat_watts=u.heat_watts,
        unit_id=u.unit_id,
        dwelling_type=DwellingType(u.dwelling_type),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
def root():
    return {
        "service": "EVSE Load Calculator",
        "nec_section": "220.82",
        "version": "1.0.0",
        "endpoints": [
            "/calc/unit-demand",
            "/calc/available-capacity",
            "/calc/size-evse",
            "/calc/size-wire",
            "/calc/building-demand",
            "/calc/upgrade-pathways",
        ],
    }


@app.post("/calc/unit-demand")
def unit_demand(req: SingleFamilyCalcRequest):
    """NEC 220.82 full demand calculation for one dwelling unit."""
    try:
        unit = _unit_from_in(req.unit)
        return calc_unit_demand_va(unit)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/calc/available-capacity")
def available_capacity(req: SingleFamilyCalcRequest):
    """Return available amps after demand calculation."""
    try:
        unit = _unit_from_in(req.unit)
        return calc_available_capacity(unit)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/calc/size-evse")
def size_evse_endpoint(req: SingleFamilyCalcRequest):
    """Recommend EVSE level (L1/L2) and breaker size."""
    try:
        unit = _unit_from_in(req.unit)
        demand = calc_unit_demand_va(unit)
        capacity = calc_available_capacity(unit)
        evse = size_evse(unit)
        return {
            "demand": demand,
            "capacity": capacity,
            "evse_recommendation": evse,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/calc/size-wire")
def size_wire_endpoint(req: WireSizeRequest):
    """Select wire gauge to keep line resistance ≤ max_resistance_mohm."""
    try:
        return size_wire(
            evse_amps=req.evse_amps,
            run_length_ft=req.run_length_ft,
            max_resistance_mohm=req.max_resistance_mohm,
            voltage=req.voltage,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/calc/building-demand")
def building_demand(req: MultifamilyBuildingIn):
    """NEC 220.84 multifamily building demand and available capacity."""
    try:
        units = [_unit_from_in(u) for u in req.units]
        main_panel = _panel_from_in(req.main_panel)
        building = MultifamilyBuilding(
            units=units,
            main_panel=main_panel,
            house_load_kva=req.house_load_kva,
        )
        return calc_building_demand(building)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/calc/upgrade-pathways")
def upgrade_pathways(req: UpgradePathwayRequest):
    """Analyze three upgrade pathways for adding EVSE circuits to a multifamily building."""
    try:
        units = [_unit_from_in(u) for u in req.building.units]
        main_panel = _panel_from_in(req.building.main_panel)
        building = MultifamilyBuilding(
            units=units,
            main_panel=main_panel,
            house_load_kva=req.building.house_load_kva,
        )
        return analyze_upgrade_pathways(
            building=building,
            evse_amps_per_unit=req.evse_amps_per_unit,
            units_to_serve=req.units_to_serve,
            voltage=req.voltage,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
