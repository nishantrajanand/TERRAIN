import type { EarthquakeLayerCoverage } from "@/types/earthquake";

const EARTH_RADIUS_KM = 6371.0088;

export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dp = ((lat2 - lat1) * Math.PI) / 180;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const sinP = Math.sin(dp * 0.5);
  const sinL = Math.sin(dl * 0.5);
  const a = Math.max(0, Math.min(1, sinP * sinP + Math.cos(p1) * Math.cos(p2) * sinL * sinL));
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(a));
}

function azimuthBin(epiLat: number, epiLon: number, lat: number, lon: number, bins: number): number {
  const cosLat = Math.max(0.05, Math.cos((epiLat * Math.PI) / 180));
  const dx = (lon - epiLon) * cosLat;
  const dy = lat - epiLat;
  const ang = (Math.atan2(dx, dy) + Math.PI * 2) % (Math.PI * 2);
  return Math.min(bins - 1, Math.floor((ang / (Math.PI * 2)) * bins));
}

export interface SpatialSampleResult<T> {
  selected: T[];
  coverage: EarthquakeLayerCoverage;
}

/**
 * Build a deterministic canonical fingerprint for missing-ID tie-breaking.
 *
 * Uses coordinates (7 decimal places ≈ 1 cm) plus optional attribute fingerprint so
 * missing-ID features with distinct attributes or locations sort identically regardless
 * of input array order. Exact indistinguishable missing-ID duplicates remain separate
 * via their deterministic duplicate occurrence rank (`dupRank`).
 */
function buildMissingFingerprint(
  lat: number,
  lon: number,
  attrFingerprint?: string,
): string {
  const base = `${lat.toFixed(7)},${lon.toFixed(7)}`;
  return attrFingerprint ? `${base}|${attrFingerprint}` : base;
}

/**
 * Deterministic coprime rank for the final partial round-robin allocation.
 *
 * Eliminates systematic preference for lower radial bands or northern azimuth sectors
 * (aBin=0) when the final round is incomplete. Full rounds remain strictly uniform
 * across all non-empty sectors; any remainder slots cycle evenly across azimuth
 * quadrants and radial bands.
 */
function partialRoundOrderKey(rBand: number, aBin: number, radialBands: number, azimuthBins: number): number {
  // Use coprime strides (7 mod 12, 3 mod 5; generalized fallback for other sizes)
  const aStride = azimuthBins === 12 ? 7 : Math.max(1, Math.floor(azimuthBins / 2) - 1 || 1);
  const rStride = radialBands === 5 ? 3 : Math.max(1, Math.floor(radialBands / 2) || 1);
  const aRank = (aBin * aStride + rBand * 5) % Math.max(1, azimuthBins);
  const rRank = (rBand * rStride + aBin * 2) % Math.max(1, radialBands);
  return rRank * Math.max(1, azimuthBins) + aRank;
}

/**
 * Deterministic deduplication + epicentre-priority + fair radial×azimuth stratified selection.
 *
 * Guarantees:
 * - Each stable non-empty feature ID is counted once per category.
 * - Features with missing/empty IDs are preserved separately (never merged with each other).
 * - Missing-ID tie-breaking uses a canonical coordinate+attribute fingerprint so reversing
 *   input order does not change selection when distinguishing attributes exist.
 *   Only exact indistinguishable missing-ID records fall back to arrival occurrence rank.
 * - Distinct IDs sharing identical coordinates are never merged.
 * - Features outside `analysisRadiusKm` are excluded before counting `eligible_in_radius`.
 * - When `eligible_in_radius > maxItems`, reserves a nearest-to-epicentre priority core (25%)
 *   and distributes the remaining 75% across radial×azimuth sectors using full uniform rounds
 *   followed by a fair coprime-ordered partial final round (no systematic northern/inner bias).
 */
