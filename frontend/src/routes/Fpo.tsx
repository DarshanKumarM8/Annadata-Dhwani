// Owner: Darshan. Phase 7: the FPO manager's screen: stock, members, points and agents, settlement, demand, reports.
// Everything here is limited to the manager's own FPO by the server.
import { useEffect, useState } from "react";
import { api, getToken, setToken } from "../lib/api";
import { MapPicker } from "../components/admin/PlacesTab";
import { btn, btn2, btnRed, errText, inr, input, Msg, Pill, Table, useAct, useLoad } from "../components/admin/ui";

type Pt = { lat: number; lon: number };

function SignIn({ onIn }: { onIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const r = await api.post("/api/auth/fpo/login", { email, password });
      setToken(r.token);
      onIn();
    } catch (err) {
      setMsg(errText(err));
    }
  }
  return (
    <form onSubmit={submit} className="mx-auto mt-10 max-w-sm space-y-3 rounded-lg bg-white p-6 shadow">
      <h1 className="text-lg font-semibold">FPO manager sign in</h1>
      <input className={`${input} w-full`} type="email" placeholder="email" aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
      <input className={`${input} w-full`} type="password" placeholder="password" aria-label="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button className={`${btn} w-full`}>Sign in</button>
      {msg && <p role="alert" className="text-sm text-red-700">{msg}</p>}
    </form>
  );
}

const STAGE: Record<string, string> = {
  POOLING: "Pooling", TO_VERIFY: "Waiting for grading", AUCTION: "In auction", SOLD_AWAITING_PICKUP: "Sold, waiting for pickup", IN_STORAGE: "In storage",
};

function Stock() {
  const { data, error } = useLoad<any>("/api/fpo/stock");
  if (error) return <p className="text-red-700">{error}</p>;
  if (!data) return <p>Loading…</p>;
  if (!data.stock.length) return <p className="text-stone-500">Nothing listed by your members right now.</p>;
  return (
    <Table head={["Collection point", "Crop", "Stage", "Quintals", "Lots"]}>
      {data.stock.map((s: any, i: number) => (
        <tr key={i}><td className="px-2 py-2">{s.point}</td><td className="px-2">{s.crop}</td><td className="px-2">{STAGE[s.stage] ?? s.stage}</td>
          <td className="px-2">{s.qty}</td><td className="px-2">{s.lots}</td></tr>
      ))}
    </Table>
  );
}

