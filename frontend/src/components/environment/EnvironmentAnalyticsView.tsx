import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { ArrowLeft, RefreshCw } from "lucide-react";
import type { EnvironmentAnalyticsResponse } from "@/types/environment";

interface EnvironmentAnalyticsViewProps {
  analytics: EnvironmentAnalyticsResponse | null;
  loading: boolean;
  onRefresh: () => void;
  onBackToMap: () => void;
}

function EnvChartCard({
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
      console.warn("[TERRAIN] Environment ECharts warning:", err);
    }
    const onResize = () => chartRef.current?.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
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
      <div ref={ref} style={{ width: "100%", height: 185 }} />
    </div>
  );
}

export function EnvironmentAnalyticsView({
  analytics,
  loading,
  onRefresh,
  onBackToMap,
}: EnvironmentAnalyticsViewProps) {
  const aqH = analytics?.air_quality.history ?? [];
  const wH = analytics?.weather.hourly ?? [];
  const aqTimes = aqH.map((p) => p.timestamp.slice(5, 16));
  const wTimes = wH.map((p) => `${p.timestamp.slice(5, 16)}${p.is_forecast ? "*" : ""}`);

  const pm25Opt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 46, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: aqTimes, axisLabel: { fontSize: 9.5 } },
    yAxis: { type: "value", name: "µg/m³", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "PM2.5 (Est.)",
        type: "line",
        smooth: true,
        data: aqH.map((p) => p.pm2_5),
        lineStyle: { color: "#dc2626", width: 2 },
        itemStyle: { color: "#dc2626" },
        areaStyle: { color: "rgba(220, 38, 38, 0.1)" },
      },
    ],
  };

  const pm10Opt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 46, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: aqTimes, axisLabel: { fontSize: 9.5 } },
    yAxis: { type: "value", name: "µg/m³", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "PM10 (Est.)",
        type: "line",
        smooth: true,
        data: aqH.map((p) => p.pm10),
        lineStyle: { color: "#d97706", width: 2 },
        itemStyle: { color: "#d97706" },
        areaStyle: { color: "rgba(217, 119, 6, 0.1)" },
      },
    ],
  };

  const tempOpt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    legend: { top: 0, textStyle: { fontSize: 9.5 } },
    grid: { left: 46, right: 16, top: 30, bottom: 26 },
    xAxis: { type: "category", data: wTimes, axisLabel: { fontSize: 9.5 } },
    yAxis: { type: "value", name: "°C", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "Air temperature at 2 m (°C)",
        type: "line",
        smooth: true,
        data: wH.map((p) => p.temperature_2m_c),
        lineStyle: { color: "#2563eb", width: 2 },
        itemStyle: { color: "#2563eb" },
      },
      {
        name: "Soil temperature at 0 cm (°C)",
        type: "line",
        smooth: true,
        data: wH.map((p) => p.surface_temperature_0cm_c),
        lineStyle: { color: "#ea580c", width: 1.5, type: "dashed" },
        itemStyle: { color: "#ea580c" },
      },
    ],
  };

  const rainOpt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 46, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: wTimes, axisLabel: { fontSize: 9.5 } },
    yAxis: { type: "value", name: "mm", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "Precipitation (mm)",
        type: "bar",
        data: wH.map((p) => p.precipitation_mm),
        itemStyle: { color: "#0284c7" },
      },
    ],
  };

  const windOpt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 46, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: wTimes, axisLabel: { fontSize: 9.5 } },
    yAxis: { type: "value", name: "km/h", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "Wind 10m (km/h)",
        type: "line",
        smooth: true,
        data: wH.map((p) => p.wind_speed_kph),
        lineStyle: { color: "#0d9488", width: 2 },
        itemStyle: { color: "#0d9488" },
      },
    ],
  };

  const pollutants = analytics?.air_quality.pollutants ?? [];
  const pollCompareOpt: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 50, right: 16, top: 28, bottom: 26 },
    xAxis: { type: "category", data: pollutants.map((p) => p.label), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", name: "µg/m³", nameTextStyle: { fontSize: 9.5 }, axisLabel: { fontSize: 9.5 } },
    series: [
      {
        name: "Concentration (µg/m³)",
        type: "bar",
        data: pollutants.map((p) => p.value),
        itemStyle: { color: "#4f46e5", borderRadius: [3, 3, 0, 0] },
      },
    ],
  };

  return (
    <div className="traffic-analytics-page">
      <div className="traffic-analytics-header">
        <div>
          <h1 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>
            Environmental Intelligence Analytics
          </h1>
          <p className="muted-note" style={{ marginTop: 2 }}>
            {analytics
              ? `${analytics.location_name ?? "Selected Area"} · Open-Meteo.com (CC BY 4.0; non-commercial free tier) · ESTIMATED models · * = forecast · Obs ${analytics.weather.observation_time ?? "—"} · Retrieved ${analytics.weather.retrieved_at}`
              : "Retrieve environmental data to populate real charts."}
          </p>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button type="button" className="btn" disabled={loading} onClick={onRefresh}>
            <RefreshCw size={13} className={loading ? "spin" : undefined} /> Refresh
          </button>
          <button type="button" className="btn btn-primary" onClick={onBackToMap}>
            <ArrowLeft size={13} /> Back to Map
          </button>
        </div>
      </div>

      {!analytics ? (
        <div className="traffic-empty-analytics">
          <strong>No environmental data retrieved yet.</strong>
          <p className="muted-note" style={{ marginTop: 4 }}>
            Click <strong>Refresh</strong> above or open the <strong>Environment</strong> panel on the map to load live Open-Meteo weather, air quality, and temperature data.
          </p>
        </div>
      ) : (
        <div className="traffic-charts-grid">
          <EnvChartCard title="PM2.5 History & Short-Term Forecast (µg/m³ · Est.)" option={pm25Opt} />
          <EnvChartCard title="PM10 History & Short-Term Forecast (µg/m³ · Est.)" option={pm10Opt} />
          <EnvChartCard title="Air temperature at 2 m vs Soil temperature at 0 cm (°C · Est.)" option={tempOpt} />
          <EnvChartCard title="Precipitation / Rainfall (mm · * = forecast)" option={rainOpt} />
          <EnvChartCard title="Wind Speed at 10m (km/h · * = forecast)" option={windOpt} />
          <EnvChartCard title="Current Pollutant Comparison (µg/m³ · Est.)" option={pollCompareOpt} />
        </div>
      )}
    </div>
  );
}
