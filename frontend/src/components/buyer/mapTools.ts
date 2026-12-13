// Owner: Darshan. Phase 7 map: filters, grouping by zoom, distance from the buyer's warehouse.
import { Cluster } from "./types";

export type Filters = { state: string; search: string; grade: string; minQtl: string; maxKm: string };
export const NO_FILTERS: Filters = { state: "", search: "", grade: "", minQtl: "", maxKm: "" };
export type Warehouse = { lat: number; lon: number; rate: number };   // rate: rupees per quintal per km, the buyer's own figure

/** Straight-line distance. Road distance is longer; the screen says so. */
export function km(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = (x: number) => (x * Math.PI) / 180;
  const h = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lon - a.lon) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

export function applyFilters(list: Cluster[], f: Filters, wh: Warehouse | null): Cluster[] {
  const q = f.search.trim().toLowerCase();
  const rank: Record<string, number> = { A: 3, B: 2, C: 1 };
  return list.filter(
    (c) =>
      (!f.state || c.state === f.state) &&
      (!q || `${c.district} ${c.collection_point.name}`.toLowerCase().includes(q)) &&
      (!f.grade || (c.grade !== null && rank[c.grade] >= rank[f.grade])) &&
      (!f.minQtl || c.total_qtl >= Number(f.minQtl)) &&
      (!f.maxKm || !wh || km(wh, c.collection_point) <= Number(f.maxKm)),
  );
}

export type Group = { key: string; name: string; lat: number; lon: number; qtl: number; count: number };

export function groupBy(list: Cluster[], by: "state" | "district"): Group[] {
  const groups = new Map<string, Group>();
  for (const c of list) {
    const name = (by === "state" ? c.state : c.district) ?? "Unknown";
    const key = (by === "state" ? c.state : c.district_code) ?? name;
    const g = groups.get(key) ?? { key, name, lat: 0, lon: 0, qtl: 0, count: 0 };
    g.lat = (g.lat * g.count + c.collection_point.lat) / (g.count + 1);
    g.lon = (g.lon * g.count + c.collection_point.lon) / (g.count + 1);
    g.qtl += c.total_qtl;
    g.count += 1;
    groups.set(key, g);
  }
  return [...groups.values()];
}
