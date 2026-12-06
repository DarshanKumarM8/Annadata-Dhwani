// Owner: Darshan. Farmers: search, full phone (admin only), block/unblock, delete on request, and the CSV import with a preview.
import { useState } from "react";
import { api } from "../../lib/api";
import { btn, btn2, btnRed, input, Msg, Pill, Table, useAct, useLoad, when } from "./ui";

function ImportPanel({ onDone }: { onDone: () => void }) {
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const { msg, run } = useAct(onDone);

  async function pick(f?: File) {
    if (!f) return;
    setName(f.name);
    setText(await f.text());
    setRes(null);
  }
  const go = async (apply: boolean) => {
    setBusy(true);
    const r = await run(() => api.post("/api/admin/farmers/import", { csv: text, apply }), apply ? "Imported." : "Preview ready. Nothing is saved yet.");
    setBusy(false);
    if (r) setRes(r);
  };
  return (
    <details className="mb-4 rounded border bg-white p-3" open>
      <summary className="cursor-pointer font-medium">Import farmers from a CSV file</summary>
      <p className="my-2 text-xs text-stone-600">
        Columns: <code>phone,name,village,lat,lon,fpo_name</code> and optionally <code>farmer_id_no</code>. Each village must be within 5 km of one of the FPO's collection points.
        If the name of an existing number changes, that farmer's language and consent are reset.
      </p>
      <input type="file" accept=".csv,text/csv" onChange={(e) => pick(e.target.files?.[0])} aria-label="CSV file" />
      <div className="mt-2 space-x-2">
        <button className={btn2} disabled={!text || busy} onClick={() => go(false)}>Preview</button>
        <button className={btn} disabled={!text || busy || !res || res.applied || res.ok === 0} onClick={() => window.confirm(`Import ${res.ok} farmers from ${name}?`) && go(true)}>
          Apply {res && !res.applied ? `(${res.ok} rows)` : ""}
        </button>
      </div>
      <Msg m={msg} />
      {res && (
        <div className="mt-3 text-sm">
          <p>
            {res.applied ? "Imported" : "Would import"}: <b>{res.ok}</b> of {res.total} rows ({res.created} new, {res.updated} updated). <b className={res.rejected ? "text-red-700" : ""}>{res.rejected} rejected.</b>
          </p>
          {res.rows.filter((r: any) => !r.ok).length > 0 && (
            <Table head={["Line", "Problem"]}>
              {res.rows.filter((r: any) => !r.ok).map((r: any) => (
                <tr key={r.line}><td className="px-2 py-1">{r.line}</td><td className="px-2 text-red-800">{r.errors.join("; ")}</td></tr>
              ))}
            </Table>
          )}
        </div>
      )}
    </details>
  );
}

export default function FarmersTab() {
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState("");
  const { data, error, reload } = useLoad<{ farmers: any[] }>(`/api/admin/farmers?q=${encodeURIComponent(applied)}`);
  const { msg, run } = useAct(reload);
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">Farmers</h2>
      <ImportPanel onDone={reload} />
      <form className="mb-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); setApplied(q); }}>
        <input className={`${input} w-64`} placeholder="Search name, village or phone" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search farmers" />
        <button className={btn}>Search</button>
      </form>
      {error && <p className="text-red-700">{error}</p>}
      <Msg m={msg} />
      <Table head={["Name", "Phone", "Village", "FPO", "Status", "Consent", "ID", "Location", ""]}>
        {data?.farmers.map((f) => (
          <tr key={f.id}>
            <td className="px-2 py-2 font-medium">{f.name}</td>
            <td className="px-2 font-mono text-xs">{f.phone}</td>
            <td className="px-2">{f.village}</td>
            <td className="px-2">{f.fpo_name}</td>
            <td className="px-2"><Pill text={f.status} tone={f.status === "ACTIVE" ? "ok" : "bad"} /></td>
            <td className="px-2 text-xs">{f.consented ? `agreed ${when(f.consent_at)}` : "not yet"}</td>
            <td className="px-2 text-xs">{f.has_id ? f.id_verification.replace("_", " ").toLowerCase() : "no ID on file"}</td>
            <td className="px-2 text-xs">{f.location_source === "AGENT_GPS" ? "farm GPS" : "village"}</td>
            <td className="space-x-1 px-2 text-right">
              {f.status === "ACTIVE" ? (
                <button className={btn2} onClick={() => run(() => api.post(`/api/admin/farmers/${f.id}/block`, {}), "Blocked.")}>Block</button>
              ) : (
                <button className={btn2} onClick={() => run(() => api.post(`/api/admin/farmers/${f.id}/unblock`, {}), "Unblocked.")}>Unblock</button>
              )}
              <button
                className={btnRed}
                onClick={() =>
                  window.confirm(`Delete ${f.name} on their request? Their name, number and ID are erased and live lots withdrawn. This cannot be undone.`) &&
                  run(() => api.post(`/api/admin/farmers/${f.id}/delete`, {}), "Deleted. Trade records are kept without personal data.")
                }
              >
                Delete
              </button>
            </td>
          </tr>
        ))}
      </Table>
      {data && data.farmers.length === 0 && <p className="p-3 text-sm text-stone-500">No farmers match.</p>}
    </section>
  );
}
