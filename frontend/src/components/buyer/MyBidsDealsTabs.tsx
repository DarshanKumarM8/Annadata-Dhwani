// Owner: Darshan. Buyer "My bids" and "My deals" tabs.
import React, { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { DealCard } from "./DealCard";
import { StatementModal } from "./StatementModal";
import { type Cluster, type DealStatus, formatINR, type MyBid, type MyDeal } from "./types";

const BID_CHIP: Record<string, string> = {
  LEADING: "bg-emerald-100 text-emerald-800",
  OUTBID: "bg-slate-200 text-slate-700",
  CONFIRMING: "bg-amber-100 text-amber-800",
  DEAL: "bg-purple-100 text-purple-800",
  FAILED: "bg-red-100 text-red-700",
  CANCELLED: "bg-slate-200 text-slate-600",
};

export const MyBidsTab: React.FC<{ clusters: Cluster[]; onOpen: (clusterId: string) => void }> = ({ clusters, onOpen }) => {
  const [bids, setBids] = useState<MyBid[] | null>(null);
  useEffect(() => {
    api.get("/api/bids/mine").then((r) => setBids(r.bids));
  }, []);
  const byId = Object.fromEntries(clusters.map((c) => [c.id, c]));
  if (!bids) return <p className="p-6 text-sm text-slate-500">Loading…</p>;
  if (bids.length === 0) return <p className="rounded-xl border bg-white p-6 text-center text-sm text-slate-500">You have not placed any bids yet.</p>;
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-50 text-xs uppercase text-slate-500">
          <tr>
            <th className="px-4 py-2">Lot</th>
            <th className="px-4 py-2 text-right">Your price</th>
            <th className="px-4 py-2 text-right">Min qty</th>
            <th className="px-4 py-2">Status</th>
            <th className="px-4 py-2">Farmers' answers</th>
          </tr>
        </thead>
        <tbody>
          {bids.map((b) => {
            const c = byId[b.cluster_id];
            return (
              <tr key={b.id} className="border-t border-slate-100">
                <td className="px-4 py-2">
                  <button onClick={() => onOpen(b.cluster_id)} className="font-semibold text-emerald-800 underline">
                    {c ? `C-${c.code} ${c.crop_name}` : "Open lot"}
                  </button>
                </td>
                <td className="px-4 py-2 text-right">{formatINR(b.price_per_qtl)}</td>
                <td className="px-4 py-2 text-right">{b.min_qty_qtl} q</td>
                <td className="px-4 py-2">
                  <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${BID_CHIP[b.status] ?? ""}`}>{b.status}</span>
                </td>
                <td className="px-4 py-2 text-xs text-slate-600">
                  {b.progress ? `${b.progress.accepted_qtl} q yes · ${b.progress.rejected_qtl} q no · ${b.progress.pending_qtl} q waiting` : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

export const MyDealsTab: React.FC<{ refreshKey: number }> = ({ refreshKey }) => {
  const [deals, setDeals] = useState<MyDeal[] | null>(null);
  const [statement, setStatement] = useState<string | null>(null);
  const load = () => api.get("/api/deals/mine").then((r) => setDeals(r.deals));
  useEffect(() => {
    load();
  }, [refreshKey]);
  if (!deals) return <p className="p-6 text-sm text-slate-500">Loading…</p>;
  if (deals.length === 0) return <p className="rounded-xl border bg-white p-6 text-center text-sm text-slate-500">No deals yet.</p>;
  return (
    <div className="space-y-4">
      {deals.map((d) => (
        <div key={d.id} className="space-y-2">
          <div className="flex items-center justify-between text-sm">
            <b className="text-slate-800">
              C-{d.cluster_code} · {d.crop_name} · {d.collection_point}
            </b>
            <button onClick={() => setStatement(d.id)} className="rounded-lg border border-slate-300 bg-white px-3 py-1 text-xs font-semibold">
              Statement
            </button>
          </div>
          {d.status === "CANCELLED" ? (
            <p className="rounded-xl border border-slate-300 bg-white p-4 text-sm text-slate-600">
              Cancelled{d.cancel_reason ? `: ${d.cancel_reason}` : ""}. {d.qty_qtl} q at {formatINR(d.price_per_qtl)} / q.
            </p>
          ) : (
            <DealCard deal={d} onStatusChange={(_: string, __: DealStatus) => load()} />
          )}
          {d.timeline && (
            <p className="text-[11px] text-slate-500">
              {(["confirmed", "payment_reported", "paid", "picked_up"] as const)
                .filter((k) => d.timeline![k])
                .map((k) => `${k.replace("_", " ")} ${new Date(d.timeline![k]!).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}`)
                .join("  →  ")}
            </p>
          )}
        </div>
      ))}
      {statement && <StatementModal dealId={statement} onClose={() => setStatement(null)} />}
    </div>
  );
};
