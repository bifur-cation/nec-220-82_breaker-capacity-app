#!/usr/bin/env python3
"""
EVSE Load Calculator – Command-Line Client
Communicates with the FastAPI server at BASE_URL.

Usage:
    python client/cli.py single-family
    python client/cli.py wire-size
    python client/cli.py multifamily
    python client/cli.py upgrade

Requirements:
    pip install requests rich
"""

from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import argparse
import requests
from typing import Optional

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.prompt import Prompt, IntPrompt, FloatPrompt, Confirm
    from rich import box
    RICH = True
except ImportError:
    RICH = False
    print("Tip: install 'rich' for a prettier CLI experience (pip install rich)")

BASE_URL = os.environ.get("EVSE_SERVER_URL", "http://localhost:8000")
console = Console() if RICH else None


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def post(endpoint: str, payload: dict) -> dict:
    url = f"{BASE_URL}{endpoint}"
    try:
        r = requests.post(url, json=payload, timeout=15)
        r.raise_for_status()
        return r.json()
    except requests.ConnectionError:
        _err(f"Cannot connect to server at {BASE_URL}. Is it running?")
        sys.exit(1)
    except requests.HTTPError as e:
        _err(f"Server error {r.status_code}: {r.text}")
        sys.exit(1)


def get(endpoint: str) -> dict:
    url = f"{BASE_URL}{endpoint}"
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return r.json()
    except requests.ConnectionError:
        _err(f"Cannot connect to server at {BASE_URL}.")
        sys.exit(1)


def _err(msg: str):
    if RICH:
        console.print(f"[bold red]ERROR:[/bold red] {msg}")
    else:
        print(f"ERROR: {msg}")


def _print_json(data: dict):
    if RICH:
        console.print_json(json.dumps(data))
    else:
        print(json.dumps(data, indent=2))


def _header(title: str):
    if RICH:
        console.rule(f"[bold cyan]{title}[/bold cyan]")
    else:
        print(f"\n{'='*60}\n{title}\n{'='*60}")


# ---------------------------------------------------------------------------
# Input builders (interactive prompts)
# ---------------------------------------------------------------------------

def _prompt(label: str, default: str = "") -> str:
    if RICH:
        return Prompt.ask(label, default=default)
    val = input(f"{label} [{default}]: ").strip()
    return val if val else default


def _prompt_int(label: str, default: int) -> int:
    if RICH:
        return IntPrompt.ask(label, default=default)
    val = input(f"{label} [{default}]: ").strip()
    return int(val) if val else default


def _prompt_float(label: str, default: float) -> float:
    if RICH:
        return FloatPrompt.ask(label, default=default)
    val = input(f"{label} [{default}]: ").strip()
    return float(val) if val else default


