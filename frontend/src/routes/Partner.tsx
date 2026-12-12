// Owner: Darshan. Warehouse and lender portals (D5.4). Neither screen ever shows a farmer's name or phone.
import { useEffect, useState } from "react";
import { absUrl, api, getToken, setToken } from "../lib/api";
import { btn, btn2, inr, input, Msg, Pill, Table, useAct, useLoad, errText } from "../components/admin/ui";

type Role = "warehouse" | "lender";

interface Lot {
  lot_id: string; status: string; crop_code: string; village: string; qty_qtl: number; grade: string | null; receipt_no: string | null;
  photo_url: string | null; value_today: number | null; loan_id: string | null; loan_status: string | null; principal?: number | null;
}

function SignIn({ role, onIn }: { role: Role; onIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const r = await api.post("/api/auth/partner/login", { role, email, password });
      setToken(r.token);
      onIn();
    } catch (err) {
      setMsg(errText(err));
    }
  }
  return (
    <form onSubmit={submit} className="mx-auto mt-10 max-w-sm space-y-3 rounded-lg bg-white p-6 shadow">
      <h1 className="text-lg font-semibold">{role === "warehouse" ? "Warehouse sign in" : "Lender sign in"}</h1>
      <input className={`${input} w-full`} type="email" placeholder="email" aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
      <input className={`${input} w-full`} type="password" placeholder="password" aria-label="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button className={`${btn} w-full`}>Sign in</button>
      {msg && <p role="alert" className="text-sm text-red-700">{msg}</p>}
    </form>
  );
}

function Deposit({ lot, run }: { lot: Lot; run: (fn: () => Promise<unknown>, ok?: string) => void }) {
  const [qty, setQty] = useState(String(lot.qty_qtl));
  const [grade, setGrade] = useState("A");
  const [receipt, setReceipt] = useState("");
  return (
    <span className="flex flex-wrap items-center gap-1">
      <input className={`${input} w-20`} aria-label="Weight in quintals" value={qty} onChange={(e) => setQty(e.target.value)} />
      <select className={input} aria-label="Grade" value={grade} onChange={(e) => setGrade(e.target.value)}>{["A", "B", "C"].map((g) => <option key={g}>{g}</option>)}</select>
      <input className={`${input} w-28`} aria-label="Receipt number" placeholder="receipt no." value={receipt} onChange={(e) => setReceipt(e.target.value)} />
      <button className={btn} onClick={() => run(() => api.post(`/api/warehouse/lots/${lot.lot_id}/deposit`, { qty_qtl: qty, grade, receipt_no: receipt }), "Deposit recorded.")}>Deposit</button>
    </span>
  );
}

function Offer({ lot, ltv, run }: { lot: Lot; ltv: number; run: (fn: () => Promise<unknown>, ok?: string) => void }) {
  const max = lot.value_today ? Math.floor((lot.value_today * ltv) / 100) : 0;
  const [amount, setAmount] = useState(String(max));
  if (!max) return <span className="text-xs text-stone-500">No price today</span>;
  return (
    <span className="flex items-center gap-1">
      <input className={`${input} w-28`} aria-label="Loan amount" value={amount} onChange={(e) => setAmount(e.target.value)} />
      <span className="text-xs text-stone-500">up to {inr(max)}</span>
      <button className={btn} onClick={() => run(() => api.post(`/api/lender/lots/${lot.lot_id}/offer`, { amount }), "Offer sent. The farmer will get a call.")}>Offer</button>
    </span>
  );
}

function Lots({ role }: { role: Role }) {
  const { data, error, reload } = useLoad<any>(`/api/${role}/lots`);
  const { msg, run } = useAct(reload);
  useEffect(() => {
    const t = setInterval(reload, 15000);
    return () => clearInterval(t);
  }, [reload]);
  if (error) return <p className="p-4 text-red-700">{error}</p>;
  if (!data) return <p className="p-4">Loading…</p>;
  const me = data[role];
  const lots: Lot[] = data.lots;
  return (
    <div>
      <h1 className="text-lg font-semibold">{me.name} {me.sample && <Pill text="sample partner" tone="warn" />}</h1>
      {role === "lender" && <p className="text-sm text-stone-600">Lends up to {me.ltv_pct}% of value at {me.rate_pct_year}% a year, for at most {me.max_days} days. You pay the farmer directly; this site only records it.</p>}
      <Msg m={msg} />
      {lots.length === 0 ? <p className="mt-4 text-stone-500">No stored lots yet.</p> : (
        <Table head={["Crop", "Village", "Quintals", "Grade", "Receipt", "Photo", "Value today", "Status", "Action"]}>
          {lots.map((l) => (
            <tr key={l.lot_id}>
              <td className="px-2 py-2">{l.crop_code.replace("_", " ")}</td>
              <td className="px-2 py-2">{l.village}</td>
              <td className="px-2 py-2">{l.qty_qtl}</td>
              <td className="px-2 py-2">{l.grade ?? "-"}</td>
              <td className="px-2 py-2">{l.receipt_no ?? "-"}</td>
              <td className="px-2 py-2">{l.photo_url ? <a className="underline" href={absUrl(l.photo_url)} target="_blank" rel="noreferrer">view</a> : "-"}</td>
              <td className="px-2 py-2">{inr(l.value_today)}</td>
              <td className="px-2 py-2"><Pill text={l.status} /> {l.loan_status && <Pill text={`loan ${l.loan_status.toLowerCase()}`} tone="ok" />}{l.principal ? ` ${inr(l.principal)}` : ""}</td>
              <td className="px-2 py-2">
                {role === "warehouse" && l.status === "BOOKED" && <Deposit lot={l} run={run} />}
                {role === "warehouse" && (l.status === "BOOKED" || l.status === "DEPOSITED") && (
                  <button className={`${btn2} mt-1`} onClick={() => window.confirm("Release this lot unsold?") && run(() => api.post(`/api/warehouse/lots/${l.lot_id}/release`), "Released.")}>Release</button>
                )}
                {role === "lender" && l.status === "DEPOSITED" && (!l.loan_status || ["DECLINED", "CLOSED", "REPAID"].includes(l.loan_status)) && <Offer lot={l} ltv={me.ltv_pct} run={run} />}
                {role === "lender" && l.loan_status === "ACCEPTED" && <button className={btn} onClick={() => window.confirm("Confirm you have paid the farmer?") && run(() => api.post(`/api/lender/loans/${l.loan_id}/disburse`), "Marked as paid out.")}>Mark paid out</button>}
                {role === "lender" && l.loan_status === "DISBURSED" && <button className={btn2} onClick={() => window.confirm("Repaid outside a sale?") && run(() => api.post(`/api/lender/loans/${l.loan_id}/repaid`), "Marked repaid.")}>Mark repaid</button>}
              </td>
            </tr>
          ))}
        </Table>
      )}
    </div>
  );
}

export default function Partner({ role }: { role: Role }) {
  const [state, setState] = useState<"checking" | "out" | "in">("checking");
  const check = async () => {
    if (!getToken()) return setState("out");
    try {
      await api.get(`/api/${role}/lots`);
      setState("in");
    } catch {
      setState("out");
    }
  };
  useEffect(() => { setState("checking"); check(); }, [role]);
  if (state === "checking") return <p className="p-6">Loading…</p>;
  if (state === "out") return <SignIn role={role} onIn={check} />;
  return (
    <div className="mx-auto max-w-7xl p-4">
      <Lots role={role} />
      <button className={`${btn2} mt-4`} onClick={() => { setToken(null); setState("out"); }}>Sign out</button>
    </div>
  );
}
