// Owner: Darshan. Buyers: approve new registrations (they are listed first), suspend, reinstate (resets strikes).
import { api } from "../../lib/api";
import { btn, btn2, btnRed, Msg, Pill, Table, useAct, useLoad, when } from "./ui";

export default function BuyersTab() {
  const { data, error, reload } = useLoad<{ buyers: any[] }>("/api/admin/buyers");
  const { msg, run } = useAct(reload);
  const tone = (s: string) => (s === "APPROVED" ? "ok" : s === "PENDING" ? "warn" : "bad");
  const act = (id: string, what: string, label: string) => run(() => api.post(`/api/admin/buyers/${id}/${what}`, {}), label);
  const pending = data?.buyers.filter((b) => b.status === "PENDING").length ?? 0;
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">Buyers {pending > 0 && <Pill text={`${pending} awaiting approval`} tone="warn" />}</h2>
      {error && <p className="text-red-700">{error}</p>}
      <Msg m={msg} />
      <Table head={["Organisation", "Email", "Phone", "Licence / GST", "Status", "Strikes", "Registered", ""]}>
        {data?.buyers.map((b) => (
          <tr key={b.id}>
            <td className="px-2 py-2 font-medium">{b.org_name}</td>
            <td className="px-2">{b.email}</td>
            <td className="px-2">{b.phone}</td>
            <td className="px-2">{b.license_no ?? <span className="text-stone-400">none</span>}</td>
            <td className="px-2"><Pill text={b.status} tone={tone(b.status)} /></td>
            <td className="px-2">{b.strikes}</td>
            <td className="px-2 text-xs">{when(b.created_at)}</td>
            <td className="space-x-1 px-2 text-right">
              {b.status === "PENDING" && <button className={btn} onClick={() => act(b.id, "approve", "Approved.")}>Approve</button>}
              {b.status !== "SUSPENDED" && <button className={btnRed} onClick={() => window.confirm(`Suspend ${b.org_name}?`) && act(b.id, "suspend", "Suspended.")}>Suspend</button>}
              {b.status === "SUSPENDED" && <button className={btn2} onClick={() => act(b.id, "reinstate", "Reinstated; strikes reset to 0.")}>Reinstate</button>}
            </td>
          </tr>
        ))}
      </Table>
    </section>
  );
}
