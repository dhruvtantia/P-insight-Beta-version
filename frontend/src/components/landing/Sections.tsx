import { Link2, LineChart, ShieldCheck, MapPin, Eye, FileText } from 'lucide-react'

const steps = [
  { icon: Link2, title: 'Bring your holdings', body: 'Link your broker for a read-only view, or upload a CSV or XLSX export.' },
  { icon: LineChart, title: 'See how it is built', body: 'Concentration, diversification, sector mix and risk measures, each with a plain-English explanation.' },
  { icon: Eye, title: 'Track over time', body: 'Compare snapshots and watch how your portfolio changes. Analytics only, with no trading.' },
]

export function HowItWorks() {
  return <section aria-labelledby="how-title" className="mx-auto max-w-6xl px-4 py-12">
    <h2 id="how-title" className="text-xl font-semibold text-slate-900">How it works</h2>
    <ol className="mt-5 grid gap-4 md:grid-cols-3">
      {steps.map((s, i) => <li key={s.title} className="rounded-xl border border-slate-200 bg-white p-5">
        <span className="flex items-center gap-2 text-sm font-semibold text-indigo-700"><s.icon className="h-4 w-4" aria-hidden />Step {i + 1}</span>
        <h3 className="mt-2 font-semibold text-slate-900">{s.title}</h3>
        <p className="mt-1 text-sm text-slate-600">{s.body}</p>
      </li>)}
    </ol>
  </section>
}

const trust = [
  { icon: MapPin, title: 'Portfolio data stays in India', body: 'Our design requires Indian storage and processing for portfolio data. This is a requirement we are building to, not yet a certified guarantee.' },
  { icon: ShieldCheck, title: 'Read-only, by design', body: 'P-Insight reads holdings. It has no code to place orders or move money.' },
  { icon: FileText, title: 'Information, not advice', body: 'We show measures about your own portfolio. We are not a SEBI-registered investment adviser and do not tell you what to buy or sell.' },
]

export function TrustNotes() {
  return <section aria-labelledby="trust-title" className="border-t border-slate-200 bg-white">
    <div className="mx-auto max-w-6xl px-4 py-12">
      <h2 id="trust-title" className="text-xl font-semibold text-slate-900">Your data, your call</h2>
      <ul className="mt-5 grid gap-4 md:grid-cols-3">
        {trust.map(t => <li key={t.title} className="flex gap-3">
          <t.icon className="mt-0.5 h-5 w-5 shrink-0 text-indigo-700" aria-hidden />
          <div><h3 className="font-semibold text-slate-900">{t.title}</h3><p className="mt-1 text-sm text-slate-600">{t.body}</p></div>
        </li>)}
      </ul>
    </div>
  </section>
}
