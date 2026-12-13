// Owner: Darshan. FPOs and collection points (location picked on a map) and agents (temporary PIN shown once).
import "leaflet/dist/leaflet.css";
import { useState } from "react";
import { CircleMarker, MapContainer, TileLayer, useMapEvents } from "react-leaflet";
import { api } from "../../lib/api";
import { btn, btn2, btnRed, input, Msg, Pill, Table, useAct, useLoad } from "./ui";

type Pt = { lat: number; lon: number };

function Clicker({ onPick }: { onPick: (p: Pt) => void }) {
  useMapEvents({ click: (e) => onPick({ lat: +e.latlng.lat.toFixed(6), lon: +e.latlng.lng.toFixed(6) }) });
  return null;
}

export function MapPicker({ value, others, onPick }: { value: Pt | null; others: Pt[]; onPick: (p: Pt) => void }) {
  const centre: [number, number] = value ? [value.lat, value.lon] : others[0] ? [others[0].lat, others[0].lon] : [12.55, 76.9];
  return (
    <MapContainer center={centre} zoom={11} style={{ height: 260 }} className="rounded border" aria-label="Map: click to place the collection point">
      <TileLayer attribution="© OpenStreetMap" url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" />
      <Clicker onPick={onPick} />
      {others.map((o, i) => <CircleMarker key={i} center={[o.lat, o.lon]} radius={6} pathOptions={{ color: "#78716c" }} />)}
      {value && <CircleMarker center={[value.lat, value.lon]} radius={9} pathOptions={{ color: "#166534", fillOpacity: 0.7 }} />}
    </MapContainer>
  );
}

function PointForm({ fpo, edit, others, onSaved, onCancel }: { fpo: any; edit?: any; others: Pt[]; onSaved: () => void; onCancel: () => void }) {
  const [name, setName] = useState(edit?.name ?? "");
  const [pt, setPt] = useState<Pt | null>(edit ? { lat: edit.lat, lon: edit.lon } : null);
  const { msg, run } = useAct(onSaved);
  const save = () =>
    run(
      () => (edit ? api.put(`/api/admin/collection-points/${edit.id}`, { name, ...pt }) : api.post("/api/admin/collection-points", { fpo_id: fpo.id, name, ...pt })),
      "Collection point saved.",
    );
  return (
    <div className="mt-2 space-y-2 rounded border bg-stone-50 p-3">
      <input className={`${input} w-64`} placeholder="Collection point name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Collection point name" />
      <MapPicker value={pt} others={others} onPick={setPt} />
      <p className="text-xs text-stone-600">{pt ? `Selected: ${pt.lat}, ${pt.lon}` : "Click the map where the grain is collected."}</p>
      <Msg m={msg} />
      <button className={btn} disabled={!pt || name.trim().length < 2} onClick={save}>Save</button> <button className={btn2} onClick={onCancel}>Cancel</button>
    </div>
  );
}

