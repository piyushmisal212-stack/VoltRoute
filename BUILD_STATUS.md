# MINOR 2.0 build status

## Delivered

- Source-based development workflow using `setup.bat` and `start.bat`.
- Windows x64 PyInstaller one-folder distribution at `dist/MINOR/`, with `MINOR.exe`, `MINOR.ico`, the application runtime, and offline assets. Keep `_internal` beside the executable.
- Portable archive at `dist/MINOR-Windows-x64.zip`. Build with `build_windows.bat`.
- Per-user Windows installer at `dist/MINOR-Setup.exe`. Build with `build_installer.ps1` after generating the portable payload.
- Pre-upgrade source backup at `.backups/MINOR-before-2.0-20261215-162006.zip`.

## Verified

| Check | Result |
| --- | --- |
| Source automated suite | 28 passed. Existing tests and six nationwide tests covered pin handling, road snapping, OSRM response handling, geometry and annotations, overlapping timed effects, rejection of blocked roads, reproducibility, two charging stops, an outage, timeouts and quotas. |
| Original research batch | 400 matched evaluations and 30 paired summaries completed on the fixed Pune graph. |
| Real provider integration | Live OSRM requests returned an 8.86 km custom Bengaluru route and a 284.89 km Delhi–Jaipur route. The browser replanned the latter with two enabled events and reported the no-safe-route result for its selected vehicle and charging configuration. A Photon endpoint request returned place search data. |
| Browser workflow | Map-click coordinates reached the planner. Custom coordinates generated a route. The illustrative bridge demo with a 100 kWh battery showed a feasible charging recovery. The emergency demo rejected dispatch. |
| Frozen Windows runtime | Copied to a temporary folder outside the project and launched in offline mode. Verified health on a dynamically selected 127.0.0.1 port, reuse on a second launch, the bundled Pune festival map and solver, and the 40-evaluation research run with output export controls. Browser opening was suppressed by the test harness and the app was opened directly at its reported URL. |
| Windows installer | Verified installation to a temporary directory, the installed executable's hash, Start Menu shortcuts, uninstall registration, offline loopback startup, and uninstall. An unrelated test file in the installation directory survived uninstall. |
| Google | Missing-key fallback and mocked Routes payloads were covered. Live Maps JavaScript, Satellite, Hybrid and Routes calls require configured credentials and were unverified. |

## Scope limits

- OSRM evaluates provider-supplied alternatives plus up to two explicitly requested waypoint bypasses. It does not expose arbitrary polygon avoidance, and these alternatives are not an exhaustive road-network search.
- The nationwide provider uses a standard driving profile. Commercial-vehicle height, weight, permit and turn restrictions have not been comprehensively validated. Regional graph availability depends on the supplied extract.
- Nationwide sequential charging searches up to six compatible, assumed-available stops along candidate roads. The regional solver retains its single-stop detour recovery. OSM charger discovery currently uses local XML imports. There is no live national charger inventory, queuing forecast, or dispatch integration.
- Dehu–Shirdi remains illustrative. The nationwide features are prototype extensions and are separate from the original research-paper results.
- Both Windows packages are unsigned and were tested on the current Windows host.

