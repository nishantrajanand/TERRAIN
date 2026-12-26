/** Bounded copy of what is on screen. Never sends whole map datasets. */
export function buildSession(input: {
  city: { name: string; lat: number; lon: number } | null;
  camera: object | null;
  area: object | null;
  environment: Record<string, any> | null;
  map: { layers: any[]; selected: object | null };
  viewport?: object | null;
  previous?: object | null;
}) {
  const arrays = Object.entries(input.area ?? {}).filter((e): e is [string, any[]] => Array.isArray(e[1]) && e[0] !== "layers");
  const named = (list: any[], limit: number) =>
    list.filter((x) => x?.name).slice(0, limit).map((x) => ({
      name: String(x.name).slice(0, 80), category: x.category ?? null, center: x.center ?? null, height_m: x.height_m ?? null,
    }));
  const buildings = arrays.find(([key]) => key === "buildings")?.[1];
  const env = input.environment;
  const trim = (v: unknown) => (v && JSON.stringify(v).length < 12000 ? v : null);
  return {
    city: input.city && { name: input.city.name, lat: input.city.lat, lon: input.city.lon },
    camera: input.camera,
    viewport: input.viewport ?? null,
    previous: input.previous ?? null,
    points: arrays.filter(([k]) => k !== "buildings").flatMap(([kind, v]) =>
      v.filter((x) => x?.name && x.center).slice(0, 60).map((x) => ({ kind, name: String(x.name).slice(0, 80), center: x.center }))),
    layers: input.map.layers.map((l) => ({ id: l.id, visible: l.visible, status: l.status, count: l.featureCount, source: l.source, quality: l.quality })),
    selected: input.map.selected,
    buildings: buildings ? { total: buildings.length, named: named(buildings, 200),
      footprints: buildings.slice(0, 2000).filter((b) => b.id && b.center).map((b) => [b.id, b.center[0], b.center[1]]) } : null,
    infrastructure: input.area
      ? Object.fromEntries(arrays.filter(([k]) => k !== "buildings").map(([k, v]) => [k, { count: v.length, named: named(v, 8).map((x) => x.name) }]))
      : null,
    environment: env && {
      lat: env.lat, lon: env.lon, retrieved_at: env.retrieved_at, air_quality: trim(env.air_quality),
      weather: trim(env.weather), temperature: trim(env.temperature), noise: trim(env.noise),
    },
  };
}
