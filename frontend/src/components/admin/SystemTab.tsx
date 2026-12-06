// Owner: Darshan. Health, call budget, queue, Exotel mode, recent errors, and the audit trail.
import { useEffect } from "react";
import { Pill, Table, useLoad, when } from "./ui";

export default function SystemTab() {
  const sys = useLoad<any>("/api/admin/system");
  const audit = useLoad<{ entries: any[] }>("/api/admin/audit?limit=100");
  useEffect(() => { const t = setInterval(sys.reload, 10000); return () => clearInterval(t); }, [sys.reload]);
  const s = sys.data;
  const up = (v: string) => <Pill text={v} tone={v === "up" ? "ok" : "bad"} />;
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">System</h2>
      {sys.error && <p className="text-red-700">{sys.error}</p>}
      {s && (
        <div className="grid gap-2 text-sm sm:grid-cols-3">
          <div className="rounded border bg-white p-3">Database {up(s.db)}<br />Valkey {up(s.redis)}</div>
          <div className="rounded border bg-white p-3">Calls today <b>{s.calls_today}</b> of {s.call_budget}<br />Telephony: <b>{s.provider}</b>{s.demo_mode && <> <Pill text="demo mode" tone="warn" /></>}<br />Calling hours: {s.demo_mode ? "any time (demo)" : s.call_window}</div>
          <div className="rounded border bg-white p-3">Call queue: {Object.keys(s.queue).length ? Object.entries(s.queue).map(([k, v]) => `${k} ${v}`).join(", ") : "empty"}<br />Next job: {when(s.next_job_at)}</div>
          <div className="rounded border bg-white p-3">Buyers awaiting approval <b>{s.pending_buyers}</b><br />Open disputes <b>{s.open_disputes}</b></div>
          <div className="rounded border bg-white p-3">Official farmer-registry lookup: <b>{s.farmer_registry_enabled ? "on" : "off"}</b></div>
        </div>
      )}
      <h3 className="mb-1 mt-5 font-semibold">Recent server errors</h3>
      {s && s.recent_errors.length === 0 ? <p className="text-sm text-stone-500">None since the server started.</p> : (
        <ul className="space-y-1 text-xs">{s?.recent_errors.map((e: any, i: number) => <li key={i} className="rounded bg-red-50 p-2"><b>{when(e.at)}</b> {e.logger}: {e.message}</li>)}</ul>
      )}
      <h3 className="mb-1 mt-5 font-semibold">Audit trail</h3>
      <Table head={["When", "Who", "Action", "Target", "Before", "After"]}>
        {audit.data?.entries.map((a) => (
          <tr key={a.id} className="align-top">
            <td className="px-2 py-1 text-xs">{when(a.at)}</td><td className="px-2 text-xs">{a.actor_label}</td><td className="px-2 font-mono text-xs">{a.action}</td>
            <td className="px-2 text-xs">{a.target_type} {a.target_id ? String(a.target_id).slice(0, 8) : ""}</td>
            <td className="max-w-xs break-words px-2 font-mono text-[11px]">{a.before ? JSON.stringify(a.before) : ""}</td>
            <td className="max-w-xs break-words px-2 font-mono text-[11px]">{a.after ? JSON.stringify(a.after) : ""}</td>
          </tr>
        ))}
      </Table>
    </section>
  );
}
