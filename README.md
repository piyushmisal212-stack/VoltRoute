# MINOR 2.0 · EV Dispatch Intelligence

MINOR is a local EV dispatch prototype from MIT Academy of Engineering. Version 2.0 adds nationwide pin-to-pin planning, timed multi-event simulation, and a portable Windows launcher. The existing Pune research workflow and all five original demos remain available.
<img width="1864" height="1029" alt="Screenshot 2026-12-23 130129" src="https://github.com/user-attachments/assets/e612efc1-dbc5-493a-bc7f-f2895553f929" />

Video demonstration - https://youtu.be/WetLBmh80B0 

## Windows installer

Run `dist/MINOR-Setup.exe` for a per-user installation. Setup adds Start Menu shortcuts and offers an optional desktop shortcut. Close MINOR before uninstalling it from Windows Installed Apps or the **Uninstall MINOR** Start Menu shortcut. Settings and logs in `%LOCALAPPDATA%\MINOR` are kept.

To rebuild Setup from the existing portable folder, run `.\build_installer.ps1`. It uses the pinned [NSIS 3.11 portable compiler](https://sourceforge.net/projects/nsis/files/NSIS%203/3.11/nsis-3.11.zip/download).

## Portable Windows application

Extract `dist/MINOR-Windows-x64.zip` and run `MINOR.exe` from the extracted `MINOR` folder. Keep `_internal` next to the executable. The launcher starts the loopback server on an available port, opens the dashboard when it is ready, and reuses an existing instance. Close the launcher window or press Ctrl+C to stop. End users do not need a separate Python installation.

The launcher writes logs and reads optional local settings from `%LOCALAPPDATA%\MINOR`. Rebuild with `build_windows.bat`. Third-party credits are in [THIRD_PARTY.md](THIRD_PARTY.md), and verification details are in [BUILD_STATUS.md](BUILD_STATUS.md).

## Run on Windows

Use Python 3.11–3.13. Run `setup.bat` once, then `start.bat` and open [localhost:8501](http://127.0.0.1:8501). Dependency installation needs network access or a local wheel cache. After setup, the bundled demos work offline with no credentials.

```powershell
.\setup.bat
.\start.bat
```

Run the test suite from the project folder.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Start with the [five-minute demo guide](DEMO_GUIDE.md). The Command Center opens with Demo A. Scenario Lab accepts your own event window, coordinates, vehicle, reserve, grid factor and scoring weights. Route Intelligence contains the route and configuration downloads. Use the camera icon on a Plotly chart to export a PNG.

## Nationwide planner

1. Open **Nationwide Planner**. Search a place, enter latitude and longitude, click the map in **Select Origin** and **Select Destination** mode, or load a journey preset. Drag an existing pin to move it. Add and reorder optional delivery waypoints.
2. Choose **Nationwide · OSRM corridors** for online routing, **Regional · OpenStreetMap graph** for the bundled Pune graph or a local extract, or **Offline · illustrative Pune graph**. Click **Generate Routes** once to load the base journey.
3. Add independent road events, outages or vehicle events. Use the map or event editor and set dates, durations, seeds and severity. Automatic and Compound modes place events near the current route. Click **Run Simulation** to replay the same frozen graph or provider corridors with the updated scenario and vehicle.
4. Choose **Compare Alternatives** for the synchronised comparison, trajectory scrubber, charging details and exports. **Restore Baseline** reruns the same journey with disruptions inactive while keeping the event list.

OSRM uses geographic road snapping, annotated distance and duration when aligned, and complete provider route geometry. It supplies a limited set of road-following alternatives. Each returned corridor is a separate connected chain. Geometric crossings never become links. **Request verified bypass candidate** sends one optional via-pin request to OSRM and rechecks returned roads against all active closures. Public providers are contacted on user actions. Experiments run on frozen local graphs or provider candidates without network calls. The default online driving profile is a car-road access proxy for this research model. [OSRM protocol](https://project-osrm.org/docs/v26.6.1/http) · [Public service policy](https://routing.openstreetmap.de/about.html).

Regional routing continues to use Dijkstra and Yen-style alternatives with the 0.70 Jaccard filter. Regional uploads and provider snapshots are session-local. The bundled Pune graph remains available offline; the Dehu–Shirdi preset remains illustrative. A pin outside the regional extract or beyond the road snap tolerance produces an error.

Manual events, seeded generation and compound events share the same time and geography filters. Event clocks use IST relative to the journey date. Overlapping speed factors multiply, and any active closure takes priority. Battery emergencies and high auxiliary loads active at dispatch change the starting simulation configuration. A breakdown during the base journey holds dispatch. All event parameters are synthetic engineering assumptions.

Sequential charging supports up to six compatible, assumed-available stops on a candidate corridor, checks the minimum SoC after every integration step and includes charging time. A user can request an actual provider-routed charging approach by including its location as a delivery waypoint. Regional networks retain the original validated charging detour search. Stations imported from local OSM XML are disabled pending user review. Nationwide station locations are snapped to nearby route nodes and do not represent a live availability service.

## Local settings

Use environment variables or copy `.env.example` to `%LOCALAPPDATA%\MINOR\.env`. Source runs also accept a project-root `.env`. Existing environment variables take precedence. **Application Settings** reports which values are configured without displaying them.

| Variable | Purpose |
| --- | --- |
| `OSRM_BASE_URL` | Compatible OSRM profile base URL, omitting `/route/v1/driving` |
| `OSM_TILE_URL` | OpenStreetMap-compatible tiles |
| `PHOTON_URL` | Photon geocoding endpoint |
| `GOOGLE_MAPS_API_KEY` | Optional referrer-restricted JavaScript browser key |
| `GOOGLE_ROUTES_API_KEY` | Optional server-side Routes key |
| `MINOR_MAP_PROVIDER` | Default basemap, including Google Hybrid |
| `MINOR_MAP_LOCATION` | Initial nationwide map latitude, longitude and zoom |
| `MINOR_VEHICLE` | Default nationwide vehicle profile name |
| `MINOR_OFFLINE` | Set to 1 to disable online planner, tile and Google requests |

## Data sources

- **OpenStreetMap road graph** is the default for the Central Pune presets. The bundled extract in `data/pune-osm.json` covers Goodluck Chowk to Shaniwar Wada and is usable offline. It was derived from a small OpenStreetMap export on 15 December 2026. It preserves way shapes, supported one-way and access tags, road classes, and available speed limits. Scenario Lab also accepts OSM XML, WGS84 OSMnx GraphML, or Overpass JSON made with `out geom`. The default extract is loaded locally before checking a prior cache or contacting Overpass. [OpenStreetMap contributors, ODbL](https://www.openstreetmap.org/copyright).
- **Offline demonstration** in Scenario Lab selects the illustrative graphs. Dehu–Shirdi uses the illustrative graph for the bridge closure preset. **Offline Road Network** in the map selector only switches off the basemap. It can display either the real or illustrative network. Charger locations and availability remain illustrative and editable.
- **Map controls** offer OpenStreetMap tiles, Google street and satellite, and a tile-free road view. Google map controls also offer hybrid labels. Road and landmark search uses the loaded network and bundled named endpoints. In Scenario Lab, enable **Place disruption on map**, click the map, choose the event type and run the scenario. Coordinate inputs are editable after placement. `OSM_TILE_URL` can point at a compatible OSM-derived tile provider. The browser requests only visible tiles and honours standard HTTP caching. [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/).

## Optional Google credentials

Copy `.env.example` to `.env` and set `GOOGLE_MAPS_API_KEY`. Restart MINOR after changing the file. Enable Maps JavaScript API for a standard key, restrict its HTTP referrers to your local app origins (such as `http://127.0.0.1:8501/*`), and restrict the key to the required APIs. A Maps Demo Key can be used for supported features within its quota. Google street and satellite views fall back to the OpenStreetMap interface on a missing key or load failure. The road lines remain visible without tiles. [Maps Demo Key](https://developers.google.com/maps/documentation/javascript/demo-key) · [API key restrictions](https://developers.google.com/maps/api-security-best-practices).

To request a static Google route, use **Compare with Google Routes** in Route Intelligence. Enable Routes API. For a standard setup, use a separate `GOOGLE_ROUTES_API_KEY` restricted to Routes API and your server's outbound IP. The reference polyline, distance and duration appear on a separate Google map. Google responses stay in the active session and are excluded from network files, measurements and exports. Standard keys may incur charges. [Routes billing](https://developers.google.com/maps/documentation/routes/usage-and-billing) · [Routes attribution and storage policy](https://developers.google.com/maps/documentation/routes/policies).

Google receives the requested map view or route endpoints when those features are enabled. Google-provided data is subject to [Google Maps terms](https://www.google.com/help/terms_maps/) and [Google's privacy policy](https://policies.google.com/privacy). The optional perspective view uses PyDeck and browser WebGL with no basemap.

## Model assumptions and scope

- Dijkstra computes the free-flow reference. NetworkX's Yen-style enumeration generates loopless alternatives within a bounded search. Candidate paths use scenario-adjusted travel-time snapshots, then replay against actual traversal times. Final direct candidates meet the 0.70 Jaccard edge-overlap limit. Closures overlapping actual edge occupancy invalidate the plan. The bounded search can miss paths, and vehicles do not wait at closures.
- Events are generated from a seeded rule set. Congestion uses a BPR travel-time function, `1 + 0.15(v/c)^4`, with baseline `v/c = 0.9` and a default 30% increase in demand. Speed changes use the ratio of baseline and disrupted travel-time factors. The traffic model blends active event speeds over estimated edge traversal and adds synthetic stops and dwell to the driving cycle.
- The flat-road battery model samples acceleration, cruise and braking at intervals up to two seconds, with stationary auxiliary energy integrated over dwell. Force and power use the longitudinal vehicle dynamics equations. Enter a gross vehicle mass with payload zero, or add payload to curb mass. Reserve feasibility uses the minimum SoC over the trajectory and batteries saturate at 100%.
- The original regional charger recovery compares one detour stop with discrete target SoCs. Nationwide sequential charging plans up to six stops on a verified route and charges to the model's usable capacity. Both methods enforce reserve, include charging time, and recheck downstream closure windows after charging. A graph node represents the station access point, with no queue or taper model.
- The grid factor is the historical 0.727 kg CO₂/kWh value specified in the project brief. CO₂ tracks grid-attributed operational energy, with charging efficiency applied. Ranking uses four min–max normalised objectives. Deadlines measure on-time delivery, and the battery reserve and access rules govern feasibility.
- Experiments compare the four strategies across matched synthetic seeds. Time and energy comparisons are conditional on both strategies completing a trial. Completion and failure rates use all trials. Holm adjustment runs separately for each test family. The paired feasibility test uses discordant outcomes. Paired bootstrap intervals describe differences in the original units. Historical values from the brief appear in Research and Experiments.
- The illustrative bus and study graphs are assumptions supplied for this implementation because the workspace did not contain the original paper or bus configuration. OSM routing omits turn-restriction relations, vehicle size limits and elevation. Traffic predictions, charging availability and emergency actions are simulated.

Configuration JSON records vehicle, scenario, weights, endpoints, charging stations, software version and network hash. Reproduce a run with the same inputs and graph version. A changed OSM cache changes the network hash. Active results and recent runs are kept in the Streamlit session.


## Source layout

`app.py` and `components/` implement the dashboard. `core/` contains the network, scenario, traffic, routing, energy, charging, optimisation, reliability, emergency and experimental logic. The bundled graphs and stations are in `data/demo_networks.json`.