def _prompt_bool(label: str, default: bool = False) -> bool:
    if RICH:
        return Confirm.ask(label, default=default)
    val = input(f"{label} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    if not val:
        return default
    return val in ("y", "yes")


def _collect_breakers() -> list:
    breakers = []
    if RICH:
        console.print("\n[bold]Enter breaker details[/bold] (blank label to stop):")
    else:
        print("\nEnter breaker details (blank label to stop):")

    common = [
        ("Range/Oven", 50, 240), ("Dryer", 30, 240), ("HVAC", 40, 240),
        ("Water Heater", 30, 240), ("Dishwasher", 20, 120), ("Washer", 20, 120),
        ("Lighting", 15, 120), ("Recept. 1", 20, 120), ("Recept. 2", 20, 120),
    ]
    if _prompt_bool("Use common residential breaker set as starting point?", True):
        for label, amps, volts in common:
            breakers.append({
                "label": label, "amps": amps, "voltage": volts,
                "in_use": True, "is_spare": False, "is_tandem": False
            })
        if RICH:
            console.print(f"[green]Added {len(breakers)} common breakers.[/green]")
        else:
            print(f"Added {len(breakers)} common breakers.")

    while True:
        label = _prompt("\nBreaker label (or Enter to finish)", "")
        if not label:
            break
        amps = _prompt_int("  Amps", 20)
        voltage = _prompt_int("  Voltage (120/240)", 240)
        in_use = _prompt_bool("  In use?", True)
        is_spare = _prompt_bool("  Mark as spare slot?", False)
        breakers.append({
            "label": label, "amps": amps, "voltage": voltage,
            "in_use": in_use, "is_spare": is_spare, "is_tandem": False
        })

    # Ask for spare slots count
    spare_count = _prompt_int("How many additional spare/empty slots does the panel have?", 2)
    for i in range(spare_count):
        breakers.append({
            "label": f"Spare {i+1}", "amps": 0, "voltage": 240,
            "in_use": False, "is_spare": True, "is_tandem": False
        })
    return breakers


def _collect_appliances() -> list:
    appliances = []
    print()
    if _prompt_bool("Add fixed appliances (water heater, dryer, etc.)?", False):
        print("Enter appliances (blank name to stop):")
        while True:
            name = _prompt("  Appliance name", "")
            if not name:
                break
            watts = _prompt_float("  Watts", 1000)
            appliances.append({"name": name, "watts": watts,
                                "is_electric_heat": False, "is_ac": False, "is_motor": False})
    return appliances


def _build_unit_payload(unit_id: Optional[str] = None) -> dict:
    sq_ft = _prompt_float("Square footage of dwelling unit", 1500)
    main_amps = _prompt_int("Main breaker / panel amperage", 200)
    slots = _prompt_int("Total panel slots", 40)
    breakers = _collect_breakers()

    has_heat = _prompt_bool("Electric heat (not gas)?", False)
    heat_watts = _prompt_float("  Electric heat watts", 10000) if has_heat else 0
    has_ac = _prompt_bool("Central air conditioning?", True)
    ac_watts = _prompt_float("  AC nameplate watts", 5000) if has_ac else 0

    appliances = _collect_appliances()

    return {
        "unit_id": unit_id,
        "sq_ft": sq_ft,
        "panel": {
            "main_breaker_amps": main_amps,
            "voltage": 240,
            "slots_total": slots,
            "breakers": breakers,
        },
        "has_electric_heat": has_heat,
        "heat_watts": heat_watts,
        "has_ac": has_ac,
        "ac_watts": ac_watts,
        "appliances": appliances,
        "dwelling_type": "single_family",
    }


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def _show_evse_result(result: dict):
    demand = result["demand"]
    cap = result["capacity"]
    evse = result["evse_recommendation"]

    if RICH:
        # Demand table
        t = Table(title="NEC 220.82 Load Calculation", box=box.ROUNDED, style="cyan")
        t.add_column("Component", style="bold")
        t.add_column("VA", justify="right")
        t.add_row("General lighting (3 VA/sq-ft)", f"{demand['general_lighting_va']:,.0f}")
        t.add_row("Small appliance + laundry", f"{demand['small_appliance_laundry_va']:,.0f}")
        t.add_row("Fixed appliances", f"{demand['fixed_appliances_va']:,.0f}")
        t.add_row("Subtotal", f"{demand['subtotal_va']:,.0f}")
        t.add_row("After demand factors (220.82(B))", f"{demand['demand_va']:,.0f}")
        t.add_row("HVAC (larger of heat/AC)", f"{demand['hvac_va']:,.0f}")
        t.add_row("[bold green]Total Demand", f"[bold green]{demand['total_demand_va']:,.0f}")
        t.add_row("Total Demand Amps", f"{demand['total_demand_amps']:.1f} A")
        console.print(t)

        # Capacity
        c = Table(title="Available Capacity", box=box.ROUNDED, style="yellow")
        c.add_column("Item", style="bold")
        c.add_column("Value", justify="right")
        c.add_row("Main breaker", f"{cap['main_breaker_amps']} A")
        c.add_row("Calculated demand", f"{cap['calculated_demand_amps']:.1f} A")
        c.add_row("Available headroom", f"{cap['available_amps']:.1f} A")
        c.add_row("Available for EVSE (÷1.25)", f"[bold]{cap['available_for_evse_amps']:.1f} A[/bold]")
        c.add_row("Spare panel slots", str(cap['panel_spare_slots']))
        console.print(c)

        # EVSE
        level = evse.get("recommended_level", "None")
        color = "green" if level == "L2" else ("yellow" if level == "L1" else "red")
        console.print(Panel(
            f"[bold {color}]Recommended: {level or 'No fit'}[/bold {color}]\n"
            + (f"Breaker: {evse['recommended_breaker_amps']} A  |  "
               f"EVSE: {evse['recommended_evse_amps']} A  |  "
               f"Power: {evse['recommended_evse_amps'] * 240 / 1000:.1f} kW\n"
               if evse['recommended_level'] else "")
            + "\n".join(evse["notes"]),
            title="EVSE Recommendation (NEC 625.42)",
            border_style=color,
        ))
    else:
        _print_json(result)


def _show_wire_result(result: dict):
    if RICH:
        t = Table(title="Wire Sizing Result", box=box.ROUNDED, style="magenta")
        t.add_column("Parameter", style="bold")
        t.add_column("Value", justify="right")
        t.add_row("EVSE Load", f"{result['evse_amps']} A")
        t.add_row("Run length (one-way)", f"{result['run_length_ft']} ft")
        t.add_row("Round-trip length", f"{result['round_trip_ft']} ft")
        t.add_row("Recommended AWG", f"[bold]{result['recommended_awg']}[/bold]")
        t.add_row("Ampacity", f"{result['ampacity_a']} A")
        t.add_row("Resistance/ft", f"{result['resistance_per_ft_mohm']} mΩ/ft")
        t.add_row("Total resistance", f"{result['total_resistance_mohm']} mΩ")
        t.add_row("Max allowed", f"{result['max_allowed_resistance_mohm']} mΩ")
        t.add_row("Voltage drop", f"{result['voltage_drop_volts']} V ({result['voltage_drop_pct']:.2f}%)")
        feasible_str = "[green]Yes[/green]" if result['feasible'] else "[red]No – see note[/red]"
        t.add_row("Within limits?", feasible_str)
        console.print(t)
        if result.get("note"):
            console.print(f"[yellow]Note:[/yellow] {result['note']}")
    else:
        _print_json(result)


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

def cmd_single_family(_args):
    _header("Single-Family EVSE Sizing (NEC 220.82)")
    unit_payload = _build_unit_payload()

    # Run sizing
    result = post("/calc/size-evse", {"unit": unit_payload})
    _show_evse_result(result)

    # Wire sizing follow-up
    evse = result["evse_recommendation"]
    if evse.get("recommended_evse_amps"):
        if _prompt_bool("\nRun wire sizing for this EVSE?", True):
            evse_amps = evse["recommended_evse_amps"]
            run_ft = _prompt_float("Cable run length (one-way, feet)", 50)
            max_r = _prompt_float("Max allowed resistance (mΩ)", 150)
            wire = post("/calc/size-wire", {
                "evse_amps": evse_amps,
                "run_length_ft": run_ft,
                "max_resistance_mohm": max_r,
                "voltage": 240,
            })
            _show_wire_result(wire)


def cmd_wire_size(_args):
    _header("Wire Sizing Tool")
    evse_amps = _prompt_int("EVSE charging amps", 48)
    run_ft = _prompt_float("Cable run length (one-way, feet)", 50)
    max_r = _prompt_float("Max line resistance (mΩ)", 150)
    voltage = _prompt_int("Circuit voltage", 240)
    result = post("/calc/size-wire", {
        "evse_amps": evse_amps,
        "run_length_ft": run_ft,
        "max_resistance_mohm": max_r,
        "voltage": voltage,
    })
    _show_wire_result(result)


def cmd_multifamily(_args):
    _header("Multifamily Building Demand (NEC 220.84)")
    num_units = _prompt_int("Number of dwelling units", 4)
    units = []
    for i in range(num_units):
        if RICH:
            console.rule(f"[yellow]Unit {i+1} of {num_units}[/yellow]")
        else:
            print(f"\n--- Unit {i+1} of {num_units} ---")
        units.append(_build_unit_payload(unit_id=f"Unit-{i+1}"))

    if RICH:
        console.rule("[yellow]Main Building Panel[/yellow]")
    else:
        print("\n--- Main Building Panel ---")
    main_amps = _prompt_int("Building main breaker amps", 400)
    main_slots = _prompt_int("Main panel slots", 60)
    main_spare = _prompt_int("Spare slots in main panel", 10)
    house_kva = _prompt_float("Common/house area load (kVA)", 20)

    main_breakers = [{"label": f"Spare {i+1}", "amps": 0, "voltage": 240,
                       "in_use": False, "is_spare": True, "is_tandem": False}
                     for i in range(main_spare)]

    payload = {
        "units": units,
        "main_panel": {
            "main_breaker_amps": main_amps,
            "voltage": 240,
            "slots_total": main_slots,
            "breakers": main_breakers,
        },
        "house_load_kva": house_kva,
    }

    result = post("/calc/building-demand", payload)
    if RICH:
        t = Table(title="Building Demand Summary (NEC 220.84)", box=box.ROUNDED)
        t.add_column("Item", style="bold")
        t.add_column("Value", justify="right")
        t.add_row("Number of units", str(result["num_units"]))
        t.add_row("Demand factor", f"{result['demand_factor']*100:.0f}%")
        t.add_row("Undiversified unit VA", f"{result['total_unit_va_undiversified']:,.0f}")
        t.add_row("Diversified unit VA", f"{result['diversified_unit_va']:,.0f}")
        t.add_row("House loads VA", f"{result['house_load_va']:,.0f}")
        t.add_row("[bold]Total Building Demand", f"[bold]{result['total_building_demand_va']:,.0f} VA")
        t.add_row("Main panel capacity", f"{result['main_panel_capacity_va']:,.0f} VA")
        t.add_row("[bold green]Available", f"[bold green]{result['available_va']:,.0f} VA  /  {result['available_amps']:.1f} A")
        console.print(t)
    else:
        _print_json(result)


def cmd_upgrade(_args):
    _header("Multifamily EVSE Upgrade Pathway Analysis")
    console.print("[dim]First, enter your building configuration.[/dim]") if RICH else None

    num_units = _prompt_int("Number of dwelling units", 4)
    units = []
    for i in range(num_units):
        if RICH:
            console.rule(f"[yellow]Unit {i+1}[/yellow]")
        else:
            print(f"\n--- Unit {i+1} ---")
        units.append(_build_unit_payload(unit_id=f"Unit-{i+1}"))

    main_amps = _prompt_int("Building main breaker amps", 400)
    main_spare = _prompt_int("Spare slots in main panel", 6)
    house_kva = _prompt_float("House/common area kVA", 15)

    evse_amps = _prompt_int("Target EVSE amps per station (e.g. 32, 40, 48)", 40)
    units_to_serve = _prompt_int("How many EVSE circuits do you want to add?", num_units)

    main_breakers = [{"label": f"Spare {i+1}", "amps": 0, "voltage": 240,
                       "in_use": False, "is_spare": True, "is_tandem": False}
                     for i in range(main_spare)]

    payload = {
        "building": {
            "units": units,
            "main_panel": {
                "main_breaker_amps": main_amps,
                "voltage": 240,
                "slots_total": 60,
                "breakers": main_breakers,
            },
            "house_load_kva": house_kva,
        },
        "evse_amps_per_unit": evse_amps,
        "units_to_serve": units_to_serve,
        "voltage": 240,
    }

    result = post("/calc/upgrade-pathways", payload)

    if RICH:
        pa = result["pathway_A_direct"]
        pb = result["pathway_B_service_upgrade"]
        pc = result["pathway_C_branch_splitter"]

        console.print(Panel(
            f"Requested EVSE circuits: [bold]{result['requested_evse_circuits']}[/bold]  "
            f"@ {result['evse_amps_each']} A each  "
            f"(requires {result['breaker_per_evse_amps']} A breakers)",
            title="EVSE Upgrade Analysis", border_style="cyan"
        ))

        # Pathway A
        console.print(Panel(
            f"[bold]Achievable without upgrade:[/bold] {pa['achievable_without_upgrade']} circuits\n"
            f"  Limited by capacity: {pa['max_by_capacity']} circuits\n"
            f"  Limited by spare slots: {pa['max_by_spare_slots']} circuits\n"
            f"  Shortfall: [red]{pa['shortfall']}[/red] circuits",
            title="Pathway A – Add Breakers to Main Panel", border_style="green"
        ))

        # Pathway B
        rows = "\n".join(
            f"  Upgrade to [bold]{o['new_main_amps']}A[/bold]: +{o['additional_evse_circuits']} circuits "
            f"(total {o['total_evse_possible']})"
            for o in pb
        )
        console.print(Panel(rows, title="Pathway B – Service Upgrade", border_style="yellow"))

        # Pathway C
        cands = "\n".join(
            f"  {c['unit_id']}: {c['available_amps']} A available → up to {c['can_support_evse_amps']} A EVSE"
            for c in pc["candidate_units"]
        ) or "  None"
        console.print(Panel(
            f"Eligible units for branch splitter taps: {pc['eligible_unit_count']}\n"
            f"{cands}\n[dim]{pc['note']}[/dim]",
            title="Pathway C – Branch Splitter / Unit Tap", border_style="magenta"
        ))
    else:
        _print_json(result)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

COMMANDS = {
    "single-family": (cmd_single_family, "Size EVSE for one dwelling (NEC 220.82)"),
    "wire-size": (cmd_wire_size, "Size wire for a given EVSE run"),
    "multifamily": (cmd_multifamily, "Whole-building demand for multifamily (NEC 220.84)"),
    "upgrade": (cmd_upgrade, "EVSE upgrade pathway analysis for multifamily buildings"),
}


def main():
    parser = argparse.ArgumentParser(
        description="EVSE Load Calculator CLI – NEC 220.82/220.84",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n".join(f"  {k:20s}{v}" for k, (_, v) in COMMANDS.items()),
    )
    parser.add_argument("command", choices=list(COMMANDS.keys()),
                        help="Calculation to perform")
    parser.add_argument("--server", default=BASE_URL,
                        help=f"Server URL (default: {BASE_URL})")
    args = parser.parse_args()

    global BASE_URL
    BASE_URL = args.server.rstrip("/")

    # Health check
    try:
        info = get("/")
        if RICH:
            console.print(f"[dim]Connected to: {info['service']} v{info['version']}[/dim]")
    except SystemExit:
        pass

    fn, _ = COMMANDS[args.command]
    fn(args)


if __name__ == "__main__":
    main()
