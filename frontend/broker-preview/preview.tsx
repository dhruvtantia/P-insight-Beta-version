// Loaded only by the isolated local launcher. No Next routes or persistent stores.
type Amount = string | null
type Units = number | null
type HoldingLine = {
  index: number, symbol: string, exchange: string, isin: string, cost: Amount, price: Amount,
  settled: Units, delivered: Units, pending: Units, sold: Units, pledged: Units, funded: Units,
  quantity: Units, invested: Amount, value: Amount, weight: Amount, gain: Amount, brokerGain: Amount,
  exclusions: string[], notes: string[]
}
type Comparison = {
  id: string, fetched: string, rows: HoldingLine[], count: number, included: number, priced: number,
  costed: number, flagged: number, invested: Amount, value: Amount, gain: Amount
}
type PreviewView = {
  storage?: boolean, saved?: {version:number, saved:string, synced:string},
  plan?: {version:number, changes?:string[], done?:string},
  demo: boolean, locked: boolean, ended?: boolean, pending?: boolean, running?: boolean,
  error?: string, report?: Comparison, account?: string, seconds?: number
}
type SendAction = (operation: string, data?: Record<string, unknown>) => Promise<void>

const scenarios = [
  ['balanced', 'Two delivery holdings'],
  ['changed', 'Changed holdings · update A, replace B with C'],
  ['review', 'Unpriced and excluded holdings'],
  ['empty', 'Empty account'],
  ['different', 'Wrong account'],
  ['unavailable', 'Broker unavailable'],
]

function rupees(amount: Amount) {
  if (amount === null) return '—'
  const [whole, fraction = ''] = amount.replace(/^-/, '').split('.')
  const sign = amount.startsWith('-') ? '−' : ''
  return sign + '₹' + BigInt(whole).toLocaleString('en-IN') + '.' + fraction.padEnd(2, '0')
}

async function api(operation: string, data = {}) {
  const result = await fetch('/kite/' + operation, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Preview': '1' },
    body: JSON.stringify(data), cache: 'no-store', credentials: 'same-origin',
  })
  const json = await result.json()
  if (!result.ok) throw new Error(json.error || 'Could not continue. Reload the preview.')
  return json
}

