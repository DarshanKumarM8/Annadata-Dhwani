// Owner: Darshan. Phase 7: a buyer posts what they need before harvest; farmers hear it on the phone,
// and the platform bids the stated price for them on every matching verified lot.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../../lib/api";

type Crop = { code: string; name: string; min_price: number; max_price: number };
type District = { code: string; name: string; state: string };
type Req = {
  id: string; code: string; crop: string; crop_name: string; qty_qtl: number; bought_qtl: number; pending_qtl: number;
  remaining_qtl: number; min_grade: string; price_per_qtl: number; need_by: string; days_left: number;
  district_names: string[]; note: string | null; status: string; mine?: boolean;
};

const ERRORS: Record<string, string> = {
  HAS_STRIKES: "Your account has a missed-pickup strike, so you cannot post requirements.",
  BUYER_NOT_APPROVED: "Your account is not approved yet.",
  PRICE_OUT_OF_RANGE: "That price is outside the allowed range for this crop.",
  BAD_DATE: "Pick a date between tomorrow and 180 days from now.",
  TOO_MANY_OPEN: "You already have 20 open requirements. Cancel one first.",
  BAD_VALUE: "Check the quantity and the note.",
};

const inr = (n: number) => "₹" + n.toLocaleString("en-IN");
const field = "w-full rounded border border-slate-300 px-2 py-1.5 text-sm";

export function RequirementsTab() {
  const [opts, setOpts] = useState<{ crops: Crop[]; districts: District[] } | null>(null);
  const [mine, setMine] = useState<Req[]>([]);
  const [market, setMarket] = useState<Req[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const tomorrow = new Date(Date.now() + 86400e3).toISOString().slice(0, 10);
  const [f, setF] = useState({ crop: "", qty_qtl: "20", min_grade: "B", price_per_qtl: "", need_by: tomorrow, district: "", note: "" });

  const load = useCallback(async () => {
    const [m, all] = await Promise.all([api.get("/api/requirements/mine"), api.get("/api/requirements")]);
    setMine(m.requirements);
    setMarket(all.requirements.filter((r: Req) => !r.mine));
  }, []);

  useEffect(() => {
    api.get("/api/requirements/options").then((o) => {
      setOpts(o);
      setF((x) => ({ ...x, crop: o.crops[0]?.code ?? "" }));
    });
    load().catch(() => setErr("Could not load requirements."));
  }, [load]);

  const crop = opts?.crops.find((c) => c.code === f.crop);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      await api.post("/api/requirements", {
        crop: f.crop, qty_qtl: Number(f.qty_qtl), min_grade: f.min_grade, price_per_qtl: Number(f.price_per_qtl),
        need_by: f.need_by, districts: f.district ? [f.district] : [], note: f.note,
      });
      setF((x) => ({ ...x, note: "" }));
      await load();
    } catch (e) {
      const code = e instanceof ApiError ? e.body?.error : "";
      setErr(ERRORS[code] ?? `Could not post (${code || "network"}).`);
    } finally {
      setBusy(false);
    }
  }

  async function cancel(id: string) {
    if (!window.confirm("Cancel this requirement? Bids already placed for it stay in their auctions.")) return;
    await api.post(`/api/requirements/${id}/cancel`, {});
    await load();
  }

  return (
    <div className="grid gap-4 lg:grid-cols-12">
      <form onSubmit={submit} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 lg:col-span-4">
        <h2 className="text-lg font-bold text-slate-800">Post a requirement</h2>
        <p className="text-xs text-slate-500">
          Farmers in that district hear it on their phone. When a matching lot is verified, we bid your price for you.
          Others may still outbid you, and farmers still accept or refuse.
        </p>
        <label className="block text-sm">Crop
          <select className={field} value={f.crop} onChange={(e) => setF({ ...f, crop: e.target.value })}>
            {opts?.crops.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-sm">Quantity (quintals)
            <input className={field} type="number" min={1} max={10000} required value={f.qty_qtl}
                   onChange={(e) => setF({ ...f, qty_qtl: e.target.value })} />
          </label>
          <label className="block text-sm">Grade at least
            <select className={field} value={f.min_grade} onChange={(e) => setF({ ...f, min_grade: e.target.value })}>
              <option value="A">A</option><option value="B">B</option><option value="C">C</option>
            </select>
          </label>
        </div>
        <label className="block text-sm">Your price per quintal (₹)
          <input className={field} type="number" required min={crop?.min_price} max={crop?.max_price} value={f.price_per_qtl}
                 placeholder={crop ? `${crop.min_price} to ${crop.max_price}` : ""}
                 onChange={(e) => setF({ ...f, price_per_qtl: e.target.value })} />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-sm">Needed by
            <input className={field} type="date" required min={tomorrow} value={f.need_by}
                   onChange={(e) => setF({ ...f, need_by: e.target.value })} />
          </label>
          <label className="block text-sm">District
            <select className={field} value={f.district} onChange={(e) => setF({ ...f, district: e.target.value })}>
              <option value="">Anywhere</option>
              {opts?.districts.map((d) => <option key={d.code} value={d.code}>{d.name}, {d.state}</option>)}
            </select>
          </label>
        </div>
        <label className="block text-sm">Note (optional)
          <input className={field} maxLength={300} value={f.note} placeholder="e.g. moisture under 14%"
                 onChange={(e) => setF({ ...f, note: e.target.value })} />
        </label>
        {err && <p className="text-sm text-red-700">{err}</p>}
        <button disabled={busy || !opts} className="w-full rounded bg-emerald-700 py-2 text-sm font-semibold text-white hover:bg-emerald-800 disabled:opacity-50">
          {busy ? "Posting…" : "Post requirement"}
        </button>
      </form>

      <div className="space-y-4 lg:col-span-8">
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-lg font-bold text-slate-800">My requirements</h2>
          {mine.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : (
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500">
                <th className="py-1">Id</th><th>Crop</th><th>Bought / wanted</th><th>Price</th><th>By</th><th>Where</th><th>Status</th><th />
              </tr></thead>
              <tbody>
                {mine.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100">
                    <td className="py-1.5 font-mono text-xs">{r.code}</td>
                    <td>{r.crop_name} <span className="text-xs text-slate-500">grade {r.min_grade}+</span></td>
                    <td>
                      {r.bought_qtl} / {r.qty_qtl} q
                      {r.pending_qtl > 0 && <span className="ml-1 text-xs text-amber-700">({r.pending_qtl} q bidding)</span>}
                    </td>
                    <td>{inr(r.price_per_qtl)}</td>
                    <td>{r.need_by}</td>
                    <td className="text-xs">{r.district_names.join(", ") || "Anywhere"}</td>
                    <td><span className={`rounded px-1.5 py-0.5 text-xs ${r.status === "OPEN" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"}`}>{r.status}</span></td>
                    <td>{r.status === "OPEN" && <button type="button" onClick={() => cancel(r.id)} className="text-xs text-red-700 hover:underline">Cancel</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        <section className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-1 text-lg font-bold text-slate-800">Demand from other buyers</h2>
          <p className="mb-2 text-xs text-slate-500">Open requirements on the platform. Buyer names are not shown.</p>
          {market.length === 0 ? <p className="text-sm text-slate-500">No other open requirements.</p> : (
            <ul className="divide-y divide-slate-100 text-sm">
              {market.map((r) => (
                <li key={r.id} className="py-1.5">
                  <b>{r.remaining_qtl} q {r.crop_name}</b> grade {r.min_grade}+ at {inr(r.price_per_qtl)} by {r.need_by}
                  <span className="text-slate-500"> · {r.district_names.join(", ") || "anywhere"}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
