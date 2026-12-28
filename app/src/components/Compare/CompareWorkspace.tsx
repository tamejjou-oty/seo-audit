import { useEffect, useMemo, useState } from 'react'
import {
  compareAuditRuns,
  exportComparison,
  type AuditRunSummary,
  type ComparisonExportFormat,
  type ComparisonIssueDiff,
  type ComparisonPageDiff,
  type ComparisonResult,
  type ProjectSummary,
} from '../../api/engine.ts'
import './CompareWorkspace.css'

export interface CompareWorkspaceProps {
  auditRuns: AuditRunSummary[]
  projects: ProjectSummary[]
  onOpenExportFile?: (path: string) => void | Promise<void>
}

type IssueFilter =
  | 'all'
  | 'VERIFIED_FIXED'
  | 'POSSIBLY_FIXED'
  | 'NEW'
  | 'POSSIBLY_NEW'
  | 'PERSISTENT'
type PageFilter = 'all' | 'changed' | 'new' | 'removed' | 'unchanged'

function normalizeDomain(rawUrlOrDomain: string): string {
  const trimmed = (rawUrlOrDomain || '').trim().toLowerCase()
  if (!trimmed) return ''
  try {
    const withProto = trimmed.startsWith('http://') || trimmed.startsWith('https://')
      ? trimmed
      : `https://${trimmed}`
    const host = new URL(withProto).hostname.toLowerCase()
    return host.startsWith('www.') ? host.slice(4) : host
  } catch {
    return trimmed.replace(/^www\./, '')
  }
}

function formatRunDate(iso: string | null | undefined): string {
  if (!iso) return 'Unknown date'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 19).replace('T', ' ')
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatScoreDeltaPoints(delta: number | null): string {
  if (delta === null || Number.isNaN(delta)) return 'N/A'
  const sign = delta > 0 ? '+' : ''
  return `${sign}${delta.toFixed(1)} pts`
}

function validateCrawlSelection(
  previousRun: AuditRunSummary | undefined,
  currentRun: AuditRunSummary | undefined
): string | null {
  if (!previousRun || !currentRun) {
    return 'Select both a previous crawl and a current crawl to compare.'
  }
  if (previousRun.id === currentRun.id) {
    return 'Cannot compare a crawl with itself. Select two different audit runs.'
  }
  const prevDomain = normalizeDomain(previousRun.seed_url)
  const currDomain = normalizeDomain(currentRun.seed_url)
  if (prevDomain && currDomain && prevDomain !== currDomain) {
    return `Domain mismatch: "${prevDomain}" vs "${currDomain}". Select two crawls from the same website.`
  }
  return null
}

function formatSignedInt(val: number): string {
  if (val > 0) return `+${val}`
  return String(val)
}

function shortenUrl(fullUrl: string, domain: string): string {
  try {
    const u = new URL(fullUrl)
    const host = u.hostname.replace(/^www\./, '')
    const baseDomain = normalizeDomain(domain)
    if (host === baseDomain || host === domain) {
      return `${u.pathname}${u.search}` || '/'
    }
  } catch {
    // keep raw string
  }
  return fullUrl
}

function fieldChanged(diff: ComparisonPageDiff, fields: string[]): boolean {
  return fields.some((f) => diff.changed_fields.includes(f))
}