export function selectSpatiallyRepresentative<T>(
  items: T[],
  opts: {
    getId: (item: T) => string | null | undefined;
    getCoords: (item: T) => { lat: number; lon: number } | null;
    getFingerprint?: (item: T) => string;
    epicentreLat: number;
    epicentreLon: number;
    analysisRadiusKm: number;
    maxItems: number;
    radialBands?: number;
    azimuthBins?: number;
  },
): SpatialSampleResult<T> {
  const {
    getId,
    getCoords,
    getFingerprint,
    epicentreLat,
    epicentreLon,
    analysisRadiusKm,
    maxItems,
    radialBands = 5,
    azimuthBins = 12,
  } = opts;

  const seenIds = new Set<string>();
  const missingFpCounts = new Map<string, number>();
  let duplicatesRemoved = 0;
  let missingIds = 0;

  interface IndexedItem {
    item: T;
    tieKey: string;
    distKm: number;
    rBand: number;
    aBin: number;
    sectorKey: number;
  }

  const eligible: IndexedItem[] = [];
  let deduplicated = 0;

  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const rawId = (getId(item) ?? "").trim();
    const coords = getCoords(item);

    let tieKey: string;
    if (!rawId) {
      missingIds += 1;
      const attrFp = getFingerprint ? getFingerprint(item) : "";
      const fp = coords
        ? buildMissingFingerprint(coords.lat, coords.lon, attrFp)
        : `nocoord|${attrFp}`;
      const rank = missingFpCounts.get(fp) ?? 0;
      missingFpCounts.set(fp, rank + 1);
      // Fallback rank applies ONLY when coordinates AND fingerprint are indistinguishable.
      tieKey = `__missing__:${fp}:${String(rank).padStart(7, "0")}`;
    } else {
      if (seenIds.has(rawId)) {
        duplicatesRemoved += 1;
        continue;
      }
      seenIds.add(rawId);
      tieKey = rawId;
    }
    deduplicated += 1;

    if (!coords) continue;
    const distKm = haversineKm(epicentreLat, epicentreLon, coords.lat, coords.lon);
    if (distKm > analysisRadiusKm) continue;

    const rBand = Math.min(
      radialBands - 1,
      Math.floor((distKm / Math.max(0.001, analysisRadiusKm)) * radialBands),
    );
    const aBin = azimuthBin(epicentreLat, epicentreLon, coords.lat, coords.lon, azimuthBins);
    eligible.push({
      item,
      tieKey,
      distKm,
      rBand,
      aBin,
      sectorKey: rBand * azimuthBins + aBin,
    });
  }

  eligible.sort((a, b) => {
    if (a.distKm !== b.distKm) return a.distKm - b.distKm;
    return a.tieKey < b.tieKey ? -1 : a.tieKey > b.tieKey ? 1 : 0;
  });

  const eligCount = eligible.length;
  if (eligCount <= maxItems) {
    return {
      selected: eligible.map((x) => x.item),
      coverage: {
        client_reported_loaded: items.length,
        client_reported_eligible_in_radius: eligCount,
        client_reported_duplicates_removed: duplicatesRemoved,
        client_reported_missing_ids: missingIds,
        client_selection_method: "complete",
        loaded: items.length,
        deduplicated,
        duplicates_removed: duplicatesRemoved,
        missing_ids: missingIds,
        eligible_in_radius: eligCount,
        submitted: eligCount,
        analyzed: eligCount,
        omitted: 0,
        coverage_pct: 100.0,
        truncated: false,
        selection_method: "complete",
      },
    };
  }

  // Reserve 25% strictly nearest to epicentre; stratify remaining 75% across radial×azimuth sectors.
  const coreCount = Math.floor(maxItems * 0.25);
  const chosen: IndexedItem[] = [];
  const chosenKeys = new Set<string>();

  for (let i = 0; i < coreCount && i < eligible.length; i++) {
    chosen.push(eligible[i]);
    chosenKeys.add(eligible[i].tieKey);
  }

  const buckets = new Map<number, { rBand: number; aBin: number; list: IndexedItem[] }>();
  for (let i = coreCount; i < eligible.length; i++) {
    const entry = eligible[i];
    if (chosenKeys.has(entry.tieKey)) continue;
    const b = buckets.get(entry.sectorKey);
    if (b) b.list.push(entry);
    else buckets.set(entry.sectorKey, { rBand: entry.rBand, aBin: entry.aBin, list: [entry] });
  }

  // Precompute deterministic fair sector order for the partial final round.
  const fairSectorKeys = Array.from(buckets.entries())
    .sort(([, A], [, B]) => {
      const ka = partialRoundOrderKey(A.rBand, A.aBin, radialBands, azimuthBins);
      const kb = partialRoundOrderKey(B.rBand, B.aBin, radialBands, azimuthBins);
      if (ka !== kb) return ka - kb;
      const sa = A.rBand * azimuthBins + A.aBin;
      const sb = B.rBand * azimuthBins + B.aBin;
      return sa - sb;
    })
    .map(([k]) => k);

  const cursors = new Map<number, number>();
  for (const k of fairSectorKeys) cursors.set(k, 0);

  // Step 1: Full uniform rounds while remaining slots cover every active non-empty sector.
  while (chosen.length < maxItems) {
    const active = fairSectorKeys.filter((k) => cursors.get(k)! < buckets.get(k)!.list.length);
    if (active.length === 0) break;
    const remaining = maxItems - chosen.length;
    if (remaining >= active.length) {
      for (const k of active) {
        const cur = cursors.get(k)!;
        chosen.push(buckets.get(k)!.list[cur]);
        cursors.set(k, cur + 1);
      }
    } else {
      // Step 2: Fair partial final round — greedily assign remainder slots to the
      // least-represented azimuth bins and radial bands (breaking ties by coprime fair rank).
      // The nearest-25% core is already locked in `chosen` and never sacrificed.
      const azCounts = new Array<number>(azimuthBins).fill(0);
      const rCounts = new Array<number>(radialBands).fill(0);
      for (const c of chosen) {
        azCounts[c.aBin] += 1;
        rCounts[c.rBand] += 1;
      }
      const pool = new Set(active);
      for (let j = 0; j < remaining && pool.size > 0; j++) {
        let bestKey: number | null = null;
        let bestAz = Infinity;
        let bestR = Infinity;
        let bestFair = Infinity;
        for (const k of pool) {
          const b = buckets.get(k)!;
          const ac = azCounts[b.aBin];
          const rc = rCounts[b.rBand];
          const fk = partialRoundOrderKey(b.rBand, b.aBin, radialBands, azimuthBins);
          if (
            ac < bestAz ||
            (ac === bestAz && rc < bestR) ||
            (ac === bestAz && rc === bestR && fk < bestFair)
          ) {
            bestKey = k;
            bestAz = ac;
            bestR = rc;
            bestFair = fk;
          }
        }
        if (bestKey === null) break;
        pool.delete(bestKey);
        const b = buckets.get(bestKey)!;
        const cur = cursors.get(bestKey)!;
        if (cur < b.list.length) {
          chosen.push(b.list[cur]);
          cursors.set(bestKey, cur + 1);
          azCounts[b.aBin] += 1;
          rCounts[b.rBand] += 1;
        }
      }
      break;
    }
  }

  const omitted = Math.max(0, eligCount - chosen.length);
  return {
    selected: chosen.map((x) => x.item),
    coverage: {
      client_reported_loaded: items.length,
      client_reported_eligible_in_radius: eligCount,
      client_reported_duplicates_removed: duplicatesRemoved,
      client_reported_missing_ids: missingIds,
      client_selection_method: "epicentre_priority_fair_stratified_radial_azimuth",
      loaded: items.length,
      deduplicated,
      duplicates_removed: duplicatesRemoved,
      missing_ids: missingIds,
      eligible_in_radius: eligCount,
      submitted: chosen.length,
      analyzed: chosen.length,
      omitted,
      coverage_pct: eligCount > 0 ? Math.round((chosen.length / eligCount) * 1000) / 10 : 100.0,
      truncated: omitted > 0,
      selection_method: "epicentre_priority_fair_stratified_radial_azimuth",
    },
  };
}
