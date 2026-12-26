"""Automated tests for Step 4: Traffic Intelligence & Simulation."""

from __future__ import annotations

from app.schemas.traffic import (
    SimulationStartRequest,
    TrafficNetworkInputRoad,
)
from app.traffic.road_graph import build_road_graph
from app.traffic.routing import find_route
from app.traffic.simulation import TrafficSimulationEngine
from app.traffic.sumo_adapter import SumoTrafficAdapter, detect_sumo_availability


def _sample_grid_roads() -> list[TrafficNetworkInputRoad]:
    """Small realistic 3x2 connected road grid plus a one-way avenue and disconnected stub."""
    return [
        # Horizontal avenue south (bidirectional)
        TrafficNetworkInputRoad(
            id="r1",
            osm_id=1001,
            name="Main Ave",
            category="primary",
            coordinates=[[73.8500, 18.5200], [73.8515, 18.5200], [73.8530, 18.5200]],
            lanes=2,
            maxspeed="50 km/h",
        ),
        # Horizontal avenue north (one-way westbound: reverse order via oneway=-1)
        TrafficNetworkInputRoad(
            id="r2",
            osm_id=1002,
            name="North OneWay",
            category="secondary",
            oneway="yes",
            coordinates=[[73.8500, 18.5212], [73.8515, 18.5212], [73.8530, 18.5212]],
        ),
        # Three vertical cross streets connecting south & north avenues
        TrafficNetworkInputRoad(
            id="r3",
            osm_id=1003,
            name="West St",
            category="tertiary",
            coordinates=[[73.8500, 18.5200], [73.8500, 18.5212]],
        ),
        TrafficNetworkInputRoad(
            id="r4",
            osm_id=1004,
            name="Center St",
            category="tertiary",
            coordinates=[[73.8515, 18.5200], [73.8515, 18.5212]],
        ),
        TrafficNetworkInputRoad(
            id="r5",
            osm_id=1005,
            name="East St",
            category="tertiary",
            coordinates=[[73.8530, 18.5200], [73.8530, 18.5212]],
        ),
        # Disconnected island road (should be counted as separate component)
        TrafficNetworkInputRoad(
            id="r_island",
            osm_id=1006,
            name="Isolated Lane",
            category="residential",
            coordinates=[[73.8600, 18.5300], [73.8610, 18.5300]],
        ),
        # Non-drivable footway (must be excluded)
        TrafficNetworkInputRoad(
            id="r_foot",
            osm_id=1007,
            name="Park Path",
            category="footway",
            coordinates=[[73.8500, 18.5200], [73.8530, 18.5212]],
        ),
    ]


def test_road_graph_directed_oneway_and_disconnected_components():
    graph = build_road_graph(_sample_grid_roads(), location_name="Test Grid")
    summary = graph.summary()

    assert summary.built is True
    assert summary.connected_components == 2
    assert summary.oneway_edge_count == 2  # split at middle shared vertex
    assert summary.verified_speed_edges == 4  # r1 split at middle vertex × fwd & rev
    assert summary.verified_lane_edges == 4
    assert summary.intersection_count >= 2
    assert summary.signalized_intersection_count >= 1
    assert all(e.road_class != "footway" for e in graph.edges.values())


def test_bridge_does_not_create_false_midspan_connection():
    roads = [
        TrafficNetworkInputRoad(
            id="ground",
            osm_id=2001,
            category="primary",
            coordinates=[[73.8500, 18.5200], [73.8510, 18.5200], [73.8520, 18.5200]],
        )
    ]
    bridges = [
        TrafficNetworkInputRoad(
            id="bridge",
            osm_id=2002,
            category="primary",
            is_bridge=True,
            coordinates=[[73.8510, 18.5190], [73.8510, 18.5200], [73.8510, 18.5210]],
        )
    ]
    graph = build_road_graph(roads, bridges=bridges)
    # Bridge passes over (73.8510, 18.5200) without sharing an endpoint — must remain separate!
    assert graph.connected_components == 2


def test_routing_oneway_unreachable_and_modes():
    graph = build_road_graph(_sample_grid_roads())
    west_north = "n:18.52120:73.85000"
    east_north = "n:18.52120:73.85300"
    island = "n:18.53000:73.86000"

    r_fwd = find_route(graph, west_north, east_north, mode="travel_time")
    assert r_fwd.reachable is True
    assert r_fwd.total_length_m > 0
    assert len(r_fwd.geometry) >= 2

    r_short = find_route(graph, west_north, east_north, mode="shortest_path")
    assert r_short.reachable is True

    # Reverse route cannot traverse North OneWay westbound directly — must detour via south ave!
    r_rev = find_route(graph, east_north, west_north, mode="travel_time")
    assert r_rev.reachable is True
    assert any("r1" in eid for eid in r_rev.edge_ids)

    # Disconnected node is unreachable (no infinite loop).
    r_bad = find_route(graph, west_north, island, mode="travel_time")
    assert r_bad.reachable is False


