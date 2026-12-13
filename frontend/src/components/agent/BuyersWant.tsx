// Owner: Darshan. Phase 7: open buyer requirements in this agent's district, with each buyer's record,
// so the FPO can tell members what to bring and when.
import { useEffect, useState } from "react";
import { api } from "../../lib/api";

type Req = { id: string; code: string; crop_name: string; remaining_qtl: number; min_grade: string; price_per_qtl: number;
  need_by: string; days_left: number; note: string | null; buyer?: { org_name: string; strikes: number; completed_pickups: number } };

export function BuyersWant({ token }: { token: string | null }) {
  const [rows, setRows] = useState<Req[] | null>(null);
  useEffect(() => {
    if (!token) return;
    api.get("/api/agent/requirements").then((r) => setRows(r.requirements)).catch(() => setRows([]));
  }, [token]);
  if (!rows || rows.length === 0) return null;
  return (
    <div className="bg-slate-900 p-3 rounded-2xl border border-amber-800/60 space-y-2">
      <p className="text-xs font-semibold text-amber-400 uppercase tracking-wider">Buyers want ({rows.length})</p>
      <ul className="space-y-1.5 text-sm text-slate-200">
        {rows.map((r) => (
          <li key={r.id}>
            <b>{r.remaining_qtl} q {r.crop_name}</b> grade {r.min_grade}+ at ₹{r.price_per_qtl.toLocaleString("en-IN")} within {r.days_left} days
            {r.buyer && (
              <span className="block text-xs text-slate-400">
                {r.buyer.org_name} · {r.buyer.completed_pickups} pickups{r.buyer.strikes ? ` · ${r.buyer.strikes} strikes` : ""}
                {r.note ? ` · ${r.note}` : ""}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
