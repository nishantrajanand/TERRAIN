import type { LucideIcon } from "lucide-react";
import {
  Activity,
  Bot,
  Building2,
  Car,
  CloudRain,
  Flame,
  Globe,
  LayoutDashboard,
  Map,
  Settings,
  Zap,
} from "lucide-react";

export type TopViewId =
  | "geography"
  | "simulation"
  | "analytics"
  | "assistant"
  | "settings";

export type ModuleId =
  | "overview"
  | "geography"
  | "buildings"
  | "traffic"
  | "environment"
  | "disaster"
  | "energy"
  | "urban_planning"
  | "simulations"
  | "intelligence"
  | "analytics"
  | "settings";

export interface ModuleDefinition {
  id: ModuleId;
  label: string;
  icon: LucideIcon;
  implemented: boolean;
  plannedStep: string;
  description: string;
  requiredData: string[];
  showInLeftSidebar: boolean;
  topView?: TopViewId;
}

export const MODULES: ModuleDefinition[] = [
  {
    id: "overview",
    label: "Overview",
    icon: LayoutDashboard,
    implemented: true,
    plannedStep: "Step 0",
    description: "Live system diagnostics for backend API, PostgreSQL/PostGIS, local Ollama AI, and geography configuration.",
    requiredData: ["Backend /api/v1/health"],
    showInLeftSidebar: true,
  },
  {
    id: "geography",
    label: "Geography",
    icon: Globe,
    implemented: true,
    plannedStep: "Step 0 / Step 1",
    description: "CesiumJS geographical viewer foundation with isolated Three.js custom-object bridge and OpenStreetMap configuration.",
    requiredData: ["OpenStreetMap tile source", "Local GIS layers (Step 1)"],
    showInLeftSidebar: true,
    topView: "geography",
  },
  {
    id: "buildings",
    label: "Buildings",
    icon: Building2,
    implemented: false,
    plannedStep: "Step 2",
    description: "Real-world building footprints, heights, land-use metadata, and extruded 3D geometry sourced from OSM/GIS data.",
    requiredData: ["PostGIS building footprints", "OSM building tags"],
    showInLeftSidebar: true,
  },
  {
    id: "traffic",
    label: "Traffic",
    icon: Car,
    implemented: false,
    plannedStep: "Step 3",
    description: "Road network graphs and transportation simulation prepared for future SUMO/TraCI integration.",
    requiredData: ["OSM road network", "SUMO runtime"],
    showInLeftSidebar: true,
  },
  {
    id: "environment",
    label: "Environment",
    icon: CloudRain,
    implemented: false,
    plannedStep: "Step 4",
    description: "Air quality, urban heat, vegetation, and weather observation layers from verified external/local datasets.",
    requiredData: ["DEM / land-cover rasters", "Environmental sensor feeds"],
    showInLeftSidebar: true,
  },
  {
    id: "disaster",
    label: "Disaster Management",
    icon: Flame,
    implemented: false,
    plannedStep: "Step 5",
    description: "Flood, hazard zone, and emergency evacuation modeling bound to real terrain and road networks.",
    requiredData: ["High-resolution DEM", "Hydrological & road network data"],
    showInLeftSidebar: true,
  },
  {
    id: "energy",
    label: "Energy",
    icon: Zap,
    implemented: false,
    plannedStep: "Step 6",
    description: "Power distribution infrastructure, load estimates, and solar/renewable potential analysis.",
    requiredData: ["Utility/grid GeoJSON", "Building energy metadata"],
    showInLeftSidebar: true,
  },
  {
    id: "urban_planning",
    label: "Urban Planning",
    icon: Map,
    implemented: false,
    plannedStep: "Step 7",
    description: "Zoning analysis, scenario creation, and side-by-side comparison of urban interventions.",
    requiredData: ["Parcel/zoning layers", "Scenario database tables"],
    showInLeftSidebar: true,
  },
  {
    id: "simulations",
    label: "Simulations",
    icon: Activity,
    implemented: false,
    plannedStep: "Step 3+",
    description: "Unified scenario execution manager built on simulation/shared/interfaces.py.",
    requiredData: ["Simulation engine adapters (SUMO, flood, energy)"],
    showInLeftSidebar: true,
    topView: "simulation",
  },
  {
    id: "intelligence",
    label: "Intelligence",
    icon: Bot,
    implemented: true,
    plannedStep: "Step 0 (connectivity)",
    description: "Local Ollama AI connectivity console. Full RAG, embeddings, and permission-gated tool calling are deferred.",
    requiredData: ["Local Ollama service", "Configured model (e.g. qwen3:8b)"],
    showInLeftSidebar: true,
    topView: "assistant",
  },
  {
    id: "analytics",
    label: "Analytics",
    icon: Activity,
    implemented: false,
    plannedStep: "Step 4+",
    description: "Apache ECharts analytical workspace prepared for real simulation outputs and comparative scenario metrics.",
    requiredData: ["Simulation results from PostgreSQL"],
    showInLeftSidebar: false,
    topView: "analytics",
  },
  {
    id: "settings",
    label: "Settings",
    icon: Settings,
    implemented: true,
    plannedStep: "Step 0",
    description: "System diagnostics, Ollama AI connection manager, database status, geography source, and permission boundaries.",
    requiredData: ["Backend /api/v1/health", "Backend /api/v1/ai/status"],
    showInLeftSidebar: false,
    topView: "settings",
  },
];

export const LEFT_SIDEBAR_MODULES = MODULES.filter((m) => m.showInLeftSidebar);

export function getModuleById(id: ModuleId): ModuleDefinition {
  return MODULES.find((m) => m.id === id) ?? MODULES[0];
}
