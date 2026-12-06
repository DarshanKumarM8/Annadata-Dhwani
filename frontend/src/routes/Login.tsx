// Owner: Darshan. Sign-in for buyers, FPO agents and platform admins.
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, setToken, ApiError } from "../lib/api";

type Role = "buyer" | "agent" | "admin";
const ROLES: [Role, string][] = [["buyer", "Buyer"], ["agent", "FPO agent"], ["admin", "Admin"]];

export default function Login() {
  const [role, setRole] = useState<Role>("buyer");
  const [id, setId] = useState("buyer1@demo.test");
  const [secret, setSecret] = useState("");
  const [msg, setMsg] = useState("");
  const nav = useNavigate();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMsg("");
    try {
      const res =
        role === "agent"
          ? await api.post("/api/auth/agent/login", { phone: id, pin: secret })
          : await api.post(role === "admin" ? "/api/auth/admin/login" : "/api/auth/buyer/login", { email: id, password: secret });
      setToken(res.token);
      if (role === "admin") nav("/admin");
      else setMsg(`Logged in as ${res.buyer?.org_name ?? res.agent?.name}`);
    } catch (err) {
      if (err instanceof ApiError) {
        const b = err.body ?? {};
        setMsg(b.message ?? (b.error === "LOCKED" ? "Too many wrong attempts. Try again in 15 minutes." : `Login failed: ${b.error ?? err.status}`));
      } else setMsg("Network error");
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-10 max-w-sm space-y-3 rounded-lg bg-white p-6 shadow">
      <h1 className="text-lg font-semibold">Log in</h1>
      <div className="flex gap-2">
        {ROLES.map(([r, label]) => (
          <button
            type="button"
            key={r}
            onClick={() => {
              setRole(r);
              setId(r === "buyer" ? "buyer1@demo.test" : r === "admin" ? "admin@demo.test" : "+919800000101");
            }}
            className={`rounded px-3 py-1 text-sm ${role === r ? "bg-green-800 text-white" : "bg-stone-200"}`}
          >
            {label}
          </button>
        ))}
      </div>
      <input className="w-full rounded border p-2" value={id} onChange={(e) => setId(e.target.value)} placeholder={role === "agent" ? "phone (+91…)" : "email"} />
      <input className="w-full rounded border p-2" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder={role === "agent" ? "PIN" : "password"} />
      <button className="w-full rounded bg-green-800 p-2 text-white">Log in</button>
      {msg && <p className="text-sm" role="alert">{msg}</p>}
      {role === "buyer" && (
        <p className="text-sm">
          New buyer? <Link to="/register" className="text-green-800 underline">Register your organisation</Link>
        </p>
      )}
    </form>
  );
}
