import { useState } from 'react'
import Dashboard from './screens/Dashboard'
import PortfolioScreen from './screens/PortfolioScreen'
import TradeSimulator from './screens/TradeSimulator'
import DecisionHistory from './screens/DecisionHistory'

type Screen = 'dashboard' | 'portfolio' | 'trade' | 'history'

const TABS: { id: Screen; label: string }[] = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'portfolio', label: 'Portfolio' },
  { id: 'trade', label: 'Trade Simulator' },
  { id: 'history', label: 'Decision History' },
]

function App() {
  const [screen, setScreen] = useState<Screen>('dashboard')

  return (
    <div className="min-h-screen bg-neutral-950 font-sans text-neutral-100">
      <header className="border-b border-neutral-800 bg-neutral-900">
        <div className="mx-auto max-w-6xl px-4 py-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h1 className="text-xl font-semibold tracking-tight">PSX RiskGuard</h1>
            <p className="text-xs text-neutral-400">
              Pre-trade risk firewall for the Pakistan Stock Exchange
            </p>
          </div>
          <p className="mt-2 rounded border border-amber-800/60 bg-amber-950/40 px-3 py-1.5 text-xs font-medium text-amber-200">
            Simulated trades only — not investment advice. Prices are the latest stored closes from
            the local data store, not live quotes.
          </p>
          <nav className="mt-3 flex flex-wrap gap-2" aria-label="Screens">
            {TABS.map((t) => (
              <button
                key={t.id}
                onClick={() => setScreen(t.id)}
                className={`rounded px-3 py-1.5 text-sm font-medium ${
                  screen === t.id
                    ? 'bg-sky-600 text-white'
                    : 'bg-neutral-800 text-neutral-300 hover:bg-neutral-700'
                }`}
              >
                {t.label}
              </button>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        {screen === 'dashboard' && <Dashboard />}
        {screen === 'portfolio' && <PortfolioScreen />}
        {screen === 'trade' && <TradeSimulator />}
        {screen === 'history' && <DecisionHistory />}
      </main>
      <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs text-neutral-500">
        Simulated trades only — not investment advice.
      </footer>
    </div>
  )
}

export default App
