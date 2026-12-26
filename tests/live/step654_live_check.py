"""Drive the Step 6.5.4 simulation against a running local backend (standard library only).

Start the API first (from backend/):  uvicorn app.main:app --port 8765
Then:                                 python ../tests/live/step654_live_check.py
Uses SYNTHETIC roads and demand, and replaces the server's active road graph.
"""
import json
import sys
import threading
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765") + "/api/v1"
LAT = 18.520


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, headers={"Content-Type": "application/json"},
                                 data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


def ok(method, path, body=None):
    status, data = call(method, path, body)
    assert status < 300, (method, path, status, data)
    return data


def road(rid, a, b):
    return {"id": rid, "name": rid, "category": "residential", "oneway": "yes",
            "coordinates": [[a, LAT], [b, LAT]]}


ok("POST", "/traffic/network/build", {"location_name": "Pune", "roads": [
    road("a", 73.850, 73.851), road("b", 73.851, 73.852), road("c", 73.852, 73.853)]})
scenario = ok("POST", "/disaster/scenarios", {
    "scenario_type": "EVACUATION", "name": "Live check", "location_name": "Pune",
    "bbox": {"south": 18.515, "west": 73.845, "north": 18.525, "east": 73.858}})
sid = scenario["scenario_id"]
evac = f"/disaster/scenarios/{sid}/evacuation"
# A manual zone far from every road: roads screen as covered and passable.
ok("POST", f"{evac}/configure", {"incident": {"incident_type": "OTHER", "manual_circle": {
    "center_lat": 18.60, "center_lon": 73.95, "radius_m": 10.0}}})
ok("POST", f"{evac}/assess-roads")
ok("POST", f"{evac}/demand", {"zones": [{"zone_id": "z", "name": "z", "center_lat": LAT,
                                         "center_lon": 73.850, "vehicle_count": 50}]})
ok("POST", f"{evac}/shelters", {"shelters": [{"shelter_id": "s", "name": "s", "lat": LAT, "lon": 73.853,
                                              "capacity_persons": 200, "operational_status": "OPEN"}]})
allocation = ok("POST", f"{evac}/allocation/run")
assert allocation["summary"]["allocated_vehicles"] == 50, allocation["summary"]

sim = f"{evac}/simulation"
assert ok("POST", f"{sim}/validate")["valid"]
ok("POST", f"{sim}/configure", {"seed": 5})
ok("POST", f"{sim}/start")
ok("POST", f"{sim}/step", {"steps": 30})
ok("POST", f"{sim}/pause")
frozen = ok("GET", f"{sim}/state")
assert ok("GET", f"{sim}/state") == frozen
ok("POST", f"{sim}/resume")

statuses = []
actions = [("POST", "/step", {"steps": 20}), ("POST", "/pause", None), ("POST", "/resume", None),
           ("GET", "/analytics", None), ("GET", "/state", None)]
threads = [threading.Thread(target=lambda a=a: statuses.extend(
    call(a[0], sim + a[1], a[2])[0] for _ in range(20))) for a in actions]
for t in threads:
    t.start()
for t in threads:
    t.join()
assert len(statuses) == 100 and set(statuses) <= {200, 409}, set(statuses)

if ok("GET", f"{sim}/state")["status"] == "paused":
    ok("POST", f"{sim}/resume")
if ok("GET", f"{sim}/state")["status"] == "running":
    ok("POST", f"{sim}/step", {"steps": 3600})
done = ok("GET", f"{sim}/analytics")
assert done["progress"]["arrived_vehicles"] == 50 and done["progress"]["persons_remaining"] == 0, done
ok("POST", f"{sim}/reset")
last_edge = ok("GET", f"{evac}/allocation/routes")["routes"][0]["edge_ids"][-1]
ok("POST", f"{evac}/closures", {"edge_ids": [last_edge], "action": "close"})
assert ok("GET", f"{sim}/state")["status"] == "stale"
assert call("POST", f"{sim}/start")[0] == 409
assert call("DELETE", f"/disaster/scenarios/{sid}")[0] == 204
assert call("GET", f"{sim}/state")[0] == 404
print(f"LIVE CHECK PASSED: 50 vehicles, {len(statuses)} concurrent requests, stale and delete handling")