function Members() {
  const [q, setQ] = useState("");
  const { data, reload } = useLoad<any>(`/api/fpo/members?q=${encodeURIComponent(q)}`);
  const places = useLoad<any>("/api/fpo/places");
  const { msg, run } = useAct(reload);
  const [csv, setCsv] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const send = async (apply: boolean) => {
    const r = await run(() => api.post("/api/fpo/members/import", { csv, apply }), apply ? "Imported." : "Preview ready. Nothing is saved yet.");
    if (r) setPreview(r);
  };
  return (
    <div className="space-y-4">
      <div className="space-y-2 rounded border bg-white p-3">
        <h3 className="font-semibold">Add or update members</h3>
        <p className="text-xs text-stone-500">CSV columns: phone, name, village, lat, lon. A village must be within 5 km of one of your collection points.</p>
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={async (e) => { setPreview(null); setCsv((await e.target.files?.[0]?.text()) ?? ""); }} />
        <div className="flex gap-2">
          <button className={btn2} disabled={!csv} onClick={() => send(false)}>Preview</button>
          <button className={btn} disabled={!csv || !preview || preview.applied} onClick={() => send(true)}>Import</button>
        </div>
        {preview && (
          <div className="text-sm">
            <p>{preview.ok} good ({preview.created} new, {preview.updated} updated), {preview.rejected} rejected.</p>
            {preview.rows.filter((r: any) => !r.ok).slice(0, 10).map((r: any) => <p key={r.line} className="text-red-700">Line {r.line}: {r.errors.join("; ")}</p>)}
          </div>
        )}
      </div>
      <Msg m={msg} />
      <input className={input} placeholder="Search name, village or number" aria-label="Search members" value={q} onChange={(e) => setQ(e.target.value)} />
      <Table head={["Name", "Phone", "Village", "Collection point", "Consent", "Live lots"]}>
        {data?.members.map((m: any) => (
          <tr key={m.id}>
            <td className="px-2 py-2 font-medium">{m.name}{m.status !== "ACTIVE" && <Pill text="blocked" tone="bad" />}</td>
            <td className="px-2">{m.phone}</td>
            <td className="px-2">
              <input className={`${input} w-36`} aria-label={`Village of ${m.name}`} defaultValue={m.village}
                onBlur={(e) => e.target.value !== m.village && run(() => api.put(`/api/fpo/members/${m.id}`, { village: e.target.value }))} />
            </td>
            <td className="px-2">
              <select className={input} aria-label={`Collection point of ${m.name}`} value={m.collection_point_id}
                onChange={(e) => run(() => api.put(`/api/fpo/members/${m.id}`, { collection_point_id: e.target.value }))}>
                {places.data?.points.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </td>
            <td className="px-2"><Pill text={m.consented ? "given" : "not yet"} tone={m.consented ? "ok" : "warn"} /></td>
            <td className="px-2">{m.live_lots}</td>
          </tr>
        ))}
      </Table>
    </div>
  );
}

function Places() {
  const { data, reload } = useLoad<any>("/api/fpo/places");
  const { msg, run } = useAct(reload);
  const [edit, setEdit] = useState<any>(null);          // {} for a new point
  const [name, setName] = useState("");
  const [pt, setPt] = useState<Pt | null>(null);
  const [agent, setAgent] = useState({ name: "", phone: "" });
  const [pin, setPin] = useState<{ who: string; pin: string } | null>(null);
  const open = (p: any) => { setEdit(p); setName(p.name ?? ""); setPt(p.id ? { lat: p.lat, lon: p.lon } : null); };
  const save = async () => {
    const body = { name, ...pt };
    const r = await run(() => (edit.id ? api.put(`/api/fpo/points/${edit.id}`, body) : api.post("/api/fpo/points", body)));
    if (r) setEdit(null);
  };
  return (
    <div className="space-y-6">
      <Msg m={msg} />
      <section>
        <h3 className="mb-1 font-semibold">Collection points</h3>
        <ul className="divide-y rounded border bg-white text-sm">
          {data?.points.map((p: any) => (
            <li key={p.id} className="flex items-center justify-between px-3 py-2"><span>{p.name}</span><button className={btn2} onClick={() => open(p)}>Edit</button></li>
          ))}
        </ul>
        {edit ? (
          <div className="mt-2 space-y-2 rounded border bg-white p-3">
            <input className={input} placeholder="Point name" aria-label="Point name" value={name} onChange={(e) => setName(e.target.value)} />
            <p className="text-xs text-stone-500">Click the map to place it.</p>
            <MapPicker key={edit.id ?? "new"} value={pt} others={data?.points ?? []} onPick={setPt} />
            <button className={btn} disabled={!name || !pt} onClick={save}>Save</button>
            <button className={`${btn2} ml-2`} onClick={() => setEdit(null)}>Cancel</button>
          </div>
        ) : <button className={`${btn} mt-2`} onClick={() => open({})}>Add a point</button>}
      </section>
      <section>
        <h3 className="mb-1 font-semibold">Field agents</h3>
        {pin && (
          <p role="alert" className="mb-2 rounded border-2 border-amber-400 bg-amber-50 p-3 text-sm">
            Temporary PIN for <b>{pin.who}</b>: <b className="font-mono text-xl">{pin.pin}</b>. It is shown only now.
            <button className={`${btn2} ml-3`} onClick={() => setPin(null)}>Done</button>
          </p>
        )}
        <Table head={["Name", "Phone", "Status", ""]}>
          {data?.agents.map((a: any) => (
            <tr key={a.id}>
              <td className="px-2 py-2 font-medium">{a.name}</td><td className="px-2">{a.phone}</td>
              <td className="px-2"><Pill text={a.active ? "active" : "deactivated"} tone={a.active ? "ok" : "bad"} /></td>
              <td className="space-x-1 px-2 text-right">
                <button className={btn2} onClick={async () => { const r = await run(() => api.post(`/api/fpo/agents/${a.id}/reset-pin`, {}), "PIN reset."); if (r) setPin({ who: a.name, pin: r.temporary_pin }); }}>Reset PIN</button>
                <button className={a.active ? btnRed : btn2} onClick={() => run(() => api.post(`/api/fpo/agents/${a.id}/${a.active ? "deactivate" : "activate"}`, {}))}>{a.active ? "Deactivate" : "Activate"}</button>
              </td>
            </tr>
          ))}
        </Table>
        <div className="mt-2 flex flex-wrap gap-2 rounded border bg-white p-3">
          <input className={input} placeholder="Agent name" aria-label="Agent name" value={agent.name} onChange={(e) => setAgent({ ...agent, name: e.target.value })} />
          <input className={input} placeholder="Mobile number" aria-label="Agent mobile number" value={agent.phone} onChange={(e) => setAgent({ ...agent, phone: e.target.value })} />
          <button className={btn} disabled={!agent.name || !agent.phone}
            onClick={async () => { const r = await run(() => api.post("/api/fpo/agents", agent), "Agent created."); if (r) { setPin({ who: r.name, pin: r.temporary_pin }); setAgent({ name: "", phone: "" }); } }}>
            Create agent
          </button>
        </div>
      </section>
    </div>
  );
}

function Settlement({ payee, onPayee }: { payee: string | null; onPayee: () => void }) {
  const { data, error, reload } = useLoad<any>("/api/fpo/settlements");
  const { msg, run } = useAct(reload);
  const [acct, setAcct] = useState(payee ?? "");
  const savePayee = useAct(onPayee);
  if (error) return <p className="text-red-700">{error}</p>;
  return (
    <div className="space-y-4">
      <div className="rounded border bg-white p-3 text-sm">
        <p className="mb-1">Where buyers pay your FPO (shown to them on the deal note):</p>
        <input className={`${input} w-72`} aria-label="UPI id or account details" value={acct} onChange={(e) => setAcct(e.target.value)} />
        <button className={`${btn} ml-2`} onClick={() => savePayee.run(() => api.put("/api/fpo/me", { payee_details: acct }))}>Save</button>
        <Msg m={savePayee.msg} />
      </div>
      <p className="text-xs text-stone-500">The buyer pays the FPO. You pay each farmer yourself and mark it here; this site never holds money.</p>
      <Msg m={msg} />
      {data && data.deals.length === 0 && <p className="text-stone-500">No deals yet.</p>}
      {data?.deals.map((d: any) => (
        <section key={d.id} className="rounded border bg-white p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">C-{d.cluster_code} · {d.crop} at {inr(d.price_per_qtl)} a quintal</h3>
            <span className="flex items-center gap-2">
              <Pill text={d.status} tone={d.payable ? "ok" : "warn"} />
              {d.payment_ref && <span className="text-xs text-stone-500">buyer ref {d.payment_ref}</span>}
              <button className={btn2} onClick={() => run(() => api.download(`/api/fpo/settlements/${d.id}/export.csv`, `settlement-C-${d.cluster_code}.csv`), "Downloaded.")}>Export CSV</button>
            </span>
          </div>
          <Table head={["Farmer", "Village", "Phone", "Weighed (q)", "Share", "Paid"]}>
            {d.lots.map((l: any) => (
              <tr key={l.listing_id}>
                <td className="px-2 py-1">{l.farmer}</td><td className="px-2">{l.village}</td><td className="px-2">{l.phone}</td>
                <td className="px-2">{l.actual_qtl ?? "-"}</td><td className="px-2">{inr(l.amount)}</td>
                <td className="px-2">
                  {l.paid_at ? <span className="text-green-800">{new Date(l.paid_at).toLocaleDateString()} {l.reference ?? ""}</span>
                    : d.payable && l.amount != null ? (
                      <button className={btn} onClick={() => {
                        const reference = window.prompt(`Paid ${inr(l.amount)} to ${l.farmer}? Enter the payment reference (or leave blank).`);
                        if (reference !== null) run(() => api.post(`/api/fpo/settlements/${d.id}/lots/${l.listing_id}/paid`, { reference }), "Marked as paid.");
                      }}>Mark paid</button>
                    ) : <span className="text-xs text-stone-500">after weighing</span>}
                </td>
              </tr>
            ))}
          </Table>
        </section>
      ))}
    </div>
  );
}

function Demand() {
  const { data } = useLoad<any>("/api/fpo/demand");
  if (!data) return <p>Loading…</p>;
  if (!data.requirements.length) return <p className="text-stone-500">No buyer has posted a requirement for your district.</p>;
  return (
    <Table head={["Crop", "Quintals wanted", "Grade", "Price", "Needed by", "Buyer", "Note"]}>
      {data.requirements.map((r: any) => (
        <tr key={r.id}>
          <td className="px-2 py-2 font-medium">{r.crop_name}</td><td className="px-2">{r.remaining_qtl}</td><td className="px-2">{r.min_grade}+</td>
          <td className="px-2">{inr(r.price_per_qtl)}</td><td className="px-2">{r.need_by}</td>
          <td className="px-2">{r.buyer?.org_name} <span className="text-xs text-stone-500">{r.buyer?.completed_pickups} pickups</span></td>
          <td className="px-2 text-xs">{r.note}</td>
        </tr>
      ))}
    </Table>
  );
}

function Reports() {
  const { data } = useLoad<any>("/api/fpo/reports");
  if (!data) return <p>Loading…</p>;
  return (
    <div className="space-y-5">
      {data.months.length === 0 ? <p className="text-stone-500">No completed pickups yet.</p> : (
        <Table head={["Month", "Deals", "Farmers", "Quintals", "Paid to farmers", "Against mandi price"]}>
          {data.months.map((m: any) => (
            <tr key={m.month}>
              <td className="px-2 py-2">{m.month}</td><td className="px-2">{m.deals}</td><td className="px-2">{m.farmers}</td><td className="px-2">{m.qty}</td>
              <td className="px-2">{inr(m.farmer_value)}</td>
              <td className="px-2">{m.mandi_value ? `${m.compared_value >= m.mandi_value ? "+" : "-"}${inr(Math.abs(m.compared_value - m.mandi_value))}` : "-"}</td>
            </tr>
          ))}
        </Table>
      )}
      {data.fees.length > 0 && (
        <p className="text-sm text-stone-600">Fees on your deals: {data.fees.map((f: any) => `${f.entry.replace(/_/g, " ").toLowerCase()} ${inr(f.total)} (${f.status.toLowerCase()})`).join(", ")}</p>
      )}
    </div>
  );
}

const MONTHS = ["Every month", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** The crops this FPO's members hear on the keypad, in order. */
function CropMenu() {
  const [month, setMonth] = useState(0);
  const [data, setData] = useState<{ crops: string[]; automatic: string[]; all: { code: string; name: string }[] } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let live = true;
    setData(null);
    api.get(`/api/fpo/crop-menu?month=${month}`)
      .then((d: any) => { if (live) { setData(d); setPicked(d.crops); } })
      .catch((e) => { if (live) setNote({ ok: false, text: errText(e) }); });
    return () => { live = false; };
  }, [month]);

  const name = (code: string) => data?.all.find((c) => c.code === code)?.name ?? code;
  const move = (i: number) => setPicked((p) => p.map((c, k) => (k === i - 1 ? p[i] : k === i ? p[i - 1] : c)));

  async function save(crops: string[]) {
    try {
      await api.put("/api/fpo/crop-menu", { month, crops });
      setPicked(crops);
      setNote({ ok: true, text: crops.length ? "Saved. Members hear this list on their next call." : "Back to the automatic list." });
    } catch (e) {
      setNote({ ok: false, text: errText(e) });
    }
  }

  return (
    <section className="max-w-lg space-y-3">
      <p className="text-sm text-stone-600">Members hear these crops in this order, three at a time. A farmer's own recent crops still come first.</p>
      <select aria-label="Month" className={input} value={month} onChange={(e) => { setMonth(Number(e.target.value)); setNote(null); }}>
        {MONTHS.map((m, i) => <option key={m} value={i}>{m}</option>)}
      </select>
      {data && (
        <>
          {picked.length === 0 && <p className="text-sm text-stone-500">No list of your own. Automatic for your district: {data.automatic.map(name).join(", ") || "all crops"}.</p>}
          <ol className="space-y-1">
            {picked.map((c, i) => (
              <li key={c} className="flex items-center gap-2 rounded-lg border border-stone-200 bg-white p-2 text-sm">
                <span className="w-5 text-stone-400">{i + 1}</span>
                <span className="flex-1">{name(c)}</span>
                <button type="button" className={btn2} disabled={i === 0} onClick={() => move(i)}>Up</button>
                <button type="button" className={btn2} onClick={() => setPicked(picked.filter((x) => x !== c))}>Remove</button>
              </li>
            ))}
          </ol>
          <select aria-label="Add a crop" className={input} value="" disabled={picked.length >= 10}
            onChange={(e) => e.target.value && setPicked([...picked, e.target.value])}>
            <option value="">Add a crop…</option>
            {data.all.filter((c) => !picked.includes(c.code)).map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
          <div className="flex gap-2">
            <button type="button" className={btn} disabled={picked.length < 3} onClick={() => save(picked)}>Save list</button>
            <button type="button" className={btn2} onClick={() => save([])}>Use the automatic list</button>
          </div>
          {picked.length > 0 && picked.length < 3 && <p className="text-xs text-stone-500">Add at least three crops.</p>}
        </>
      )}
      {note && <p className={`text-sm ${note.ok ? "text-green-800" : "text-red-700"}`}>{note.text}</p>}
    </section>
  );
}

const TABS = ["Stock", "Members", "Points and agents", "Settlement", "Buyer demand", "Crop menu", "Reports"] as const;

export default function Fpo() {
  const [me, setMe] = useState<any>(null);
  const [state, setState] = useState<"checking" | "out" | "in">("checking");
  const [tab, setTab] = useState<(typeof TABS)[number]>("Stock");
  const check = async () => {
    if (!getToken()) return setState("out");
    try {
      setMe(await api.get("/api/fpo/me"));
      setState("in");
    } catch {
      setState("out");
    }
  };
  useEffect(() => { check(); }, []);
  if (state === "checking") return <p className="p-6">Loading…</p>;
  if (state === "out") return <SignIn onIn={check} />;
  return (
    <div className="mx-auto max-w-7xl p-4">
      <div className="mb-3 flex items-center justify-between">
        <h1 className="text-lg font-semibold">{me.fpo}</h1>
        <span className="text-sm text-stone-500">{me.manager} <button className={`${btn2} ml-2`} onClick={() => { setToken(null); setState("out"); }}>Sign out</button></span>
      </div>
      <div className="mb-4 flex flex-wrap gap-1 border-b">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-3 py-2 text-sm font-semibold ${tab === t ? "border-b-2 border-green-800 text-green-900" : "text-stone-500"}`}>{t}</button>
        ))}
      </div>
      {tab === "Stock" && <Stock />}
      {tab === "Members" && <Members />}
      {tab === "Points and agents" && <Places />}
      {tab === "Settlement" && <Settlement payee={me.payee_details} onPayee={check} />}
      {tab === "Buyer demand" && <Demand />}
      {tab === "Crop menu" && <CropMenu />}
      {tab === "Reports" && <Reports />}
    </div>
  );
}
