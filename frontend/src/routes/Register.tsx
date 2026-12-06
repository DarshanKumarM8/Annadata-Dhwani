// Owner: Darshan. Buyer self-registration (D3.5). The account stays PENDING until the platform approves it. No emails are sent.
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../lib/api";

const FIELDS: [string, string, string, string][] = [
  ["org_name", "Organisation", "text", "Mysuru Grain Traders"],
  ["email", "Email", "email", "you@company.in"],
  ["password", "Password (at least 10 characters)", "password", ""],
  ["phone", "Mobile number", "tel", "98765 43210"],
  ["license_no", "APMC licence or GST number", "text", "29ABCDE1234F1Z5"],
];

export default function Register() {
  const [f, setF] = useState<Record<string, string>>({});
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [done, setDone] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErrs({});
    setMsg("");
    try {
      await api.post("/api/auth/buyer/register", f);
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.body?.fields) setErrs(err.body.fields);
        else if (err.body?.error === "EMAIL_TAKEN") setErrs({ email: "This email is already registered." });
        else setMsg(err.body?.error === "TOO_MANY" ? "Too many attempts. Please try again later." : "Could not register. Please try again.");
      } else setMsg("Network error. Please try again.");
    }
  }

  if (done)
    return (
      <div className="mx-auto mt-10 max-w-md space-y-3 rounded-lg bg-white p-6 shadow">
        <h1 className="text-lg font-semibold">Thank you. You are registered.</h1>
        <p>The platform will check your licence number and approve your account. You can sign in once it is approved. We do not send emails, so please check back.</p>
        <Link to="/login" className="text-green-800 underline">Go to sign in</Link>
      </div>
    );

  return (
    <form onSubmit={submit} className="mx-auto mt-10 max-w-md space-y-3 rounded-lg bg-white p-6 shadow">
      <h1 className="text-lg font-semibold">Register as a buyer</h1>
      {FIELDS.map(([k, label, type, ph]) => (
        <label key={k} className="block text-sm">
          {label}
          <input className="mt-1 w-full rounded border p-2" type={type} placeholder={ph} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} aria-invalid={!!errs[k]} />
          {errs[k] && <span className="text-red-700" role="alert">{errs[k]}</span>}
        </label>
      ))}
      <p className="text-xs text-stone-600">
        By registering you accept the <Link to="/terms" className="underline">terms</Link> and the <Link to="/privacy" className="underline">privacy notice</Link>.
      </p>
      <button className="w-full rounded bg-green-800 p-2 text-white">Register</button>
      {msg && <p className="text-sm text-red-700" role="alert">{msg}</p>}
      <p className="text-sm">Already registered? <Link to="/login" className="text-green-800 underline">Sign in</Link></p>
    </form>
  );
}
