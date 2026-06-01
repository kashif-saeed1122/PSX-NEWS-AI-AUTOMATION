import { useState, useEffect, useCallback } from 'react'
import { api } from '../api'

const METHOD_LABEL = {
  jazzcash:  'JazzCash',
  easypaisa: 'EasyPaisa',
  bank:      'Bank transfer',
}

export default function PricingPage() {
  const myTier  = (localStorage.getItem('psx_tier') || 'free').toLowerCase()
  const myEmail = localStorage.getItem('psx_email') || ''

  const [tiers,       setTiers]       = useState([])
  const [meSub,       setMeSub]       = useState(null)
  const [myPayments,  setMyPayments]  = useState([])
  const [error,       setError]       = useState('')

  // Subscribe flow state
  const [subTier,   setSubTier]   = useState(null)        // 'basic' | 'pro' | null
  const [subMethod, setSubMethod] = useState('jazzcash')
  const [subMonths, setSubMonths] = useState(1)
  const [busy,      setBusy]      = useState(false)
  const [invoice,   setInvoice]   = useState(null)        // result of initiate

  const refresh = useCallback(async () => {
    try {
      const [tiersResp, sub, payments] = await Promise.all([
        api.getTiers(),
        api.getMySubscription().catch(() => null),
        api.getMyPayments().catch(() => ({ payments: [] })),
      ])
      setTiers(tiersResp.tiers || [])
      setMeSub(sub)
      setMyPayments(payments.payments || [])
    } catch (e) {
      setError(e.message || 'Failed to load pricing')
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  async function subscribe(tierId) {
    setSubTier(tierId); setInvoice(null); setError('')
  }

  async function initiate() {
    if (!subTier) return
    setBusy(true); setError('')
    try {
      const res = await api.initiatePayment(subTier, subMethod, subMonths)
      setInvoice(res)
      refresh()
    } catch (e) {
      setError(e.message || 'Could not initiate payment')
    } finally {
      setBusy(false)
    }
  }

  async function cancelMyPayment(p) {
    if (!confirm(`Cancel payment ${p.txn_ref} (Rs ${p.amount_pkr.toLocaleString()})? You can always start a new one.`)) return
    try {
      await api.cancelPayment(p.payment_id)
      refresh()
    } catch (e) {
      alert(e.message || 'Cancel failed')
    }
  }

  const tierRank = { free: 0, basic: 1, pro: 2 }

  return (
    <div className="max-w-[1400px] mx-auto pb-12">
      {/* Headline */}
      <header className="editorial-rule-double pb-3 anim-rise">
        <div className="flex items-baseline justify-between mb-3">
          <div className="eyebrow-ivory">SUBSCRIPTION DESK</div>
          <div className="eyebrow">{myEmail || 'guest'}</div>
        </div>
        <h1 className="masthead">
          One brief.<span className="italic font-light text-mute"> Three desks.</span>
        </h1>
        <p className="text-ghost text-sm mt-3 max-w-xl">
          Pay only when the picks pay for themselves. Manual JazzCash, EasyPaisa,
          or bank transfer — we confirm within hours.
        </p>
      </header>

      {error && (
        <p className="font-mono text-xs uppercase tracking-wider mt-4" style={{ color: 'var(--rust)' }}>
          › {error}
        </p>
      )}

      {/* Current plan strip */}
      {meSub?.subscription && (
        <section className="mt-8 anim-rise delay-1 panel p-5">
          <div className="flex items-baseline justify-between flex-wrap gap-4">
            <div>
              <div className="eyebrow mb-1">YOUR PLAN</div>
              <div className="flex items-baseline gap-3">
                <span className="font-display font-bold text-3xl tracking-tight uppercase">{myTier}</span>
                <span className="font-mono text-mute text-sm">
                  active until {new Date(meSub.subscription.expires_at).toLocaleDateString('en-GB', {day:'2-digit', month:'short', year:'numeric'})}
                </span>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Tier ladder — 3 columns desktop */}
      <section className="mt-10 grid grid-cols-1 lg:grid-cols-3 gap-0 border border-smoke anim-rise delay-2">
        {tiers.map((t, i) => {
          const isMine = tierRank[t.id] === tierRank[myTier]
          const isLower = tierRank[t.id] < tierRank[myTier]
          const isPaid  = t.price_pkr > 0
          return (
            <article
              key={t.id}
              className="p-6 lg:p-8 border-r border-smoke last:border-r-0 flex flex-col"
              style={{
                background: t.id === 'pro' ? 'var(--ash)' : 'transparent',
                borderTop:  isMine ? '3px solid var(--ivory)' : '3px solid transparent',
              }}
            >
              {/* Editorial header */}
              <div className="flex items-baseline justify-between mb-4">
                <div className="flex items-baseline gap-2">
                  <span className="font-mono text-mute text-xs">§{String(i + 1).padStart(2, '0')}</span>
                  <span className="font-display font-bold text-2xl tracking-tight uppercase">{t.name}</span>
                </div>
                {isMine && (
                  <span className="font-mono text-[10px] uppercase tracking-wider text-vine">CURRENT</span>
                )}
              </div>

              {/* Price */}
              <div className="mb-2">
                {t.price_pkr === 0 ? (
                  <div className="font-display font-bold text-4xl tracking-tight">Free</div>
                ) : (
                  <div className="flex items-baseline gap-1">
                    <span className="font-mono text-mute text-sm">Rs</span>
                    <span className="font-display font-bold text-5xl tracking-tight num">
                      {t.price_pkr.toLocaleString()}
                    </span>
                    <span className="font-mono text-mute text-sm">/mo</span>
                  </div>
                )}
                <div className="text-mute text-sm italic mt-2">{t.tagline}</div>
              </div>

              {/* Features */}
              <ul className="space-y-2 mt-4 mb-6 flex-1">
                {t.features.map((f, j) => (
                  <li key={j} className="flex items-baseline gap-2 text-sm text-ivory">
                    <span style={{ color: 'var(--vine)' }}>—</span>
                    <span>{f}</span>
                  </li>
                ))}
              </ul>

              {/* CTA */}
              <div>
                {isMine && <button className="btn w-full justify-center" style={{ background: 'var(--smoke)', color: 'var(--ghost)', cursor: 'default' }}>Your plan</button>}
                {!isMine && isLower && (
                  <div className="font-mono text-[10px] uppercase tracking-wider text-mute">
                    You're already on a higher tier.
                  </div>
                )}
                {!isMine && !isLower && isPaid && (
                  <button onClick={() => subscribe(t.id)} className="btn btn-primary w-full justify-center">
                    Subscribe →
                  </button>
                )}
                {!isMine && !isLower && !isPaid && (
                  <div className="font-mono text-[10px] uppercase tracking-wider text-mute">
                    Default tier on signup.
                  </div>
                )}
              </div>
            </article>
          )
        })}
      </section>

      {/* Subscribe modal-ish inline section */}
      {subTier && !invoice && (
        <section className="mt-8 panel p-6 anim-rise">
          <div className="flex items-baseline justify-between mb-4">
            <div className="eyebrow-ivory">CHECKOUT · {subTier.toUpperCase()}</div>
            <button onClick={() => { setSubTier(null); setInvoice(null) }} className="btn-ghost text-xs">Cancel</button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {/* Method */}
            <div>
              <div className="field-label mb-2">Pay via</div>
              <div className="space-y-2">
                {['jazzcash', 'easypaisa', 'bank'].map(m => (
                  <button
                    key={m}
                    onClick={() => setSubMethod(m)}
                    className="w-full text-left font-mono text-sm uppercase tracking-wider pb-1 transition-colors"
                    style={subMethod === m
                      ? { color: 'var(--ivory)', borderBottom: '2px solid currentColor' }
                      : { color: 'var(--mute)',  borderBottom: '2px solid transparent' }}
                  >
                    {subMethod === m ? '●' : '○'} &nbsp; {METHOD_LABEL[m]}
                  </button>
                ))}
              </div>
            </div>

            {/* Months */}
            <div>
              <div className="field-label mb-2">Billing period</div>
              <div className="flex flex-wrap gap-3">
                {[1, 3, 6, 12].map(n => (
                  <button
                    key={n}
                    onClick={() => setSubMonths(n)}
                    className="font-mono text-xs uppercase tracking-wider pb-1 transition-colors"
                    style={subMonths === n
                      ? { color: 'var(--ivory)', borderBottom: '2px solid currentColor' }
                      : { color: 'var(--mute)',  borderBottom: '2px solid transparent' }}
                  >
                    {n} {n === 1 ? 'month' : 'months'}
                  </button>
                ))}
              </div>
              <div className="mt-4">
                <div className="eyebrow mb-1">TOTAL</div>
                <div className="font-display font-bold text-3xl tracking-tight">
                  Rs {(tiers.find(t => t.id === subTier)?.price_pkr * subMonths || 0).toLocaleString()}
                </div>
              </div>
            </div>

            {/* CTA */}
            <div className="flex flex-col justify-end">
              <button onClick={initiate} disabled={busy} className="btn btn-vine w-full justify-center">
                {busy ? 'Generating invoice…' : 'Generate payment instructions →'}
              </button>
              <div className="font-mono text-[10px] uppercase tracking-wider text-mute mt-3">
                No card. Pay manually. Admin confirms within hours.
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Payment instructions — the killer view */}
      {invoice && (
        <section className="mt-8 panel p-6 anim-rise" style={{ background: 'var(--ash)' }}>
          <div className="flex items-baseline justify-between mb-4">
            <div className="eyebrow-vine">INVOICE · PENDING</div>
            <div className="font-mono text-[10px] uppercase tracking-wider text-mute">{invoice.txn_ref}</div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-6 items-baseline">
            <div>
              <h2 className="font-display font-bold text-2xl mb-3 tracking-tight">
                Send Rs {invoice.amount_pkr.toLocaleString()} via {METHOD_LABEL[invoice.method]} to:
              </h2>

              <div className="border-l-2 border-ivory pl-4 my-4 space-y-2">
                {invoice.method === 'jazzcash' && (
                  <div>
                    <div className="eyebrow mb-1">JAZZCASH NUMBER</div>
                    <div className="font-mono text-2xl text-ivory num">{invoice.wallet.jazzcash || '(admin not configured)'}</div>
                  </div>
                )}
                {invoice.method === 'easypaisa' && (
                  <div>
                    <div className="eyebrow mb-1">EASYPAISA NUMBER</div>
                    <div className="font-mono text-2xl text-ivory num">{invoice.wallet.easypaisa || '(admin not configured)'}</div>
                  </div>
                )}
                {invoice.method === 'bank' && (
                  <div>
                    <div className="eyebrow mb-1">BANK ACCOUNT</div>
                    <div className="font-sans text-base text-ivory">{invoice.wallet.bank || '(admin not configured)'}</div>
                  </div>
                )}
              </div>

              <div className="my-4">
                <div className="eyebrow mb-1">REFERENCE TO INCLUDE</div>
                <div className="font-mono text-base text-ivory bg-ink px-3 py-2 inline-block border border-smoke">
                  {invoice.txn_ref}
                </div>
              </div>

              <ol className="space-y-2 text-sm text-ghost mt-6">
                <li className="flex items-baseline gap-3"><span className="font-mono text-mute">01</span><span>Open your {METHOD_LABEL[invoice.method]} app.</span></li>
                <li className="flex items-baseline gap-3"><span className="font-mono text-mute">02</span><span>Send <span className="text-ivory">Rs {invoice.amount_pkr.toLocaleString()}</span> to the number / account above.</span></li>
                <li className="flex items-baseline gap-3"><span className="font-mono text-mute">03</span><span>Paste the reference <span className="text-ivory font-mono">{invoice.txn_ref}</span> in the message field.</span></li>
                <li className="flex items-baseline gap-3"><span className="font-mono text-mute">04</span><span>Our team confirms within hours and upgrades your tier automatically.</span></li>
              </ol>
            </div>

            <button
              onClick={() => navigator.clipboard.writeText(invoice.txn_ref)}
              className="btn btn-primary self-start"
            >
              Copy reference
            </button>
          </div>
        </section>
      )}

      {/* Your payment history */}
      {myPayments.length > 0 && (
        <section className="mt-12 anim-rise">
          <div className="editorial-rule-thick pb-3">
            <span className="eyebrow-ivory">YOUR PAYMENTS</span>
          </div>
          <table className="data-table mt-3">
            <thead>
              <tr>
                <th>Reference</th><th>Method</th><th className="text-right">Amount</th><th>Status</th><th>Paid</th><th></th>
              </tr>
            </thead>
            <tbody>
              {myPayments.map(p => (
                <tr key={p.payment_id}>
                  <td className="ticker">{p.txn_ref}</td>
                  <td className="uppercase">{p.method}</td>
                  <td className="text-right">Rs {p.amount_pkr.toLocaleString()}</td>
                  <td style={{ color: p.status === 'confirmed' ? 'var(--leaf)' : p.status === 'pending' ? 'var(--ember)' : 'var(--rust)' }}>
                    {p.status}
                  </td>
                  <td className="text-ghost">{p.paid_at ? new Date(p.paid_at).toLocaleString() : '—'}</td>
                  <td className="text-right">
                    {p.status === 'pending' && (
                      <button onClick={() => cancelMyPayment(p)} className="btn-ghost text-xs">
                        Cancel
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

    </div>
  )
}
