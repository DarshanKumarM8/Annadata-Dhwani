// Owner: Darshan. Warehouse and lender accounts for Store & Borrow (D5.4).
import { useState } from "react";
import { api } from "../../lib/api";
import { btn, input, Msg, Pill, Table, useAct, useLoad } from "./ui";

const FIELDS: Record<"warehouses" | "lenders", [string, string][]> = {
  warehouses: [["name", "Name"], ["operator", "Operator"], ["district_code", "District code"], ["lat", "Latitude"], ["lon", "Longitude"],
    ["capacity_qtl", "Capacity (quintals)"], ["rate_qtl_month", "Rent per quintal per month"], ["contact", "Contact"], ["email", "Login email"], ["password", "Password (10+)"]],
  lenders: [["name", "Name"], ["ltv_pct", "Lends up to % of value"], ["rate_pct_year", "Interest % a year"], ["max_days", "Maximum days"],
    ["email", "Login email"], ["password", "Password (10+)"]],
};

function AddForm({ table, onDone }: { table: keyof typeof FIELDS; onDone: () => void }) {
  const [v, setV] = useState<Record<string, string>>({});
  const [sample, setSample] = useState(true);
  const { msg, run } = useAct(onDone);
  return (
    <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); run(() => api.post(`/api/admin/partners/${table}`, { ...v, sample }), "Added.").then((r) => r && setV({})); }}>
      {FIELDS[table].map(([k, label]) => (
        <input key={k} className={input} type={k === "password" ? "password" : "text"} placeholder={label} aria-label={label} value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
      ))}
      <label className="text-sm"><input type="checkbox" checked={sample} onChange={(e) => setSample(e.target.checked)} /> sample partner</label>
      <button className={btn}>Add</button>
      <Msg m={msg} />
    </form>
  );
}

export default function PartnersTab() {
  const { data, error, reload } = useLoad<{ warehouses: any[]; lenders: any[] }>("/api/admin/partners");
  if (error) return <p className="text-red-700">{error}</p>;
  if (!data) return <p>Loading…</p>;
  return (
    <div className="space-y-6">
      <section>
        <h2 className="font-semibold">Warehouses (sign in at /warehouse)</h2>
        <Table head={["Name", "District", "Capacity", "Rent/qtl/month", "Login", ""]}>
          {data.warehouses.map((w) => (
            <tr key={w.id}><td className="px-2 py-1">{w.name}</td><td className="px-2 py-1">{w.district_code}</td><td className="px-2 py-1">{w.capacity_qtl}</td>
              <td className="px-2 py-1">{w.rate_qtl_month}</td><td className="px-2 py-1">{w.email}</td><td className="px-2 py-1">{w.sample && <Pill text="sample" tone="warn" />}</td></tr>
          ))}
        </Table>
        <AddForm table="warehouses" onDone={reload} />
      </section>
      <section>
        <h2 className="font-semibold">Lenders (sign in at /lender)</h2>
        <Table head={["Name", "Up to %", "Rate %", "Days", "Login", ""]}>
          {data.lenders.map((l) => (
            <tr key={l.id}><td className="px-2 py-1">{l.name}</td><td className="px-2 py-1">{l.ltv_pct}</td><td className="px-2 py-1">{l.rate_pct_year}</td>
              <td className="px-2 py-1">{l.max_days}</td><td className="px-2 py-1">{l.email}</td><td className="px-2 py-1">{l.sample && <Pill text="sample" tone="warn" />}</td></tr>
          ))}
        </Table>
        <AddForm table="lenders" onDone={reload} />
      </section>
    </div>
  );
}
