"""
NEC Section 220.82 – Dwelling Unit Load Calculations
EVSE Sizing & Wire Sizing Engine

Covers:
  - Single-family dwelling unit load calculations (220.82)
  - Multifamily building demand factor analysis (220.84 / 220.86)
  - EVSE level determination (L1 / L2 / DCFC headroom)
  - Wire sizing to keep line resistance ≤ 150 mΩ
  - Upgrade pathways: new breaker, service upgrade, branch splitter
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


# ---------------------------------------------------------------------------
# Constants & NEC tables
# ---------------------------------------------------------------------------

# NEC 220.82(B): General load (3 VA/sq-ft) + small appliance + laundry
GENERAL_LOAD_VA_PER_SQFT = 3.0
SMALL_APPLIANCE_CIRCUITS_VA = 1500 * 2   # two 20A circuits
LAUNDRY_CIRCUIT_VA = 1500

# NEC 220.82(C): Heating/cooling: larger of H or AC, 100% of largest motor
# Demand factors per 220.82(B)
DEMAND_FACTOR_FIRST_10KVA = 1.00
DEMAND_FACTOR_REMAINDER = 0.40

# NEC Table 220.84 – Multifamily demand factors (# units → factor)
MF_DEMAND_TABLE = [
    (3,    0.45),
    (4,    0.44),
    (5,    0.43),
    (6,    0.42),
    (7,    0.41),
    (8,    0.40),
    (9,    0.39),
    (10,   0.38),
    (11,   0.37),
    (12,   0.36),
    (13,   0.35),
    (14,   0.34),
    (15,   0.33),
    (16,   0.32),
    (17,   0.31),
    (18,   0.30),
    (19,   0.29),
    (20,   0.28),
    (21,   0.26),
    (22,   0.25),
    (23,   0.24),
    (24,   0.23),
    (25,   0.22),
    (26,   0.21),
    (27,   0.21),
    (28,   0.20),
    (29,   0.20),
    (30,   0.20),
    (31,   0.19),
    (62,   0.18),
]

# Wire data: AWG → (resistance mΩ/ft at 75°C copper, ampacity 75°C copper in conduit)
# Source: NEC Table 9 (impedance) and Table 310.15(B)(16)
WIRE_TABLE = {
    "14": {"resistance_mohm_per_ft": 3.07,  "ampacity_a": 15},
    "12": {"resistance_mohm_per_ft": 1.93,  "ampacity_a": 20},
    "10": {"resistance_mohm_per_ft": 1.21,  "ampacity_a": 30},
    "8":  {"resistance_mohm_per_ft": 0.764, "ampacity_a": 50},
    "6":  {"resistance_mohm_per_ft": 0.481, "ampacity_a": 65},
    "4":  {"resistance_mohm_per_ft": 0.302, "ampacity_a": 85},
    "3":  {"resistance_mohm_per_ft": 0.240, "ampacity_a": 100},
    "2":  {"resistance_mohm_per_ft": 0.190, "ampacity_a": 115},
    "1":  {"resistance_mohm_per_ft": 0.151, "ampacity_a": 130},
    "1/0":{"resistance_mohm_per_ft": 0.120, "ampacity_a": 150},
    "2/0":{"resistance_mohm_per_ft": 0.0948,"ampacity_a": 175},
    "3/0":{"resistance_mohm_per_ft": 0.0752,"ampacity_a": 200},
    "4/0":{"resistance_mohm_per_ft": 0.0596,"ampacity_a": 230},
}

WIRE_ORDER = ["14","12","10","8","6","4","3","2","1","1/0","2/0","3/0","4/0"]

# Standard breaker sizes (amps)
STANDARD_BREAKERS = [15, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100, 125, 150, 175, 200, 225, 250, 300, 350, 400]

# EVSE levels
L1_MAX_AMPS = 16          # 120 V, 16 A continuous (NEC 625.42)
L2_MIN_AMPS = 16          # 240 V minimum for L2
L2_MAX_AMPS = 80          # 240 V, 80 A (100 A breaker at 80%)
DCFC_MIN_AMPS = 100       # 480 V+ DC fast charge starts around here

SYSTEM_VOLTAGE_L1 = 120
SYSTEM_VOLTAGE_L2 = 240

MAX_RESISTANCE_MOHM = 150.0   # target: ≤ 150 mΩ total line resistance


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

class DwellingType(str, Enum):
    SINGLE_FAMILY = "single_family"
    MULTIFAMILY = "multifamily"


@dataclass
class Appliance:
    name: str
    watts: float
    is_electric_heat: bool = False
    is_ac: bool = False
    is_motor: bool = False


@dataclass
class BreakerSlot:
    label: str
    amps: int
    voltage: int = 240   # 120 or 240
    in_use: bool = True
    is_spare: bool = False
    is_tandem: bool = False


@dataclass
class Panel:
    main_breaker_amps: int
    voltage: int = 240          # service voltage (240 single-phase typical)
    slots_total: int = 40
    breakers: list[BreakerSlot] = field(default_factory=list)

    @property
    def total_load_amps(self) -> float:
        total = 0.0
        for b in self.breakers:
            if b.in_use and not b.is_spare:
                if b.voltage == 240:
                    total += b.amps
                else:
                    total += b.amps / 2   # 120V circuits share one hot leg
        return total

    @property
    def spare_slots(self) -> int:
        return sum(1 for b in self.breakers if b.is_spare or not b.in_use)

    @property
    def used_slots(self) -> int:
        return sum(1 for b in self.breakers if b.in_use and not b.is_spare)


@dataclass
class DwellingUnit:
    """Represents one dwelling unit (house or apartment)."""
    sq_ft: float
    panel: Panel
    appliances: list[Appliance] = field(default_factory=list)
    has_electric_heat: bool = False
    has_ac: bool = False
    ac_watts: float = 0
    heat_watts: float = 0
    dwelling_type: DwellingType = DwellingType.SINGLE_FAMILY

    # Multifamily extras
    unit_id: Optional[str] = None


@dataclass
class MultifamilyBuilding:
    units: list[DwellingUnit]
    main_panel: Panel
    house_load_kva: float = 0    # common area / house loads


# ---------------------------------------------------------------------------
# NEC 220.82 single-unit load calculation
# ---------------------------------------------------------------------------

def calc_general_lighting_load(sq_ft: float) -> float:
    """220.82(B)(1) – 3 VA/sq-ft general lighting."""
    return sq_ft * GENERAL_LOAD_VA_PER_SQFT


def calc_small_appliance_laundry() -> float:
    """220.82(B)(2) – small appliance + laundry circuits."""
    return SMALL_APPLIANCE_CIRCUITS_VA + LAUNDRY_CIRCUIT_VA


def apply_demand_factor(total_va: float) -> float:
    """220.82(B) demand factors: 100% of first 10 kVA, 40% of remainder."""
    if total_va <= 10_000:
        return total_va * DEMAND_FACTOR_FIRST_10KVA
    return 10_000 + (total_va - 10_000) * DEMAND_FACTOR_REMAINDER


def calc_hvac_load(unit: DwellingUnit) -> float:
    """220.82(C) – use larger of heating or cooling (not both)."""
    heat = unit.heat_watts if unit.has_electric_heat else 0
    cool = unit.ac_watts if unit.has_ac else 0
    return max(heat, cool)


def calc_appliance_load(unit: DwellingUnit) -> float:
    """Sum nameplate VA of fixed appliances (dishwasher, dryer, range, etc.)."""
    return sum(a.watts for a in unit.appliances
               if not a.is_electric_heat and not a.is_ac)


def calc_unit_demand_va(unit: DwellingUnit) -> dict:
    """Full NEC 220.82 load calculation for one dwelling unit."""
    general = calc_general_lighting_load(unit.sq_ft)
    small_app = calc_small_appliance_laundry()
    appliances = calc_appliance_load(unit)

    subtotal = general + small_app + appliances
    demand = apply_demand_factor(subtotal)

    hvac = calc_hvac_load(unit)

    total_va = demand + hvac
    total_amps = total_va / unit.panel.voltage

    return {
        "general_lighting_va": round(general, 1),
        "small_appliance_laundry_va": round(small_app, 1),
        "fixed_appliances_va": round(appliances, 1),
        "subtotal_va": round(subtotal, 1),
        "demand_va": round(demand, 1),
        "hvac_va": round(hvac, 1),
        "total_demand_va": round(total_va, 1),
        "total_demand_amps": round(total_amps, 2),
    }


# ---------------------------------------------------------------------------
# Available capacity & EVSE sizing
# ---------------------------------------------------------------------------

def calc_available_capacity(unit: DwellingUnit) -> dict:
    """
    Determine available amps for new load after NEC 220.82 demand calc.
    Applies 80% rule to main breaker for continuous loads.
    """
    load = calc_unit_demand_va(unit)
    demand_amps = load["total_demand_amps"]

    main_amps = unit.panel.main_breaker_amps
    # NEC 220.82: service must accommodate calculated load
    # Available = (main breaker × 1.0) – calculated demand
    # For EVSE (continuous): breaker must be 125% of EVSE amps,
    # so available_for_evse = available / 1.25 per 625.42
    available_amps = main_amps - demand_amps
    available_for_evse_amps = available_amps / 1.25   # 625.42 continuous factor

    return {
        "main_breaker_amps": main_amps,
        "calculated_demand_amps": round(demand_amps, 2),
        "available_amps": round(available_amps, 2),
        "available_for_evse_amps": round(available_for_evse_amps, 2),
        "panel_spare_slots": unit.panel.spare_slots,
    }


def size_evse(unit: DwellingUnit) -> dict:
    """
    Recommend EVSE level and max charging amps.
    Returns L1, L2, or no-fit with details.
    """
    cap = calc_available_capacity(unit)
    avail = cap["available_for_evse_amps"]
    spare_slots = cap["panel_spare_slots"]

    results = {
        "available_for_evse_amps": round(avail, 2),
        "spare_slots": spare_slots,
        "l1_feasible": False,
        "l2_feasible": False,
        "recommended_level": None,
        "recommended_breaker_amps": None,
        "recommended_evse_amps": None,
        "max_l2_evse_amps": None,
        "notes": [],
    }

    if avail <= 0:
        results["notes"].append("No available capacity. Consider load management or service upgrade.")
        return results

    if spare_slots == 0:
        results["notes"].append("No spare panel slots. Tandem breaker or sub-panel required.")

    # L1: needs 20A breaker, 16A EVSE (120 V)
    if avail >= 16 and spare_slots >= 1:
        results["l1_feasible"] = True

    # L2: needs at least 20A breaker at 240V
    if avail >= 16 and spare_slots >= 1:
        # Max EVSE amps = floor to nearest standard breaker × 0.8
        max_breaker = _next_standard_breaker_below(avail)
        max_evse = int(max_breaker * 0.8)
        results["l2_feasible"] = True
        results["max_l2_evse_amps"] = max_evse
        results["recommended_level"] = "L2"
        results["recommended_breaker_amps"] = max_breaker
        results["recommended_evse_amps"] = max_evse
        results["notes"].append(
            f"L2 EVSE: install {max_breaker}A 240V breaker, EVSE rated {max_evse}A "
            f"({max_evse * SYSTEM_VOLTAGE_L2 / 1000:.1f} kW)."
        )
    elif results["l1_feasible"]:
        results["recommended_level"] = "L1"
        results["recommended_breaker_amps"] = 20
        results["recommended_evse_amps"] = 16
        results["notes"].append(
            "Only L1 feasible (120V, 16A, ~1.9 kW). Upgrade panel or manage loads for L2."
        )
    else:
        results["notes"].append("Insufficient capacity even for L1. Service upgrade required.")

    return results


def _next_standard_breaker_below(amps: float) -> int:
    """Largest standard breaker size that fits within available amps."""
    fit = [b for b in STANDARD_BREAKERS if b <= amps]
    return fit[-1] if fit else 0


# ---------------------------------------------------------------------------
# Wire sizing tool
# ---------------------------------------------------------------------------

def size_wire(
    evse_amps: int,
    run_length_ft: float,
    max_resistance_mohm: float = MAX_RESISTANCE_MOHM,
    voltage: int = SYSTEM_VOLTAGE_L2,
) -> dict:
    """
    Select minimum wire gauge so total round-trip resistance ≤ max_resistance_mohm.
    Also reports voltage drop at full load.

    Round-trip = 2 × one-way length for single-phase (hot + neutral/hot).
    """
    round_trip_ft = run_length_ft * 2
    # Required resistance per foot ≤ max_R / round_trip_ft
    required_r_per_ft = max_resistance_mohm / round_trip_ft

    selected_gauge = None
    selected_r = None
    selected_ampacity = None

    for gauge in WIRE_ORDER:
        data = WIRE_TABLE[gauge]
        if (data["resistance_mohm_per_ft"] <= required_r_per_ft
                and data["ampacity_a"] >= evse_amps):
            selected_gauge = gauge
            selected_r = data["resistance_mohm_per_ft"]
            selected_ampacity = data["ampacity_a"]
            break

    if selected_gauge is None:
        # Return largest available and flag it
        gauge = WIRE_ORDER[-1]
        data = WIRE_TABLE[gauge]
        selected_gauge = gauge
        selected_r = data["resistance_mohm_per_ft"]
        selected_ampacity = data["ampacity_a"]
        feasible = False
        note = (
            f"Even {gauge} AWG exceeds {max_resistance_mohm} mΩ at {run_length_ft} ft. "
            "Consider parallel conductors or reducing run length."
        )
    else:
        feasible = True
        note = None

    total_r_mohm = selected_r * round_trip_ft
    voltage_drop_v = (evse_amps * total_r_mohm) / 1000  # V = I × R (R in Ω)
    voltage_drop_pct = (voltage_drop_v / voltage) * 100

    return {
        "evse_amps": evse_amps,
        "run_length_ft": run_length_ft,
        "round_trip_ft": round_trip_ft,
        "recommended_awg": selected_gauge,
        "ampacity_a": selected_ampacity,
        "resistance_per_ft_mohm": round(selected_r, 4),
        "total_resistance_mohm": round(total_r_mohm, 2),
        "max_allowed_resistance_mohm": max_resistance_mohm,
        "voltage_drop_volts": round(voltage_drop_v, 2),
        "voltage_drop_pct": round(voltage_drop_pct, 2),
        "feasible": feasible,
        "note": note,
    }


# ---------------------------------------------------------------------------
# Multifamily building analysis
# ---------------------------------------------------------------------------

def mf_demand_factor(num_units: int) -> float:
    """NEC Table 220.84 demand factor for multifamily buildings."""
    if num_units <= 2:
        return 1.0
    factor = 0.18   # floor for 62+
    for (threshold, f) in MF_DEMAND_TABLE:
        if num_units <= threshold:
            return f
    return factor


def calc_building_demand(building: MultifamilyBuilding) -> dict:
    """
    NEC 220.84 whole-building demand calculation.
    Returns total demand, per-unit breakdown, and available capacity.
    """
    num_units = len(building.units)
    unit_demands = []
    total_unit_va = 0

    for unit in building.units:
        d = calc_unit_demand_va(unit)
        unit_demands.append({
            "unit_id": unit.unit_id or f"Unit-{len(unit_demands)+1}",
            **d
        })
        total_unit_va += d["total_demand_va"]

    factor = mf_demand_factor(num_units)
    diversified_unit_va = total_unit_va * factor
    house_va = building.house_load_kva * 1000
    total_building_va = diversified_unit_va + house_va

    main_kva = building.main_panel.main_breaker_amps * building.main_panel.voltage
    available_va = main_kva - total_building_va
    available_amps = available_va / building.main_panel.voltage

    return {
        "num_units": num_units,
        "demand_factor": factor,
        "total_unit_va_undiversified": round(total_unit_va, 1),
        "diversified_unit_va": round(diversified_unit_va, 1),
        "house_load_va": round(house_va, 1),
        "total_building_demand_va": round(total_building_va, 1),
        "main_panel_capacity_va": round(main_kva, 1),
        "available_va": round(available_va, 1),
        "available_amps": round(available_amps, 2),
        "unit_demands": unit_demands,
    }


# ---------------------------------------------------------------------------
# Upgrade pathway analysis
# ---------------------------------------------------------------------------

def analyze_upgrade_pathways(
    building: MultifamilyBuilding,
    evse_amps_per_unit: int,
    units_to_serve: int,
    voltage: int = SYSTEM_VOLTAGE_L2,
) -> dict:
    """
    Determine how many EVSE circuits can be added and what upgrades enable more.
    Three pathways:
      A) Add breakers to main panel (if slots/capacity exist)
      B) Service upgrade (increase main breaker)
      C) Branch splitter / load sharing on existing unit circuits
    """
    bldg_demand = calc_building_demand(building)
    avail_amps = bldg_demand["available_amps"]
    main_amps = building.main_panel.main_breaker_amps
    spare_slots = building.main_panel.spare_slots

    # Each EVSE needs breaker_amps = evse_amps / 0.8 (continuous)
    breaker_per_evse = _next_standard_breaker_above(evse_amps_per_unit / 0.8)
    load_per_evse_amps = evse_amps_per_unit  # demand (EVSE is continuous)

    # A) Direct new breakers
    max_by_capacity = int(avail_amps / load_per_evse_amps)
    max_by_slots = spare_slots // 2  # 240V circuits take 2 slots
    max_direct = min(max_by_capacity, max_by_slots)

    # B) Service upgrade
    upgrade_sizes = [s for s in [200, 320, 400, 600, 800, 1200] if s > main_amps]
    upgrade_options = []
    for new_main in upgrade_sizes[:3]:
        extra_amps = (new_main - main_amps)
        additional_evse = int(extra_amps / load_per_evse_amps)
        upgrade_options.append({
            "new_main_amps": new_main,
            "additional_evse_circuits": additional_evse,
            "total_evse_possible": max_direct + additional_evse,
        })

    # C) Branch splitter / load-share tapping spare unit capacity
    # Find units with unused breaker headroom
    splitter_candidates = []
    for unit in building.units:
        unit_cap = calc_available_capacity(unit)
        unit_avail = unit_cap["available_for_evse_amps"]
        if unit_avail >= evse_amps_per_unit:
            splitter_candidates.append({
                "unit_id": unit.unit_id or "?",
                "available_amps": round(unit_avail, 1),
                "can_support_evse_amps": int(unit_avail),
            })

    gap = units_to_serve - max_direct
    shortfall = max(0, gap)

    return {
        "requested_evse_circuits": units_to_serve,
        "evse_amps_each": evse_amps_per_unit,
        "breaker_per_evse_amps": breaker_per_evse,
        "pathway_A_direct": {
            "max_by_capacity": max_by_capacity,
            "max_by_spare_slots": max_by_slots,
            "achievable_without_upgrade": max_direct,
            "shortfall": shortfall,
        },
        "pathway_B_service_upgrade": upgrade_options,
        "pathway_C_branch_splitter": {
            "candidate_units": splitter_candidates,
            "eligible_unit_count": len(splitter_candidates),
            "note": (
                "Branch splitters tap into unit sub-panels with excess capacity. "
                "Requires load management relay to prevent overload."
            ),
        },
    }


def _next_standard_breaker_above(amps: float) -> int:
    """Smallest standard breaker at or above the given amperage."""
    for b in STANDARD_BREAKERS:
        if b >= amps:
            return b
    return STANDARD_BREAKERS[-1]
