import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  DEMAND_FIELDS, RowsEditor, SHELTER_FIELDS, newRow, toPayload, type Field, type FormRow,
} from "@/components/disaster/EvacuationForms";
import { buildEvacuationItems } from "@/geography/evacuationItems";
import {
  EVAC_LAYERS, emptyMapData, getEvacuationView, publishEvacuationMap, selectEvacuationItem,
  setEvacuationLayer, subscribeEvacuationMap,
} from "@/geography/evacuationMapStore";
import { apiRequest } from "@/services/apiClient";
import type { DisasterScenarioRecord } from "@/types/disaster";

type Json = Record<string, any>;
const TABS = ["Incidents", "Demand", "Shelters", "Roads", "Allocation", "Simulation", "Analytics", "Diagnostics"] as const;

const show = (v: unknown) => (v === null || v === undefined || v === "" ? "unavailable" : String(v));
const rowsFrom = (records: Json[], fields: Field[], idKey: string): FormRow[] =>
  records.map((r) => ({ ...newRow(fields), [idKey]: r[idKey],
    ...Object.fromEntries(fields.map((f) => [f.key, r[f.key] == null ? "" : String(r[f.key])])) }));

function Table({ caption, columns, rows }: { caption: string; columns: string[]; rows: Json[] }) {
  return (
    <div style={{ overflowX: "auto", margin: "6px 0" }}>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <caption style={{ textAlign: "left", fontWeight: 600 }}>{caption}</caption>
        <thead><tr>{columns.map((c) => <th key={c} style={{ textAlign: "left", padding: 2 }}>{c.replace(/_/g, " ")}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} style={{ borderTop: "1px solid #dee2e6" }}>
              {columns.map((c) => <td key={c} style={{ padding: 2 }}>{show(r[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EvacuationWorkspace({ scenario, scenarios }: {
  scenario: DisasterScenarioRecord;
  scenarios: DisasterScenarioRecord[];
}) {
  const base = `/disaster/scenarios/${encodeURIComponent(scenario.scenario_id)}/evacuation`;
  const hazards = scenarios.filter((s) => s.scenario_type !== "EVACUATION" && s.location_name === scenario.location_name);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Incidents");
  const [hazardIds, setHazardIds] = useState<string[]>([]);
  const [demandRows, setDemandRows] = useState<FormRow[]>([]);
  const [shelterRows, setShelterRows] = useState<FormRow[]>([]);
  const [demandJson, setDemandJson] = useState("");
  const [shelterJson, setShelterJson] = useState("");
  const [closureIds, setClosureIds] = useState("");
  const [steps, setSteps] = useState("30");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [server, setServer] = useState<Json>({});
  const view = useSyncExternalStore(subscribeEvacuationMap, getEvacuationView);
  const lock = useRef(false);
  const alive = useRef(true);

  const get = useCallback((path: string) => apiRequest<Json>(`${base}${path}`), [base]);
  const post = (path: string, body?: unknown) =>
    apiRequest<Json>(`${base}${path}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

  /** Re-read everything from the backend; a missing resource reads as empty. */
  const refresh = useCallback(async () => {
    const optional = (path: string) => get(path).catch(() => null);
    const [demand, shelters, roads, allocation, routes, sim, diagnostics] = await Promise.all([
      optional("/demand"), optional("/shelters"), optional("/roads?max_edges=2000"), optional("/allocation"),
      optional("/allocation/routes"), optional("/simulation/state?max_vehicles=2000"), optional("/diagnostics"),
    ]);
    const [analytics, simDiagnostics] = sim
      ? await Promise.all([optional("/simulation/analytics"), optional("/simulation/diagnostics")])
      : [null, null];
    if (!alive.current) return null;
    setServer({ demand, shelters, roads, allocation, sim, analytics, diagnostics, simDiagnostics });
    publishEvacuationMap({
      ...emptyMapData(),
      demand: demand?.zones ?? [], shelters: shelters?.shelters ?? [], roads: roads?.roads ?? [],
      routes: routes?.routes ?? [], occupancy: analytics?.shelters ?? [],
      // A stale simulation is frozen: do not show its vehicles as current positions.
      vehicles: sim && !sim.stale_reason ? sim.vehicles ?? [] : [],
      bottlenecks: sim && !sim.stale_reason ? analytics?.bottlenecks ?? [] : [],
    });
    return { demand, shelters };
  }, [get]);

  const run = useCallback(async (work: () => Promise<unknown>, done?: string) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await work();
      if (done) setNotice(done);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      lock.current = false;
      if (alive.current) setBusy(false);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void run(async () => {
      const loaded = await refresh();
      setDemandRows(rowsFrom(loaded?.demand?.zones ?? [], DEMAND_FIELDS, "zone_id"));
      setShelterRows(rowsFrom(loaded?.shelters?.shelters ?? [], SHELTER_FIELDS, "shelter_id"));
    });
    return () => {
      alive.current = false;
      publishEvacuationMap(null);
    };
  }, [run, refresh]);

  /** Change something, then always re-read so rejections and staleness are visible. */
  const act = (work: () => Promise<unknown>, done?: string) =>
    run(async () => {
      try {
        await work();
      } finally {
        await refresh();
      }
    }, done);
  const control = (action: string, body?: unknown) => act(() => post(`/simulation/${action}`, body));

  const button = (label: string, onClick: () => void, enabled = true) => (
    <button type="button" disabled={busy || !enabled} onClick={onClick} style={{ margin: "0 4px 4px 0" }}>{label}</button>
  );

  const { sim, analytics, allocation, diagnostics, simDiagnostics, demand, shelters, roads } = server;
  const status: string | undefined = sim?.status;
  const summary = allocation?.status === "EMPTY" ? null : allocation?.summary;
  const zoneCount = demand?.zones?.length ?? 0;
  const shelterCount = shelters?.shelters?.length ?? 0;
  const selected = view.data && view.selected
    ? buildEvacuationItems(view.data).find((i) => i.id === view.selected) : undefined;

  const demandBody = () => demandJson.trim()
    ? JSON.parse(demandJson) : toPayload(demandRows, DEMAND_FIELDS, "zone_id", "zone");
  const shelterBody = () => shelterJson.trim()
    ? JSON.parse(shelterJson) : toPayload(shelterRows, SHELTER_FIELDS, "shelter_id", "shelter");

  const closures = (action: string, ids: string[]) =>
    act(() => post("/closures", { action, edge_ids: ids }));

  return (
    <section aria-label="Evacuation workspace" style={{ fontSize: 12 }}>
      {error && <p role="alert" style={{ color: "#b3261e" }}>{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {busy && <p role="status">Working…</p>}
      {sim?.stale_reason && <p role="alert">Simulation is out of date: {sim.stale_reason} Nobody is rerouted automatically.</p>}
      {diagnostics?.road_assessments_stale && <p role="alert">Road assessment is out of date: {diagnostics.stale_reason}</p>}
      {selected && (
        <div role="region" aria-label="Map selection" style={{ border: "1px solid #1c4ed8", padding: 6 }}>
          <strong>{selected.title}</strong>
          {selected.details.map(([k, v]) => <div key={k}>{k}: {show(v)}</div>)}
          <button type="button" onClick={() => selectEvacuationItem(null)}>Close</button>
        </div>
      )}
      <div role="tablist" style={{ display: "flex", flexWrap: "wrap", gap: 2, margin: "4px 0" }}>
        {TABS.map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            style={{ border: 0, background: "none", padding: "2px 4px",
              borderBottom: tab === t ? "2px solid #1c4ed8" : "2px solid transparent" }}>{t}</button>
        ))}
      </div>

      {tab === "Incidents" && (
        <div>
          {hazards.length === 0 && <p>Create a flood, fire or earthquake scenario for this city first.</p>}
          {hazards.map((h) => (
            <label key={h.scenario_id} style={{ display: "block" }}>
              <input type="checkbox" checked={hazardIds.includes(h.scenario_id)}
                onChange={(e) => setHazardIds(e.target.checked ? [...hazardIds, h.scenario_id] : hazardIds.filter((x) => x !== h.scenario_id))} />
              {" "}{h.name} ({h.scenario_type.toLowerCase()})
            </label>
          ))}
          {button("Link incidents", () => act(() => {
            const [first, ...rest] = hazards.filter((h) => hazardIds.includes(h.scenario_id))
              .map((h) => ({ incident_type: h.scenario_type, linked_scenario_id: h.scenario_id }));
            return post("/configure", { incident: first, additional_incidents: rest });
          }, "Incidents linked."), hazardIds.length > 0)}
          {diagnostics?.linked_hazards && (
            <Table caption="Linked hazards" columns={["scenario_id", "scenario_type", "lifecycle_status", "usable"]}
              rows={diagnostics.linked_hazards} />
          )}
        </div>
      )}

      {tab === "Demand" && (
        <div>
          <RowsEditor noun="Zone" fields={DEMAND_FIELDS} rows={demandRows} onChange={setDemandRows}
            json={demandJson} onJson={setDemandJson} />
          {button("Save demand", () => act(async () => post("/demand", { zones: demandBody() }), "Demand validated and saved."),
            demandRows.length > 0 || demandJson.trim() !== "")}
          {demand && <p>{show(demand.total_persons_known)} persons and {show(demand.total_vehicles_known)} vehicles known; {demand.unavailable_cohort_count} cohorts unavailable.</p>}
        </div>
      )}

      {tab === "Shelters" && (
        <div>
          <RowsEditor noun="Shelter" fields={SHELTER_FIELDS} rows={shelterRows} onChange={setShelterRows}
            json={shelterJson} onJson={setShelterJson}
            rowAction={(row) => button(`Test snap ${row.name || "point"}`, () => run(async () => {
              const r = await post("/snap", { lat: Number(row.lat), lon: Number(row.lon) });
              setNotice(`Snap ${r.status}: node ${show(r.snapped_node_id)}, edge ${show(r.snapped_edge_id)}. ${r.note ?? ""}`);
            }), Boolean(row.lat?.trim() && row.lon?.trim()))} />
          {button("Save and snap shelters", () => act(async () => post("/shelters", { shelters: shelterBody() }), "Shelters validated, saved and snapped."),
            shelterRows.length > 0 || shelterJson.trim() !== "")}
          {shelters && <Table caption="Shelters on the server" rows={shelters.shelters}
            columns={["name", "approval_status", "operational_status", "capacity_persons", "snap_status", "eligible_for_capacity_assignment"]} />}
        </div>
      )}

      {tab === "Roads" && (
        <div>
          {button("Assess roads", () => act(() => post("/assess-roads"), "Road screening finished."))}
          <input aria-label="Road edge IDs" value={closureIds} onChange={(e) => setClosureIds(e.target.value)}
            placeholder="Edge IDs, comma separated" />
          {button("Close roads", () => closures("close", closureIds.split(",").map((x) => x.trim()).filter(Boolean)), closureIds.trim() !== "")}
          {button("Reopen roads", () => closures("reopen", closureIds.split(",").map((x) => x.trim()).filter(Boolean)), closureIds.trim() !== "")}
          {selected?.id.startsWith("evac:road:") && button("Close selected road", () => closures("close", [selected.id.slice(10)]))}
          <Table caption="Closed or restricted roads (screening estimate, first 50)"
            columns={["edge_id", "road_name", "overall_status", "manual_closure", "is_blocked_by_policy"]}
            rows={(roads?.roads ?? []).filter((r: Json) => r.manual_closure || r.is_blocked_by_policy || r.delay_multiplier > 1).slice(0, 50)} />
        </div>
      )}

      {tab === "Allocation" && (
        <div>
          {button("Validate allocation", () => run(async () => {
            const r = await post("/allocation/validate");
            setServer((s) => ({ ...s, validation: r }));
            setNotice(r.can_run ? "Allocation can run." : "Allocation cannot run yet.");
          }), zoneCount > 0 && shelterCount > 0)}
          {button("Run allocation", () => act(() => post("/allocation/run")), zoneCount > 0 && shelterCount > 0)}
          {server.validation && <Table caption="Validation issues" columns={["severity", "code", "message"]} rows={server.validation.issues} />}
          {!summary && <p>No current allocation.</p>}
          {summary && <>
            <p>Allocated {summary.allocated_persons} of {summary.total_known_persons} persons and {summary.allocated_vehicles} of {summary.total_known_vehicles} vehicles (estimated).</p>
            <Table caption="Outcome by zone and cohort" rows={allocation.outcomes}
              columns={["zone_id", "cohort_id", "status", "allocated_persons", "unallocated_persons", "unallocated_reason"]} />
          </>}
        </div>
      )}

      {tab === "Simulation" && (
        <div>
          {button("Validate simulation", () => run(async () => {
            const r = await post("/simulation/validate", {});
            setNotice(r.valid ? `Simulation is valid: ${r.vehicles} vehicles.` : `Not valid: ${r.errors.join(" ")}`);
          }), Boolean(summary))}
          {button("Set up", () => control("configure", {}), Boolean(summary) && status !== "running")}
          {button("Start", () => control("start"), status === "configured")}
          {button("Pause", () => control("pause"), status === "running")}
          {button("Resume", () => control("resume"), status === "paused")}
          <label>Steps <input type="number" min={1} max={3600} value={steps} onChange={(e) => setSteps(e.target.value)} style={{ width: 64 }} /></label>
          {button("Step", () => control("step", { steps: Number(steps) }), (status === "running" || status === "paused") && Number(steps) >= 1)}
          {button("Reset", () => control("reset"), Boolean(sim))}
          {button("Stop", () => control("stop"), Boolean(sim) && status !== "stopped")}
          {!sim && <p>No simulation session. Sessions are held in memory and are lost when the backend restarts.</p>}
          {sim && <p role="status">{sim.status} at {sim.sim_time_s}s (step {sim.step_count}). Waiting {sim.vehicles_waiting}, in transit {sim.vehicles_in_transit}, arrived {sim.vehicles_arrived}. {sim.end_reason}</p>}
          {sim && sim.vehicles_in_transit > sim.vehicles.length && <p>Map shows {sim.vehicles.length} of {sim.vehicles_in_transit} vehicles in transit (display limit).</p>}
        </div>
      )}

      {tab === "Analytics" && (!analytics ? <p>Set up a simulation to see analytics.</p> : (
        <div>
          <p>Simulated at {analytics.sim_time_s}s ({analytics.status}). Demand {analytics.demand.total_persons} persons, allocated {analytics.demand.allocated_persons}, unallocated {analytics.demand.unallocated_persons}.</p>
          <p>Dispatched {analytics.progress.dispatched_vehicles}, in transit {analytics.progress.vehicles_in_transit}, arrived {analytics.progress.arrived_vehicles}. Evacuated {analytics.progress.persons_evacuated}, remaining {analytics.progress.persons_remaining}. Queued {analytics.queued_vehicles} (includes vehicles waiting to enter a road).</p>
          <p>Travel time from release: average {show(analytics.travel_time_from_release.average_s)} s, maximum {show(analytics.travel_time_from_release.max_s)} s.</p>
          <Table caption="Unallocated by reason" columns={["reason", "count"]}
            rows={Object.entries(analytics.demand.unallocated_by_reason).map(([reason, count]) => ({ reason, count }))} />
          <Table caption="Zones" rows={analytics.zones} columns={["zone_id", "total_persons", "allocated_persons", "persons_evacuated", "persons_remaining"]} />
          <Table caption="Cohorts" rows={analytics.cohorts} columns={["zone_id", "cohort_id", "total_persons", "allocated_persons", "persons_evacuated", "persons_remaining"]} />
          <Table caption="Shelters" rows={analytics.shelters} columns={["name", "capacity_persons", "occupancy_persons", "inbound_persons", "remaining_capacity_persons"]} />
          <Table caption="Bottlenecks" rows={analytics.bottlenecks} columns={["edge_id", "queued_now", "max_queue", "total_delay_s"]} />
        </div>
      ))}

      {tab === "Diagnostics" && (
        <div>
          <fieldset>
            <legend>Map layers</legend>
            {EVAC_LAYERS.map((name) => (
              <label key={name} style={{ marginRight: 8 }}>
                <input type="checkbox" checked={view.visible[name]} onChange={(e) => setEvacuationLayer(name, e.target.checked)} /> {name}
              </label>
            ))}
          </fieldset>
          <p>Demand and shelters are user defined, road geometry is observed, road capacity is estimated, vehicle movement is simulated. Live traffic and pedestrian routing are unavailable.</p>
          {button("Reload from server", () => act(async () => undefined))}
          {[...(diagnostics?.warnings ?? []), ...(diagnostics?.limitations ?? []), ...(simDiagnostics?.warnings ?? []), ...(simDiagnostics?.limitations ?? [])]
            .map((text: string, i: number) => <p key={i}>{text}</p>)}
        </div>
      )}
    </section>
  );
}
