# EVSE Load Calculator — NEC 220.82 / 220.84

Full-stack tool for sizing EV chargers and analyzing electrical capacity
for both single-family homes and multifamily buildings.

Software is offered for demostration and knowledge as is and with no warranty. The creators are not responsible for the accuracy, results, or usage in any real wiring scenarios.

---

## Features

| Feature | Description |
|---------|-------------|
| NEC 220.82 | Single-dwelling demand calculation with demand factors |
| NEC 220.84 | Multifamily diversity factor analysis |
| EVSE Sizing | L1 / L2 recommendation with breaker sizing (NEC 625.42) |
| Wire Sizing | AWG selection to keep line resistance ≤ 150 mΩ |
| Upgrade Pathways | 3 strategies: new breakers / service upgrade / branch splitter |
| REST API | FastAPI server with full OpenAPI docs |
| Web Client | Single-file HTML app with dark industrial UI |
| CLI Client | Interactive terminal tool with rich formatting |

---

## Quick Start

### 1. Install python dependencies

Download and install python 3
(Recommended) Create and activate a virtual environment in the repository.

```bash
pip install -r requirements.txt
```

### 2. Start the API server

```bash
uvicorn main:app --port 8000
```
 The server starts successfully without --reload. The problem is the --reload flag.

  On Windows with Python 3.13, uvicorn's --reload uses multiprocessing which can fail if the entry point isn't in a
  proper package or if watchfiles isn't installed. Try one of:

  Option 1 — Run without reload (simplest for now):
  uvicorn main:app --port 8000

  Option 2 — Use --reload-delay workaround or switch reload engine:
  uvicorn main:app --reload --port 8000 --reload-delay 1

  Option 3 — Install watchfiles explicitly (uvicorn prefers it over the default):
  pip install watchfiles
  uvicorn main:app --reload --port 8000

The API is now at `http://localhost:8000`
Interactive docs: `http://localhost:8000/docs`

### 3. Open the web client

Open `client/index.html` in your browser.
The client connects to `http://localhost:8000` by default.

### 4. Use the CLI

```bash
# Single-family EVSE sizing
python client/cli.py single-family

# Wire sizing only
python client/cli.py wire-size

# Multifamily building demand
python client/cli.py multifamily

# Upgrade pathway analysis
python client/cli.py upgrade

# Point to a different server
python client/cli.py single-family --server http://192.168.1.100:8000
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Service info |
| POST | `/calc/unit-demand` | NEC 220.82 load calc for one unit |
| POST | `/calc/available-capacity` | Available headroom after demand calc |
| POST | `/calc/size-evse` | Full EVSE recommendation |
| POST | `/calc/size-wire` | Wire gauge selection |
| POST | `/calc/building-demand` | NEC 220.84 multifamily demand |
| POST | `/calc/upgrade-pathways` | Three upgrade pathway analysis |

Full request/response schemas: `http://localhost:8000/docs`

---

## Key NEC Sections Applied

- **220.82(B)** — General lighting at 3 VA/sq-ft + small appliance + laundry circuits
- **220.82(B) demand factors** — 100% of first 10 kVA, 40% of remainder
- **220.82(C)** — HVAC: use larger of heating OR cooling (not both)
- **220.84** — Multifamily demand factors (diversity), Table 220.84
- **625.42** — EVSE is a continuous load; breaker must be rated at 125% of EVSE amps
- **NEC Table 9** — Wire resistance values (75°C copper in conduit)
- **NEC Table 310.15(B)(16)** — Wire ampacity (75°C copper in conduit)

---

## Wire Sizing Logic

Round-trip resistance = `resistance_per_ft × (run_ft × 2)`

Target: ≤ 150 mΩ total (100 mΩ for stricter installs).

The tool selects the smallest AWG that satisfies both:
1. Total resistance ≤ max_resistance_mohm
2. Ampacity ≥ EVSE amps

---

## Upgrade Pathways Explained

**Pathway A – Add Breakers**
Installs additional EVSE circuits directly at the main panel.
Limited by: available capacity AND spare panel slots.

**Pathway B – Service Upgrade**
Increases the main service breaker size (e.g., 200A → 400A).
Requires utility coordination and meter/service entrance work.

**Pathway C – Branch Splitter**
Taps into individual unit sub-panels that have unused headroom.
Requires a load management relay to prevent overload.
Best for buildings with uneven usage patterns.

---

## Project Structure

```
evse_calc/
├── core/
│   └── nec_220_82.py        # All NEC calculation logic
├── server/
│   └── main.py              # FastAPI REST server
├── client/
│   ├── index.html           # Web application (single-file)
│   └── cli.py               # Command-line client
├── requirements.txt
└── README.md
```
