import { useState } from "react";
import { Building2, ChevronDown, ChevronRight, MapPin, X } from "lucide-react";
import { BUILDING_CATEGORY_LABELS } from "@/geography/config";
import {
  BUILDING_CLASSIFICATION_LABELS,
  type ConfidenceStatus,
} from "@/types/buildingIntelligence";
import type { SelectedFeatureInfo } from "@/types/geography";

interface FeatureInspectorProps {
  feature: SelectedFeatureInfo;
  onClear: () => void;
}

function StatusTag({ status }: { status: ConfidenceStatus }) {
  const cls =
    status === "VERIFIED"
      ? "conf-tag verified"
      : status === "DERIVED"
        ? "conf-tag derived"
        : status === "ESTIMATED"
          ? "conf-tag estimated"
          : "conf-tag unavailable";
  return <span className={cls}>{status}</span>;
}

function SectionHeader({
  title,
  meta,
  open,
  onToggle,
}: {
  title: string;
  meta?: string;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      className="bi-section-header"
      onClick={onToggle}
      aria-expanded={open}
    >
      <span className="bi-section-title">
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <span>{title}</span>
      </span>
      {meta && <span className="bi-section-meta mono">{meta}</span>}
    </button>
  );
}

const INFRA_LAYER_LABELS: Record<string, string> = {
  roads: "Road",
  railways: "Railway",
  bridges: "Bridge",
  tunnels: "Tunnel",
  water: "Water",
  parks: "Park",
  facilities: "Facility",
};

