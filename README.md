

# TERRAIN

**INTELLIGENT PLANETARY SYSTEMS**<br>
*Understand the World. Simulate the Future.*

◈ &nbsp;Created &amp; Developed by <b>Nishant Raj Anand</b>&nbsp; ◈

A 3D planetary digital twin that brings maps, city data, traffic, environment readings,<br>hazard screening and a local AI assistant into one command centre.

![React](https://img.shields.io/badge/React-18-0b1f3a?style=for-the-badge&logo=react&logoColor=22d3ee)
![TypeScript](https://img.shields.io/badge/TypeScript-5-0b1f3a?style=for-the-badge&logo=typescript&logoColor=22d3ee)
![CesiumJS](https://img.shields.io/badge/CesiumJS-3D%20Globe-0b1f3a?style=for-the-badge&logo=cesium&logoColor=22d3ee)
![FastAPI](https://img.shields.io/badge/FastAPI-Python-0b1f3a?style=for-the-badge&logo=fastapi&logoColor=22d3ee)
![Ollama](https://img.shields.io/badge/Ollama-qwen3%3A8b-0b1f3a?style=for-the-badge&logo=ollama&logoColor=white)

[About](#about) · [Capabilities](#capabilities) · [Gallery](#gallery) · [Local AI](#ai) · [Simulation](#simulation) · [Architecture](#architecture) · [Setup](#setup) · [Testing](#testing) · [Roadmap](#roadmap)

</div>

<img src="docs/readme/divider.svg" alt="" width="100%">

<a id="about"></a>
## ◈ About TERRAIN

TERRAIN is an intelligent 3D planetary digital twin platform for **geospatial visualization, urban intelligence, environmental monitoring and multi-hazard simulation**. Choose a place, load what open data knows about it, then explore it and test hypothetical scenarios against it.

Its guiding rule is visible honesty: data is labelled as verified, derived, estimated, simulated or user-defined, and anything missing is reported as unavailable.

> [!NOTE]
> TERRAIN was developed under the working name **MIRROR**. That name still appears in package names, some documents, logger names and `.env.example`.

<a id="capabilities"></a>
## ◈ Core capabilities

**Status key:** `IMPLEMENTED` working code · `SCREENING` simplified, unvalidated model · `FRAMEWORK` partial, not activated as a full engine

<table>
<tr>
<td width="50%" valign="top">
<h3>Planetary visualization</h3>
<code>IMPLEMENTED</code>
<p>Interactive CesiumJS globe with terrain, imagery, camera controls, feature picking and toggleable layers.</p>
</td>
<td width="50%" valign="top">
<h3>Navigation and city exploration</h3>
<code>IMPLEMENTED</code>
<p>Worldwide place search, progressive tile loading and a remembered active location.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>Building and infrastructure intelligence</h3>
<code>IMPLEMENTED</code>
<p>Extruded buildings, classification, search and inspection, plus roads, rail, bridges, tunnels and facilities. Coverage depends on OpenStreetMap.</p>
</td>
<td valign="top">
<h3>Traffic visualization</h3>
<code>SCREENING</code>
<p>Native deterministic simulation on the loaded road network, with analytics charts. It is <b>not live traffic</b>.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>Environmental monitoring</h3>
<code>IMPLEMENTED</code>
<p>Weather, temperature and air-quality model data from Open-Meteo; optional OpenAQ stations. Calibrated noise data is unavailable.</p>
</td>
<td valign="top">
<h3>Flood, fire and heat, earthquake</h3>
<code>SCREENING</code>
<p>Seeded, step-based scenarios with map overlays and exposure summaries.</p>
</td>
</tr>
<tr>
<td valign="top">
<h3>Evacuation</h3>
<code>FRAMEWORK</code>
<p>Screening tools for demand, shelters, road restrictions, allocation and stepped movement. See the limits below.</p>
</td>
<td valign="top">
<h3>Local AI assistant</h3>
<code>IMPLEMENTED</code>
<p>Ollama-powered questions over application data, through a fixed list of backend tools.</p>
</td>
</tr>
</table>

<a id="gallery"></a>

<<<<<<< HEAD
## ◈ Visual Showcase

Explore TERRAIN through real application screenshots showcasing its 3D planetary visualization, urban intelligence, disaster simulation and system configuration.

### 🌍 3D Urban Digital Twin

\<p align="center">
&#x20; \<img src="docs/readme/screenshots/city-view\.png.jpeg" alt="TERRAIN 3D city visualization" width="100%">
&#x20; \<br>
&#x20; \<b>Interactive 3D City View\</b>
&#x20; \<br>
&#x20; \<sub>Explore urban environments through 3D buildings, roads, terrain and geographic visualization.\</sub>
\</p>

### ◈ Disaster Intelligence & Simulation

\<table>   \<tr>     \<td width="50%" align="center">       \<img src="docs/readme/screenshots/earthquake-screening.png.jpeg" alt="Earthquake screening interface" width="100%">       \<br>       \<b>Earthquake Screening\</b>       \<br>       \<sub>Shaking analysis, distance visualization and data availability.\</sub>     \</td>     \<td width="50%" align="center">       \<img src="docs/readme/screenshots/scenario-engine.png.jpeg" alt="Disaster scenario engine" width="100%">       \<br>       \<b>Multi-Hazard Scenarios\</b>       \<br>       \<sub>Flood, fire and earthquake scenario interfaces.\</sub>     \</td>   \</tr> \</table>

### ◈ System Configuration & Diagnostics

\<p align="center">
&#x20; \<img src="docs/readme/screenshots/diagnostics.png.jpeg" alt="TERRAIN settings and diagnostics" width="85%">
&#x20; \<br>
&#x20; \<b>System Diagnostics\</b>
&#x20; \<br>
&#x20; \<sub>Local AI, database, rendering and application configuration.\</sub>
\</p>
=======

## ◈ Visual Showcase

Explore TERRAIN through real application screenshots showcasing its 3D planetary visualization, urban intelligence, disaster simulation and system configuration.

### 🌍 3D Urban Digital Twin

<p align="center">
  <img src="docs/readme/screenshots/city-view.png.jpeg" alt="TERRAIN 3D city visualization" width="100%">
  <br>
  <strong>Interactive 3D City View</strong>
  <br>
  <sub>Explore urban environments through 3D buildings, roads, terrain and geographic visualization.</sub>
</p>

### ◈ Disaster Intelligence & Simulation

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/readme/screenshots/earthquake-screening.png.jpeg" alt="Earthquake screening interface" width="100%">
      <br>
      <strong>Earthquake Screening</strong>
      <br>
      <sub>Shaking analysis, distance visualization and data availability.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/readme/screenshots/scenario-engine.png.jpeg" alt="Disaster scenario engine" width="100%">
      <br>
      <strong>Multi-Hazard Scenarios</strong>
      <br>
      <sub>Flood, fire and earthquake scenario interfaces.</sub>
    </td>
  </tr>
</table>
>>>>>>> a3f74e5 (Update README visual showcase with application screenshots)

### ◈ System Configuration & Diagnostics

<p align="center">
  <img src="docs/readme/screenshots/diagnostics.png.jpeg" alt="TERRAIN settings and diagnostics" width="85%">
  <br>
  <strong>System Diagnostics</strong>
  <br>
  <sub>Local AI, database, rendering and application configuration.</sub>
</p>

## ◈ Technology stack

| Layer | Used in this project |
|---|---|
| **Frontend** | React 18, TypeScript, Vite 6, ECharts 5, Lucide icons, Vitest, Testing Library |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic 2, HTTPX, pytest |
| **3D and geospatial** | CesiumJS, OpenFreeMap vector tiles, OpenStreetMap, Nominatim, Overpass, Esri World Imagery, AWS Terrain Tiles, Re:Earth 3D buildings. A Three.js bridge module exists but is not yet wired into the interface |
| **Simulation** | Custom Python engines for traffic, flood, fire and heat, earthquake and evacuation. SUMO is only detected, not required or used as the engine |
| **AI** | Ollama, `qwen3:8b` |
| **Data and storage** | Local JSON and tile cache; optional PostgreSQL + PostGIS via SQLAlchemy 2, psycopg 3 and Alembic |

Optional providers configurable by environment variable include Cesium ion, Google Photorealistic 3D Tiles (needs a billed key), a custom tileset or a local glTF model. None is required.

<a id="ai"></a>
## ◈ Local AI intelligence

Inference runs on your machine through Ollama. No cloud AI key is used. Map, geocoding and weather data still come from online services.

| Specification | Value |
|---|---|
| Model | `qwen3:8b` (`OLLAMA_MODEL`) |
| Endpoint | `http://localhost:11434` |
| Agent context window | At least 8192 tokens |
| Tool rounds per question | At most 4 |
| Tool timeout | 10 seconds |

**What it can read:** the active city, scenarios and hazard results, building impacts, evacuation summaries, simulated traffic status, loaded buildings and infrastructure, environment readings, the selected feature and map state.

**What it can do:** open a panel, switch view and toggle a map layer. Flying the camera or changing city **requires your confirmation**.

Follow-up questions can use the previous results. City questions such as "which city is selected?" are answered directly from app state without calling the model.

> [!IMPORTANT]
> The assistant has **no shell, filesystem or arbitrary code-execution tool**. Unknown tools and invalid arguments are rejected. Its instructions tell it to report missing data and not to invent hazard figures, but a language model can still be wrong, so check important answers against the panels.

The permission matrix in Settings (where `tool_execution` reads *denied*) describes the basic AI layer. The agent endpoint uses its own fixed tool list.

<a id="simulation"></a>
## ◈ Disaster simulation

| | Flood | Fire and heat | Earthquake |
|---|---|---|---|
| **Method** | Terrain-grid surface-water routing or static water level | Cellular-automaton spread with a relative heat index | Distance-decay relative shaking index |
| **Inputs** | AWS elevation; your rainfall or water level, or Open-Meteo | OSM features; your assumptions; optional wind and slope | Your epicentre, magnitude, depth and radius |
| **Outputs** | Depth, extent, flow, exposure | Burn state, heat index, exposure | Shaking cells, building and infrastructure indicators |
| **Not modelled** | Drains, river hydraulics, levees | Flame temperature, ember spotting, suppression | Soil, faults, liquefaction, collapse, casualties |

### Flood
A deterministic screening of where water may accumulate on a coarse elevation grid. It is not a hydrodynamic solver.

### Fire and heat
Three modes: urban fire, vegetation fire and heat exposure. The heat index is a dimensionless 0–100 score, **not a temperature**.

### Earthquake
A relative 0–100 index. It is not a published ground-motion prediction equation. Missing structural data is reported as insufficient, never as safe.

### Evacuation

> [!WARNING]
> `EVACUATION` is still flagged **framework-only**, and the generic scenario start/step for it is a placeholder. Dedicated screening endpoints and a workspace cover demand, shelters, road restrictions, allocation and stepped vehicle movement, but they are **uncalibrated and not verified against a live setup**. The AI can read evacuation results, not operate them. Do not use them to plan a real evacuation.

<a id="architecture"></a>
## ◈ Architecture

```mermaid
flowchart LR
    U([User]) --> FE["React + CesiumJS<br/>:5173"]
    FE -->|/api proxy| API["FastAPI /api/v1<br/>:8000"]
    FE --> MAP[(Map and terrain tiles)]
    API --> GEO[Geography services]
    API --> SIM["Traffic and hazard engines"]
    API --> ENV[Environment providers]
    API --> AI[Tool-calling agent]
    AI <--> OL["Ollama<br/>qwen3:8b"]
    AI -->|allowlisted tools| SIM
    FE -->|bounded session snapshot| AI
    GEO --> EXT[(OSM services)]
    ENV --> WX[(Open-Meteo / OpenAQ)]
    GEO --> CACHE[(data/ cache and state)]
    GEO -.optional.-> DB[(PostGIS)]
```

The browser renders the globe and sends requests through the Vite proxy. The backend collects geographic and environmental data and runs the engines. For an AI question, the model selects from the tool list, the backend validates and runs each call, and the model writes the answer.

Scenario and simulation sessions are held **in memory** and are lost when the backend restarts.

<a id="setup"></a>
## ◈ Installation on Windows

### Prerequisites

| Requirement | Notes |
|---|---|
| Python | 3.11 or newer |
| Node.js and npm | Node 20 or newer |
| Ollama | Optional, needed for AI answers |
| PostgreSQL + PostGIS | Optional, see [database setup](docs/DATABASE_SETUP.md) |
| Internet connection | Needed for map, search and weather data |

Run the commands from the project's root folder.

### 1. Ollama and model

Install [Ollama](https://ollama.com), then:

```powershell
ollama pull qwen3:8b
ollama list
```

If Ollama is not already running, start it with `ollama serve`.

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Frontend (second PowerShell window)

```powershell
cd frontend
npm ci
npm run dev
```

| Service | Local URL |
|---|---|
| **Application** | http://127.0.0.1:5173 |
| API documentation | http://127.0.0.1:8000/docs |
| Health check | http://127.0.0.1:8000/api/v1/health |

### Configuration (optional)

Defaults work without any `.env` file.

- **Backend:** copy the template with `Copy-Item .env.example .env` in the root folder. The template sets `APP_NAME=MIRROR`; change it to `TERRAIN` if you want the new name in API metadata.
- **Frontend:** Vite reads `VITE_*` variables from the `frontend` folder, so put them in `frontend\.env.local`.
- **Air-quality stations:** set `OPENAQ_API_KEY` in the root `.env`.

> [!CAUTION]
> This setup is meant for local use. Do not expose the backend to the internet without adding your own access controls.

## ◈ Project structure

```text
.
├── backend/
│   ├── app/
│   │   ├── api/             REST endpoints
│   │   ├── core/            Config, errors, logging
│   │   ├── database/        SQLAlchemy session
│   │   ├── disaster/        Flood, fire, earthquake, evacuation
│   │   ├── environment/     Data providers
│   │   ├── geography/       Search, tiles, buildings, cache
│   │   ├── intelligence/    Ollama client and agent tools
│   │   ├── models/          Database models
│   │   ├── schemas/         API schemas
│   │   ├── services/        Health and project services
│   │   └── traffic/         Road graph and simulation
│   └── alembic/             Database migrations
├── frontend/src/
│   ├── components/          Panels and workspaces
│   ├── geography/           Cesium viewer and map layers
│   ├── hooks/  services/    State and API clients
│   └── __tests__/           Vitest suite
├── simulation/shared/       Simulation interfaces
├── tests/                   Backend tests and live-check scripts
├── docs/                    Technical documentation and README art
├── verification/            Report, scripts and screenshots
├── data/                    Local state and cache (Git-ignored)
└── .env.example
```

<a id="testing"></a>
## ◈ Testing and verification

**Automated checks, run 27 December 2026** on Linux (Python 3.12.3, Node 22.24.0), on a copy of the project:

| Check | Result |
|---|---|
| Backend `pytest` | **756 passed**, 46 deprecation warnings |
| Frontend `npm test` | **71 passed** across 19 files |
| `npm run typecheck` | Passed |
| `npm run build` | Passed, with a large-bundle warning for Cesium |
| Start-up smoke test | API docs, health check and frontend proxy responded |

**Not verified:** a Windows run, answers from a real Ollama model, live map rendering, GPU performance, a PostGIS server and end-to-end evacuation. The earlier [verification report](verification/REPORT.md) lists the manual checks still to do.

To repeat the four checks on Windows, run this **in a separate copy** of the project, as it creates a virtual environment, `node_modules` and build output:

```powershell
powershell -ExecutionPolicy Bypass -File verification\run_checks.ps1
```

<a id="roadmap"></a>
## ◈ Roadmap

- [ ] Verify on Windows with a live map and a real `qwen3:8b` model
- [ ] Measure and improve rendering performance
- [ ] Finish evacuation: live validation, background traffic and rerouting
- [ ] Persist scenarios across backend restarts
- [ ] Keep hazard form settings consistent across scenario switches and reloads
- [ ] Reduce the frontend bundle size
- [ ] Local retrieval using embeddings (`nomic-embed-text` is configured, retrieval is not built)
- [ ] Energy infrastructure and urban planning modules
- [ ] Finish the MIRROR to TERRAIN rename and update older documents

<img src="docs/readme/divider.svg" alt="" width="100%">

## ◈ Disclaimer and credits

> [!WARNING]
> Simulation results depend on the available data and on model assumptions. They are screening estimates, **not forecasts, safety assessments or emergency guidance**. In an emergency, follow official authorities.

TERRAIN builds on third-party work, which belongs to its respective owners: [CesiumJS](https://cesium.com/platform/cesiumjs/), [React](https://react.dev), [Vite](https://vite.dev), [FastAPI](https://fastapi.tiangolo.com), [Apache ECharts](https://echarts.apache.org), [Three.js](https://threejs.org), [Ollama](https://ollama.com), [Qwen](https://github.com/QwenLM/Qwen3), [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), [OpenFreeMap](https://openfreemap.org), [Open-Meteo](https://open-meteo.com) (CC BY 4.0), [OpenAQ](https://openaq.org), [AWS Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), Esri World Imagery and Re:Earth. Check each provider's terms before public or commercial use.

<div align="center">
<br>
<img src="docs/readme/logo.svg" alt="" width="64">

**TERRAIN**<br>
*Understand the World. Simulate the Future.*

</div>
