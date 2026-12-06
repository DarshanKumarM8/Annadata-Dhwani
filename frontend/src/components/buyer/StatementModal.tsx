// Owner: Darshan. One-page statement for a deal: lots, weights, amount, platform fee, who to pay. Print with the browser.
import React, { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { formatINR } from "./types";

interface Statement {
  id: string;
  cluster_code: number;
  crop_name: string;
  collection_point: string;
  qty_qtl: number;
  price_per_qtl: number;
  gross_value: number;
  platform_fee: number;
  status: string;
  pickup_by: string;
  payment_ref: string | null;
  buyer: string;
  fpo: { name: string; payee_details: string };
  lots: { lot_no: number; agreed_qtl: number; weighed_qtl: number | null }[];
  timeline: Record<string, string | null>;
}

const when = (s?: string | null) => (s ? new Date(s).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—");

export const StatementModal: React.FC<{ dealId: string; onClose: () => void }> = ({ dealId, onClose }) => {
  const [st, setSt] = useState<Statement | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.get(`/api/deals/${dealId}/statement`).then(setSt).catch(() => setErr("Could not load the statement."));
  }, [dealId]);

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-auto bg-black/50 p-4 print:static print:bg-transparent print:p-0">
      <div className="print-area w-full max-w-2xl rounded-xl bg-white p-8 text-slate-900 shadow-xl print:max-w-none print:shadow-none">
        <div className="mb-4 flex items-center justify-between print:hidden">
          <button onClick={() => window.print()} className="rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white">
            Print
          </button>
          <button onClick={onClose} className="rounded-lg border border-slate-300 px-4 py-2 text-sm">
            Close
          </button>
        </div>
        {err && <p className="text-sm text-red-600">{err}</p>}
        {!st && !err && <p className="text-sm text-slate-500">Loading…</p>}
        {st && (
          <div className="space-y-4 text-sm">
            <div className="border-b pb-3">
              <h1 className="text-xl font-extrabold">Deal statement</h1>
              <p className="text-slate-600">Annadata Dhwani · C-{st.cluster_code} · {st.crop_name} · {st.collection_point}</p>
              <p className="text-slate-600">Buyer: {st.buyer} · Status: <b>{st.status.replace("_", " ")}</b></p>
            </div>
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b text-xs uppercase text-slate-500">
                  <th className="py-1">Lot</th>
                  <th className="py-1 text-right">Agreed (q)</th>
                  <th className="py-1 text-right">Weighed (q)</th>
                </tr>
              </thead>
              <tbody>
                {st.lots.map((l) => (
                  <tr key={l.lot_no} className="border-b border-slate-100">
                    <td className="py-1">Lot {l.lot_no}</td>
                    <td className="py-1 text-right">{l.agreed_qtl}</td>
                    <td className="py-1 text-right">{l.weighed_qtl ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="space-y-1 border-t pt-3">
              <div className="flex justify-between"><span>Quantity</span><b>{st.qty_qtl} q</b></div>
              <div className="flex justify-between"><span>Price</span><b>{formatINR(st.price_per_qtl)} / q</b></div>
              <div className="flex justify-between"><span>Crop value (pay to the FPO)</span><b>{formatINR(st.gross_value)}</b></div>
              <div className="flex justify-between"><span>Platform fee, 1.5% (invoiced to you)</span><b>{formatINR(st.platform_fee)}</b></div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs uppercase text-slate-500">Pay to (seller of record)</p>
              <p className="font-bold">{st.fpo.name}</p>
              <p className="font-mono">{st.fpo.payee_details}</p>
              {st.payment_ref && <p className="mt-1 text-slate-600">Your payment reference: {st.payment_ref}</p>}
            </div>
            <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-slate-600">
              <span>Deal confirmed</span><span>{when(st.timeline.confirmed)}</span>
              <span>Payment reported</span><span>{when(st.timeline.payment_reported)}</span>
              <span>Payment confirmed by FPO</span><span>{when(st.timeline.paid)}</span>
              <span>Picked up</span><span>{when(st.timeline.picked_up)}</span>
              <span>Pickup due by</span><span>{st.pickup_by}</span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
