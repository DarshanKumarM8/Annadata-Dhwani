// Owner: Darshan. Crops (bounds, MSP), deduction rules per district, and the crop calendar (which crops a farmer hears, in order).
import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { btn, btn2, input, Msg, Table, useAct, useLoad } from "./ui";

function CropRow({ c, run }: { c: any; run: (fn: () => Promise<any>, ok?: string) => Promise<any> }) {
  const [v, setV] = useState({ msp: c.msp ?? "", min_price: c.min_price, max_price: c.max_price, max_listing_qtl: c.max_listing_qtl, agmark_name: c.agmark_name });
  const dirty = JSON.stringify(v) !== JSON.stringify({ msp: c.msp ?? "", min_price: c.min_price, max_price: c.max_price, max_listing_qtl: c.max_listing_qtl, agmark_name: c.agmark_name });
  const f = (k: keyof typeof v, w = "w-24") => <input className={`${input} ${w}`} value={v[k] as any} onChange={(e) => setV({ ...v, [k]: e.target.value })} aria-label={`${c.name_en} ${k}`} />;
  return (
    <tr>
      <td className="px-2 py-1 font-medium">{c.name_en}</td>
      <td className="px-2">{f("msp")}</td><td className="px-2">{f("min_price")}</td><td className="px-2">{f("max_price")}</td>
      <td className="px-2">{f("max_listing_qtl", "w-16")}</td><td className="px-2">{f("agmark_name", "w-56")}</td>
      <td className="px-2"><button className={btn} disabled={!dirty} onClick={() => run(() => api.put(`/api/admin/crops/${c.code}`, v), `${c.name_en} saved.`)}>Save</button></td>
    </tr>
  );
}

function Deductions() {
  const { data, reload } = useLoad<{ rules: any[] }>("/api/admin/deduction-rules");
  const { msg, run } = useAct(reload);
  return (
    <div className="mt-8">
      <h2 className="mb-1 text-lg font-semibold">Deduction rules (price floor)</h2>
      <p className="mb-2 text-xs text-stone-600">Fair floor = mandi price × (1 − percentage) − transport − handling. The percentage is a fraction: 0.02 means 2 %. A source note is required.</p>
      <Msg m={msg} />
      {data?.rules.map((r) => <RuleRow key={r.district_code} r={r} run={run} />)}
    </div>
  );
}
function RuleRow({ r, run }: { r: any; run: (fn: () => Promise<any>, ok?: string) => Promise<any> }) {
  const [v, setV] = useState({ transport_per_qtl: r.transport_per_qtl, handling_per_qtl: r.handling_per_qtl, pct_deduction: r.pct_deduction, source_note: r.source_note });
  const f = (k: keyof typeof v, w = "w-24") => <input className={`${input} ${w}`} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} aria-label={`${r.district} ${k}`} />;
  return (
    <div className="mb-2 flex flex-wrap items-center gap-2 rounded border bg-white p-2 text-sm">
      <b className="w-24">{r.district}</b> transport ₹{f("transport_per_qtl")} handling ₹{f("handling_per_qtl")} % {f("pct_deduction", "w-20")} source {f("source_note", "w-64")}
      <button className={btn} onClick={() => run(() => api.put(`/api/admin/deduction-rules/${r.district_code}`, v), `${r.district} rule saved.`)}>Save</button>
    </div>
  );
}

function Calendar({ crops, districts }: { crops: any[]; districts: any[] }) {
  const [district, setDistrict] = useState("");
  const [month, setMonth] = useState(new Date().getMonth() + 1);
  const [order, setOrder] = useState<string[]>([]);
  const { msg, run } = useAct(() => {});
  useEffect(() => { if (!district && districts[0]) setDistrict(districts[0].code); }, [districts, district]);
  useEffect(() => {
    if (!district) return;
    api.get(`/api/admin/crop-calendar?district=${district}&month=${month}`).then((r) => setOrder(r.crops.map((c: any) => c.crop_code)));
  }, [district, month]);
  const move = (i: number, d: number) => { const o = [...order]; [o[i], o[i + d]] = [o[i + d], o[i]]; setOrder(o); };
  const name = (code: string) => crops.find((c) => c.code === code)?.name_en ?? code;
  return (
    <div className="mt-8">
      <h2 className="mb-1 text-lg font-semibold">Crop calendar: the order a farmer hears</h2>
      <p className="mb-2 text-xs text-stone-600">The first three are read on page 1; key 9 reads the next three, up to 10 crops. The monthly ranking script overwrites this; a hand-set order lasts until the next run.</p>
      <div className="mb-2 flex gap-2">
        <select className={input} value={district} onChange={(e) => setDistrict(e.target.value)} aria-label="District">{districts.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}</select>
        <select className={input} value={month} onChange={(e) => setMonth(+e.target.value)} aria-label="Month">{Array.from({ length: 12 }, (_, i) => <option key={i} value={i + 1}>{new Date(2000, i).toLocaleString("en", { month: "long" })}</option>)}</select>
      </div>
      <Msg m={msg} />
      <ol className="space-y-1 text-sm">
        {order.map((c, i) => (
          <li key={c} className="flex items-center gap-2 rounded border bg-white px-2 py-1">
            <span className="w-6 text-stone-500">{i + 1}</span><span className="w-40">{name(c)}</span>
            <button className={btn2} disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${name(c)} up`}>↑</button>
            <button className={btn2} disabled={i === order.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${name(c)} down`}>↓</button>
            <button className={btn2} onClick={() => setOrder(order.filter((x) => x !== c))}>remove</button>
          </li>
        ))}
      </ol>
      <div className="mt-2 flex gap-2">
        <select className={input} value="" onChange={(e) => e.target.value && order.length < 10 && setOrder([...order, e.target.value])} aria-label="Add a crop">
          <option value="">Add a crop…</option>{crops.filter((c) => !order.includes(c.code)).map((c) => <option key={c.code} value={c.code}>{c.name_en}</option>)}
        </select>
        <button className={btn} disabled={!order.length} onClick={() => run(() => api.put("/api/admin/crop-calendar", { district_code: district, month, crops: order }), "Calendar saved.")}>Save order</button>
      </div>
    </div>
  );
}

export default function RulesTab() {
  const crops = useLoad<{ crops: any[] }>("/api/admin/crops");
  const fpos = useLoad<any>("/api/admin/fpos");
  const { msg, run } = useAct(crops.reload);
  return (
    <section>
      <h2 className="mb-1 text-lg font-semibold">Crops</h2>
      <p className="mb-2 text-xs text-stone-600">Price limits stop typing mistakes on the keypad. MSP can be empty. The Agmarknet name must match the price feed exactly. Lots are limited to 50 quintals.</p>
      <Msg m={msg} />
      <Table head={["Crop", "MSP", "Lowest price", "Highest price", "Max lot (q)", "Agmarknet name", ""]}>
        {crops.data?.crops.map((c) => <CropRow key={c.code + JSON.stringify(c)} c={c} run={run} />)}
      </Table>
      <Deductions />
      <Calendar crops={crops.data?.crops ?? []} districts={fpos.data?.districts ?? []} />
    </section>
  );
}
