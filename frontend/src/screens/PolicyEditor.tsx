import { useEffect, useState } from 'react'
import { api, pct, type Policies, type Policy } from '../api'
import { ErrorBox, Loading } from '../components'

interface FieldDef {
  key: keyof Policy
  label: string
  nullable: boolean
  hint: string
}

const FIELDS: FieldDef[] = [
  { key: 'max_stock_exposure', label: 'Max single-stock exposure', nullable: false, hint: 'Largest share of total value in one stock.' },
  { key: 'max_sector_exposure', label: 'Max sector exposure', nullable: false, hint: 'Largest share of total value in one sector.' },
  { key: 'min_cash', label: 'Minimum cash', nullable: false, hint: 'Cash must stay at or above this share of total value.' },
  { key: 'max_var_95', label: 'Max portfolio VaR (95%, 1-day)', nullable: true, hint: 'Largest tolerated 1-day VaR as a positive loss fraction.' },
  { key: 'max_drawdown', label: 'Max drawdown', nullable: true, hint: 'Largest tolerated historical drawdown as a positive loss fraction.' },
]

const toPctInput = (v: number | null): string => (v === null ? '' : String(Math.round(v * 10000) / 100))

export default function PolicyEditor({ onSaved }: { onSaved?: () => void }) {
  const [data, setData] = useState<Policies | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [form, setForm] = useState<Record<keyof Policy, string>>({
    max_stock_exposure: '',
    max_sector_exposure: '',
    min_cash: '',
    max_var_95: '',
    max_drawdown: '',
  })
  const [disabled, setDisabled] = useState<Record<string, boolean>>({ max_var_95: false, max_drawdown: false })
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<unknown>(null)
  const [savedNote, setSavedNote] = useState<string | null>(null)

  const load = () => {
    setError(null)
    api
      .policies()
      .then((p) => {
        setData(p)
        if (p.current) {
          const c = p.current.policy
          setForm({
            max_stock_exposure: toPctInput(c.max_stock_exposure),
            max_sector_exposure: toPctInput(c.max_sector_exposure),
            min_cash: toPctInput(c.min_cash),
            max_var_95: toPctInput(c.max_var_95),
            max_drawdown: toPctInput(c.max_drawdown),
          })
          setDisabled({ max_var_95: c.max_var_95 === null, max_drawdown: c.max_drawdown === null })
        }
      })
      .catch(setError)
  }

  useEffect(load, [])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setSaveError(null)
    setSavedNote(null)
    try {
      const parse = (key: keyof Policy): number | null => {
        if (FIELDS.find((f) => f.key === key)?.nullable && disabled[key]) return null
        const raw = Number(form[key])
        if (Number.isNaN(raw) || raw < 0 || raw > 100) {
          throw new Error(`${key} must be a percentage between 0 and 100.`)
        }
        return raw / 100
      }
      const policy: Policy = {
        max_stock_exposure: parse('max_stock_exposure') as number,
        max_sector_exposure: parse('max_sector_exposure') as number,
        min_cash: parse('min_cash') as number,
        max_var_95: parse('max_var_95'),
        max_drawdown: parse('max_drawdown'),
      }
      const result = await api.postPolicy(policy)
      const warn =
        result.warnings.length > 0 ? ` Warnings: ${result.warnings.join(' ')}` : ''
      setSavedNote(`Saved as policy version ${result.version}.${warn}`)
      load()
      onSaved?.()
    } catch (err) {
      setSaveError(err)
    } finally {
      setSaving(false)
    }
  }

  if (error) return <ErrorBox error={error} onRetry={load} />
  if (!data) return <Loading label="Loading policy…" />
  if (!data.current) {
    return <p className="text-sm text-neutral-400">No policy exists yet for this portfolio.</p>
  }

  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-900 p-4">
      <p className="text-sm text-neutral-300">
        Current policy: <span className="font-semibold text-neutral-50">version {data.current.version}</span>{' '}
        · {data.history.length} version{data.history.length === 1 ? '' : 's'} in history. Saving creates a
        new version — old versions are never changed.
      </p>
      <form onSubmit={submit} className="mt-4 grid gap-4 sm:grid-cols-2">
        {FIELDS.map((f) => (
          <label key={f.key} className="block text-sm">
            <span className="text-neutral-200">{f.label}</span>
            <span className="mt-1 flex items-center gap-2">
              <input
                type="number"
                step="0.01"
                min="0"
                max="100"
                required={!f.nullable || !disabled[f.key]}
                disabled={f.nullable && disabled[f.key]}
                value={form[f.key]}
                onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                className="w-28 rounded border border-neutral-700 bg-neutral-800 px-2 py-1.5 text-neutral-50 disabled:opacity-40"
              />
              <span className="text-neutral-400">%</span>
              {f.nullable && (
                <label className="flex items-center gap-1 text-xs text-neutral-400">
                  <input
                    type="checkbox"
                    checked={!!disabled[f.key]}
                    onChange={(e) => setDisabled({ ...disabled, [f.key]: e.target.checked })}
                  />
                  Rule disabled
                </label>
              )}
            </span>
            <span className="mt-1 block text-xs text-neutral-500">{f.hint}</span>
          </label>
        ))}
        <div className="flex items-end">
          <button
            type="submit"
            disabled={saving}
            className="rounded bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {saving ? 'Saving…' : 'Save as new version'}
          </button>
        </div>
      </form>
      {saveError !== null && (
        <div className="mt-3">
          <ErrorBox error={saveError} />
        </div>
      )}
      {savedNote && <p className="mt-3 text-sm text-emerald-300">{savedNote}</p>}
      {data.history.length > 0 && (
        <details className="mt-4 text-sm text-neutral-400">
          <summary className="cursor-pointer text-neutral-300">Version history</summary>
          <ul className="mt-2 space-y-1">
            {[...data.history].reverse().map((v) => (
              <li key={v.version}>
                v{v.version} — stock {pct(v.policy.max_stock_exposure)}, sector{' '}
                {pct(v.policy.max_sector_exposure)}, min cash {pct(v.policy.min_cash)}, VaR{' '}
                {pct(v.policy.max_var_95)}, drawdown {pct(v.policy.max_drawdown)} (
                {new Date(v.created_at).toLocaleString()})
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
