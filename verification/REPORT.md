# Step 6.5.5 verification report (26 December 2026)

**Status: NOT VERIFIED.** The required suites, real backend, real map and laptop GPU were not available.

## Blocked here
No network access, so nothing could be installed. Missing: FastAPI, Pydantic, pytest (backend); Cesium, Vite, Vitest, Testing Library, type packages (frontend).
pytest, `npm test`, `npm run typecheck` and `npm run build` were **not run**: no counts, warnings or times exist. The 730/56 figures from an earlier session apply to the code before the debug changes.

## What was run
Real Chromium, real React panel and hooks (React 19, project uses 18), bundled with esbuild, backend responses **mocked**.

`frontend/src/__tests__/FloodConfigState.test.tsx` (new, 4 tests), run through a small stand-in for Vitest and Testing Library, not the real tools:

| Test | Before fix | After fix |
| --- | --- | --- |
| Old flood output dropped on reconfigure | fail | pass |
| No output carried to another scenario | fail | pass |
| Each scenario restores its applied settings | fail | pass |
| Rejected configuration shows an error | pass | pass |

Also checked with mocks: Flood success/error feedback at 1100x800, 1100x620, 1100x480; Flood terrain failure message; Fire and Earthquake configuration error messages.

## Changes in this round
- `hooks/useFloodScreening.ts`: remembers applied settings per scenario; clears old output on reconfigure and scenario change.
- `components/disaster/FloodWorkspace.tsx`: restores those settings.

Earlier debug round: feedback strip for three hazard panels; no re-render on pointer drag while diagnostics is closed (effect unmeasured).

## Performance
No before/after measurements. The cause of the lag is not established and no rendering setting was changed. `perf_probe.js` was smoke-tested on a blank canvas only; its numbers there mean nothing.

## Known limitations
- Restored settings are lost on page reload.
- After switching back to a flood scenario, the map shows no water until Run or Step.
- A slow request finishing after a scenario switch could still show the previous scenario's output (from reading the code).
- Fire and Earthquake forms were not changed; they likely have the same reset behaviour.

## Remaining, on the laptop
1. `powershell -ExecutionPolicy Bypass -File verification\run_checks.ps1` (not tested; no PowerShell here). Expect 730 backend, and 56 + 4 = 60 frontend tests.
2. Start the app. Test Flood, Fire, Earthquake: configure, prepare, run, step, reset.
3. Evacuation: demand, shelters, snapping, assessment, linking, restrictions, allocation, cohorts, start/step/pause/resume/stop/reset, map selection, layers.
4. City switching and overlay cleanup; layouts 1120x720, 1280x800, 1440x900.
5. Performance: paste `perf_probe.js` in the console on Balanced, then Performance, same city and starting view (use the same camera preset).
6. Console errors and failed requests throughout.

Browser tests of items 2-4 were not possible here because neither the backend nor the map can run.