function FposSection() {
  const { data, error, reload } = useLoad<any>("/api/admin/fpos");
  const [adding, setAdding] = useState<string | null>(null);
  const [editing, setEditing] = useState<any>(null);
  const [nf, setNf] = useState({ name: "", district_code: "", payee_details: "" });
  const { msg, run } = useAct(reload);
  const all: Pt[] = data?.fpos.flatMap((f: any) => f.points) ?? [];
  return (
    <div>
      <h2 className="mb-2 text-lg font-semibold">FPOs and collection points</h2>
      {error && <p className="text-red-700">{error}</p>}
      <Msg m={msg} />
      {data?.fpos.map((f: any) => (
        <div key={f.id} className="mb-3 rounded border bg-white p-3">
          <div className="flex flex-wrap items-center gap-2">
            <b>{f.name}</b> <Pill text={f.district_code} />
            <input
              className={`${input} w-72`}
              defaultValue={f.payee_details ?? ""}
              placeholder="Payee details shown on deal notes (UPI ID or account)"
              aria-label={`Payee details for ${f.name}`}
              onBlur={(e) => e.target.value !== (f.payee_details ?? "") && run(() => api.put(`/api/admin/fpos/${f.id}`, { payee_details: e.target.value }), "Payee details saved.")}
            />
          </div>
          <ul className="mt-2 space-y-1 text-sm">
            {f.points.map((p: any) => (
              <li key={p.id}>
                {p.name} <span className="text-xs text-stone-500">({p.lat.toFixed(4)}, {p.lon.toFixed(4)})</span>{" "}
                <button className="text-green-800 underline" onClick={() => { setEditing(p); setAdding(null); }}>edit</button>
              </li>
            ))}
          </ul>
          {editing && editing.fpo_id === f.id && <PointForm key={editing.id} fpo={f} edit={editing} others={all} onSaved={() => { setEditing(null); reload(); }} onCancel={() => setEditing(null)} />}
          {adding === f.id ? (
            <PointForm fpo={f} others={all} onSaved={() => { setAdding(null); reload(); }} onCancel={() => setAdding(null)} />
          ) : (
            <button className={`${btn2} mt-2`} onClick={() => { setAdding(f.id); setEditing(null); }}>Add collection point</button>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-end gap-2 rounded border bg-white p-3">
        <input className={input} placeholder="New FPO name" value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} aria-label="New FPO name" />
        <select className={input} value={nf.district_code} onChange={(e) => setNf({ ...nf, district_code: e.target.value })} aria-label="District">
          <option value="">District…</option>
          {data?.districts.map((d: any) => <option key={d.code} value={d.code}>{d.name}</option>)}
        </select>
        <input className={input} placeholder="Payee details (optional)" value={nf.payee_details} onChange={(e) => setNf({ ...nf, payee_details: e.target.value })} aria-label="Payee details" />
        <button className={btn} disabled={!nf.name || !nf.district_code} onClick={() => run(() => api.post("/api/admin/fpos", nf), "FPO created.").then(() => setNf({ name: "", district_code: "", payee_details: "" }))}>Create FPO</button>
      </div>
    </div>
  );
}

function AgentsSection() {
  const { data, reload } = useLoad<{ agents: any[] }>("/api/admin/agents");
  const fpos = useLoad<any>("/api/admin/fpos");
  const [na, setNa] = useState({ name: "", phone: "", fpo_id: "" });
  const [pin, setPin] = useState<{ who: string; pin: string } | null>(null);
  const { msg, run } = useAct(reload);
  return (
    <div className="mt-8">
      <h2 className="mb-2 text-lg font-semibold">Agents</h2>
      <Msg m={msg} />
      {pin && (
        <p role="alert" className="mb-2 rounded border-2 border-amber-400 bg-amber-50 p-3 text-sm">
          Temporary PIN for <b>{pin.who}</b>: <b className="font-mono text-xl">{pin.pin}</b>. It is shown only now. Give it to the agent in person or by phone.
          <button className={`${btn2} ml-3`} onClick={() => setPin(null)}>Done</button>
        </p>
      )}
      <Table head={["Name", "Phone", "FPO", "Status", ""]}>
        {data?.agents.map((a) => (
          <tr key={a.id}>
            <td className="px-2 py-2 font-medium">{a.name}</td><td className="px-2">{a.phone}</td><td className="px-2">{a.fpo_name}</td>
            <td className="px-2"><Pill text={a.active ? "active" : "deactivated"} tone={a.active ? "ok" : "bad"} /></td>
            <td className="space-x-1 px-2 text-right">
              <button className={btn2} onClick={async () => { const r = await run(() => api.post(`/api/admin/agents/${a.id}/reset-pin`, {}), "PIN reset."); if (r) setPin({ who: a.name, pin: r.temporary_pin }); }}>Reset PIN</button>
              {a.active ? <button className={btnRed} onClick={() => run(() => api.post(`/api/admin/agents/${a.id}/deactivate`, {}), "Deactivated.")}>Deactivate</button>
                : <button className={btn2} onClick={() => run(() => api.post(`/api/admin/agents/${a.id}/activate`, {}), "Activated.")}>Activate</button>}
            </td>
          </tr>
        ))}
      </Table>
      <div className="mt-3 flex flex-wrap items-end gap-2 rounded border bg-white p-3">
        <input className={input} placeholder="Agent name" value={na.name} onChange={(e) => setNa({ ...na, name: e.target.value })} aria-label="Agent name" />
        <input className={input} placeholder="Mobile number" value={na.phone} onChange={(e) => setNa({ ...na, phone: e.target.value })} aria-label="Agent mobile number" />
        <select className={input} value={na.fpo_id} onChange={(e) => setNa({ ...na, fpo_id: e.target.value })} aria-label="Agent FPO">
          <option value="">FPO…</option>
          {fpos.data?.fpos.map((f: any) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
        <button className={btn} disabled={!na.name || !na.phone || !na.fpo_id}
          onClick={async () => { const r = await run(() => api.post("/api/admin/agents", na), "Agent created."); if (r) { setPin({ who: r.name, pin: r.temporary_pin }); setNa({ name: "", phone: "", fpo_id: "" }); } }}>
          Create agent
        </button>
      </div>
    </div>
  );
}

function ManagersSection() {
  const { data, reload } = useLoad<{ managers: any[] }>("/api/admin/fpo-managers");
  const fpos = useLoad<any>("/api/admin/fpos");
  const [nm, setNm] = useState({ name: "", email: "", fpo_id: "" });
  const [pw, setPw] = useState<{ who: string; password: string } | null>(null);
  const { msg, run } = useAct(reload);
  return (
    <div className="mt-8">
      <h2 className="mb-2 text-lg font-semibold">FPO managers</h2>
      <p className="mb-2 text-xs text-stone-500">A manager signs in at /fpo and sees only their own FPO.</p>
      <Msg m={msg} />
      {pw && (
        <p role="alert" className="mb-2 rounded border-2 border-amber-400 bg-amber-50 p-3 text-sm">
          Temporary password for <b>{pw.who}</b>: <b className="font-mono text-lg">{pw.password}</b>. It is shown only now.
          <button className={`${btn2} ml-3`} onClick={() => setPw(null)}>Done</button>
        </p>
      )}
      <Table head={["Name", "Email", "FPO", "Status", ""]}>
        {data?.managers.map((m) => (
          <tr key={m.id}>
            <td className="px-2 py-2 font-medium">{m.name}</td><td className="px-2">{m.email}</td><td className="px-2">{m.fpo_name}</td>
            <td className="px-2"><Pill text={m.active ? "active" : "deactivated"} tone={m.active ? "ok" : "bad"} /></td>
            <td className="space-x-1 px-2 text-right">
              <button className={btn2} onClick={async () => { const r = await run(() => api.post(`/api/admin/fpo-managers/${m.id}/reset-password`, {}), "Password reset."); if (r) setPw({ who: m.name, password: r.temporary_password }); }}>Reset password</button>
              <button className={m.active ? btnRed : btn2} onClick={() => run(() => api.post(`/api/admin/fpo-managers/${m.id}/${m.active ? "deactivate" : "activate"}`, {}))}>{m.active ? "Deactivate" : "Activate"}</button>
            </td>
          </tr>
        ))}
      </Table>
      <div className="mt-3 flex flex-wrap items-end gap-2 rounded border bg-white p-3">
        <input className={input} placeholder="Manager name" aria-label="Manager name" value={nm.name} onChange={(e) => setNm({ ...nm, name: e.target.value })} />
        <input className={input} placeholder="Email" aria-label="Manager email" value={nm.email} onChange={(e) => setNm({ ...nm, email: e.target.value })} />
        <select className={input} aria-label="Manager FPO" value={nm.fpo_id} onChange={(e) => setNm({ ...nm, fpo_id: e.target.value })}>
          <option value="">FPO…</option>
          {fpos.data?.fpos.map((f: any) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
        <button className={btn} disabled={!nm.name || !nm.email || !nm.fpo_id}
          onClick={async () => { const r = await run(() => api.post("/api/admin/fpo-managers", nm), "Manager created."); if (r) { setPw({ who: r.name, password: r.temporary_password }); setNm({ name: "", email: "", fpo_id: "" }); } }}>
          Create manager
        </button>
      </div>
    </div>
  );
}

export default function PlacesTab() {
  return (
    <section>
      <FposSection />
      <AgentsSection />
      <ManagersSection />
    </section>
  );
}
