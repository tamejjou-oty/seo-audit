import { useState } from 'react'
import type { AuditRunSummary, KeywordItem, PageItemRecord } from '../../api/engine.ts'
import {
  addCompetitor,
  analyzeBacklinks,
  analyzeCompetitors,
  analyzeKeywordGap,
  analyzeSerp,
  buildSeoStrategy,
  checkOllamaStatus,
  computeOrganicVisibility,
  discoverKeywords,
  exportKeywords,
  extractPageKeywords,
  importBacklinks,
  importKeywordMetrics,
  importSerpSnapshots,
  listKeywords,
  listPages,
  optimizePageContent,
} from '../../api/engine.ts'
import './IntelligenceWorkspace.css'

type IntelTab = 'keywords' | 'page_optimizer' | 'serp' | 'competitors' | 'gap' | 'backlinks' | 'strategy'

interface IntelligenceWorkspaceProps {
  auditRuns: AuditRunSummary[]
}

export function IntelligenceWorkspace({ auditRuns }: IntelligenceWorkspaceProps) {
  const completedRuns = auditRuns.filter(
    (r) => r.status === 'completed' || r.status === 'max_pages_reached'
  )
  const [selectedRunId, setSelectedRunId] = useState<string>(completedRuns[0]?.id ?? '')
  const [activeTab, setActiveTab] = useState<IntelTab>('keywords')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // Keyword state (Phases 06 & 07)
  const [seedsInput, setSeedsInput] = useState('')
  const [country, setCountry] = useState('')
  const [language, setLanguage] = useState('')
  const [searchTerm, setSearchTerm] = useState('')
  const [keywords, setKeywords] = useState<KeywordItem[]>([])
  const [kwMeta, setKwMeta] = useState<{ total: number; note?: string; cannibalized?: number }>({ total: 0 })

  // Other modules (Phases 08-14)
  const [serpResult, setSerpResult] = useState<Record<string, unknown> | null>(null)
  const [visResult, setVisResult] = useState<Record<string, unknown> | null>(null)
  const [compDomain, setCompDomain] = useState('')
  const [compResult, setCompResult] = useState<Record<string, unknown> | null>(null)
  const [gapResult, setGapResult] = useState<Record<string, unknown> | null>(null)
  const [backlinkResult, setBacklinkResult] = useState<Record<string, unknown> | null>(null)
  const [strategyResult, setStrategyResult] = useState<Record<string, unknown> | null>(null)
  const [ollamaInfo, setOllamaInfo] = useState<{ available: boolean; models: string[]; error?: string } | null>(null)

  // Import JSON states (Phases 07, 08, 12)
  const [metricsImportJson, setMetricsImportJson] = useState('')
  const [serpImportJson, setSerpImportJson] = useState('')
  const [backlinkImportJson, setBacklinkImportJson] = useState('')

  // Page Optimizer & Multilingual Extraction state (Phase 14 + Multilingual NLP)
  const [pagesList, setPagesList] = useState<PageItemRecord[]>([])
  const [selectedPageId, setSelectedPageId] = useState<number | ''>('')
  const [targetKwInput, setTargetKwInput] = useState('')
  const [pageOptResult, setPageOptResult] = useState<Record<string, unknown> | null>(null)
  const [pageKwResult, setPageKwResult] = useState<Record<string, unknown> | null>(null)

  const selectedRun = completedRuns.find((r) => r.id === selectedRunId) ?? completedRuns[0]
  const domainFromUrl = (url?: string) => {
    try {
      return url ? new URL(url).hostname : ''
    } catch {
      return ''
    }
  }

  async function runAction(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await fn()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  const handleDiscoverKeywords = () =>
    runAction(async () => {
      if (!selectedRun) return
      const seeds = seedsInput
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
      const res = await discoverKeywords({
        auditRunId: selectedRun.id,
        seedKeywords: seeds.length ? seeds : undefined,
        country: country.trim() || undefined,
        language: language.trim() || undefined,
      })
      setKeywords(res.items)
      setKwMeta({
        total: res.total_keywords,
        note: res.provenance_note,
        cannibalized: res.cannibalized_count,
      })
      setNotice(`Discovered ${res.total_keywords} keyword(s) locally from ${res.pages_analyzed} page(s).`)
    })

  const handleLoadKeywords = () =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await listKeywords({
        auditRunId: selectedRun.id,
        search: searchTerm.trim() || undefined,
      })
      setKeywords(res.items)
      setKwMeta((prev) => ({ ...prev, total: res.total }))
    })

  const handleExportKeywords = (fmt: 'csv' | 'json' | 'xlsx') =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await exportKeywords(selectedRun.id, fmt)
      setNotice(`Exported ${fmt.toUpperCase()} (${res.file_size_bytes} bytes) to ${res.output_path}`)
    })

  const handleLoadSerpVisibility = () =>
    runAction(async () => {
      if (!selectedRun) return
      const dom = domainFromUrl(selectedRun.seed_url)
      const [s, v] = await Promise.all([
        analyzeSerp(selectedRun.project_id, dom),
        computeOrganicVisibility(selectedRun.id, dom),
      ])
      setSerpResult(s)
      setVisResult(v)
    })

  const handleAddCompetitor = () =>
    runAction(async () => {
      if (!selectedRun || !compDomain.trim()) return
      await addCompetitor(selectedRun.project_id, compDomain.trim())
      setCompDomain('')
      const res = await analyzeCompetitors(selectedRun.project_id, selectedRun.id)
      setCompResult(res)
      setNotice('Competitor added.')
    })

  const handleLoadCompetitors = () =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await analyzeCompetitors(selectedRun.project_id, selectedRun.id)
      setCompResult(res)
    })

  const handleLoadGap = () =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await analyzeKeywordGap(selectedRun.project_id, selectedRun.id)
      setGapResult(res)
    })

  const handleLoadBacklinks = () =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await analyzeBacklinks(selectedRun.project_id)
      setBacklinkResult(res)
    })

  const handleLoadStrategy = () =>
    runAction(async () => {
      if (!selectedRun) return
      const [st, ol] = await Promise.all([
        buildSeoStrategy(selectedRun.id),
        checkOllamaStatus().catch((e) => ({ available: false, models: [], error: String(e) })),
      ])
      setStrategyResult(st)
      setOllamaInfo({ available: Boolean(ol.available), models: ol.models ?? [], error: ol.error })
    })

  const parseRecordsInput = (raw: string, label: string): Array<Record<string, unknown>> => {
    const trimmed = raw.trim()
    if (!trimmed) return []
    if (trimmed.startsWith('[')) {
      const parsed = JSON.parse(trimmed)
      if (!Array.isArray(parsed)) throw new Error(`${label} must be a JSON array.`)
      return parsed as Array<Record<string, unknown>>
    }
    // RFC-4180-style CSV fallback (header row + data rows)
    const lines = trimmed.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
    if (lines.length < 2) throw new Error(`${label}: provide a JSON array or CSV with header + at least 1 row.`)
    const splitCsv = (line: string): string[] => {
      const out: string[] = []
      let cur = ''
      let inQ = false
      for (let i = 0; i < line.length; i++) {
        const ch = line[i]
        if (ch === '"') { inQ = !inQ } else if (ch === ',' && !inQ) { out.push(cur.trim()); cur = '' } else { cur += ch }
      }
      out.push(cur.trim())
      return out
    }
    const headers = splitCsv(lines[0]).map((h) => h.toLowerCase())
    return lines.slice(1).map((line) => {
      const vals = splitCsv(line)
      const obj: Record<string, unknown> = {}
      headers.forEach((h, idx) => {
        if (h) obj[h] = vals[idx] ?? ''
      })
      return obj
    })
  }

  const handleImportMetrics = () =>
    runAction(async () => {
      if (!selectedRun || !metricsImportJson.trim()) return
      const records = parseRecordsInput(metricsImportJson, 'Metrics import')
      const res = await importKeywordMetrics({
        auditRunId: selectedRun.id,
        records,
        source: 'ui_import',
        country: country.trim() || undefined,
        language: language.trim() || undefined,
      })
      setMetricsImportJson('')
      setNotice(`Imported ${res.imported_metrics} metric row(s) (${res.created_keywords} new keyword(s)).`)
      await handleLoadKeywords()
    })

  const handleImportSerp = () =>
    runAction(async () => {
      if (!selectedRun || !serpImportJson.trim()) return
      const snapshots = parseRecordsInput(serpImportJson, 'SERP import')
      const res = await importSerpSnapshots({
        projectId: selectedRun.project_id,
        auditRunId: selectedRun.id,
        snapshots,
        source: 'ui_import',
      })
      setSerpImportJson('')
      setNotice(`Imported ${res.inserted_snapshots} SERP snapshot(s).`)
      await handleLoadSerpVisibility()
    })

  const handleImportBacklinks = () =>
    runAction(async () => {
      if (!selectedRun || !backlinkImportJson.trim()) return
      const records = parseRecordsInput(backlinkImportJson, 'Backlinks import')
      const res = await importBacklinks({
        projectId: selectedRun.project_id,
        records,
        source: 'ui_import',
      })
      setBacklinkImportJson('')
      setNotice(`Imported ${res.imported_backlinks} backlink record(s).`)
      await handleLoadBacklinks()
    })

  const handleLoadPages = () =>
    runAction(async () => {
      if (!selectedRun) return
      const res = await listPages(selectedRun.id, { limit: 200 })
      const items = res.data.pages
      setPagesList(items)
      if (items.length && !selectedPageId && items[0].id != null) setSelectedPageId(items[0].id)
    })

  const handleAnalyzeSelectedPage = () =>
    runAction(async () => {
      if (!selectedRun || !selectedPageId) return
      const pid = Number(selectedPageId)
      const [opt, kws] = await Promise.all([
        optimizePageContent(selectedRun.id, pid, targetKwInput.trim() || undefined),
        extractPageKeywords(selectedRun.id, pid, 50),
      ])
      setPageOptResult(opt)
      setPageKwResult(kws)
    })

  if (!completedRuns.length) {
    return (
      <div className="intel-workspace">
        <div className="intel-card">No completed audit runs yet. Run a site audit first to unlock SEO Intelligence.</div>
      </div>
    )
  }

  return (
    <div className="intel-workspace">
      <div className="intel-header">
        <div>
          <h2>SEO Intelligence Suite (Phases 06–14)</h2>
          <p className="intel-subtitle">
            Local-first keyword discovery, SERP visibility, competitors, keyword gap, backlinks, and strategy — zero fabricated metrics.
          </p>
        </div>
        <div className="intel-controls">
          <select
            value={selectedRun?.id ?? ''}
            onChange={(e) => setSelectedRunId(e.target.value)}
            aria-label="Select audit run"
          >
            {completedRuns.map((r) => (
              <option key={r.id} value={r.id}>
                {domainFromUrl(r.seed_url) || r.seed_url} ({r.id.slice(0, 8)})
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="intel-tabs" role="tablist">
        {([
          ['keywords', 'Keywords & Metrics'],
          ['page_optimizer', 'Page Optimizer (en/fr/ar)'],
          ['serp', 'SERP & Visibility'],
          ['competitors', 'Competitors'],
          ['gap', 'Keyword Gap'],
          ['backlinks', 'Backlinks'],
          ['strategy', 'Strategy & Local AI'],
        ] as [IntelTab, string][]).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            aria-selected={activeTab === id}
            className={`intel-tab ${activeTab === id ? 'active' : ''}`}
            onClick={() => setActiveTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {error && <div className="intel-error">{error}</div>}
      {notice && <div className="intel-note">{notice}</div>}

      {activeTab === 'keywords' && (
        <div className="intel-card">
          <div className="intel-controls" style={{ marginBottom: 12 }}>
            <input placeholder="Seed keywords (comma-separated)" value={seedsInput} onChange={(e) => setSeedsInput(e.target.value)} style={{ minWidth: 220 }} />
            <input placeholder="Country (e.g. MA)" value={country} onChange={(e) => setCountry(e.target.value)} style={{ width: 110 }} />
            <input placeholder="Lang (e.g. fr)" value={language} onChange={(e) => setLanguage(e.target.value)} style={{ width: 95 }} />
            <button className="intel-btn" disabled={busy} onClick={handleDiscoverKeywords}>Discover Keywords</button>
            <input placeholder="Filter…" value={searchTerm} onChange={(e) => setSearchTerm(e.target.value)} style={{ width: 140 }} />
            <button className="intel-btn secondary" disabled={busy} onClick={handleLoadKeywords}>Load Saved</button>
            <button className="intel-btn secondary" disabled={busy} onClick={() => handleExportKeywords('csv')}>CSV</button>
            <button className="intel-btn secondary" disabled={busy} onClick={() => handleExportKeywords('xlsx')}>XLSX</button>
            <button className="intel-btn secondary" disabled={busy} onClick={() => handleExportKeywords('json')}>JSON</button>
          </div>
          {kwMeta.note && <div className="intel-note" style={{ marginBottom: 10 }}>{kwMeta.note}</div>}
          <div className="intel-kpis">
            <div className="intel-kpi"><div className="intel-kpi-label">Total Keywords</div><div className="intel-kpi-val">{kwMeta.total}</div></div>
            <div className="intel-kpi"><div className="intel-kpi-label">Cannibalized</div><div className="intel-kpi-val">{kwMeta.cannibalized ?? 0}</div></div>
          </div>
          {keywords.length > 0 && (
            <table className="intel-table">
              <thead>
                <tr><th>Keyword</th><th>Origin</th><th>Intent</th><th>Cluster</th><th>Pages</th><th>Score</th><th>Volume</th><th>Status</th></tr>
              </thead>
              <tbody>
                {keywords.slice(0, 100).map((kw, i) => (
                  <tr key={`${kw.normalized_term}-${kw.origin}-${i}`}>
                    <td>{kw.term} {kw.is_cannibalized && <span className="intel-badge warn">cannibalized</span>}</td>
                    <td><span className="intel-badge">{kw.origin}</span></td>
                    <td>{kw.intent}</td>
                    <td>{kw.cluster}</td>
                    <td>{kw.page_count}</td>
                    <td>{kw.relevance_score}</td>
                    <td>{kw.metrics?.search_volume ?? '—'}</td>
                    <td><span className="intel-badge">{kw.metrics?.availability_status ?? 'unavailable'}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div style={{ marginTop: 14 }}>
            <div className="intel-subtitle" style={{ marginBottom: 6 }}>Import Keyword Metrics (CSV or JSON array)</div>
            <div className="intel-controls">
              <textarea
                rows={2}
                placeholder='[{"keyword":"example","search_volume":500,"keyword_difficulty":35,"cpc":1.2}]'
                value={metricsImportJson}
                onChange={(e) => setMetricsImportJson(e.target.value)}
                style={{ width: '100%', background: '#0d1117', color: '#e6edf3', border: '1px solid #30363d', borderRadius: 6, padding: 8, fontSize: 12 }}
              />
              <button className="intel-btn secondary" disabled={busy || !metricsImportJson.trim()} onClick={handleImportMetrics}>
                Import Metrics JSON
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'page_optimizer' && (
        <div className="intel-card">
          <div className="intel-controls" style={{ marginBottom: 12 }}>
            <button className="intel-btn secondary" disabled={busy} onClick={handleLoadPages}>Load Pages</button>
            <select
              value={selectedPageId}
              onChange={(e) => setSelectedPageId(e.target.value ? Number(e.target.value) : '')}
              aria-label="Select page to optimize"
            >
              <option value="">Select a page…</option>
              {pagesList.map((p) => (
                <option key={p.id ?? p.url} value={p.id ?? ''}>{p.url}</option>
              ))}
            </select>
            <input
              placeholder="Target keyword (optional)"
              value={targetKwInput}
              onChange={(e) => setTargetKwInput(e.target.value)}
              style={{ minWidth: 180 }}
            />
            <button className="intel-btn" disabled={busy || !selectedPageId} onClick={handleAnalyzeSelectedPage}>
              Analyze Page &amp; Extract Keywords
            </button>
          </div>
          {pageOptResult && (
            <div style={{ marginBottom: 12 }}>
              <div className="intel-note" style={{ marginBottom: 8 }}>
                <strong>Recommendations ({Array.isArray(pageOptResult.recommendations) ? pageOptResult.recommendations.length : 0})</strong> — rule-based checks; original crawled content is never modified.
              </div>
              <ul style={{ margin: '0 0 12px 18px', fontSize: 13 }}>
                {(pageOptResult.recommendations as string[] ?? []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
            </div>
          )}
          {pageKwResult && Array.isArray(pageKwResult.keywords) && (
            <>
              <div className="intel-note" style={{ marginBottom: 8 }}>
                <strong>Detected Language:</strong> {String((pageKwResult.language_analysis as Record<string, unknown>)?.primary ?? 'unknown')}
                {(pageKwResult.language_analysis as Record<string, unknown>)?.is_mixed ? ' (mixed language)' : ''}
                {' '}— Body tokens: {String(pageKwResult.total_body_tokens ?? 0)}
              </div>
              <table className="intel-table">
                <thead><tr><th>Keyword</th><th>Lang</th><th>Freq</th><th>Density %</th><th>Prominence</th><th>Locations</th></tr></thead>
                <tbody>
                  {(pageKwResult.keywords as Array<Record<string, unknown>>).slice(0, 40).map((kw, i) => (
                    <tr key={i}>
                      <td>{String(kw.keyword ?? '')}</td>
                      <td><span className="intel-badge">{String(kw.language ?? '')}</span></td>
                      <td>{String(kw.frequency ?? 0)}</td>
                      <td>{String(kw.density_percent ?? 0)}%</td>
                      <td>{String(kw.prominence_score ?? 0)}</td>
                      <td>{Array.isArray(kw.locations) ? kw.locations.join(', ') : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}

      {activeTab === 'serp' && (
        <div className="intel-card">
          <button className="intel-btn" disabled={busy} onClick={handleLoadSerpVisibility} style={{ marginBottom: 12 }}>
            Analyze SERP & Organic Visibility
          </button>
          {serpResult && (
            <div className="intel-note" style={{ marginBottom: 10 }}>
              <strong>SERP Status:</strong> {String(serpResult.availability_status ?? 'unavailable')}
              {serpResult.note ? ` — ${String(serpResult.note)}` : ''}
            </div>
          )}
          {visResult && (
            <div className="intel-kpis">
              <div className="intel-kpi"><div className="intel-kpi-label">Tracked Keywords</div><div className="intel-kpi-val">{String(visResult.tracked_keywords ?? 0)}</div></div>
              <div className="intel-kpi"><div className="intel-kpi-label">With Volume</div><div className="intel-kpi-val">{String(visResult.keywords_with_volume ?? 0)}</div></div>
              <div className="intel-kpi"><div className="intel-kpi-label">With Rankings</div><div className="intel-kpi-val">{String(visResult.keywords_with_rankings ?? 0)}</div></div>
              <div className="intel-kpi"><div className="intel-kpi-label">Est. Monthly Traffic</div><div className="intel-kpi-val">{visResult.estimated_monthly_traffic == null ? 'unavailable' : String(visResult.estimated_monthly_traffic)}</div></div>
            </div>
          )}
          <div style={{ marginTop: 14 }}>
            <div className="intel-subtitle" style={{ marginBottom: 6 }}>Import SERP Snapshots (CSV or JSON array)</div>
            <div className="intel-controls">
              <textarea
                rows={2}
                placeholder='[{"keyword":"example","position":2,"url":"https://example.com/","title":"Example"}]'
                value={serpImportJson}
                onChange={(e) => setSerpImportJson(e.target.value)}
                style={{ width: '100%', background: '#0d1117', color: '#e6edf3', border: '1px solid #30363d', borderRadius: 6, padding: 8, fontSize: 12 }}
              />
              <button className="intel-btn secondary" disabled={busy || !serpImportJson.trim()} onClick={handleImportSerp}>
                Import SERP JSON
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'competitors' && (
        <div className="intel-card">
          <div className="intel-controls" style={{ marginBottom: 12 }}>
            <input placeholder="competitor.com" value={compDomain} onChange={(e) => setCompDomain(e.target.value)} />
            <button className="intel-btn" disabled={busy} onClick={handleAddCompetitor}>Add Competitor</button>
            <button className="intel-btn secondary" disabled={busy} onClick={handleLoadCompetitors}>Analyze</button>
          </div>
          {compResult && (
            <pre style={{ fontSize: 12, overflowX: 'auto' }}>{JSON.stringify(compResult, null, 2)}</pre>
          )}
        </div>
      )}

      {activeTab === 'gap' && (
        <div className="intel-card">
          <button className="intel-btn" disabled={busy} onClick={handleLoadGap} style={{ marginBottom: 12 }}>
            Run Keyword Gap Analysis
          </button>
          {gapResult && Array.isArray(gapResult.opportunities) && (
            <>
              <div className="intel-kpis">
                <div className="intel-kpi"><div className="intel-kpi-label">Total Opportunities</div><div className="intel-kpi-val">{String(gapResult.total_opportunities ?? 0)}</div></div>
              </div>
              <table className="intel-table">
                <thead><tr><th>Keyword</th><th>Type</th><th>Priority</th><th>Evidence</th></tr></thead>
                <tbody>
                  {(gapResult.opportunities as Array<Record<string, unknown>>).slice(0, 60).map((op, i) => (
                    <tr key={i}>
                      <td>{String(op.keyword ?? '')}</td>
                      <td><span className="intel-badge">{String(op.type ?? '')}</span></td>
                      <td><span className={`intel-badge ${op.priority === 'high' ? 'crit' : op.priority === 'medium' ? 'warn' : ''}`}>{String(op.priority ?? '')}</span></td>
                      <td>{String(op.evidence ?? '')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}

      {activeTab === 'backlinks' && (
        <div className="intel-card">
          <button className="intel-btn" disabled={busy} onClick={handleLoadBacklinks} style={{ marginBottom: 12 }}>
            Load Backlink Analysis
          </button>
          {backlinkResult && (
            <>
              <div className="intel-note" style={{ marginBottom: 10 }}>
                <strong>Status:</strong> {String(backlinkResult.availability_status ?? 'unavailable')}
                {backlinkResult.note ? ` — ${String(backlinkResult.note)}` : ''}
              </div>
              <div className="intel-kpis">
                <div className="intel-kpi"><div className="intel-kpi-label">Total Backlinks</div><div className="intel-kpi-val">{String(backlinkResult.total_backlinks ?? 0)}</div></div>
                <div className="intel-kpi"><div className="intel-kpi-label">Referring Domains</div><div className="intel-kpi-val">{String(backlinkResult.referring_domains_count ?? 0)}</div></div>
                <div className="intel-kpi"><div className="intel-kpi-label">Follow / Nofollow</div><div className="intel-kpi-val">{String(backlinkResult.follow_count ?? 0)} / {String(backlinkResult.nofollow_count ?? 0)}</div></div>
              </div>
            </>
          )}
          <div style={{ marginTop: 14 }}>
            <div className="intel-subtitle" style={{ marginBottom: 6 }}>Import External Backlinks (CSV or JSON array)</div>
            <div className="intel-controls">
              <textarea
                rows={2}
                placeholder='[{"source_url":"https://blog.example/post","target_url":"https://yoursite.com/","anchor_text":"brand"}]'
                value={backlinkImportJson}
                onChange={(e) => setBacklinkImportJson(e.target.value)}
                style={{ width: '100%', background: '#0d1117', color: '#e6edf3', border: '1px solid #30363d', borderRadius: 6, padding: 8, fontSize: 12 }}
              />
              <button className="intel-btn secondary" disabled={busy || !backlinkImportJson.trim()} onClick={handleImportBacklinks}>
                Import Backlinks JSON
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'strategy' && (
        <div className="intel-card">
          <button className="intel-btn" disabled={busy} onClick={handleLoadStrategy} style={{ marginBottom: 12 }}>
            Generate Evidence-Based SEO Strategy
          </button>
          {ollamaInfo && (
            <div className="intel-note" style={{ marginBottom: 10 }}>
              <strong>Optional Local Ollama AI:</strong>{' '}
              {ollamaInfo.available ? `Connected (${ollamaInfo.models.length} model(s))` : 'Not running (optional — core strategy works without AI).'}
            </div>
          )}
          {strategyResult && Array.isArray(strategyResult.actions) && (
            <table className="intel-table">
              <thead><tr><th>Priority</th><th>Horizon</th><th>Finding</th><th>Evidence</th></tr></thead>
              <tbody>
                {(strategyResult.actions as Array<Record<string, unknown>>).slice(0, 60).map((a, i) => (
                  <tr key={i}>
                    <td><span className={`intel-badge ${a.priority === 'P0' ? 'crit' : a.priority === 'P1' ? 'warn' : ''}`}>{String(a.priority ?? '')}</span></td>
                    <td>{String(a.horizon ?? '')}</td>
                    <td>{String(a.finding ?? '')}</td>
                    <td>{String(a.evidence ?? '')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div style={{ marginTop: 14 }}>
            <div className="intel-subtitle" style={{ marginBottom: 6 }}>Import Keyword Metrics (CSV or JSON array)</div>
            <div className="intel-controls">
              <textarea
                rows={2}
                placeholder='[{"keyword":"example","search_volume":500,"keyword_difficulty":35,"cpc":1.2}]'
                value={metricsImportJson}
                onChange={(e) => setMetricsImportJson(e.target.value)}
                style={{ width: '100%', background: '#0d1117', color: '#e6edf3', border: '1px solid #30363d', borderRadius: 6, padding: 8, fontSize: 12 }}
              />
              <button className="intel-btn secondary" disabled={busy || !metricsImportJson.trim()} onClick={handleImportMetrics}>
                Import Metrics JSON
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'page_optimizer' && (
        <div className="intel-card">
          <div className="intel-controls" style={{ marginBottom: 12 }}>
            <button className="intel-btn secondary" disabled={busy} onClick={handleLoadPages}>Load Pages</button>
            <select
              value={selectedPageId}
              onChange={(e) => setSelectedPageId(e.target.value ? Number(e.target.value) : '')}
              aria-label="Select page to optimize"
            >
              <option value="">Select a page…</option>
              {pagesList.map((p) => (
                <option key={p.id ?? p.url} value={p.id ?? ''}>{p.url}</option>
              ))}
            </select>
            <input
              placeholder="Target keyword (optional)"
              value={targetKwInput}
              onChange={(e) => setTargetKwInput(e.target.value)}
              style={{ minWidth: 180 }}
            />
            <button className="intel-btn" disabled={busy || !selectedPageId} onClick={handleAnalyzeSelectedPage}>
              Analyze Page &amp; Extract Keywords
            </button>
          </div>
          {pageOptResult && (
            <div style={{ marginBottom: 12 }}>
              <div className="intel-note" style={{ marginBottom: 8 }}>
                <strong>Recommendations ({Array.isArray(pageOptResult.recommendations) ? pageOptResult.recommendations.length : 0})</strong> — rule-based checks; original crawled content is never modified.
              </div>
              <ul style={{ margin: '0 0 12px 18px', fontSize: 13 }}>
                {(pageOptResult.recommendations as string[] ?? []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
            </div>
          )}
          {pageKwResult && Array.isArray(pageKwResult.keywords) && (
            <>
              <div className="intel-note" style={{ marginBottom: 8 }}>
                <strong>Detected Language:</strong> {String((pageKwResult.language_analysis as Record<string, unknown>)?.primary ?? 'unknown')}
                {(pageKwResult.language_analysis as Record<string, unknown>)?.is_mixed ? ' (mixed language)' : ''}
                {' '}— Body tokens: {String(pageKwResult.total_body_tokens ?? 0)}
              </div>
              <table className="intel-table">
                <thead><tr><th>Keyword</th><th>Lang</th><th>Freq</th><th>Density %</th><th>Prominence</th><th>Locations</th></tr></thead>
                <tbody>
                  {(pageKwResult.keywords as Array<Record<string, unknown>>).slice(0, 40).map((kw, i) => (
                    <tr key={i}>
                      <td>{String(kw.keyword ?? '')}</td>
                      <td><span className="intel-badge">{String(kw.language ?? '')}</span></td>
                      <td>{String(kw.frequency ?? 0)}</td>
                      <td>{String(kw.density_percent ?? 0)}%</td>
                      <td>{String(kw.prominence_score ?? 0)}</td>
                      <td>{Array.isArray(kw.locations) ? kw.locations.join(', ') : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
    </div>
  )
}
