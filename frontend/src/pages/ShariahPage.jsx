import { useState } from 'react'
import { ShieldCheck, Layers, Database, BrainCircuit, History } from 'lucide-react'
import { isAdmin } from '../api'
import PaywallStub, { tierAtLeast } from '../components/PaywallStub'
import UniverseTab from '../components/shariah/UniverseTab'
import DataTab from '../components/shariah/DataTab'
import AnalysisTab from '../components/shariah/AnalysisTab'
import RunsTab from '../components/shariah/RunsTab'

const TABS = [
  { id: 'universe', label: 'Universe',       icon: Layers },
  { id: 'data',     label: 'Data readiness', icon: Database },
  { id: 'analysis', label: 'Analysis',       icon: BrainCircuit },
  { id: 'runs',     label: 'Runs & versions', icon: History },
]

export default function ShariahPage() {
  const [tab, setTab] = useState('universe')
  const [runId, setRunId] = useState(null)
  const canSeeVerdicts = isAdmin() || tierAtLeast('basic')

  return (
    <div className="space-y-5">
      <div className="pb-4 border-b border-line">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 bg-accent-tint rounded-lg flex items-center justify-center">
            <ShieldCheck className="w-4 h-4 text-accent" />
          </div>
          <div>
            <h1 className="text-primary font-bold text-lg leading-tight">Shariah KSE-100</h1>
            <p className="text-secondary text-xs">
              Finalized Shariah-compliant KSE-100 universe · grouped by PSX sector · evidence-grounded verdicts on 200 sessions of data
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-1 mt-4">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button key={id} onClick={() => setTab(id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-all ${
                tab === id ? 'bg-accent-tint text-accent-strong' : 'text-secondary hover:text-primary hover:bg-raised'}`}>
              <Icon className="w-3.5 h-3.5" /> {label}
            </button>
          ))}
        </div>
      </div>

      {tab === 'universe' && <UniverseTab />}
      {tab === 'data' && <DataTab />}
      {(tab === 'analysis' || tab === 'runs') && !canSeeVerdicts && (
        <PaywallStub required="basic" pageLabel="Shariah KSE-100 analysis"
          reason="Every Shariah-compliant KSE-100 stock gets an evidence-grounded verdict — entry, target, stop-loss and the cited data behind each claim — ranked overall and within its PSX sector." />
      )}
      {tab === 'analysis' && canSeeVerdicts && <AnalysisTab runId={runId} onRunChange={setRunId} />}
      {tab === 'runs' && canSeeVerdicts && <RunsTab onOpenRun={id => { setRunId(id); setTab('analysis') }} />}
    </div>
  )
}
