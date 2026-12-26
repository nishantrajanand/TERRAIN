import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { ArrowLeft, RefreshCw } from "lucide-react";
import type { TrafficAnalyticsResponse } from "@/types/traffic";

interface TrafficAnalyticsViewProps {
  analytics: TrafficAnalyticsResponse | null;
  onRefresh: () => void;
  onBackToMap: () => void;
}

function EChartCard({
  title,
  option,
}: {
  title: string;
  option: echarts.EChartsOption;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    try {
      if (!chartRef.current) {
        chartRef.current = echarts.init(ref.current);
      }
      chartRef.current.setOption(option, true);
      chartRef.current.resize();
    } catch (err) {
      console.warn("[TERRAIN] ECharts render warning:", err);
    }
    const onResize = () => chartRef.current?.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
    };
  }, [option]);

  useEffect(() => {
    return () => {
      chartRef.current?.dispose();
      chartRef.current = null;
    };
  }, []);

  return (
    <div className="traffic-chart-card">
      <div className="traffic-chart-title">{title}</div>
      <div ref={ref} style={{ width: "100%", height: 175 }} />
    </div>
  );
}

export function TrafficAnalyticsView({
  analytics,
  onRefresh,
  onBackToMap,
}: TrafficAnalyticsViewProps) {
  const history = analytics?.history ?? [];
  const hasData = history.length > 0;
  const times = history.map((p) => `${p.sim_time_s.toFixed(0)}s`);

  const speedOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 42, right: 16, top: 18, bottom: 26 },
    xAxis: { type: "category", data: times, axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", name: "km/h", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "Avg Speed",
        type: "line",
        smooth: true,
        data: history.map((p) => p.avg_speed_kph),
        lineStyle: { color: "#2563eb", width: 2 },
        itemStyle: { color: "#2563eb" },
        areaStyle: { color: "rgba(37, 99, 235, 0.12)" },
      },
    ],
  };

  const volumeOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    grid: { left: 44, right: 44, top: 28, bottom: 26 },
    xAxis: { type: "category", data: times, axisLabel: { fontSize: 10 } },
    yAxis: [
      { type: "value", name: "Active", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
      { type: "value", name: "veh/h", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    ],
    series: [
      {
        name: "Active Vehicles",
        type: "line",
        smooth: true,
        data: history.map((p) => p.active_vehicles),
        lineStyle: { color: "#0d9488", width: 2 },
        itemStyle: { color: "#0d9488" },
      },
      {
        name: "Flow (veh/h)",
        type: "bar",
        yAxisIndex: 1,
        data: history.map((p) => p.traffic_flow_vph),
        itemStyle: { color: "rgba(100, 116, 139, 0.35)" },
      },
    ],
  };

  const congestionOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 42, right: 16, top: 18, bottom: 26 },
    xAxis: { type: "category", data: times, axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", name: "%", max: 100, nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "Congested Roads %",
        type: "line",
        smooth: true,
        data: history.map((p) => Number((p.congestion_ratio * 100).toFixed(1))),
        lineStyle: { color: "#dc2626", width: 2 },
        itemStyle: { color: "#dc2626" },
        areaStyle: { color: "rgba(220, 38, 38, 0.12)" },
      },
    ],
  };

  const travelTimeOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    grid: { left: 42, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: times, axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", name: "sec", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "Avg Travel Time",
        type: "line",
        smooth: true,
        data: history.map((p) => p.avg_travel_time_s),
        lineStyle: { color: "#d97706", width: 2 },
        itemStyle: { color: "#d97706" },
      },
      {
        name: "Avg Wait Time",
        type: "line",
        smooth: true,
        data: history.map((p) => p.avg_wait_s),
        lineStyle: { color: "#6366f1", width: 1.5, type: "dashed" },
        itemStyle: { color: "#6366f1" },
      },
    ],
  };

  const vtDist = analytics?.vehicle_type_distribution;
  const vtEntries = vtDist
    ? [
        { name: "Car", value: vtDist.car ?? 0 },
        { name: "Motorcycle", value: vtDist.motorcycle ?? 0 },
        { name: "Bus", value: vtDist.bus ?? 0 },
        { name: "Truck", value: vtDist.truck ?? 0 },
        { name: "Emergency", value: vtDist.emergency ?? 0 },
      ]
    : [];

  const categoryOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 42, right: 16, top: 18, bottom: 26 },
    xAxis: { type: "category", data: vtEntries.map((e) => e.name), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", name: "Trips", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "Vehicles Spawned",
        type: "bar",
        data: vtEntries.map((e) => e.value),
        itemStyle: { color: "#2563eb", borderRadius: [3, 3, 0, 0] },
      },
    ],
  };

  return (
    <div className="traffic-analytics-page">
      <div className="traffic-analytics-header">
        <div>
          <h1 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>
            Traffic Simulation Analytics
          </h1>
          <p className="muted-note" style={{ marginTop: 2 }}>
            All charts reflect real outputs from the deterministic simulation engine{" "}
            {analytics ? `(seed ${analytics.seed} · ${analytics.demand_level} demand · t=${analytics.sim_time_s.toFixed(1)}s)` : ""}.
            <strong> Simulated data — not live real-world traffic.</strong>
          </p>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button type="button" className="btn" onClick={onRefresh}>
            <RefreshCw size={13} /> Refresh
          </button>
          <button type="button" className="btn btn-primary" onClick={onBackToMap}>
            <ArrowLeft size={13} /> Back to Map
          </button>
        </div>
      </div>

      {!hasData ? (
        <div className="traffic-empty-analytics">
          <strong>No simulation data recorded yet.</strong>
          <p className="muted-note" style={{ marginTop: 4 }}>
            Switch to <strong>Geography</strong>, open the <strong>Traffic</strong> panel, build the road network, and start a simulation to populate real charts here.
          </p>
        </div>
      ) : (
        <>
          <div className="traffic-kpi-grid">
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Active / Generated</span>
              <span className="traffic-kpi-val">
                {analytics!.overview.active_vehicles} / {analytics!.overview.total_generated_vehicles}
              </span>
            </div>
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Avg Speed</span>
              <span className="traffic-kpi-val">{analytics!.overview.avg_speed_kph.toFixed(1)} km/h</span>
            </div>
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Avg Travel Time</span>
              <span className="traffic-kpi-val">{analytics!.overview.avg_travel_time_s.toFixed(1)} s</span>
            </div>
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Avg Wait Time</span>
              <span className="traffic-kpi-val">{analytics!.overview.avg_wait_s.toFixed(1)} s</span>
            </div>
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Congested Segments</span>
              <span className="traffic-kpi-val">{analytics!.overview.congested_edge_count}</span>
            </div>
            <div className="traffic-kpi">
              <span className="traffic-kpi-label">Max Queue</span>
              <span className="traffic-kpi-val">{analytics!.overview.max_queue_length} veh</span>
            </div>
          </div>

          <div className="traffic-charts-grid">
            <EChartCard title="Average Speed Over Time (km/h)" option={speedOption} />
            <EChartCard title="Traffic Volume & Flow Over Time" option={volumeOption} />
            <EChartCard title="Congestion Ratio Over Time (%)" option={congestionOption} />
            <EChartCard title="Average Travel & Wait Time (s)" option={travelTimeOption} />
            <EChartCard title="Vehicle Category Distribution" option={categoryOption} />
          </div>
        </>
      )}
    </div>
  );
}