export function CompareWorkspace({
  auditRuns,
  projects,
  onOpenExportFile,
}: CompareWorkspaceProps) {
  const completedRuns = useMemo(() => {
    return [...auditRuns]
      .filter((r) => r.status === 'completed' || r.status === 'max_pages_reached')
      .sort((a, b) => (b.started_at || '').localeCompare(a.started_at || ''))
  }, [auditRuns])

  const projectById = useMemo(() => {
    const map = new Map<string, ProjectSummary>()
    for (const p of projects) map.set(p.id, p)
    return map
  }, [projects])

  const [previousRunId, setPreviousRunId] = useState<string>('')
  const [currentRunId, setCurrentRunId] = useState<string>('')
  const [isComparing, setIsComparing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [comparison, setComparison] = useState<ComparisonResult | null>(null)
  const [exportingFormat, setExportingFormat] = useState<ComparisonExportFormat | null>(null)
  const [exportNotice, setExportNotice] = useState<{ path: string; format: string } | null>(null)

  const [issueFilter, setIssueFilter] = useState<IssueFilter>('all')
  const [issueSearch, setIssueSearch] = useState('')
  const [pageFilter, setPageFilter] = useState<PageFilter>('all')
  const [pageSearch, setPageSearch] = useState('')
  const [selectedPageKey, setSelectedPageKey] = useState<string | null>(null)

  // Pre-select the two most recent runs from the same domain once available
  useEffect(() => {
    if (previousRunId || currentRunId || completedRuns.length < 2) return
    for (let i = 0; i < completedRuns.length; i++) {
      const curr = completedRuns[i]
      const dom = normalizeDomain(curr.seed_url)
      const prev = completedRuns.find(
        (r, idx) => idx > i && normalizeDomain(r.seed_url) === dom
      )
      if (prev) {
        const timer = window.setTimeout(() => {
          setCurrentRunId(curr.id)
          setPreviousRunId(prev.id)
        }, 0)
        return () => window.clearTimeout(timer)
      }
    }
  }, [completedRuns, previousRunId, currentRunId])

  const previousRun = useMemo(
    () => completedRuns.find((r) => r.id === previousRunId),
    [completedRuns, previousRunId]
  )
  const currentRun = useMemo(
    () => completedRuns.find((r) => r.id === currentRunId),
    [completedRuns, currentRunId]
  )

  const selectionError = useMemo(() => {
    if (!previousRunId && !currentRunId) return null
    return validateCrawlSelection(previousRun, currentRun)
  }, [previousRun, currentRun, previousRunId, currentRunId])

  async function handleCompare() {
    setError(null)
    setExportNotice(null)
    const validationErr = validateCrawlSelection(previousRun, currentRun)
    if (validationErr) {
      setError(validationErr)
      return
    }
    setIsComparing(true)
    try {
      const ack = await compareAuditRuns(previousRunId, currentRunId)
      setComparison(ack.data)
      setSelectedPageKey(
        ack.data.pages.find((p) => p.change_type === 'changed')?.normalized_url ??
          ack.data.pages[0]?.normalized_url ??
          null
      )
      setIssueFilter('all')
      setPageFilter('all')
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setError(msg)
      setComparison(null)
    } finally {
      setIsComparing(false)
    }
  }

  async function handleExport(format: ComparisonExportFormat) {
    if (!comparison) return
    setExportingFormat(format)
    setError(null)
    setExportNotice(null)
    try {
      const ack = await exportComparison(
        comparison.previous_run.id,
        comparison.current_run.id,
        format
      )
      setExportNotice({
        path: ack.data.output_path,
        format: ack.data.format.toUpperCase(),
      })
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setError(`Export failed (${format.toUpperCase()}): ${msg}`)
    } finally {
      setExportingFormat(null)
    }
  }

  const filteredIssues = useMemo(() => {
    if (!comparison) return []
    const q = issueSearch.trim().toLowerCase()
    return comparison.issues.filter((iss: ComparisonIssueDiff) => {
      if (issueFilter !== 'all' && iss.classification !== issueFilter) return false
      if (!q) return true
      return (
        iss.code.toLowerCase().includes(q) ||
        iss.name.toLowerCase().includes(q) ||
        iss.url.toLowerCase().includes(q) ||
        iss.category.toLowerCase().includes(q) ||
        iss.certainty_reason.toLowerCase().includes(q)
      )
    })
  }, [comparison, issueFilter, issueSearch])

  const filteredPages = useMemo(() => {
    if (!comparison) return []
    const q = pageSearch.trim().toLowerCase()
    return comparison.pages.filter((p: ComparisonPageDiff) => {
      if (pageFilter !== 'all' && p.change_type !== pageFilter) return false
      if (!q) return true
      return (
        p.url.toLowerCase().includes(q) ||
        (p.current?.title || '').toLowerCase().includes(q) ||
        (p.previous?.title || '').toLowerCase().includes(q)
      )
    })
  }, [comparison, pageFilter, pageSearch])

  const selectedPage = useMemo(() => {
    if (!comparison || !selectedPageKey) return null
    return comparison.pages.find((p) => p.normalized_url === selectedPageKey) ?? null
  }, [comparison, selectedPageKey])

  const totalIssueBars = comparison
    ? Math.max(
        1,
        comparison.summary.fixed_issues +
          comparison.summary.new_issues +
          comparison.summary.persistent_issues
      )
    : 1

  const statusText = isComparing
    ? 'Comparing'
    : error
    ? 'Error'
    : comparison
    ? 'Ready'
    : 'Select Crawls'

  const statusClass = isComparing
    ? 'loading'
    : error
    ? 'error'
    : comparison
    ? 'ready'
    : ''

  function renderRunOptionLabel(run: AuditRunSummary): string {
    const dom = normalizeDomain(run.seed_url) || projectById.get(run.project_id)?.domain || 'site'
    const dateStr = formatRunDate(run.started_at)
    return `${dom} — ${dateStr} (${run.pages_crawled} pages, #${run.id.slice(0, 8)})`
  }

  return (
    <div className="cmp-root">
      {/* 1. HEADER */}
      <header className="cmp-header">
        <div className="cmp-header-left">
          <div className="cmp-title-row">
            <h2>Crawl Comparison</h2>
            <span className={`cmp-status-pill ${statusClass}`}>{statusText}</span>
          </div>
          <p className="cmp-subtitle">
            Compare two completed audits from the same domain to track fixed issues, regressions, and page-level SEO changes.
          </p>
        </div>

        <div className="cmp-export-actions">
          <button
            type="button"
            className="cmp-export-btn"
            disabled={!comparison || exportingFormat !== null}
            onClick={() => handleExport('json')}
          >
            {exportingFormat === 'json' ? 'Exporting…' : 'Export JSON'}
          </button>
          <button
            type="button"
            className="cmp-export-btn"
            disabled={!comparison || exportingFormat !== null}
            onClick={() => handleExport('csv')}
          >
            {exportingFormat === 'csv' ? 'Exporting…' : 'Export CSV'}
          </button>
          <button
            type="button"
            className="cmp-export-btn primary"
            disabled={!comparison || exportingFormat !== null}
            onClick={() => handleExport('pdf')}
          >
            {exportingFormat === 'pdf' ? 'Exporting…' : 'Export PDF'}
          </button>
        </div>
      </header>

      {/* 2. CRAWL SELECTION */}
      <section className="cmp-panel" aria-label="Crawl selection">
        <div className="cmp-panel-header">
          <h3 className="cmp-panel-title">Select Two Crawls</h3>
          <span className="cmp-panel-meta">
            {completedRuns.length} completed crawl{completedRuns.length === 1 ? '' : 's'} available
          </span>
        </div>

        <div className="cmp-selectors-grid">
          <div className="cmp-field">
            <label className="cmp-label" htmlFor="cmp-prev-select">
              Previous Crawl (Baseline)
            </label>
            <select
              id="cmp-prev-select"
              className="cmp-select"
              value={previousRunId}
              onChange={(e) => {
                setPreviousRunId(e.target.value)
                setError(null)
              }}
            >
              <option value="">Select baseline crawl…</option>
              {completedRuns.map((run) => (
                <option key={run.id} value={run.id}>
                  {renderRunOptionLabel(run)}
                </option>
              ))}
            </select>
          </div>

          <div className="cmp-field">
            <label className="cmp-label" htmlFor="cmp-curr-select">
              Current Crawl (Latest)
            </label>
            <select
              id="cmp-curr-select"
              className="cmp-select"
              value={currentRunId}
              onChange={(e) => {
                setCurrentRunId(e.target.value)
                setError(null)
              }}
            >
              <option value="">Select current crawl…</option>
              {completedRuns.map((run) => (
                <option key={run.id} value={run.id}>
                  {renderRunOptionLabel(run)}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className="cmp-compare-btn"
            disabled={isComparing || Boolean(selectionError) || !previousRunId || !currentRunId}
            onClick={handleCompare}
          >
            {isComparing ? 'Comparing…' : 'Compare'}
          </button>
        </div>

        {(previousRun || currentRun) && (
          <div className="cmp-run-cards">
            <div className="cmp-run-card">
              <span className="cmp-run-card-label">Previous Crawl</span>
              <span className="cmp-run-card-date">
                {previousRun ? formatRunDate(previousRun.started_at) : 'Not selected'}
              </span>
              <span className="cmp-run-card-meta">
                {previousRun
                  ? `${normalizeDomain(previousRun.seed_url)} · ${previousRun.pages_crawled} pages · #${previousRun.id.slice(0, 8)}${
                      comparison?.previous_run.id === previousRun.id
                        ? ` · ${comparison.previous_run.crawl_mode}`
                        : ''
                    }`
                  : 'Choose a baseline run'}
              </span>
            </div>
            <div className="cmp-run-card">
              <span className="cmp-run-card-label">Current Crawl</span>
              <span className="cmp-run-card-date">
                {currentRun ? formatRunDate(currentRun.started_at) : 'Not selected'}
              </span>
              <span className="cmp-run-card-meta">
                {currentRun
                  ? `${normalizeDomain(currentRun.seed_url)} · ${currentRun.pages_crawled} pages · #${currentRun.id.slice(0, 8)}${
                      comparison?.current_run.id === currentRun.id
                        ? ` · ${comparison.current_run.crawl_mode}`
                        : ''
                    }`
                  : 'Choose a run to compare'}
              </span>
            </div>
          </div>
        )}

        {(selectionError || error) && (
          <div className="cmp-alert error" role="alert">
            <span>{error || selectionError}</span>
          </div>
        )}

        {exportNotice && (
          <div className="cmp-alert success" role="status">
            <span>
              {exportNotice.format} exported to <code>{exportNotice.path}</code>
            </span>
            {onOpenExportFile && (
              <button
                type="button"
                className="cmp-export-btn"
                onClick={() => onOpenExportFile(exportNotice.path)}
              >
                Open File
              </button>
            )}
          </div>
        )}
      </section>

      {/* 9. EMPTY STATE */}
      {!comparison && !isComparing && (
        <section className="cmp-empty">
          <div className="cmp-empty-icon">⇄</div>
          <h3>No comparison generated yet</h3>
          <p>
            Select two different completed crawls from the same website above and click{' '}
            <strong>Compare</strong> to inspect Health Score changes (in percentage points),
            fixed/new/persistent issues, and page-level before/after diffs.
          </p>
        </section>
      )}

      {comparison && (
        <>
          {/* COMPARABILITY WARNING BANNER */}
          {!comparison.comparability.is_fully_comparable && (
            <div className="cmp-alert warning" role="alert">
              <strong>
                Comparability Warning —{' '}
                {comparison.comparability.status === 'cross_mode'
                  ? 'Cross-Mode Comparison (JS vs Static HTTP)'
                  : comparison.comparability.status === 'partial_rendering'
                  ? 'Partial JavaScript Rendering Coverage'
                  : comparison.comparability.status === 'mixed_ruleset'
                  ? 'Analyzer / Ruleset Difference Detected'
                  : 'Unverified Historical Ruleset Version'}
              </strong>
              <ul>
                {comparison.comparability.reasons.map((reason, idx) => (
                  <li key={idx}>{reason}</li>
                ))}
              </ul>
              <span>
                Uncertain issue changes are labeled <strong>POSSIBLY_FIXED</strong> or{' '}
                <strong>POSSIBLY_NEW</strong> instead of confirmed fixes or regressions.
              </span>
            </div>
          )}

          {/* 3. SEO HEALTH OVERVIEW */}
          <section className="cmp-health-card" aria-label="SEO Health Score comparison">
            <div className="cmp-health-top">
              <div className="cmp-health-left">
                <span className="cmp-health-title">SEO Health Score</span>
                <div className="cmp-health-scores">
                  <span className="cmp-health-current">
                    {comparison.health_score.current !== null
                      ? `${comparison.health_score.current.toFixed(1)}%`
                      : 'N/A'}
                  </span>
                  <span className="cmp-health-prev">
                    Previous:{' '}
                    {comparison.health_score.previous !== null
                      ? `${comparison.health_score.previous.toFixed(1)}%`
                      : 'N/A'}
                  </span>
                </div>
              </div>

              <span
                className={`cmp-delta-badge ${
                  comparison.health_score.is_comparable
                    ? comparison.health_score.direction
                    : 'unchanged'
                }`}
              >
                {formatScoreDeltaPoints(comparison.health_score.delta_points)}
                {' · '}
                {!comparison.health_score.is_comparable
                  ? 'Not directly comparable'
                  : comparison.health_score.direction === 'improved'
                  ? 'Improved'
                  : comparison.health_score.direction === 'regressed'
                  ? 'Regressed'
                  : comparison.health_score.direction === 'unchanged'
                  ? 'Unchanged'
                  : 'Unavailable'}
              </span>
            </div>

            <div className="cmp-health-bar-track">
              {comparison.health_score.previous !== null && (
                <div
                  className="cmp-health-bar-prev"
                  style={{ width: `${Math.max(0, Math.min(100, comparison.health_score.previous))}%` }}
                />
              )}
              {comparison.health_score.current !== null && (
                <div
                  className={`cmp-health-bar-curr ${
                    comparison.health_score.is_comparable
                      ? comparison.health_score.direction
                      : 'unchanged'
                  }`}
                  style={{ width: `${Math.max(0, Math.min(100, comparison.health_score.current))}%` }}
                />
              )}
            </div>

            <div className="cmp-health-legend">
              <span>0%</span>
              <span>
                {comparison.health_score.warning ||
                  'Score difference is measured in absolute percentage points (pts), not relative % change.'}
              </span>
              <span>100%</span>
            </div>
          </section>

          {/* 4. COMPARISON METRICS */}
          <section className="cmp-metrics-grid" aria-label="Comparison summary metrics">
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">New Pages</span>
              <span className="cmp-metric-value blue">{comparison.summary.new_pages}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Removed Pages</span>
              <span className="cmp-metric-value amber">{comparison.summary.removed_pages}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Changed Pages</span>
              <span className="cmp-metric-value blue">{comparison.summary.changed_pages}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Unchanged Pages</span>
              <span className="cmp-metric-value">{comparison.summary.unchanged_pages}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Verified Fixed</span>
              <span className="cmp-metric-value green">
                {comparison.summary.verified_fixed_issues ?? comparison.summary.confirmed_fixed_issues}
              </span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Possibly Fixed</span>
              <span className="cmp-metric-value amber">{comparison.summary.possibly_fixed_issues}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Confirmed New</span>
              <span className="cmp-metric-value red">{comparison.summary.confirmed_new_issues}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Possibly New</span>
              <span className="cmp-metric-value amber">{comparison.summary.possibly_new_issues}</span>
            </div>
            <div className="cmp-metric-card">
              <span className="cmp-metric-label">Persistent Issues</span>
              <span className="cmp-metric-value">{comparison.summary.persistent_issues}</span>
            </div>
          </section>

          {/* 5. ISSUE COMPARISON */}
          <section className="cmp-panel" aria-label="Issue comparison">
            <div className="cmp-panel-header">
              <h3 className="cmp-panel-title">Issue Changes</h3>
              <span className="cmp-panel-meta">
                {comparison.summary.total_compared_issues} compared issue record
                {comparison.summary.total_compared_issues === 1 ? '' : 's'}
              </span>
            </div>

            <div className="cmp-bars-list">
              <div className="cmp-bar-row">
                <span className="cmp-bar-label">Fixed</span>
                <div className="cmp-bar-track">
                  <div
                    className="cmp-bar-fill fixed"
                    style={{ width: `${(comparison.summary.fixed_issues / totalIssueBars) * 100}%` }}
                  />
                </div>
                <span className="cmp-bar-count">{comparison.summary.fixed_issues}</span>
              </div>
              <div className="cmp-bar-row">
                <span className="cmp-bar-label">New</span>
                <div className="cmp-bar-track">
                  <div
                    className="cmp-bar-fill new"
                    style={{ width: `${(comparison.summary.new_issues / totalIssueBars) * 100}%` }}
                  />
                </div>
                <span className="cmp-bar-count">{comparison.summary.new_issues}</span>
              </div>
              <div className="cmp-bar-row">
                <span className="cmp-bar-label">Persistent</span>
                <div className="cmp-bar-track">
                  <div
                    className="cmp-bar-fill persistent"
                    style={{ width: `${(comparison.summary.persistent_issues / totalIssueBars) * 100}%` }}
                  />
                </div>
                <span className="cmp-bar-count">{comparison.summary.persistent_issues}</span>
              </div>
            </div>

            <div className="cmp-toolbar">
              <div className="cmp-tabs" role="tablist" aria-label="Issue filter tabs">
                {(
                  [
                    ['all', 'All changes', comparison.summary.total_compared_issues],
                    ['VERIFIED_FIXED', 'Verified Fixed', comparison.summary.verified_fixed_issues ?? comparison.summary.confirmed_fixed_issues],
                    ['POSSIBLY_FIXED', 'Possibly Fixed', comparison.summary.possibly_fixed_issues],
                    ['NEW', 'Confirmed New', comparison.summary.confirmed_new_issues],
                    ['POSSIBLY_NEW', 'Possibly New', comparison.summary.possibly_new_issues],
                    ['PERSISTENT', 'Persistent', comparison.summary.persistent_issues],
                  ] as Array<[IssueFilter, string, number]>
                ).map(([tab, label, count]) => (
                  <button
                    key={tab}
                    type="button"
                    role="tab"
                    aria-selected={issueFilter === tab}
                    className={`cmp-tab ${issueFilter === tab ? 'active' : ''}`}
                    onClick={() => setIssueFilter(tab)}
                  >
                    {label} ({count})
                  </button>
                ))}
              </div>
              <div className="cmp-search-wrap">
                <input
                  type="search"
                  className="cmp-search"
                  placeholder="Filter by rule, URL, or reason…"
                  value={issueSearch}
                  onChange={(e) => setIssueSearch(e.target.value)}
                />
              </div>
            </div>

            <div className="cmp-table-wrap">
              <table className="cmp-table">
                <thead>
                  <tr>
                    <th>Classification</th>
                    <th>Severity</th>
                    <th>Rule</th>
                    <th>URL</th>
                    <th>Previous Evidence</th>
                    <th>Current Evidence</th>
                    <th>Certainty / Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredIssues.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No issues match the current filter.</td>
                    </tr>
                  ) : (
                    filteredIssues.slice(0, 150).map((iss, idx) => (
                      <tr key={`${iss.code}-${iss.url}-${idx}`}>
                        <td>
                          <span
                            className={`cmp-badge ${iss.classification.toLowerCase()}`}
                          >
                            {iss.classification}
                          </span>
                        </td>
                        <td>
                          <span className={`cmp-badge ${iss.severity.toLowerCase()}`}>
                            {iss.severity}
                          </span>
                        </td>
                        <td>
                          <strong>{iss.code}</strong>
                          <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>{iss.name}</div>
                          {iss.rule_threshold && (
                            <div style={{ fontSize: 10.5, color: 'var(--blue-400)', marginTop: 2 }}>
                              Rule: {iss.rule_threshold}
                            </div>
                          )}
                        </td>
                        <td className="cmp-url-cell">{shortenUrl(iss.url, comparison.domain)}</td>
                        <td>{iss.previous_value || iss.previous_evidence || '—'}</td>
                        <td>{iss.current_value || iss.current_evidence || '—'}</td>
                        <td>
                          <div>{iss.explanation}</div>
                          {iss.certainty_reason && (
                            <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 3 }}>
                              {iss.certainty_reason}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            {filteredIssues.length > 150 && (
              <div className="cmp-note">
                Showing first 150 of {filteredIssues.length} matching issue records. Use Export CSV or JSON for the full dataset.
              </div>
            )}
          </section>

          {/* 6. PAGE-LEVEL COMPARISON */}
          <section className="cmp-panel" aria-label="Page-level comparison">
            <div className="cmp-panel-header">
              <h3 className="cmp-panel-title">Page-Level Changes</h3>
              <span className="cmp-panel-meta">
                CHANGED reflects any extracted field difference (e.g., cookie banner text or JS-injected schema) and does not automatically mean an SEO issue was FIXED. Click any row for before/after details.
              </span>
            </div>

            <div className="cmp-toolbar">
              <div className="cmp-tabs" role="tablist" aria-label="Page filter tabs">
                {(['all', 'changed', 'new', 'removed', 'unchanged'] as PageFilter[]).map((tab) => {
                  const count =
                    tab === 'all'
                      ? comparison.summary.total_compared_pages
                      : tab === 'changed'
                      ? comparison.summary.changed_pages
                      : tab === 'new'
                      ? comparison.summary.new_pages
                      : tab === 'removed'
                      ? comparison.summary.removed_pages
                      : comparison.summary.unchanged_pages
                  const label = tab[0].toUpperCase() + tab.slice(1)
                  return (
                    <button
                      key={tab}
                      type="button"
                      role="tab"
                      aria-selected={pageFilter === tab}
                      className={`cmp-tab ${pageFilter === tab ? 'active' : ''}`}
                      onClick={() => setPageFilter(tab)}
                    >
                      {label} ({count})
                    </button>
                  )
                })}
              </div>
              <div className="cmp-search-wrap">
                <input
                  type="search"
                  className="cmp-search"
                  placeholder="Filter by URL or title…"
                  value={pageSearch}
                  onChange={(e) => setPageSearch(e.target.value)}
                />
              </div>
            </div>

            <div className="cmp-table-wrap">
              <table className="cmp-table">
                <thead>
                  <tr>
                    <th>Change</th>
                    <th>URL</th>
                    <th>Status</th>
                    <th>Title</th>
                    <th>Meta</th>
                    <th>H1</th>
                    <th>Canonical</th>
                    <th>Indexability</th>
                    <th>Words Δ</th>
                    <th>Inlinks Δ</th>
                    <th>Schema</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredPages.length === 0 ? (
                    <tr>
                      <td colSpan={11}>No pages match the current filter.</td>
                    </tr>
                  ) : (
                    filteredPages.slice(0, 200).map((p) => {
                      const isSelected = p.normalized_url === selectedPageKey
                      const prevStatus = p.previous?.status_code ?? '—'
                      const currStatus = p.current?.status_code ?? '—'
                      return (
                        <tr
                          key={p.normalized_url}
                          className={`cmp-clickable-row ${isSelected ? 'cmp-selected-row' : ''}`}
                          onClick={() => setSelectedPageKey(p.normalized_url)}
                        >
                          <td>
                            <span
                              className={`cmp-badge ${
                                p.change_type === 'new' ? 'new-page' : p.change_type
                              }`}
                            >
                              {p.change_type}
                            </span>
                          </td>
                          <td className="cmp-url-cell">{shortenUrl(p.url, comparison.domain)}</td>
                          <td>
                            {prevStatus} → {currStatus}
                          </td>
                          <td>{fieldChanged(p, ['title']) ? <span className="cmp-badge changed">Changed</span> : '—'}</td>
                          <td>{fieldChanged(p, ['meta_description']) ? <span className="cmp-badge changed">Changed</span> : '—'}</td>
                          <td>{fieldChanged(p, ['h1']) ? <span className="cmp-badge changed">Changed</span> : '—'}</td>
                          <td>{fieldChanged(p, ['canonical_url']) ? <span className="cmp-badge changed">Changed</span> : '—'}</td>
                          <td>
                            {fieldChanged(p, ['indexability', 'indexability_status']) ? (
                              <span className="cmp-badge changed">Changed</span>
                            ) : (
                              '—'
                            )}
                          </td>
                          <td>
                            <span
                              className={`cmp-delta-num ${
                                p.word_count_delta > 0
                                  ? 'pos'
                                  : p.word_count_delta < 0
                                  ? 'neg'
                                  : 'zero'
                              }`}
                            >
                              {formatSignedInt(p.word_count_delta)}
                            </span>
                          </td>
                          <td>
                            <span
                              className={`cmp-delta-num ${
                                p.internal_inlinks_delta > 0
                                  ? 'pos'
                                  : p.internal_inlinks_delta < 0
                                  ? 'neg'
                                  : 'zero'
                              }`}
                            >
                              {formatSignedInt(p.internal_inlinks_delta)}
                            </span>
                          </td>
                          <td>
                            {fieldChanged(p, ['structured_data_count']) ? (
                              <span className="cmp-badge changed">
                                {p.previous?.structured_data_count ?? 0} →{' '}
                                {p.current?.structured_data_count ?? 0}
                              </span>
                            ) : (
                              '—'
                            )}
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>

            {/* 7. VISUAL CHANGE DETAILS */}
            {selectedPage && (
              <div className="cmp-diff-panel" aria-label="Visual change details">
                <div className="cmp-diff-header">
                  <div>
                    <h4 style={{ margin: 0, fontSize: 14 }}>Before / After Page Details</h4>
                    <div className="cmp-diff-url">{selectedPage.url}</div>
                  </div>
                  <span
                    className={`cmp-badge ${
                      selectedPage.change_type === 'new' ? 'new-page' : selectedPage.change_type
                    }`}
                  >
                    {selectedPage.change_type}
                  </span>
                </div>

                <div className="cmp-diff-grid">
                  {[
                    {
                      label: 'Title',
                      keys: ['title'],
                      prev: selectedPage.previous?.title || '(empty)',
                      curr: selectedPage.current?.title || '(empty)',
                    },
                    {
                      label: 'Meta Description',
                      keys: ['meta_description'],
                      prev: selectedPage.previous?.meta_description || '(empty)',
                      curr: selectedPage.current?.meta_description || '(empty)',
                    },
                    {
                      label: 'H1',
                      keys: ['h1'],
                      prev: selectedPage.previous?.h1 || '(empty)',
                      curr: selectedPage.current?.h1 || '(empty)',
                    },
                    {
                      label: 'Canonical',
                      keys: ['canonical_url'],
                      prev: selectedPage.previous?.canonical_url || '(none)',
                      curr: selectedPage.current?.canonical_url || '(none)',
                    },
                    {
                      label: 'Robots Directives',
                      keys: ['robots_directives'],
                      prev: selectedPage.previous?.robots_directives || '(none)',
                      curr: selectedPage.current?.robots_directives || '(none)',
                    },
                    {
                      label: 'Indexability',
                      keys: ['indexability', 'indexability_status'],
                      prev: selectedPage.previous?.indexability || '—',
                      curr: selectedPage.current?.indexability || '—',
                    },
                    {
                      label: 'Word Count',
                      keys: ['word_count'],
                      prev: selectedPage.previous ? String(selectedPage.previous.word_count) : '—',
                      curr: selectedPage.current
                        ? `${selectedPage.current.word_count} (${formatSignedInt(selectedPage.word_count_delta)})`
                        : '—',
                    },
                    {
                      label: 'Internal Links',
                      keys: ['internal_inlinks', 'internal_outlinks'],
                      prev: selectedPage.previous
                        ? `${selectedPage.previous.internal_inlinks} in / ${selectedPage.previous.internal_outlinks} out`
                        : '—',
                      curr: selectedPage.current
                        ? `${selectedPage.current.internal_inlinks} in / ${selectedPage.current.internal_outlinks} out`
                        : '—',
                    },
                    {
                      label: 'Structured Data',
                      keys: ['structured_data_count'],
                      prev: selectedPage.previous
                        ? `${selectedPage.previous.structured_data_count} block(s)${
                            selectedPage.previous.structured_data_types.length
                              ? ` (${selectedPage.previous.structured_data_types.join(', ')})`
                              : ''
                          }`
                        : '—',
                      curr: selectedPage.current
                        ? `${selectedPage.current.structured_data_count} block(s)${
                            selectedPage.current.structured_data_types.length
                              ? ` (${selectedPage.current.structured_data_types.join(', ')})`
                              : ''
                          }`
                        : '—',
                    },
                  ].map((row) => {
                    const isChanged =
                      selectedPage.change_type === 'new' ||
                      selectedPage.change_type === 'removed' ||
                      fieldChanged(selectedPage, row.keys)
                    return (
                      <div
                        key={row.label}
                        className={`cmp-diff-row ${isChanged ? 'is-changed' : ''}`}
                      >
                        <div className="cmp-diff-field">
                          {row.label}
                          {isChanged && <span className="cmp-badge changed">Δ</span>}
                        </div>
                        <div className="cmp-diff-val">
                          <small>Previous</small>
                          <span>{row.prev}</span>
                        </div>
                        <div className="cmp-diff-val">
                          <small>Current</small>
                          <span>{row.curr}</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
