// Owner: Darshan. Sell-or-hold advice for a cluster (D5.2): the recommendation, its range and basis, and a short explanation.
// The numbers come from the server's advisor; the words are written by it too (a fixed template unless a language model is configured).
import React, { useEffect, useState } from "react";
import { api } from "../lib/api";

interface Option { kind: string; net_per_qtl?: number; mandi?: string; distance_km?: number; days?: number; expected_net_per_qtl?: number; range?: [number, number] }
interface Advice { recommendation: string; confidence: string; basis: string; data_days: number; options: Option[] }

const LABEL: Record<string, string> = { SELL_HERE: "Sell at the local yard now", SELL_AT: "Sell at a nearby mandi", HOLD: "Hold for a few weeks" };
const inr = (n?: number) => (n == null ? "-" : "₹" + n.toLocaleString("en-IN"));

export default function AdviceCard({ clusterId, dark = false }: { clusterId: string; dark?: boolean }) {
  const [r, setR] = useState<{ advice: Advice; explanation: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setR(null);
    setErr(null);
    api.post("/api/advice/explain", { cluster_id: clusterId }).then(setR).catch((e) => setErr(e?.body?.error === "NO_PRICE_DATA" ? "No price data yet for this crop." : "Advice is not available right now."));
  }, [clusterId]);
  const box = dark ? "bg-slate-900 border-slate-800 text-slate-200" : "bg-sky-50 border-sky-200 text-slate-800";
  if (err) return <p className="text-xs text-slate-500">{err}</p>;
  if (!r) return <div className={`h-20 animate-pulse rounded-xl border ${box}`} />;
  const o = Object.fromEntries(r.advice.options.map((x) => [x.kind, x]));
  return (
    <div className={`rounded-xl border p-3 text-sm ${box}`}>
      <p className="text-xs font-bold uppercase tracking-wider">Sell or hold</p>
      <p className="mt-1 text-base font-bold">{LABEL[r.advice.recommendation] ?? r.advice.recommendation}</p>
      <ul className="mt-1 text-xs">
        <li>Sell here: {inr(o.SELL_HERE?.net_per_qtl)} per quintal</li>
        {o.SELL_AT && <li>{o.SELL_AT.mandi} ({o.SELL_AT.distance_km} km): {inr(o.SELL_AT.net_per_qtl)}</li>}
        {o.HOLD && <li>Hold {o.HOLD.days} days: {inr(o.HOLD.expected_net_per_qtl)} (range {inr(o.HOLD.range?.[0])} to {inr(o.HOLD.range?.[1])})</li>}
      </ul>
      <p className="mt-2 text-xs">{r.explanation}</p>
      <p className="mt-1 text-[11px] opacity-70">Basis {r.advice.basis.replace("_", " ").toLowerCase()}, {r.advice.data_days} days of data, confidence {r.advice.confidence.toLowerCase()}.</p>
    </div>
  );
}