function CompareRows({ report, view, send }: { report: Comparison, view: PreviewView, send: SendAction }) {
  const {demo, plan} = view
  const [count, setCount] = React.useState('')
  const [checked, setChecked] = React.useState<number[]>([])
  const [filter, setFilter] = React.useState(false)
  const countMatches = /^\d+$/.test(count) && Number(count) === report.count
  const complete = countMatches && checked.length === report.count && !report.flagged
  const visible = report.rows.filter(row => !filter || row.notes.length + row.exclusions.length)
  return <>
    <section className="summary" aria-label="Snapshot amounts">
      <div><span>{report.costed === report.count ? 'Invested' : 'Known cost'}</span>
        <strong>{rupees(report.invested)}</strong><small>{report.costed} of {report.count} with cost</small></div>
      <div><span>{report.priced === report.count ? 'Current value' : 'Partial value'}</span>
        <strong>{rupees(report.value)}</strong><small>{report.priced} of {report.count} priced</small></div>
      <div><span>Unrealised gain / loss</span>
        <strong>{rupees(report.gain)}</strong><small>{report.flagged ? 'Withheld during review' : 'Before fees and taxes'}</small></div>
    </section>
    {!!report.flagged && <p className="notice" role="status">{report.flagged} of {report.count} need review.
      {' '}{report.count - report.included} excluded from totals. Review the reasons below.</p>}
    {!plan?.done && <section className="card checklist">
      <h2>Check against {demo ? 'the sample' : 'Kite Holdings'}</h2>
      <p>{demo ? report.rows.length === 2 && report.rows[1].symbol === 'SAMPLE-C'
        ? 'The updated sample has 2 rows. A has 3 units at ₹100, last price ₹125. C has 2 units at ₹90, last price ₹85.'
        : 'The complete sample has 2 rows. A owns 2 units at ₹100. B owns 5 at ₹80, including 1 pending. Last prices are ₹120 and ₹75. The review sample adds 2 exceptions and removes B’s price.' :
        'Compare every listing, ISIN, unit count, cost and price at the same time. Mark only matching rows. If Kite shows extra rows, leave the count different.'}</p>
      <div className="line">
        <label>Rows in {demo ? 'sample' : 'Kite'} <input type="text" inputMode="numeric" autoComplete="off" value={count}
          maxLength={6} onChange={e => setCount(e.target.value)} /></label>
        <strong aria-live="polite">{count && !countMatches ? 'Row count differs' : complete ?
          'All rows checked' : checked.length + ' of ' + report.count + ' matched'}</strong>
        {!!report.flagged && <label><input type="checkbox" checked={filter} onChange={e => setFilter(e.target.checked)} /> Only issues</label>}
      </div>
    </section>}
    <div className="listhead"><h2>Holdings ({visible.length})</h2><span>{report.priced ? 'Weights use priced rows only' : 'No priced rows'}</span></div>
    {visible.map(row => {
      const issues = [...row.exclusions, ...row.notes]
      return <article className="card stock" key={row.index}>
        <div className="listing">
          <div><h3>{row.symbol || 'Row ' + row.index} <small>{row.exchange}</small></h3>
            <small>{row.isin || 'ISIN missing'}</small></div>
          <div><small>Units</small><b>{row.quantity ?? '—'}</b></div>
          <div><small>Avg. cost</small><b>{rupees(row.cost)}</b></div>
          <div><small>Last price</small><b>{rupees(row.price)}</b></div>
          <div><small>Value</small><b>{rupees(row.value)}</b></div>
          <div><small>Weight</small><b>{row.weight === null ? '—' : row.weight + '%'}</b>
            {row.weight !== null && <meter aria-label="Weight" min="0" max="100" value={row.weight} />}</div>
          {issues.length ? <strong className="flag">{row.exclusions.length ? 'Excluded' : 'Review'}</strong> : plan?.done ? null :
            <label><input type="checkbox" checked={checked.includes(row.index)}
              onChange={e => setChecked(e.target.checked ? [...checked,row.index] : checked.filter(i => i !== row.index))} /> Match</label>}
        </div>
        {issues.length > 0 && <p className="flag">{issues.join(' ')}</p>}
        <details><summary>Units and P&amp;L breakdown</summary>
          <p>Settled {row.settled ?? '—'} + pending {row.pending ?? '—'}. Delivered {row.delivered ?? '—'}.
            {' '}Pledged {row.pledged ?? '—'}. Sold {row.sold ?? '—'}. Margin funded {row.funded ?? '—'}.</p>
          <p>Invested {rupees(row.invested)} · Calculated P&amp;L {rupees(row.gain)} · Kite P&amp;L {rupees(row.brokerGain)}</p>
        </details>
      </article>
    })}
    <p>Only settled and pending units are added. Check margin funding, instrument type and any discrepancies separately.
      Amounts use full reported precision before rounding to paise. A dash means unavailable or excluded.</p>
    {plan?.changes && <section className="card">
      <h2>{plan.version ? 'Changes from version ' + plan.version : 'New local portfolio'}</h2>
      {plan.changes.length ? <ul>{plan.changes.map(change => <li key={change}>{change}</li>)}</ul> :
        <p>No changes. This check will update the sync time and keep the same version.</p>}
      {!complete && <p>Enter the row count and mark each matching holding to continue.</p>}
      <button disabled={!complete} onClick={() => send('save', {id:report.id, confirmed:true,
        count:Number(count), matched:[...checked].sort((a,b) => a-b)})}>
        {!plan.version ? 'Save portfolio' : plan.changes.length ? 'Confirm sync' : 'Confirm unchanged'}</button>
    </section>}
    {!!report.flagged && view.storage && <p>Saving is blocked. Your saved portfolio stays unchanged.</p>}
  </>
}

