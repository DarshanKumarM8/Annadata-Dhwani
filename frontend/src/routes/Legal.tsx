// Owner: Darshan. Privacy notice and terms (D3.6). The wording below is a plain-language DRAFT: Nahyan replaces it with the
// reviewed text from N5.1 (docs/legal/privacy.md and docs/legal/terms.md), which the admin should publish before real farmers are added.
import { Link } from "react-router-dom";

type Page = { title: string; sections: [string, string][] };

const PRIVACY: Page = {
  title: "Privacy notice",
  sections: [
    ["What we keep", "For a farmer: name, mobile number, village, language, the crops and quantities you list by phone, and a record that you agreed to this notice. If an FPO agent checks your ID card or records your farm position, we note that it was done. If you say the name of a crop that is not in our list, we keep that short recording until your FPO helper closes your request, then delete it. If a buyer asks for a crop you have sold before, we may call you once about it; press 0 on that call to stop these calls. For a buyer: organisation, email, phone and licence number."],
    ["Why", "To find wholesale buyers for your crop, to call you about offers, and to settle deals. We do not sell your data."],
    ["Who sees it", "FPO agents see farmers of their own FPO with the phone number partly hidden. Buyers see only the crop, quantity, grade, collection point and the words \"FPO-verified member\". They never see your name, number or ID. Platform administrators can see full details to run the service."],
    ["Your choices", "You can ask the FPO or the platform to delete your details at any time. We then remove your name, number and ID, withdraw your live listings, and keep only the trade records without personal data."],
    ["Contact", "Ask your FPO agent, or write to the platform administrator listed by your FPO."],
  ],
};

const TERMS: Page = {
  title: "Terms of use",
  sections: [
    ["Who can use the platform", "Farmers who are members of a partner FPO, FPO agents, and registered buyers whose licence has been checked and approved."],
    ["Listings and offers", "A farmer's lot is only committed when the farmer presses 1 to accept an offer. Prices shown are references and not a promise."],
    ["Buyers", "A buyer who wins an auction must pay the FPO and collect the grain within the pickup period. A buyer who does not collect receives a strike; three strikes suspend the account. The platform fee is shown on every deal statement."],
    ["Disputes", "Weight, quality or payment disputes are raised with the FPO agent or the platform administrator, who decides whether the deal stands or is cancelled."],
    ["Changes", "These terms may be updated. The date of the latest change is shown here once the final text is published."],
  ],
};

export default function Legal({ kind }: { kind: "privacy" | "terms" }) {
  const p = kind === "privacy" ? PRIVACY : TERMS;
  return (
    <article className="mx-auto max-w-2xl space-y-4 p-6">
      <h1 className="text-2xl font-semibold">{p.title}</h1>
      <p className="rounded bg-amber-50 p-2 text-sm text-amber-900">Draft text. The reviewed wording replaces this before the service goes live.</p>
      {p.sections.map(([h, t]) => (
        <section key={h}>
          <h2 className="font-semibold">{h}</h2>
          <p className="text-stone-700">{t}</p>
        </section>
      ))}
      <p className="text-sm"><Link to="/login" className="underline">Back to sign in</Link></p>
    </article>
  );
}
