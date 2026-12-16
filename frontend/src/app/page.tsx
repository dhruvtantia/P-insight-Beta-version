/**
 * Public landing page. Replaces the old redirect to /market.
 * Signed-in visitors are not redirected: the page offers "Open your dashboard" instead,
 * so the landing page stays reachable. Login still sends people to /dashboard.
 */
import type { Metadata } from 'next'
import { LandingHeader } from '@/components/landing/LandingHeader'
import { MarketStrip } from '@/components/landing/MarketStrip'
import { ConnectPanel } from '@/components/landing/ConnectPanel'
import { SamplePreview } from '@/components/landing/SamplePreview'
import { HowItWorks, TrustNotes } from '@/components/landing/Sections'

export const metadata: Metadata = {
  title: 'Understand what you own',
  description: 'Portfolio analytics for Indian investors: concentration, diversification and risk, from your broker or a file. Read-only.',
}

export default function HomePage() {
  return <div className="min-h-screen bg-slate-50">
    <LandingHeader />
    <MarketStrip />
    <main>
      <section className="mx-auto grid max-w-6xl items-start gap-8 px-4 py-10 lg:grid-cols-[1.1fr_1fr] lg:py-14">
        <div>
          <p className="text-sm font-semibold text-indigo-700">Portfolio analytics for Indian investors</p>
          <h1 className="mt-2 text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">Understand what you actually own.</h1>
          <p className="mt-4 max-w-xl text-lg text-slate-700">
            See how concentrated, diversified and exposed your holdings are. Link your broker or upload a file, and get plain-English measures instead of a wall of numbers.
          </p>
          <p className="mt-3 text-sm text-slate-600">Tracking and analytics only. No orders, no tips.</p>
          <div className="mt-8 hidden lg:block"><SamplePreview /></div>
        </div>
        <div className="space-y-6">
          <ConnectPanel />
          <div className="lg:hidden"><SamplePreview /></div>
        </div>
      </section>
      <HowItWorks />
      <TrustNotes />
    </main>
    <footer className="border-t border-slate-200 bg-slate-50 px-4 py-6 text-center text-xs text-slate-600">
      P-Insight shows information about your own portfolio. It is not investment advice. Market data is not connected yet.
    </footer>
  </div>
}
