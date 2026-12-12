// Owner: Darshan. Calls changing state, live over the WebSocket (D6.4). Rendered only after the admin signs in.
import { useState } from "react";
import { useEvents, WsEvent } from "../../lib/ws";

interface CallState { session_id: string; phone_masked: string; kind: string; state: string; provider: string; version: number; ended: boolean }

export default function LiveCalls() {
  const [rows, setRows] = useState<(CallState & { seq: number })[]>([]);
  const { connected } = useEvents(
    (e: WsEvent<CallState>) => {
      if (e.type !== "call.state") return;
      setRows((cur) => [{ ...e.payload, seq: e.seq }, ...cur.filter((r) => r.session_id !== e.payload.session_id)].slice(0, 20));
    },
    () => setRows([])
  );
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-[0.2em] text-slate-300">
        Call state changes <span className={connected ? "text-emerald-400" : "text-rose-400"}>{connected ? "live" : "reconnecting"}</span>
      </h2>
      {rows.length === 0 ? <p className="text-sm text-slate-400">Waiting for a call.</p> : (
        <ul className="space-y-1 text-sm text-slate-300">
          {rows.map((r) => (
            <li key={r.session_id} className="flex justify-between gap-3">
              <span className="text-white">{r.phone_masked}</span>
              <span>{r.kind.toLowerCase().replace("_", " ")}</span>
              <span className="font-mono">{r.state}{r.ended ? " (ended)" : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
