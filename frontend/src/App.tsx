// Owner: Darshan. Each route file belongs to one person (TASK_DIVISION.md §3, C1).
import Partner from "./routes/Partner";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import Login from "./routes/Login";
import Buyer from "./routes/Buyer"; // Nahyan
import Sim from "./routes/Sim"; // Hitesh
import Agent from "./routes/Agent"; // Anirudh
import Ops from "./routes/Ops"; // Anirudh
import Fpo from "./routes/Fpo";
import Admin from "./routes/Admin";
import Register from "./routes/Register";
import Legal from "./routes/Legal";
import { API_BASE } from "./lib/api";

const links = [
  ["/buyer", "Buyer"],
  ["/sim", "Phone simulator"],
  ["/agent", "FPO agent"],
  ["/fpo", "FPO manager"],
  ["/ops", "Ops"],
  ["/admin", "Admin"],
  ["/login", "Login"],
] as const;

export default function App() {
  return (
    <div className="flex min-h-full flex-col">
      <nav className="flex flex-wrap items-center gap-1 bg-green-800 px-4 py-2 text-sm text-white">
        <span className="mr-4 font-semibold">अन्नदाता ध्वनि · Annadata Dhwani</span>
        {links.map(([to, label]) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `rounded px-3 py-1 ${isActive ? "bg-green-950" : "hover:bg-green-700"}`
            }
          >
            {label}
          </NavLink>
        ))}
        <span className="ml-auto text-xs text-green-200">API: {API_BASE}</span>
      </nav>
      <main className="flex-1">
        <Routes>
          <Route path="/" element={<Navigate to="/buyer" replace />} />
          <Route path="/login" element={<Login />} />
          <Route path="/buyer" element={<Buyer />} />
          <Route path="/sim" element={<Sim />} />
          <Route path="/agent" element={<Agent />} />
          <Route path="/ops" element={<Ops />} />
          <Route path="/fpo" element={<Fpo />} />
          <Route path="/warehouse" element={<Partner role="warehouse" />} />
          <Route path="/lender" element={<Partner role="lender" />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="/register" element={<Register />} />
          <Route path="/privacy" element={<Legal kind="privacy" />} />
          <Route path="/terms" element={<Legal kind="terms" />} />
          <Route path="*" element={<p className="p-6">Not found</p>} />
        </Routes>
      </main>
      <footer className="flex flex-wrap gap-4 border-t bg-stone-100 px-4 py-2 text-xs text-stone-600">
        <NavLink to="/privacy" className="underline">Privacy</NavLink>
        <NavLink to="/terms" className="underline">Terms</NavLink>
        <NavLink to="/register" className="underline">Register as a buyer</NavLink>
      </footer>
    </div>
  );
}