export function FeatureInspector({ feature, onClear }: FeatureInspectorProps) {
  const [overviewOpen, setOverviewOpen] = useState(true);
  const [physicalOpen, setPhysicalOpen] = useState(true);
  const [provenanceOpen, setProvenanceOpen] = useState(false);
  const [infraOpen, setInfraOpen] = useState(true);
  const [showRawTags, setShowRawTags] = useState(false);

  const intel = feature.intelligence;
  const tagEntries = Object.entries(intel?.raw_tags ?? feature.rawTags ?? {});

  // Non-building features (roads, railways, water, parks, facilities) stay compact.
  if (!intel) {
    const isEstimated = feature.heightQuality === "estimated";
    return (
      <aside className="feature-inspector" aria-label="Selected geographical feature">
        <div className="layer-manager-header">
          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
            <MapPin size={13} color="var(--accent)" style={{ flexShrink: 0 }} />
            <span
              title={feature.title}
              style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
            >
              {feature.title}
            </span>
          </div>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ height: 20, padding: "0 4px" }}
            onClick={onClear}
            aria-label="Clear selection"
            title="Clear selection"
          >
            <X size={13} />
          </button>
        </div>

        <div className="feature-inspector-body">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 6,
              marginBottom: 8,
            }}
          >
            <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
              {feature.category
                ? BUILDING_CATEGORY_LABELS[feature.category] ?? feature.category.replace(/_/g, " ")
                : feature.subtitle}
            </span>
            {feature.heightQuality && (
              <span className={`badge ${isEstimated ? "badge-degraded" : "badge-ok"}`}>
                <span className="badge-dot" />
                {feature.heightQuality}
              </span>
            )}
          </div>

          <div className="kv-row">
            <span className="kv-key">Coordinates</span>
            <span className="kv-value">
              {feature.coordinates.lat.toFixed(5)}, {feature.coordinates.lon.toFixed(5)}
            </span>
          </div>

          {Object.entries(feature.attributes).map(([key, value]) => (
            <div className="kv-row" key={key}>
              <span className="kv-key">{key}</span>
              <span className="kv-value">{value}</span>
            </div>
          ))}

          {tagEntries.length > 0 && (
            <div style={{ marginTop: 8, borderTop: "1px solid var(--border-subtle)", paddingTop: 6 }}>
              <button
                type="button"
                className="layer-filter-toggle"
                onClick={() => setShowRawTags((s) => !s)}
                aria-expanded={showRawTags}
              >
                {showRawTags ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                <span>
                  {feature.source.toLowerCase().includes("openstreetmap")
                    ? "Original OSM Tags"
                    : "Original Source Tags"}{" "}
                  ({tagEntries.length})
                </span>
              </button>
              {showRawTags && (
                <div className="raw-tags-box mono">
                  {tagEntries.map(([k, v]) => (
                    <div key={k} className="kv-row" style={{ fontSize: 10.5 }}>
                      <span className="kv-key">{k}</span>
                      <span className="kv-value">{String(v)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="inspector-source-note">
            <div>Source: {feature.source}</div>
            {feature.lastFetchedAt && (
              <div style={{ color: "var(--text-muted)" }}>
                Fetched: {new Date(feature.lastFetchedAt).toLocaleString()}
              </div>
            )}
            <div style={{ color: "var(--text-muted)" }}>{feature.attribution}</div>
          </div>
        </div>
      </aside>
    );
  }

  const classLabel = BUILDING_CLASSIFICATION_LABELS[intel.classification] ?? "Unknown";
  const hProv = intel.provenance.height_m;
  const fProv = intel.provenance.floors;
  const aProv = intel.provenance.footprint_area_m2;
  const eProv = intel.provenance.ground_elevation_m;
  const mProv = intel.provenance.min_height_m;
  const rProv = intel.provenance.roof;

  return (
    <aside
      className="feature-inspector building-inspector"
      aria-label="Selected geographical feature"
    >
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
          <Building2 size={13} color="var(--accent)" style={{ flexShrink: 0 }} />
          <span
            title={intel.name ?? feature.title}
            style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
          >
            {intel.name ?? "Unnamed Building"}
          </span>
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onClear}
          aria-label="Clear selection"
          title="Clear selection"
        >
          <X size={13} />
        </button>
      </div>

      <div className="feature-inspector-body" style={{ padding: "6px 8px" }}>
        <div className="bi-badge-strip">
          <span className="bi-class-pill">{classLabel}</span>
          {hProv && <StatusTag status={hProv.status} />}
          {!intel.id_is_stable && <span className="conf-tag unavailable">TEMP ID</span>}
        </div>

        {/* A. Overview */}
        <section className="bi-section">
          <SectionHeader
            title="Overview"
            open={overviewOpen}
            onToggle={() => setOverviewOpen((v) => !v)}
          />
          {overviewOpen && (
            <div className="bi-section-body">
              <div className="kv-row">
                <span className="kv-key">Name</span>
                <span className="kv-value">{intel.name ?? "Unavailable"}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Building ID</span>
                <span className="kv-value" title={intel.id_is_stable ? "Stable source identifier" : "Temporary session identifier"}>
                  {intel.building_id}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Classification</span>
                <span className="kv-value">
                  {classLabel}
                  {intel.classification_inferred && intel.classification !== "unknown" ? " (inferred)" : ""}
                </span>
              </div>
              {intel.classification_evidence && (
                <div className="kv-row">
                  <span className="kv-key">Tag Evidence</span>
                  <span className="kv-value">{intel.classification_evidence}</span>
                </div>
              )}
              <div className="kv-row">
                <span className="kv-key">Address</span>
                <span className="kv-value">{intel.address ?? "Unavailable"}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Coordinates</span>
                <span className="kv-value">
                  {intel.coordinates[1].toFixed(5)}, {intel.coordinates[0].toFixed(5)}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Availability</span>
                <span className="kv-value">{intel.data_availability_summary}</span>
              </div>
            </div>
          )}
        </section>

        {/* B. Physical Details */}
        <section className="bi-section">
          <SectionHeader
            title="Physical Details"
            meta={intel.height_m !== null ? `${intel.height_m} m` : undefined}
            open={physicalOpen}
            onToggle={() => setPhysicalOpen((v) => !v)}
          />
          {physicalOpen && (
            <div className="bi-section-body">
              <div className="kv-row">
                <span className="kv-key">Height</span>
                <span className="kv-value bi-val-with-tag">
                  <span>{intel.height_m !== null ? `${intel.height_m} m` : "Unavailable"}</span>
                  {hProv && <StatusTag status={hProv.status} />}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Floors</span>
                <span className="kv-value bi-val-with-tag">
                  <span>{intel.floors !== null ? `${intel.floors}` : "Unavailable"}</span>
                  {fProv && <StatusTag status={fProv.status} />}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Footprint Area</span>
                <span className="kv-value bi-val-with-tag">
                  <span>
                    {intel.footprint_area_m2 !== null
                      ? `${Math.round(intel.footprint_area_m2).toLocaleString()} m²`
                      : "Unavailable"}
                  </span>
                  {aProv && <StatusTag status={aProv.status} />}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Ground Elev.</span>
                <span className="kv-value bi-val-with-tag">
                  <span>
                    {intel.ground_elevation_m !== null ? `${intel.ground_elevation_m} m` : "Unavailable"}
                  </span>
                  {eProv && <StatusTag status={eProv.status} />}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Min Height</span>
                <span className="kv-value bi-val-with-tag">
                  <span>{intel.min_height_m !== null ? `${intel.min_height_m} m` : "Unavailable"}</span>
                  {mProv && <StatusTag status={mProv.status} />}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Roof</span>
                <span className="kv-value bi-val-with-tag">
                  <span>
                    {intel.roof_shape || intel.roof_material || intel.roof_colour
                      ? [intel.roof_shape, intel.roof_material, intel.roof_colour]
                          .filter(Boolean)
                          .join(" · ")
                      : "Unavailable"}
                  </span>
                  {rProv && <StatusTag status={rProv.status} />}
                </span>
              </div>
            </div>
          )}
        </section>

        {/* D. Infrastructure */}
        <section className="bi-section">
          <SectionHeader
            title="Infrastructure"
            meta={String(intel.nearby_infrastructure.length)}
            open={infraOpen}
            onToggle={() => setInfraOpen((v) => !v)}
          />
          {infraOpen && (
            <div className="bi-section-body">
              {intel.nearby_infrastructure.length === 0 ? (
                <p className="muted-note" style={{ margin: "2px 0", fontSize: 10.5 }}>
                  No mapped infrastructure within 250 m in the loaded area.
                </p>
              ) : (
                <div className="bi-infra-list">
                  {intel.nearby_infrastructure.map((rel) => (
                    <div
                      key={`${rel.layer}:${rel.id}`}
                      className="bi-infra-row"
                      title={rel.relationship_reason}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div className="bi-infra-name">
                          <span className="bi-infra-layer">
                            {INFRA_LAYER_LABELS[rel.layer] ?? rel.layer}
                          </span>
                          <span>
                            {rel.name || (rel.category ? rel.category.replace(/_/g, " ") : rel.layer)}
                          </span>
                        </div>
                        <div className="bi-infra-sub">
                          {rel.relationship === "directly_connected"
                            ? "Connected (source evidence)"
                            : "Nearby (proximity only)"}
                        </div>
                      </div>
                      <span className="mono bi-infra-dist">{Math.round(rel.distance_m)} m</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>

        {/* C. Data Provenance */}
        <section className="bi-section">
          <SectionHeader
            title="Data Provenance"
            meta={String(intel.source_identifiers.length) + " ID"}
            open={provenanceOpen}
            onToggle={() => setProvenanceOpen((v) => !v)}
          />
          {provenanceOpen && (
            <div className="bi-section-body">
              <div className="kv-row">
                <span className="kv-key">Provider</span>
                <span className="kv-value">{intel.provider}</span>
              </div>
              {intel.source_identifiers.map((sid) => (
                <div className="kv-row" key={`${sid.scheme}:${sid.value}`}>
                  <span className="kv-key">{sid.label}</span>
                  <span className="kv-value">{sid.value}</span>
                </div>
              ))}
              <div className="bi-prov-matrix">
                {Object.entries(intel.provenance).map(([prop, info]) => (
                  <div className="bi-prov-row" key={prop} title={info.note ?? info.source}>
                    <span className="kv-key">{prop.replace(/_/g, " ")}</span>
                    <span className="bi-val-with-tag">
                      <span className="bi-prov-src">{info.source}</span>
                      <StatusTag status={info.status} />
                    </span>
                  </div>
                ))}
              </div>
              {tagEntries.length > 0 && (
                <div style={{ marginTop: 6 }}>
                  <button
                    type="button"
                    className="layer-filter-toggle"
                    onClick={() => setShowRawTags((s) => !s)}
                    aria-expanded={showRawTags}
                  >
                    {showRawTags ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                    <span>Original Metadata ({tagEntries.length})</span>
                  </button>
                  {showRawTags && (
                    <div className="raw-tags-box mono">
                      {tagEntries.map(([k, v]) => (
                        <div key={k} className="kv-row" style={{ fontSize: 10 }}>
                          <span className="kv-key">{k}</span>
                          <span className="kv-value">{String(v)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        <div className="inspector-source-note">
          <div>Source: {intel.provider}</div>
          <div style={{ color: "var(--text-muted)" }}>{intel.source_attribution}</div>
        </div>
      </div>
    </aside>
  );
}
