// Owner: Darshan. FPO agent "Farmers" tab (D3.3a): members of this FPO with a masked phone.
//   "I have seen the farmer's ID card": type the last 4 digits of the stored ID number.
//   "Record farm location": GPS from this phone (accuracy 50 m or better), within 5 km of the collection point.
// The full ID number and phone number are never sent to this screen.
import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../../lib/api";

interface Farmer {
  id: string;
  name: string;
  village: string;
  phone_masked: string;
  id_verification: "UNVERIFIED" | "SEEN_BY_AGENT" | "VERIFIED_ONLINE";
  id_verified_at: string | null;
  has_id: boolean;
  location_source: "ROSTER_VILLAGE" | "AGENT_GPS";
  location_accuracy_m: number | null;
  collection_point: string;
}

const say = (e: unknown) => (e instanceof ApiError ? e.body?.message ?? e.body?.error ?? `Error ${e.status}` : "Could not reach the server.");

function Row({ f, onChanged }: { f: Farmer; onChanged: () => void }) {
  const [asking, setAsking] = useState(false);
  const [last4, setLast4] = useState("");
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function seen() {
    setBusy(true);
    try {
      await api.post(`/api/agent/farmers/${f.id}/id-seen`, { last4 });
      setNote({ ok: true, text: "Marked: ID card seen." });
      setAsking(false);
      setLast4("");
      onChanged();
    } catch (e) {
      setNote({ ok: false, text: say(e) });
    }
    setBusy(false);
  }

  function locate() {
    if (!navigator.geolocation) return setNote({ ok: false, text: "This phone cannot give a location." });
    setBusy(true);
    setNote({ ok: true, text: "Getting a GPS reading… stand in the farm, in the open." });
    navigator.geolocation.getCurrentPosition(
      async (p) => {
        try {
          await api.post(`/api/agent/farmers/${f.id}/location`, { lat: p.coords.latitude, lon: p.coords.longitude, accuracy_m: p.coords.accuracy });
          setNote({ ok: true, text: `Farm location saved (accuracy ${Math.round(p.coords.accuracy)} m).` });
          onChanged();
        } catch (e) {
          setNote({ ok: false, text: say(e) });
        }
        setBusy(false);
      },
      () => {
        setNote({ ok: false, text: "Could not read the location. Allow location access and try again." });
        setBusy(false);
      },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    );
  }

  return (
    <li className="rounded-xl border border-slate-800 bg-slate-900 p-3">
      <div className="flex items-start justify-between">
        <div>
          <p className="font-semibold text-slate-100">{f.name}</p>
          <p className="text-xs text-slate-400">{f.village} · {f.phone_masked} · {f.collection_point}</p>
        </div>
        <span className={`rounded px-2 py-0.5 text-[11px] ${f.id_verification === "UNVERIFIED" ? "bg-slate-700 text-slate-300" : "bg-emerald-500/20 text-emerald-300"}`}>
          {f.id_verification === "UNVERIFIED" ? "ID not checked" : f.id_verification === "SEEN_BY_AGENT" ? "ID seen by agent" : "ID checked online"}
        </span>
      </div>
      <p className="mt-1 text-xs text-slate-400">
        Farm location: {f.location_source === "AGENT_GPS" ? `recorded by GPS (${f.location_accuracy_m ?? "?"} m)` : "village centre only"}
      </p>
      {asking ? (
        <div className="mt-2 flex items-center gap-2">
          <input
            inputMode="numeric"
            maxLength={4}
            value={last4}
            onChange={(e) => setLast4(e.target.value.replace(/\D/g, ""))}
            placeholder="Last 4 digits"
            aria-label={`Last 4 digits of ${f.name}'s ID`}
            className="w-28 rounded bg-slate-800 px-2 py-1 text-sm text-slate-100"
          />
          <button disabled={busy || last4.length !== 4} onClick={seen} className="rounded bg-emerald-600 px-3 py-1 text-sm font-semibold text-white disabled:opacity-40">Confirm</button>
          <button onClick={() => { setAsking(false); setNote(null); }} className="text-sm text-slate-400">Cancel</button>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          {f.has_id && f.id_verification !== "VERIFIED_ONLINE" && (
            <button onClick={() => { setAsking(true); setNote(null); }} className="rounded bg-slate-700 px-3 py-1 text-sm text-slate-100">I have seen the farmer's ID card</button>
          )}
          {!f.has_id && <span className="text-xs text-slate-500">No ID number on file</span>}
          <button disabled={busy} onClick={locate} className="rounded bg-slate-700 px-3 py-1 text-sm text-slate-100 disabled:opacity-40">Record farm location</button>
        </div>
      )}
      {note && <p role="status" className={`mt-2 text-sm ${note.ok ? "text-emerald-300" : "text-rose-300"}`}>{note.text}</p>}
    </li>
  );
}

export default function FarmersTab() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Farmer[] | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      setRows(await api.get(`/api/agent/farmers?q=${encodeURIComponent(q)}`));
      setErr("");
    } catch (e) {
      setErr(say(e));
    }
  }, [q]);
  useEffect(() => {
    const t = setTimeout(load, 250);
    return () => clearTimeout(t);
  }, [load]);
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-slate-100">Farmers of your FPO</h2>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or village" aria-label="Search farmers" className="w-full rounded-lg bg-slate-800 px-3 py-2 text-sm text-slate-100" />
      {err && <p className="text-sm text-rose-300">{err}</p>}
      <ul className="space-y-2">{rows?.map((f) => <Row key={f.id + f.id_verification + f.location_source} f={f} onChanged={load} />)}</ul>
      {rows && rows.length === 0 && <p className="text-sm text-slate-400">No farmers found.</p>}
    </section>
  );
}
