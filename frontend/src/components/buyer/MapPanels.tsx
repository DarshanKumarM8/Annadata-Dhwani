// Owner: Darshan. Phase 7: the filter bar, the warehouse setting and the watch alerts above the buyer's cluster list.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../../lib/api";
import { Cluster } from "./types";
import { Filters, NO_FILTERS, Warehouse } from "./mapTools";

const box = "rounded border border-slate-300 bg-white px-2 py-1 text-xs";

export function FilterBar({ clusters, filters, onFilters, warehouse, onWarehouse, placing, onPlacing }: {
  clusters: Cluster[]; filters: Filters; onFilters: (f: Filters) => void;
  warehouse: Warehouse | null; onWarehouse: (w: Warehouse | null) => void; placing: boolean; onPlacing: (p: boolean) => void;
}) {
  const states = [...new Set(clusters.map((c) => c.state).filter(Boolean) as string[])].sort();
  const set = (k: keyof Filters, v: string) => onFilters({ ...filters, [k]: v });
  return (
    <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <select className={box} aria-label="State" value={filters.state} onChange={(e) => set("state", e.target.value)}>
          <option value="">All states</option>
          {states.map((s) => <option key={s}>{s}</option>)}
        </select>
        <input className={`${box} w-32`} aria-label="Search district or yard" placeholder="District or yard" value={filters.search} onChange={(e) => set("search", e.target.value)} />
        <select className={box} aria-label="Grade at least" value={filters.grade} onChange={(e) => set("grade", e.target.value)}>
          <option value="">Any grade</option><option value="A">Grade A</option><option value="B">B or better</option><option value="C">C or better</option>
        </select>
        <input className={`${box} w-24`} type="number" min={0} aria-label="At least this many quintals" placeholder="Min qtl" value={filters.minQtl} onChange={(e) => set("minQtl", e.target.value)} />
        {warehouse && <input className={`${box} w-24`} type="number" min={0} aria-label="Within this many km" placeholder="Within km" value={filters.maxKm} onChange={(e) => set("maxKm", e.target.value)} />}
        <button type="button" className="text-xs text-emerald-800 underline" onClick={() => onFilters(NO_FILTERS)}>Clear</button>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
        <button type="button" className={box} onClick={() => onPlacing(!placing)}>{placing ? "Click the map now (cancel)" : warehouse ? "Move my warehouse" : "Set my warehouse"}</button>
        {warehouse && (
          <>
            <label>My carrying cost ₹
              <input className={`${box} mx-1 w-16`} type="number" min={0} step={0.05} aria-label="Rupees per quintal per km" value={warehouse.rate}
                onChange={(e) => onWarehouse({ ...warehouse, rate: Number(e.target.value) })} />per quintal per km</label>
            <button type="button" className="text-red-700 underline" onClick={() => onWarehouse(null)}>Remove</button>
          </>
        )}
      </div>
    </div>
  );
}

type Watch = { id: string; crop_code: string; crop_name: string; district_code: string | null; district: string | null; state: string | null };
type Options = { crops: { code: string; name: string }[]; districts: { code: string; name: string; state: string }[] };

const matches = (w: Watch, c: Cluster) =>
  c.crop_code === w.crop_code && (!w.district_code || c.district_code === w.district_code) && (!w.state || c.state === w.state);

export function Watches({ clusters, onOpen }: { clusters: Cluster[]; onOpen: (id: string) => void }) {
  const [list, setList] = useState<Watch[]>([]);
  const [opts, setOpts] = useState<Options | null>(null);
  const [open, setOpen] = useState(false);
  const [crop, setCrop] = useState("");
  const [region, setRegion] = useState("");                 // "", "s:<state>" or "d:<district code>"
  const [err, setErr] = useState("");
  const [dismissed, setDismissed] = useState<string[]>([]);
  const load = useCallback(() => api.get("/api/watches").then((r) => setList(r.watches)).catch(() => setList([])), []);
  useEffect(() => {
    load();
    api.get("/api/requirements/options").then((o: Options) => { setOpts(o); setCrop(o.crops[0]?.code ?? ""); }).catch(() => {});
  }, [load]);

  const hits = clusters.filter((c) => c.status === "BIDDING" && list.some((w) => matches(w, c)));
  const fresh = hits.filter((c) => !dismissed.includes(c.id));

  async function add() {
    setErr("");
    const [kind, value] = [region.slice(0, 1), region.slice(2)];
    try {
      await api.post("/api/watches", { crop, district_code: kind === "d" ? value : null, state: kind === "s" ? value : null });
      await load();
    } catch (e) {
      const code = e instanceof ApiError ? e.body?.error : "";
      setErr(code === "ALREADY_WATCHING" ? "You already watch that." : "Could not add the watch.");
    }
  }

  const states = [...new Set(opts?.districts.map((d) => d.state) ?? [])].sort();
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-2 text-xs">
      {fresh.length > 0 && (
        <div role="alert" className="mb-2 rounded border border-amber-300 bg-amber-50 p-2">
          <b>Open for bidding now</b>
          {fresh.map((c) => (
            <div key={c.id} className="flex items-center justify-between gap-2">
              <button type="button" className="text-left text-emerald-800 underline" onClick={() => onOpen(c.id)}>C-{c.code} {c.crop_name}, {c.district}, {c.total_qtl} qtl</button>
              <button type="button" aria-label={`Dismiss C-${c.code}`} onClick={() => setDismissed((d) => [...d, c.id])}>✕</button>
            </div>
          ))}
        </div>
      )}
      <button type="button" className="font-semibold text-slate-700" onClick={() => setOpen(!open)}>
        {open ? "▾" : "▸"} Watching ({list.length}){hits.length > 0 ? ` · ${hits.length} open now` : ""}
      </button>
      {open && (
        <div className="mt-2 space-y-1.5">
          <p className="text-slate-500">You are told here when a matching lot opens for bidding, while this page is open.</p>
          {list.map((w) => (
            <div key={w.id} className="flex justify-between">
              <span>{w.crop_name} · {w.district ?? w.state ?? "anywhere"}</span>
              <button type="button" className="text-red-700 underline" onClick={() => api.post(`/api/watches/${w.id}/remove`, {}).then(load)}>Remove</button>
            </div>
          ))}
          <div className="flex flex-wrap gap-1.5">
            <select className={box} aria-label="Crop to watch" value={crop} onChange={(e) => setCrop(e.target.value)}>
              {opts?.crops.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
            <select className={box} aria-label="Where to watch" value={region} onChange={(e) => setRegion(e.target.value)}>
              <option value="">Anywhere</option>
              {states.map((s) => <option key={s} value={`s:${s}`}>All of {s}</option>)}
              {opts?.districts.map((d) => <option key={d.code} value={`d:${d.code}`}>{d.name}, {d.state}</option>)}
            </select>
            <button type="button" className="rounded bg-emerald-700 px-3 py-1 font-semibold text-white disabled:opacity-50" disabled={!crop} onClick={add}>Watch</button>
          </div>
          {err && <p className="text-red-700">{err}</p>}
        </div>
      )}
    </div>
  );
}