def test_simulation_determinism_signals_following_and_lifecycle():
    graph = build_road_graph(_sample_grid_roads())
    cfg = SimulationStartRequest(
        demand_level="custom",
        custom_vehicle_count=12,
        max_active_vehicles=20,
        duration_s=120.0,
        step_size_s=0.5,
        seed=12345,
        signal_green_s=8.0,
        signal_yellow_s=2.0,
    )

    eng1 = TrafficSimulationEngine(graph)
    eng2 = TrafficSimulationEngine(graph)
    eng1.start(cfg)
    eng2.start(cfg)

    s1 = eng1.step(20)
    s2 = eng2.step(20)

    # Strict determinism for identical config + seed.
    assert s1.sim_time_s == s2.sim_time_s == 10.0
    assert [v.id for v in s1.vehicles] == [v.id for v in s2.vehicles]
    assert [round(v.lat, 6) for v in s1.vehicles] == [round(v.lat, 6) for v in s2.vehicles]
    assert [round(v.lon, 6) for v in s1.vehicles] == [round(v.lon, 6) for v in s2.vehicles]
    assert s1.overview.active_vehicles == s2.overview.active_vehicles
    assert all(sig.timing_source == "simulated" for sig in s1.intersections)

    # Pause / resume / reset lifecycle.
    paused = eng1.pause()
    assert paused.status == "paused"
    resumed = eng1.resume()
    assert resumed.status == "running"
    stopped = eng1.stop()
    assert stopped.status == "stopped"
    reset = eng1.reset()
    assert reset.status == "idle"
    assert reset.sim_time_s == 0.0
    assert reset.overview.active_vehicles == 0

    analytics = eng1.get_analytics()
    assert analytics.history == []


def test_sumo_detection_and_native_fallback():
    info = detect_sumo_availability()
    adapter = SumoTrafficAdapter()
    ok, msg = adapter.check_availability()
    assert ok == info.available
    assert isinstance(msg, str) and len(msg) > 0


def test_invalid_or_empty_road_data():
    empty_graph = build_road_graph([])
    assert empty_graph.summary().built is False
    assert len(empty_graph.warnings) > 0

    bad_graph = build_road_graph(
        [
            TrafficNetworkInputRoad(id="bad1", category="footway", coordinates=[[73.8, 18.5], [73.9, 18.6]]),
            TrafficNetworkInputRoad(id="bad2", category="primary", coordinates=[[999, 18.5], [73.8, 18.5]]),
        ]
    )
    assert bad_graph.summary().built is False


def test_source_only_oneway_intersection_does_not_crash():
    # Node (18.5200, 73.8500) has 3 outgoing one-way edges and 0 incoming edges.
    roads = [
        TrafficNetworkInputRoad(id="ow1", osm_id=3001, category="primary", oneway="yes", coordinates=[[73.8500, 18.5200], [73.8510, 18.5200]]),
        TrafficNetworkInputRoad(id="ow2", osm_id=3002, category="secondary", oneway="yes", coordinates=[[73.8500, 18.5200], [73.8500, 18.5210]]),
        TrafficNetworkInputRoad(id="ow3", osm_id=3003, category="tertiary", oneway="yes", coordinates=[[73.8500, 18.5200], [73.8490, 18.5200]]),
    ]
    graph = build_road_graph(roads)
    assert graph.summary().built is True
    assert graph.summary().signalized_intersection_count >= 1


def test_traffic_api_endpoints_and_step3_regression(client):
    # Status works before network is built.
    st = client.get("/api/v1/traffic/status")
    assert st.status_code == 200
    assert st.json()["active_engine"] == "native"
    assert st.json()["data_label"] == "simulated"

    # Build network via API.
    built = client.post(
        "/api/v1/traffic/network/build",
        json={"location_name": "Test City", "roads": [r.model_dump() for r in _sample_grid_roads()]},
    )
    assert built.status_code == 200
    assert built.json()["built"] is True
    assert built.json()["edge_count"] > 0

    # Summary + route + simulation lifecycle + analytics + AI tool.
    summ = client.get("/api/v1/traffic/network/summary")
    assert summ.status_code == 200
    assert summ.json()["location_name"] == "Test City"

    route = client.post(
        "/api/v1/traffic/route",
        json={
            "origin_node": "n:18.52120:73.85000",
            "destination_node": "n:18.52120:73.85300",
            "mode": "travel_time",
        },
    )
    assert route.status_code == 200
    assert route.json()["reachable"] is True

    started = client.post(
        "/api/v1/traffic/simulation/start",
        json={"demand_level": "low", "seed": 7, "duration_s": 120},
    )
    assert started.status_code == 200
    assert started.json()["status"] == "running"

    stepped = client.post("/api/v1/traffic/simulation/step", json={"steps": 8})
    assert stepped.status_code == 200
    assert stepped.json()["sim_time_s"] == 4.0

    state = client.get("/api/v1/traffic/simulation/state?include_routes=true")
    assert state.status_code == 200
    assert state.json()["data_label"] == "simulated"

    analytics = client.get("/api/v1/traffic/analytics")
    assert analytics.status_code == 200
    assert len(analytics.json()["history"]) >= 1

    ai_resp = client.post(
        "/api/v1/traffic/ai/query",
        json={"prompt": "Show me the most congested roads", "use_ollama": False},
    )
    assert ai_resp.status_code == 200
    assert ai_resp.json()["tool_called"] == "get_congested_roads"
    assert ai_resp.json()["data_label"] == "simulated"

    client.post("/api/v1/traffic/simulation/reset")

    # Step 3 Building Intelligence regression check.
    bi = client.post(
        "/api/v1/geography/buildings/inspect",
        json={
            "provider": "OpenFreeMap (OpenMapTiles)",
            "attribution": "© OpenStreetMap contributors",
            "building_id": "osm:999001",
            "osm_id": 999001,
            "coordinates": [73.8545, 18.5214],
            "height_m": 18.0,
            "height_quality": "estimated",
            "raw_tags": {"building": "commercial"},
        },
    )
    assert bi.status_code == 200
    assert bi.json()["building_id"] == "openfreemap:999001"
