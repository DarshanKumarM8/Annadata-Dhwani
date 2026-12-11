// Owner: Darshan. Price feed status per district and crop, "refresh now", and manual entry (with a source note) when the feed is down.
import { useState } from "react";
import { api } from "../../lib/api";
import { btn, btn2, input, inr, Msg, Pill, Table, useAct, useLoad, when } from "./ui";

export default function PricesTab() {
  const { data, error, reload } = useLoad<{ prices: any[]; runs: any[] }>("/api/admin/prices/status");
  const { msg, run } = useAct(reload);
  const [busy, setBusy] = useState(false);
  const [m, setM] = useState({ district_code: "", crop_code: "", market: "", modal_price: "", price_date: new Date().toISOString().slice(0, 10), source_note: "" });
  const districts = Array.from(new Map(data?.prices.map((p) => [p.district_code, p.district]) ?? []));
  const crops = Array.from(new Map(data?.prices.map((p) => [p.crop_code, p.crop]) ?? []));
  const age = (d?: string) => (d ? Math.floor((Date.now() - new Date(d).getTime()) / 86400000) : null);
  return (
    <section>
      <div className="mb-2 flex items-center gap-3">
        <h2 className="text-lg font-semibold">Prices</h2>
        <button className={btn} disabled={busy} onClick={async () => { setBusy(true); await run(() => api.post("/api/admin/prices/refresh", {}), "Prices refreshed."); setBusy(false); }}>{busy ? "Refreshing…" : "Refresh now"}</button>
      </div>
      {error && <p className="text-red-700">{error}</p>}
      <Msg m={msg} />
      <p className="mb-2 text-xs text-stone-600">
        Scheduled runs (10:30 and 14:30 IST):{" "}
        {data?.runs.length ? data.runs.slice(0, 4).map((r) => <span key={r.run_date + r.slot} className="mr-2">{r.run_date} {r.slot} <Pill text={r.ok ? "ok" : `failed (${r.attempts})`} tone={r.ok ? "ok" : "bad"} /></span>) : "none yet"}
      </p>
      <Table head={["District", "Crop", "Newest price", "Last fetched", "Days of data (90 d)", "Prices (7 days)", "Floor basis", "Floor (₹/q)"]}>
        {data?.prices.map((p) => {
          const a = age(p.last_price_date);
          return (
            <tr key={p.district_code + p.crop_code}>
              <td className="px-2 py-1">{p.district}</td><td className="px-2">{p.crop}</td>
              <td className="px-2">{p.last_price_date ?? "none"} {a != null && <Pill text={`${a} d old`} tone={a <= 2 ? "ok" : a <= 7 ? "warn" : "bad"} />}</td>
              <td className="px-2 text-xs">{when(p.last_fetched)}</td><td className="px-2">{p.days_of_data}</td><td className="px-2">{p.prices_7d}</td>
              <td className="px-2 text-xs">{p.floor_basis ?? "no floor"}</td><td className="px-2">{inr(p.afpp)}</td>
            </tr>
          );
        })}
      </Table>
      <h3 className="mb-1 mt-6 font-semibold">Enter a price by hand</h3>
      <p className="mb-2 text-xs text-stone-600">Use when the feed is down. Say where the price came from; it is saved with your name in the audit log and used for today's floor.</p>
      <div className="flex flex-wrap items-end gap-2 rounded border bg-white p-3">
        <select className={input} value={m.district_code} onChange={(e) => setM({ ...m, district_code: e.target.value })} aria-label="District"><option value="">District…</option>{districts.map(([c, n]) => <option key={c as string} value={c as string}>{n as string}</option>)}</select>
        <select className={input} value={m.crop_code} onChange={(e) => setM({ ...m, crop_code: e.target.value })} aria-label="Crop"><option value="">Crop…</option>{crops.map(([c, n]) => <option key={c as string} value={c as string}>{n as string}</option>)}</select>
        <input className={input} placeholder="Market (e.g. Mandya APMC)" value={m.market} onChange={(e) => setM({ ...m, market: e.target.value })} aria-label="Market" />
        <input className={`${input} w-28`} placeholder="Modal ₹/q" inputMode="numeric" value={m.modal_price} onChange={(e) => setM({ ...m, modal_price: e.target.value })} aria-label="Modal price" />
        <input className={input} type="date" value={m.price_date} onChange={(e) => setM({ ...m, price_date: e.target.value })} aria-label="Price date" />
        <input className={`${input} w-72`} placeholder="Source (who told you, which board)" value={m.source_note} onChange={(e) => setM({ ...m, source_note: e.target.value })} aria-label="Source note" />
        <button className={btn2} disabled={!m.district_code || !m.crop_code || !m.market || !m.modal_price || m.source_note.length < 5}
          onClick={() => run(() => api.post("/api/admin/prices/manual", { ...m, modal_price: +m.modal_price }), "Price saved and the floor recomputed.")}>Save price</button>
      </div>
    </section>
  );
}