function Connect({view, send}: {view: PreviewView, send: SendAction}) {
  const [choice, setChoice] = React.useState('balanced')
  const [consent, setConsent] = React.useState(false)
  const [code, setCode] = React.useState('')
  if (view.ended) return <section className="card"><h1>Preview closed</h1><p>Stop the terminal with Control-C to release app details. Restart for another private comparison.</p></section>
  if (view.locked && !view.demo) return <section className="card">
    <h1>Unlock private preview</h1>
    <p>Use the one-time code printed in your local terminal. Never enter a Kite password, PIN or OTP here.</p>
    <label>Local unlock code<input type="password" autoComplete="off" value={code} onChange={e => setCode(e.target.value)}/></label>
    <button onClick={() => {setCode(''); void send('open', {code})}}>Unlock</button>
  </section>
  if (location.pathname === '/sample' && view.demo && view.pending) {
    const state = new URLSearchParams(location.search).get('state')
    return <section className="card"><div className="eyebrow">Simulated return</div>
      <h1>Try the broker handoff</h1>
      <p>This step stands in for signing in on Kite. It uses a fictional account and never contacts Zerodha.</p>
      <div className="actions">
        <button onClick={() => send('sample', {allow:true, state})}>Return with sample holdings</button>
        <button className="secondary" onClick={() => send('sample', {allow:false, state})}>Cancel</button>
      </div>
    </section>
  }
  return <>
    {view.saved && <section className="card">
      <div className="eyebrow">Saved locally · Version {view.saved.version}</div>
      <h2>Zerodha sample</h2>
      <p>Last successful sync {view.saved.synced}</p>
      <button className="secondary" onClick={() => send('load')}>Open saved holdings</button>
    </section>}
    <section className="card">
    <div className="eyebrow">One-time comparison</div>
    <h1>{view.demo ? 'Try a Zerodha import' : 'Connect Zerodha'}</h1>
    <p>{view.demo ? 'Walk through a simulated sign-in and check fictional holdings. No credentials or internet access needed.' :
      'Sign in on kite.zerodha.com. We check the returning account against the client ID you entered locally before requesting holdings.'}</p>
    {view.demo && <label>Sample portfolio<select value={choice} onChange={e => setChoice(e.target.value)}>
      {scenarios.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>}
    <ul>
      <li>Compare delivery units, average cost and last price. No trades, positions or transaction history.</li>
      <li>{view.storage ? 'Previews expire after 15 minutes. Only confirmed samples are saved on this computer. Clearing a preview keeps saved versions.' :
        'The preview stays in memory for up to 15 minutes from opening. Clear it anytime. No portfolio changes.'}</li>
      {!view.demo && <li>Kite access can permit trading. This app only requests a session and holdings. Clear removes the preview locally. Use Kite to revoke broker access.</li>}
    </ul>
    <label><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />
      {view.demo ? ' Use fictional data for this check' : ' I agree to this one-time holdings check'}</label>
    <button disabled={!consent} onClick={() => send('start', {consent, case:view.demo ? choice : ''})}>
      {view.demo ? view.saved ? 'Start sample sync' : 'Start sample import' : 'Continue to Kite'} →</button>
  </section></>
}

function ZerodhaPreview() {
  const [view, setView] = React.useState<PreviewView | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  React.useEffect(() => {
    api('view').then(setView).catch(() => setError('Check the local server and reload.'))
  }, [])
  React.useEffect(() => {
    if (!view || view.locked) return
    const timer = window.setTimeout(() => location.replace('/'), view.running ? 1000 : (view.seconds ?? 0)*1000)
    return () => clearTimeout(timer)
  }, [view])
  React.useEffect(() => {
    if (!view?.report) return
    const id = view.report.id
    let disposed = false
    const check = async () => {
      try {
        const status = await api('status')
        if (!disposed && status.comparison !== id) location.replace('/')
      } catch {
        if (!disposed) {
          setView(null)
          setError('Preview closed or server unavailable.')
        }
      }
    }
    const timer = window.setInterval(check, 5000)
    document.addEventListener('visibilitychange', check)
    return () => {
      disposed = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', check)
    }
  }, [view])
  const send: SendAction = async (operation, data) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      if (['start','load'].includes(operation) && view?.locked && view.demo) await api('open')
      const result = await api(operation, data)
      if (result.target) location.assign(result.target)
      else location.replace('/')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not continue. Reload the preview.')
      setBusy(false)
    }
  }
  const report = view?.report
  return <>
    <header><div className="frame"><strong><svg aria-hidden="true" viewBox="0 0 28 28" width="28" height="28">
      <rect width="28" height="28" rx="7" fill="#4f46e5"/><path stroke="white" strokeWidth="3" d="M8 20v-6m6 6V7m6 13v-9"/></svg>
      P-Insight</strong>{view && <span className="tag">{view.demo ? 'Offline sample' : 'Private · Zerodha'}</span>}
      {view && !view.locked && <button className="secondary" onClick={() => send('clear')}>Clear preview</button>}</div></header>
    <main className={'frame ' + (report ? '' : 'narrow')}>
      {(error || view?.error) && <p role="alert" className="notice">{error || view?.error}
        <button className="secondary" onClick={() => location.replace('/')}>Reload</button></p>}
      {location.pathname === '/invalid' && <p role="alert" className="notice">Return link invalid, expired or already used.
        <button className="secondary" onClick={() => location.replace('/')}>Go back</button></p>}
      {busy || view?.running ? <p role="status">Connecting…</p> : view && !report ?
        <Connect view={view} send={send} /> : report && <>
          <div className="eyebrow">{view?.demo ? 'Sample' : 'Zerodha'} · {view?.account} · INR</div>
          <h1>{view?.plan?.done || 'Review holdings'}</h1>
          <p>{view?.plan?.done ? 'Version ' + view.plan.version + ' · Last successful sync ' + view.saved?.synced :
            'Fetched ' + report.fetched + '. Kite quote time unavailable. No changes saved.'}</p>
          {report.count ? <CompareRows report={report} view={view!} send={send} /> : <section className="card">
            <h2>No delivery holdings returned</h2><p>Check that this matches {view?.demo ? 'the empty sample' : 'Kite'}. An empty reply cannot erase an existing portfolio.</p>
          </section>}
          <button onClick={() => send('clear')}>{view?.demo ? view.saved ? 'Back to sync' : 'Try another sample' : 'Clear and finish'}</button>
        </>}
    </main>
  </>
}

const mount = document.getElementById('root')!
const previewRoot = (ReactDOM as typeof ReactDOM & {
  createRoot(element: HTMLElement): { render(node: React.ReactNode): void, unmount(): void }
}).createRoot(mount)
previewRoot.render(<ZerodhaPreview />)
window.addEventListener('pagehide', () => previewRoot.unmount())
window.addEventListener('pageshow', event => { if (event.persisted) location.reload() })
