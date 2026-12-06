// Owner: Darshan. All deals with filters, disputes to resolve, ledger totals, CSV export.
import { useState } from "react";
import { api } from "../../lib/api";
import { btn, btn2, input, inr, Msg, Pill, Table, useAct, useLoad, when } from "./ui";

const STATUSES = ["", "CONFIRMED", "PAYMENT_REPORTED", "PAID", "PICKED_UP", "DISPUTED", "CANCELLED"];

export default function DealsTab() {
  const [status, setStatus] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const qs = new URLSearchParams({ ...(status && { status }), ...(since && { since }), ...(until && { until }) }).toString();
  const { data, error, reload } = useLoad<any>(`/api/admin/deals${qs ? "?" + qs : ""}`);
  const { msg, run } = useAct(reload);
  const tone = (s: string) => (s === "DISPUTED" ? "bad" : s === "PICKED_UP" ? "ok" : s === "CANCELLED" ? "idle" : "warn");
  const totals = (entry: string, st: string) => data?.ledger.find((l: any) => l.entry === entry && l.status === st)?.total ?? 0;
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">Deals and ledger</h2>
      <div className="mb-3 grid gap-2 sm:grid-cols-4">
        {[["Platform fee due", totals("PLATFORM_FEE", "DUE")], ["Platform fee paid", totals("PLATFORM_FEE", "PAID")], ["FPO verification due", totals("FPO_VERIFICATION_FEE", "DUE")], ["FPO verification paid", totals("FPO_VERIFICATION_FEE", "PAID")]].map(([l, v]) => (
          <div key={l as string} className="rounded border bg-white p-3"><div className="text-xs text-stone-500">{l}</div><div className="text-lg font-semibold">{inr(v as number)}</div></div>
        ))}
      </div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <select className={input} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">{STATUSES.map((s) => <option key={s} value={s}>{s || "All statuses"}</option>)}</select>
        <label className="text-sm">from <input className={input} type="date" value={since} onChange={(e) => setSince(e.target.value)} /></label>
        <label className="text-sm">to <input className={input} type="date" value={until} onChange={(e) => setUntil(e.target.value)} /></label>
        <button className={btn2} onClick={() => run(() => api.download(`/api/admin/deals.csv${qs ? "?" + qs : ""}`, "deals.csv"), "Downloaded deals.csv.")}>Export CSV</button>
      </div>
      {error && <p className="text-red-700">{error}</p>}
      <Msg m={msg} />
      <Table head={["Cluster", "Crop", "Buyer", "Qty (q)", "Price", "Gross", "Status", "Created", "Fees due", ""]}>
        {data?.deals.map((d: any) => (
          <tr key={d.id} className={d.status === "DISPUTED" ? "bg-red-50" : ""}>
            <td className="px-2 py-1">C-{d.cluster_code}</td><td className="px-2">{d.crop_code}</td><td className="px-2">{d.buyer}</td>
            <td className="px-2">{d.qty_qtl}</td><td className="px-2">{inr(d.price_per_qtl)}</td><td className="px-2">{inr(d.gross_value)}</td>
            <td className="px-2"><Pill text={d.status.replace("_", " ")} tone={tone(d.status)} /></td><td className="px-2 text-xs">{when(d.created_at)}</td>
            <td className="px-2">{inr(d.ledger_due)}</td>
            <td className="space-x-1 px-2 text-right">
              {d.status === "DISPUTED" && (
                <>
                  <span className="text-xs text-stone-600">{d.dispute_note}</span>
                  <button className={btn} onClick={() => window.confirm("The deal stands (counts as picked up)?") && run(() => api.post(`/api/admin/deals/${d.id}/resolve`, { outcome: "PICKED_UP" }), "Deal stands.")}>Deal stands</button>
                  <button className={btn2} onClick={() => window.confirm("Cancel this deal? The lots return to the pool, no strike.") && run(() => api.post(`/api/admin/deals/${d.id}/resolve`, { outcome: "CANCELLED" }), "Deal cancelled.")}>Cancel deal</button>
                </>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {data && data.deals.length === 0 && <p className="p-3 text-sm text-stone-500">No deals match.</p>}
    </section>
  );
}
