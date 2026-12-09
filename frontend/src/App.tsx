function App() {
  return (
    <main className="min-h-screen bg-neutral-900 text-neutral-100 p-8">
      <h1 className="text-3xl font-semibold">PSX RiskGuard</h1>
      <p className="mt-4 max-w-xl text-neutral-300">
        Pre-trade risk firewall for the Pakistan Stock Exchange. The
        four screens (Dashboard, Portfolio, Trade Simulator, Decision
        History) are built in Stage 6 of the roadmap; this is the Stage 1
        scaffold shell.
      </p>
      <p className="mt-4 text-sm text-amber-300">
        Simulated trades only — not investment advice.
      </p>
    </main>
  )
}

export default App
