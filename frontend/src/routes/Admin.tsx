// Owner: Darshan. Admin console (D3.2). Sign in with an admin account; every change is written to the audit trail.
import { useEffect, useState } from "react";
import { api, ApiError, getToken, setToken } from "../lib/api";
import BuyersTab from "../components/admin/BuyersTab";
import DealsTab from "../components/admin/DealsTab";
import FarmersTab from "../components/admin/FarmersTab";
import PartnersTab from "../components/admin/PartnersTab";
import PlacesTab from "../components/admin/PlacesTab";
import PricesTab from "../components/admin/PricesTab";
import RulesTab from "../components/admin/RulesTab";
import SystemTab from "../components/admin/SystemTab";
import { btn, input, Pill } from "../components/admin/ui";

const TABS = [
  ["buyers", "Buyers", BuyersTab],
  ["farmers", "Farmers", FarmersTab],
  ["places", "FPOs and agents", PlacesTab],
  ["partners", "Warehouses and lenders", PartnersTab],
  ["rules", "Crops and rules", RulesTab],
  ["prices", "Prices", PricesTab],
  ["deals", "Deals and ledger", DealsTab],
  ["system", "System", SystemTab],
] as const;

function AdminLogin({ onIn }: { onIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMsg("");
    try {
      const r = await api.post("/api/auth/admin/login", { email, password });
      setToken(r.token);
      onIn();
    } catch (err) {
      setMsg(err instanceof ApiError && err.body?.error === "LOCKED" ? "Too many wrong attempts. Try again in 15 minutes." : "Wrong email or password.");
    }
  }
  return (
    <form onSubmit={submit} className="mx-auto mt-10 max-w-sm space-y-3 rounded-lg bg-white p-6 shadow">
      <h1 className="text-lg font-semibold">Admin sign in</h1>
      <input className={`${input} w-full`} type="email" placeholder="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Email" />
      <input className={`${input} w-full`} type="password" placeholder="password" value={password} onChange={(e) => setPassword(e.target.value)} aria-label="Password" />
      <button className={`${btn} w-full`}>Sign in</button>
      {msg && <p role="alert" className="text-sm text-red-700">{msg}</p>}
    </form>
  );
}

export default function Admin() {
  const [state, setState] = useState<"checking" | "out" | "in">("checking");
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("buyers");
  const [pending, setPending] = useState(0);

  const check = async () => {
    if (!getToken()) return setState("out");
    try {
      const s = await api.get("/api/admin/system");
      setPending(s.pending_buyers);
      setState("in");
    } catch {
      setState("out");
    }
  };
  useEffect(() => { check(); }, []);
  useEffect(() => {
    if (state !== "in") return;
    const t = setInterval(() => api.get("/api/admin/system").then((s) => setPending(s.pending_buyers)).catch(() => {}), 15000);
    return () => clearInterval(t);
  }, [state]);

  if (state === "checking") return <p className="p-6">Loading…</p>;
  if (state === "out") return <AdminLogin onIn={check} />;
  const Active = TABS.find((t) => t[0] === tab)![2];
  return (
    <div className="mx-auto max-w-7xl p-4">
      <div className="mb-3 flex flex-wrap items-center gap-1 border-b pb-2">
        {TABS.map(([id, label]) => (
          <button key={id} onClick={() => setTab(id)} className={`rounded px-3 py-1 text-sm ${tab === id ? "bg-green-800 text-white" : "bg-stone-200 hover:bg-stone-300"}`}>
            {label} {id === "buyers" && pending > 0 && <Pill text={String(pending)} tone="warn" />}
          </button>
        ))}
        <button className="ml-auto text-sm underline" onClick={() => { setToken(null); setState("out"); }}>Sign out</button>
      </div>
      <Active />
    </div>
  );
}
