import { useEffect, useState } from 'react'
import { useEngine } from './hooks/useEngine.ts'
import type { ReportType } from './api/engine.ts'
import { SiteAuditWorkspace } from './components/SiteAudit/SiteAuditWorkspace.tsx'
import './App.css'

function App() {
  const [activePage, setActivePage] = useState('Overview')
  const [website, setWebsite] = useState('')
  const [urlError, setUrlError] = useState<string | null>(null)
  const [isStarting, setIsStarting] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [cancelError, setCancelError] = useState<string | null>(null)
  const [selectedProjectId, setSelectedProjectId] = useState<string>('')
  const [detailsAuditRunId, setDetailsAuditRunId] = useState<string | null>(null)
  const [selectedReportAuditId, setSelectedReportAuditId] = useState<string | null>(null)
  const [reportTypeChoice, setReportTypeChoice] = useState<ReportType>('client')
  const [openReportError, setOpenReportError] = useState<string | null>(null)
  const [reportsFilterStatus, setReportsFilterStatus] = useState<'all' | 'eligible'>('all')

  // Audit History Pagination State
  const [auditHistoryPage, setAuditHistoryPage] = useState<number>(1)
  const [auditHistoryPageSize, setAuditHistoryPageSize] = useState<number>(10)
  const [reportsPage, setReportsPage] = useState<number>(1)
  const [reportsPageSize, setReportsPageSize] = useState<number>(25)

  // Cross-view Site Audit Inspection State
  const [workspaceInitialAuditRunId, setWorkspaceInitialAuditRunId] = useState<string | null>(null)
  const [workspaceInitialProjectId, setWorkspaceInitialProjectId] = useState<string | null>(null)

  const {
    initStatus,
    initError,
    dbPath,
    systemStatus,
    isAuditRunning,
    activeAuditId,
    crawlProgress,
    latestFinishedAudit,
    latestError,
    projects,
    projectsCount,
    isLoadingProjects,
    projectsError,
    auditRuns,
    totalAuditRuns,
    isLoadingAuditRuns,
    auditRunsError,
    selectedAuditDetails,
    isLoadingAuditDetails,
    auditDetailsError,
    isGeneratingReport,
    generatingAuditId,
    latestGeneratedReport,
    reportError,
    startAudit: engineStartAudit,
    cancelAudit: engineCancelAudit,
    loadProjects,
    loadAuditRuns,
    loadAuditDetails,
    clearAuditDetails,
    pagesData,
    isLoadingPages,
    pagesError,
    loadPages,
    clearPages,
    issuesData,
    isLoadingIssues,
    issuesError,
    loadIssues,
    clearIssues,
    linksData,
    isLoadingLinks,
    linksError,
    loadLinks,
    clearLinks,
    selectedPageDetails,
    isLoadingPageDetails,
    pageDetailsError,
    loadPageDetails,
    clearPageDetails,
    clearSiteAuditData,
    generateReport,
    openReport,
    clearReportState,
  } = useEngine()

  const totalAuditHistoryPages = Math.max(1, Math.ceil(totalAuditRuns / auditHistoryPageSize))
  const totalReportsPages = Math.max(1, Math.ceil(totalAuditRuns / reportsPageSize))

  const safeAuditHistoryPage = Math.min(Math.max(1, auditHistoryPage), totalAuditHistoryPages)
  const safeReportsPage = Math.min(Math.max(1, reportsPage), totalReportsPages)

  // Load projects and recent audit runs once engine is ready, when switching views, changing page/size, or when a new audit finishes
  useEffect(() => {
    if (initStatus === 'ready') {
      void loadProjects()
      const limit =
        activePage === 'Reports'
          ? reportsPageSize
          : activePage === 'Site Audit'
          ? 0
          : auditHistoryPageSize
      const offset =
        activePage === 'Reports'
          ? (safeReportsPage - 1) * reportsPageSize
          : activePage === 'Overview'
          ? (safeAuditHistoryPage - 1) * auditHistoryPageSize
          : 0
      void loadAuditRuns(selectedProjectId || undefined, limit, offset)
    }
  }, [
    initStatus,
    selectedProjectId,
    activePage,
    safeAuditHistoryPage,
    auditHistoryPageSize,
    safeReportsPage,
    reportsPageSize,
    latestFinishedAudit,
    loadProjects,
    loadAuditRuns,
  ])

  function formatDate(isoString: string | null | undefined): string {
    if (!isoString) return '—'
    try {
      const d = new Date(isoString)
      if (isNaN(d.getTime())) return isoString
      return d.toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    } catch {
      return isoString
    }
  }

  function getStatusBadgeClass(status: string): string {
    switch (status.toLowerCase()) {
      case 'completed':
        return 'status-badge-success'
      case 'max_pages_reached':
        return 'status-badge-info'
      case 'failed':
        return 'status-badge-danger'
      case 'cancelled':
      case 'interrupted':
        return 'status-badge-warning'
      case 'running':
        return 'status-badge-running'
      default:
        return 'pending'
    }
  }

  function getStatusLabel(status: string): string {
    switch (status.toLowerCase()) {
      case 'max_pages_reached':
        return 'Max Pages'
      default:
        return status.charAt(0).toUpperCase() + status.slice(1)
    }
  }

  async function handleOpenAuditDetails(auditRunId: string) {
    setDetailsAuditRunId(auditRunId)
    try {
      await loadAuditDetails(auditRunId)
    } catch (err: unknown) {
      console.warn('Failed to load audit details:', err)
    }
  }

  function handleCloseAuditDetails() {
    clearAuditDetails()
    setDetailsAuditRunId(null)
  }

  function handleInspectInSiteAudit(auditRunId: string, projectId?: string | null) {
    setWorkspaceInitialAuditRunId(auditRunId)
    setWorkspaceInitialProjectId(projectId ?? null)
    setDetailsAuditRunId(null)
    clearAuditDetails()
    setActivePage('Site Audit')
  }

  function isAuditEligibleForReport(status: string): boolean {
    const s = status.toLowerCase()
    return s === 'completed' || s === 'max_pages_reached'
  }

  function extractDomain(seedUrl: string): string {
    try {
      const parsed = new URL(seedUrl.startsWith('http') ? seedUrl : `https://${seedUrl}`)
      return parsed.hostname || seedUrl
    } catch {
      return seedUrl
    }
  }

  async function handleGenerateReport(auditRunId: string, type: ReportType) {
    setOpenReportError(null)
    setSelectedReportAuditId(auditRunId)
    setReportTypeChoice(type)
    try {
      await generateReport(auditRunId, type)
    } catch (err: unknown) {
      console.warn('Report generation failed:', err)
    }
  }

  async function handleOpenReport(path?: string) {
    setOpenReportError(null)
    try {
      await openReport(path)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setOpenReportError(`Failed to open report file: ${msg}`)
    }
  }

  const eligibleAudits = auditRuns.filter((r) => isAuditEligibleForReport(r.status))
  const displayedReportAudits = reportsFilterStatus === 'eligible' ? eligibleAudits : auditRuns
  const activeReportAudit =
    auditRuns.find((r) => r.id === selectedReportAuditId) ??
    eligibleAudits[0] ??
    null

  const hasCompletedAudit =
    latestFinishedAudit?.status === 'completed' ||
    latestFinishedAudit?.status === 'max_pages_reached'

  const navigation = [
    { name: 'Overview', icon: '◫' },
    { name: 'Site Audit', icon: '⌕' },
    { name: 'Projects', icon: '▤' },
    { name: 'Reports', icon: '▧' },
  ]

  async function handleStartAudit() {
    setUrlError(null)
    setCancelError(null)

    if (initStatus !== 'ready') {
      setUrlError(
        initStatus === 'initializing'
          ? 'Engine is initializing. Please wait a moment before starting an audit.'
          : `Engine error: ${initError ?? 'Unavailable'}. Please restart the application.`
      )
      return
    }

    if (isAuditRunning || isStarting) {
      return
    }

    const trimmed = website.trim()
    if (!trimmed) {
      setUrlError('Please enter a website URL first.')
      return
    }

    let url = trimmed
    if (!/^https?:\/\//i.test(url)) {
      url = `https://${url}`
    }

    try {
      const parsed = new URL(url)
      if (!parsed.hostname || !parsed.hostname.includes('.')) {
        setUrlError('Please enter a valid website domain (e.g. example.com).')
        return
      }
      setWebsite(url)
    } catch {
      setUrlError('Please enter a valid website URL.')
      return
    }

    try {
      setIsStarting(true)
      await engineStartAudit(url)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setUrlError(`Failed to start audit: ${msg}`)
    } finally {
      setIsStarting(false)
    }
  }

  async function handleCancelAudit() {
    if (isCancelling || !isAuditRunning) {
      return
    }

    try {
      setIsCancelling(true)
      setCancelError(null)
      await engineCancelAudit(activeAuditId ?? undefined)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setCancelError(`Cancellation failed: ${msg}`)
    } finally {
      setIsCancelling(false)
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">S</div>
          <div>
            <h2>SEO Audit</h2>
            <span>DESKTOP PLATFORM</span>
          </div>
        </div>

        <div className="workspace-label">WORKSPACE</div>

        <nav className="navigation">
          {navigation.map((item) => (
            <button
              key={item.name}
              className={`nav-item ${activePage === item.name ? 'active' : ''}`}
              onClick={() => {
                setActivePage(item.name)
                setUrlError(null)
              }}
            >
              <span className="nav-icon">{item.icon}</span>
              {item.name}
              {item.name === 'Site Audit' && (
                <span className="nav-arrow">›</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="system-status">
            <span
              className={`status-dot ${
                initStatus === 'ready'
                  ? isAuditRunning
                    ? 'active-pulse'
                    : ''
                  : initStatus === 'error'
                  ? 'error'
                  : 'warning'
              }`}
            ></span>
            Local engine
            <span
              className={
                initStatus === 'ready'
                  ? 'status-online'
                  : initStatus === 'error'
                  ? 'status-badge-danger'
                  : 'pending'
              }
            >
              {initStatus === 'ready'
                ? isAuditRunning
                  ? 'Auditing'
                  : 'Ready'
                : initStatus === 'initializing'
                ? 'Starting'
                : initStatus === 'error'
                ? 'Error'
                : 'Offline'}
            </span>
          </div>
          <div className="user-profile">
            <div className="avatar">A</div>
            <div>
              <strong>Administrator</strong>
              <span>Local workspace</span>
            </div>
            <span className="profile-menu">•••</span>
          </div>
          <div className="version">SEO Audit v0.1.0</div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{activePage}</strong>
          </div>
          <div className="topbar-right">
            <span className="local-badge">
              <span
                className={`status-dot ${
                  initStatus === 'ready'
                    ? isAuditRunning
                      ? 'active-pulse'
                      : ''
                    : initStatus === 'error'
                    ? 'error'
                    : 'warning'
                }`}
              ></span>
              LOCAL MODE
            </span>
            <button className="settings-button" title="Settings">⚙</button>
          </div>
        </header>

        <div className="page-content">
          <section className="welcome-section">
            <div>
              <div className="eyebrow">SEO PERFORMANCE WORKSPACE</div>
              <h1>{activePage === 'Overview' ? 'Website Overview' : activePage}</h1>
              <p>
                Analyze, monitor and improve your website's SEO performance.
              </p>
            </div>
            <div className="date-label">YOUR SEO CONTROL CENTER</div>
          </section>

          {activePage === 'Overview' && (
            <>
              <section className="audit-banner">
                <div className="banner-content">
                  <div className="banner-tag">NEW SITE AUDIT</div>
                  <h2>Discover what's holding<br />your website back.</h2>
                  <p>
                    Start a comprehensive technical SEO audit
                    and uncover issues affecting your website.
                  </p>

                  <div className="url-form">
                    <span className="url-icon">↗</span>
                    <input
                      type="text"
                      placeholder="Enter website URL (e.g. example.com)"
                      value={website}
                      disabled={isAuditRunning || isStarting || initStatus !== 'ready'}
                      onChange={(e) => {
                        setWebsite(e.target.value)
                        if (urlError) setUrlError(null)
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') void handleStartAudit()
                      }}
                    />
                    <button
                      onClick={() => void handleStartAudit()}
                      disabled={isAuditRunning || isStarting || initStatus !== 'ready'}
                    >
                      {isStarting
                        ? 'Starting...'
                        : isAuditRunning
                        ? 'Auditing...'
                        : initStatus === 'initializing'
                        ? 'Initializing...'
                        : (
                          <>
                            Start Audit <span>→</span>
                          </>
                        )}
                    </button>
                  </div>

                  {urlError && <div className="notice error">⚠ {urlError}</div>}
                  {latestError && (
                    <div className="notice error">
                      ⚠ Engine [{latestError.error_code}]: {latestError.message}
                    </div>
                  )}
                  {cancelError && <div className="notice error">⚠ {cancelError}</div>}
                  {initError && (
                    <div className="notice error">
                      ⚠ Engine Initialization Failed: {initError}
                    </div>
                  )}

                  {/* Live Crawl Telemetry Panel */}
                  {isAuditRunning && (
                    <div className="telemetry-card running">
                      <div className="telemetry-header">
                        <div className="telemetry-title">
                          <span className="status-dot active-pulse"></span>
                          Live Crawl in Progress
                        </div>
                        <button
                          className="cancel-audit-button"
                          onClick={() => void handleCancelAudit()}
                          disabled={isCancelling}
                          title="Request cancellation of the active crawl run"
                        >
                          {isCancelling ? 'Cancelling...' : 'Cancel Audit ✕'}
                        </button>
                      </div>

                      <div className="telemetry-grid">
                        <div className="telemetry-item">
                          <span className="telemetry-label">Pages Crawled</span>
                          <span className="telemetry-value">
                            {crawlProgress?.crawled_count ?? 0}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">Response Time</span>
                          <span className="telemetry-value">
                            {crawlProgress?.response_time_ms != null
                              ? `${crawlProgress.response_time_ms} ms`
                              : '—'}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">HTTP Status</span>
                          <span className="telemetry-value">
                            {crawlProgress?.status_code ?? '—'}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">Audit Run ID</span>
                          <span className="telemetry-value" title={activeAuditId ?? undefined}>
                            {activeAuditId ? `${activeAuditId.slice(0, 8)}...` : 'Active'}
                          </span>
                        </div>

                        <div className="telemetry-item telemetry-item-full">
                          <span className="telemetry-label">Current URL</span>
                          <span className="telemetry-value url" title={crawlProgress?.current_url ?? undefined}>
                            {crawlProgress?.current_url ?? 'Crawling seed URL...'}
                          </span>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Latest Finished Audit Summary */}
                  {!isAuditRunning && latestFinishedAudit && (
                    <div className="telemetry-card">
                      <div className="telemetry-header">
                        <div className="telemetry-title">
                          <span
                            className={`status-dot ${
                              latestFinishedAudit.status === 'completed' ? '' : 'warning'
                            }`}
                          ></span>
                          Audit Summary — {latestFinishedAudit.status.toUpperCase()}
                        </div>
                        <span className="telemetry-label">
                          {latestFinishedAudit.health_score != null
                            ? `Health Score: ${latestFinishedAudit.health_score}/100`
                            : 'Crawl Completed'}
                        </span>
                      </div>

                      <div className="telemetry-grid">
                        <div className="telemetry-item">
                          <span className="telemetry-label">Pages Crawled</span>
                          <span className="telemetry-value">
                            {latestFinishedAudit.pages_crawled}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">Discovered URLs</span>
                          <span className="telemetry-value">
                            {latestFinishedAudit.discovered_count}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">Issues / Errors</span>
                          <span className="telemetry-value">
                            {latestFinishedAudit.errors_count}
                          </span>
                        </div>

                        <div className="telemetry-item">
                          <span className="telemetry-label">Final Status</span>
                          <span className="telemetry-value">
                            {latestFinishedAudit.status}
                          </span>
                        </div>
                      </div>
                    </div>
                  )}

                  <div className="banner-footnote">
                    <span>✓</span> Runs locally on your computer
                    <span>✓</span> No subscription required
                  </div>
                </div>

                <div className="banner-visual">
                  <div className="visual-circle circle-one"></div>
                  <div className="visual-circle circle-two"></div>
                  <div className="visual-center">
                    <div className="visual-search">⌕</div>
                    <div className="visual-lines">
                      <span></span><span></span><span></span>
                    </div>
                    <div className="visual-caption">SEO ANALYSIS</div>
                  </div>
                  <div className="floating-card floating-top">
                    <span className="mini-check">✓</span>
                    Technical SEO
                  </div>
                  <div className="floating-card floating-bottom">
                    <span className="mini-chart">↗</span>
                    Website insights
                  </div>
                </div>
              </section>

              <section className="section-heading">
                <div>
                  <h2>Audit Overview</h2>
                  <p>Your workspace activity at a glance</p>
                </div>
                <span className="period-label">ALL TIME</span>
              </section>

              <section className="stats-grid">
                <div
                  className="stat-card"
                  style={{ cursor: 'pointer' }}
                  onClick={() => setActivePage('Projects')}
                  title="Click to view all projects"
                >
                  <div className="stat-top">
                    <span>Total Projects</span>
                    <span className="stat-icon purple">▤</span>
                  </div>
                  <div className="stat-value">
                    {initStatus === 'ready'
                      ? (projectsCount > 0 ? projectsCount : (systemStatus?.projects_count ?? '0'))
                      : initStatus === 'initializing'
                      ? '...'
                      : '—'}
                  </div>
                  <div className="stat-description">
                    {initStatus === 'ready'
                      ? 'Websites in workspace database'
                      : 'Database connecting...'}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Completed Audits</span>
                    <span className="stat-icon blue">⌕</span>
                  </div>
                  <div className="stat-value">
                    {typeof systemStatus?.completed_audits_count === 'number'
                      ? systemStatus.completed_audits_count
                      : hasCompletedAudit
                      ? 1
                      : '—'}
                  </div>
                  <div className="stat-description">
                    {typeof systemStatus?.completed_audits_count === 'number'
                      ? 'Completed historical audits'
                      : hasCompletedAudit
                      ? 'Completed in current session'
                      : 'Historical total across database'}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Pages Crawled</span>
                    <span className="stat-icon green">▦</span>
                  </div>
                  <div className="stat-value">
                    {isAuditRunning
                      ? (crawlProgress?.crawled_count ?? 0)
                      : latestFinishedAudit
                      ? latestFinishedAudit.pages_crawled
                      : '—'}
                  </div>
                  <div className="stat-description">
                    {isAuditRunning
                      ? 'Live crawl in progress'
                      : latestFinishedAudit
                      ? 'Pages in latest audit'
                      : 'No active or recent crawl'}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Issues Detected</span>
                    <span className="stat-icon orange">⚑</span>
                  </div>
                  <div className="stat-value">
                    {latestFinishedAudit ? latestFinishedAudit.errors_count : '—'}
                  </div>
                  <div className="stat-description">
                    {latestFinishedAudit
                      ? 'Errors in latest audit'
                      : 'Requires completed audit'}
                  </div>
                </div>
              </section>

              <section className="bottom-grid">
                <div className="panel recent-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>Recent Audits</h2>
                      <p>
                        {selectedProjectId
                          ? `Filtered by ${projects.find((p) => p.id === selectedProjectId)?.name ?? 'project'}`
                          : 'Latest website analysis across all projects'}
                      </p>
                    </div>
                    <div className="panel-controls">
                      {projects.length > 0 && (
                        <select
                          className="filter-select"
                          value={selectedProjectId}
                          onChange={(e) => {
                            setSelectedProjectId(e.target.value)
                            setAuditHistoryPage(1)
                          }}
                          title="Filter audits by project"
                        >
                          <option value="">All Projects ({projectsCount})</option>
                          {projects.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name} ({p.domain})
                            </option>
                          ))}
                        </select>
                      )}
                      <button
                        className="icon-button"
                        title="Refresh audit history"
                        disabled={isLoadingAuditRuns}
                        onClick={() => {
                          const offset = (auditHistoryPage - 1) * auditHistoryPageSize
                          void loadAuditRuns(selectedProjectId || undefined, auditHistoryPageSize, offset)
                        }}
                      >
                        ↻
                      </button>
                      <button
                        className="text-button"
                        onClick={() => setActivePage('Site Audit')}
                      >
                        View all →
                      </button>
                    </div>
                  </div>

                  {isLoadingAuditRuns && auditRuns.length === 0 ? (
                    <div className="panel-loading">
                      <span className="status-dot active-pulse"></span> Loading audit history...
                    </div>
                  ) : auditRunsError ? (
                    <div className="notice error">
                      <span>⚠ Failed to load audit history: {auditRunsError}</span>
                      <button
                        className="icon-button"
                        style={{ marginLeft: 'auto' }}
                        onClick={() => {
                          const offset = (auditHistoryPage - 1) * auditHistoryPageSize
                          void loadAuditRuns(selectedProjectId || undefined, auditHistoryPageSize, offset)
                        }}
                      >
                        Retry
                      </button>
                    </div>
                  ) : auditRuns.length > 0 ? (
                    <>
                      <div className="audit-list">
                      {auditRuns.map((run) => (
                        <div
                          key={run.id}
                          className="audit-row"
                          onClick={() => void handleOpenAuditDetails(run.id)}
                          title="Click to view detailed audit metrics and issues"
                        >
                          <div className="audit-row-left">
                            <span className="audit-row-url">{run.seed_url}</span>
                            <div className="audit-row-meta">
                              <span>{formatDate(run.started_at)}</span>
                              <span>•</span>
                              <span>{run.pages_crawled} pages</span>
                              {run.errors_count > 0 && (
                                <>
                                  <span>•</span>
                                  <span className="audit-metric-tag errors">
                                    ⚠ {run.errors_count} errors
                                  </span>
                                </>
                              )}
                            </div>
                          </div>
                          <div className="audit-row-right">
                            <span className={getStatusBadgeClass(run.status)}>
                              {getStatusLabel(run.status)}
                            </span>
                            <button
                              className="btn-sm icon-button"
                              onClick={(e) => {
                                e.stopPropagation()
                                handleInspectInSiteAudit(run.id, run.project_id)
                              }}
                              title="Inspect this audit in Site Audit workspace"
                            >
                              ⌕ Inspect
                            </button>
                            <span className="nav-arrow" style={{ fontSize: '16px' }}>›</span>
                          </div>
                        </div>
                      ))}
                    </div>

                    {totalAuditRuns > 0 && (
                      <div className="audit-history-pagination">
                        <span className="audit-pagination-info">
                          Showing {(safeAuditHistoryPage - 1) * auditHistoryPageSize + 1}–
                          {Math.min(safeAuditHistoryPage * auditHistoryPageSize, totalAuditRuns)} of{' '}
                          {totalAuditRuns} audits (Page {safeAuditHistoryPage} of {totalAuditHistoryPages})
                        </span>

                        <div className="audit-pagination-controls">
                          <label className="audit-page-size-label">
                            Per page:
                            <select
                              className="audit-page-size-select"
                              value={auditHistoryPageSize}
                              onChange={(e) => {
                                const newSize = Number(e.target.value)
                                setAuditHistoryPageSize(newSize)
                                setAuditHistoryPage(1)
                              }}
                              disabled={isLoadingAuditRuns}
                            >
                              <option value={10}>10</option>
                              <option value={25}>25</option>
                              <option value={50}>50</option>
                            </select>
                          </label>

                          <button
                            className="btn-sm btn-secondary"
                            disabled={safeAuditHistoryPage <= 1 || isLoadingAuditRuns}
                            onClick={() => setAuditHistoryPage((prev) => Math.max(1, prev - 1))}
                            title="Go to previous page"
                          >
                            ← Previous
                          </button>
                          <button
                            className="btn-sm btn-secondary"
                            disabled={safeAuditHistoryPage >= totalAuditHistoryPages || isLoadingAuditRuns}
                            onClick={() => setAuditHistoryPage((prev) => Math.min(totalAuditHistoryPages, prev + 1))}
                            title="Go to next page"
                          >
                            Next →
                          </button>
                        </div>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="empty-state">
                    <div className="empty-icon">⌕</div>
                    <strong>
                      {selectedProjectId ? 'No audits found for this project' : 'No audits yet'}
                    </strong>
                    <p>
                      {selectedProjectId
                        ? 'This project does not have any recorded audit runs yet.'
                        : 'Your website audits will appear here once executed.'}
                    </p>
                    {selectedProjectId ? (
                      <button onClick={() => { setSelectedProjectId(''); setAuditHistoryPage(1); }}>
                        Show All Projects
                        </button>
                      ) : (
                        <button
                          onClick={() => {
                            document
                              .querySelector<HTMLInputElement>('.url-form input')
                              ?.focus()
                          }}
                        >
                          Start your first audit
                        </button>
                      )}
                    </div>
                  )}
                </div>

                <div className="panel activity-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>System Status</h2>
                      <p>Application environment</p>
                    </div>
                    <span
                      className={`status-dot ${
                        initStatus === 'ready'
                          ? isAuditRunning
                            ? 'active-pulse'
                            : ''
                          : initStatus === 'error'
                          ? 'error'
                          : 'warning'
                      }`}
                    ></span>
                  </div>

                  <div className="system-row">
                    <span>Application</span>
                    <strong>
                      <i className="status-dot"></i> Running (Desktop)
                    </strong>
                  </div>

                  <div className="system-row">
                    <span>Operating mode</span>
                    <strong>Local desktop (Tauri)</strong>
                  </div>

                  <div className="system-row">
                    <span>Python Engine</span>
                    {initStatus === 'ready' ? (
                      <strong>
                        <i className="status-dot"></i> Connected (v{systemStatus?.protocol_version ?? '1.0.0'})
                      </strong>
                    ) : initStatus === 'initializing' ? (
                      <strong className="pending">Initializing...</strong>
                    ) : initStatus === 'error' ? (
                      <strong className="status-badge-danger">
                        Error: {initError ?? 'Failed'}
                      </strong>
                    ) : (
                      <strong className="pending">Offline</strong>
                    )}
                  </div>

                  <div className="system-row">
                    <span>Database</span>
                    {initStatus === 'ready' && dbPath ? (
                      <div style={{ textAlign: 'right' }}>
                        <strong>
                          <i className="status-dot"></i> Connected
                        </strong>
                        <div className="db-path-subtext" title={dbPath}>
                          {dbPath.split(/[\\/]/).pop()}
                        </div>
                      </div>
                    ) : initStatus === 'initializing' ? (
                      <strong className="pending">Connecting...</strong>
                    ) : initStatus === 'error' ? (
                      <strong className="status-badge-danger">Not connected</strong>
                    ) : (
                      <strong className="pending">Uninitialized</strong>
                    )}
                  </div>

                  <div className="system-row">
                    <span>Crawler state</span>
                    {isAuditRunning ? (
                      <strong>
                        <i className="status-dot active-pulse"></i> Crawling Active
                      </strong>
                    ) : initStatus === 'ready' ? (
                      <strong>
                        <i className="status-dot"></i> Idle / Ready
                      </strong>
                    ) : initStatus === 'initializing' ? (
                      <strong className="pending">Starting engine...</strong>
                    ) : (
                      <strong className="status-badge-danger">Unavailable</strong>
                    )}
                  </div>
                </div>
              </section>
            </>
          )}

          {activePage === 'Projects' && (
            <section className="projects-container">
              <div className="section-heading" style={{ marginBottom: '18px' }}>
                <div>
                  <h2>Projects</h2>
                  <p>Configured website domains in workspace database</p>
                </div>
                <div className="projects-header-actions">
                  <span className="project-count-pill">
                    {projectsCount} {projectsCount === 1 ? 'Project' : 'Projects'}
                  </span>
                  <button
                    className="icon-button"
                    title="Refresh projects"
                    disabled={isLoadingProjects}
                    onClick={() => void loadProjects()}
                  >
                    ↻ Refresh
                  </button>
                </div>
              </div>

              {isLoadingProjects && projects.length === 0 ? (
                <div className="panel" style={{ alignItems: 'center', justifyContent: 'center', padding: '60px 0' }}>
                  <div className="panel-loading">
                    <span className="status-dot active-pulse"></span> Loading projects...
                  </div>
                </div>
              ) : projectsError ? (
                <div className="notice error">
                  <span>⚠ Failed to load projects: {projectsError}</span>
                  <button
                    className="icon-button"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => void loadProjects()}
                  >
                    Retry
                  </button>
                </div>
              ) : projects.length > 0 ? (
                <div className="projects-grid">
                  {projects.map((p) => (
                    <div key={p.id} className="project-card">
                      <div>
                        <div className="project-card-top">
                          <div>
                            <h3 className="project-card-name">{p.name}</h3>
                            <div className="project-card-domain">↗ {p.domain}</div>
                          </div>
                          <span className="project-audits-badge">
                            {p.audit_count} {p.audit_count === 1 ? 'audit' : 'audits'}
                          </span>
                        </div>
                        <div className="project-card-meta" style={{ marginTop: '12px' }}>
                          <span>Created: {formatDate(p.created_at)}</span>
                          {p.updated_at && p.updated_at !== p.created_at && (
                            <span>Updated: {formatDate(p.updated_at)}</span>
                          )}
                        </div>
                      </div>

                      <div className="project-card-actions">
                        <button
                          className="btn-secondary"
                          onClick={() => {
                            setSelectedProjectId(p.id)
                            setAuditHistoryPage(1)
                            setActivePage('Overview')
                          }}
                        >
                          View Audits →
                        </button>
                        <button
                          className="btn-primary"
                          onClick={() => {
                            setWebsite(`https://${p.domain}`)
                            setActivePage('Overview')
                          }}
                        >
                          Audit Domain
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="panel placeholder-panel">
                  <div className="empty-icon">▤</div>
                  <h2>No projects yet</h2>
                  <p>Start a website audit to automatically create your first project profile.</p>
                  <button onClick={() => setActivePage('Overview')}>
                    Start an Audit
                  </button>
                </div>
              )}
            </section>
          )}

          {activePage === 'Reports' && (
            <section className="reports-container">
              <div className="section-heading" style={{ marginBottom: '18px' }}>
                <div>
                  <h2>Reports</h2>
                  <p>Generate high-resolution Client and Developer PDF reports from completed audits</p>
                </div>
                <div className="projects-header-actions">
                  <span className="project-count-pill">
                    {eligibleAudits.length} Eligible {eligibleAudits.length === 1 ? 'Audit' : 'Audits'}
                  </span>
                  <button
                    className="icon-button"
                    title="Refresh audits"
                    disabled={isLoadingAuditRuns}
                    onClick={() => void loadAuditRuns(selectedProjectId || undefined, 50, 0)}
                  >
                    ↻ Refresh
                  </button>
                </div>
              </div>

              {/* In-Progress Notification */}
              {isGeneratingReport && (
                <div className="report-alert in-progress">
                  <span className="status-dot active-pulse"></span>
                  <div className="report-alert-body">
                    <strong>Generating PDF Report...</strong>
                    <span>
                      Compiling audit metrics, pages, and issues for audit{' '}
                      <code>{generatingAuditId ?? 'active'}</code>. This typically takes 2–5 seconds.
                    </span>
                  </div>
                </div>
              )}

              {/* Success Notification */}
              {latestGeneratedReport && !isGeneratingReport && (
                <div className="report-alert success">
                  <div className="report-alert-icon">✓</div>
                  <div className="report-alert-body">
                    <div className="report-alert-title-row">
                      <strong>
                        {latestGeneratedReport.report_type === 'client' ? 'Client' : 'Developer'} Report Ready
                      </strong>
                      <span className="report-badge success">
                        {latestGeneratedReport.page_count} {latestGeneratedReport.page_count === 1 ? 'Page' : 'Pages'}
                      </span>
                    </div>
                    <div className="report-alert-meta">
                      <span><strong>Domain:</strong> {latestGeneratedReport.domain}</span>
                      <span>•</span>
                      <span><strong>File:</strong> <span className="report-path-text" title={latestGeneratedReport.output_path}>{latestGeneratedReport.output_path}</span></span>
                    </div>
                  </div>
                  <div className="report-alert-actions">
                    <button
                      className="btn-primary"
                      onClick={() => void handleOpenReport()}
                      title="Open generated PDF with default system viewer"
                    >
                      Open PDF ↗
                    </button>
                    <button
                      className="btn-secondary"
                      onClick={() => clearReportState()}
                      title="Dismiss notification"
                    >
                      ✕
                    </button>
                  </div>
                </div>
              )}

              {/* Error Notification */}
              {reportError && (
                <div className="notice error" style={{ margin: 0 }}>
                  <span>⚠ Report Generation Failed: {reportError}</span>
                  <button
                    className="icon-button"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => clearReportState()}
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* Open File Error Notification */}
              {openReportError && (
                <div className="notice error" style={{ margin: 0 }}>
                  <span>⚠ {openReportError}</span>
                  <button
                    className="icon-button"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => setOpenReportError(null)}
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* Report Generator Control Card */}
              {activeReportAudit ? (
                <div className="panel report-generator-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>Report Generator</h2>
                      <p>Select report type and compile your PDF documentation</p>
                    </div>
                    <span className={getStatusBadgeClass(activeReportAudit.status)}>
                      {getStatusLabel(activeReportAudit.status)}
                    </span>
                  </div>

                  <div className="selected-audit-preview">
                    <div className="selected-audit-domain">
                      ↗ {extractDomain(activeReportAudit.seed_url)}
                    </div>
                    <div className="selected-audit-meta">
                      <span><strong>URL:</strong> {activeReportAudit.seed_url}</span>
                      <span>•</span>
                      <span><strong>Audited:</strong> {formatDate(activeReportAudit.started_at)}</span>
                      <span>•</span>
                      <span><strong>Pages:</strong> {activeReportAudit.pages_crawled ?? 0}</span>
                      {activeReportAudit.errors_count !== undefined && activeReportAudit.errors_count > 0 && (
                        <>
                          <span>•</span>
                          <span className="audit-metric-tag errors">
                            ⚠ {activeReportAudit.errors_count} errors
                          </span>
                        </>
                      )}
                    </div>
                  </div>

                  <div className="report-types-grid">
                    <div
                      className={`report-type-card ${reportTypeChoice === 'client' ? 'active' : ''}`}
                      onClick={() => setReportTypeChoice('client')}
                    >
                      <div className="report-type-card-header">
                        <div className="report-type-card-radio">
                          <span className={`radio-indicator ${reportTypeChoice === 'client' ? 'selected' : ''}`} />
                          <strong>Client Report</strong>
                        </div>
                        <span className="report-pill">Executive</span>
                      </div>
                      <p>
                        Executive summary, overall health score, key metrics, issue severity distribution, and strategic high-level SEO recommendations for clients and stakeholders.
                      </p>
                    </div>

                    <div
                      className={`report-type-card ${reportTypeChoice === 'developer' ? 'active' : ''}`}
                      onClick={() => setReportTypeChoice('developer')}
                    >
                      <div className="report-type-card-header">
                        <div className="report-type-card-radio">
                          <span className={`radio-indicator ${reportTypeChoice === 'developer' ? 'selected' : ''}`} />
                          <strong>Developer Report</strong>
                        </div>
                        <span className="report-pill">Technical</span>
                      </div>
                      <p>
                        In-depth technical diagnostic, measured vs. expected values, affected URL breakdowns, and actionable code/server remediation guidance for developers.
                      </p>
                    </div>
                  </div>

                  <div className="report-generator-footer">
                    <div className="report-disclaimer">
                      PDF reports are generated on demand from local SQLite audit data and open in your default system PDF reader.
                    </div>
                    <button
                      className="btn-primary report-generate-main-btn"
                      disabled={isGeneratingReport || !isAuditEligibleForReport(activeReportAudit.status) || initStatus !== 'ready'}
                      onClick={() => void handleGenerateReport(activeReportAudit.id, reportTypeChoice)}
                    >
                      {isGeneratingReport && generatingAuditId === activeReportAudit.id ? (
                        <>
                          <span className="status-dot active-pulse" style={{ marginRight: '6px' }} />
                          Generating {reportTypeChoice === 'client' ? 'Client' : 'Developer'} PDF...
                        </>
                      ) : (
                        <>
                          Generate {reportTypeChoice === 'client' ? 'Client' : 'Developer'} PDF <span>→</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>
              ) : null}

              {/* Audit Runs Section */}
              <div className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>Available Audit Runs</h2>
                    <p>Select a completed audit run to generate a PDF or view details</p>
                  </div>
                  <div className="panel-controls">
                    <select
                      className="filter-select"
                      value={selectedProjectId}
                      onChange={(e) => {
                        setSelectedProjectId(e.target.value)
                        setReportsPage(1)
                      }}
                      title="Filter audits by project"
                    >
                      <option value="">All Projects</option>
                      {projects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.domain})
                        </option>
                      ))}
                    </select>

                    <select
                      className="filter-select"
                      value={reportsFilterStatus}
                      onChange={(e) => setReportsFilterStatus(e.target.value as 'all' | 'eligible')}
                      title="Filter by eligibility"
                    >
                      <option value="all">All Statuses</option>
                      <option value="eligible">Eligible Only ({eligibleAudits.length})</option>
                    </select>

                    <button
                      className="icon-button"
                      title="Refresh reports"
                      disabled={isLoadingAuditRuns}
                      onClick={() => {
                        const offset = (reportsPage - 1) * reportsPageSize
                        void loadAuditRuns(selectedProjectId || undefined, reportsPageSize, offset)
                      }}
                    >
                      ↻
                    </button>
                  </div>
                </div>

                {isLoadingAuditRuns && auditRuns.length === 0 ? (
                  <div className="panel-loading">
                    <span className="status-dot active-pulse"></span> Loading audit runs...
                  </div>
                ) : auditRunsError ? (
                  <div className="notice error">
                    <span>⚠ Failed to load audit runs: {auditRunsError}</span>
                    <button
                      className="icon-button"
                      style={{ marginLeft: 'auto' }}
                      onClick={() => {
                        const offset = (reportsPage - 1) * reportsPageSize
                        void loadAuditRuns(selectedProjectId || undefined, reportsPageSize, offset)
                      }}
                    >
                      Retry
                    </button>
                  </div>
                ) : displayedReportAudits.length > 0 ? (
                  <>
                    <div className="audit-list">
                    {displayedReportAudits.map((run) => {
                      const eligible = isAuditEligibleForReport(run.status)
                      const isSelected = activeReportAudit?.id === run.id
                      const isThisGenerating = isGeneratingReport && generatingAuditId === run.id

                      return (
                        <div
                          key={run.id}
                          className={`audit-row report-audit-row ${isSelected ? 'selected' : ''}`}
                          onClick={() => setSelectedReportAuditId(run.id)}
                          title={eligible ? 'Click to select this audit for report generation' : 'Audit not completed'}
                        >
                          <div className="audit-row-left">
                            <div className="report-row-title-line">
                              <span className="report-row-domain">{extractDomain(run.seed_url)}</span>
                              <span className="report-row-url-sub" title={run.seed_url}>{run.seed_url}</span>
                            </div>
                            <div className="audit-row-meta">
                              <span>{formatDate(run.started_at)}</span>
                              <span>•</span>
                              <span>{run.pages_crawled ?? 0} pages</span>
                              {run.errors_count !== undefined && run.errors_count > 0 && (
                                <>
                                  <span>•</span>
                                  <span className="audit-metric-tag errors">
                                    ⚠ {run.errors_count} errors
                                  </span>
                                </>
                              )}
                            </div>
                          </div>

                          <div className="audit-row-right report-row-actions">
                            <span className={getStatusBadgeClass(run.status)}>
                              {getStatusLabel(run.status)}
                            </span>

                            {eligible ? (
                              <div className="report-btn-group">
                                <button
                                  className="btn-sm btn-primary"
                                  disabled={isGeneratingReport}
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    void handleGenerateReport(run.id, 'client')
                                  }}
                                  title="Generate Client PDF Report"
                                >
                                  {isThisGenerating && reportTypeChoice === 'client' ? 'Generating...' : 'Client PDF'}
                                </button>
                                <button
                                  className="btn-sm btn-secondary"
                                  disabled={isGeneratingReport}
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    void handleGenerateReport(run.id, 'developer')
                                  }}
                                  title="Generate Developer PDF Report"
                                >
                                  {isThisGenerating && reportTypeChoice === 'developer' ? 'Generating...' : 'Dev PDF'}
                                </button>
                              </div>
                            ) : (
                              <span className="ineligible-badge" title="Only completed audits can generate reports">
                                Ineligible
                              </span>
                            )}

                            <button
                              className="btn-sm icon-button"
                              onClick={(e) => {
                                e.stopPropagation()
                                handleInspectInSiteAudit(run.id, run.project_id)
                              }}
                              title="Inspect this audit in Site Audit workspace"
                            >
                              ⌕ Inspect
                            </button>
                            <button
                              className="btn-sm icon-button"
                              onClick={(e) => {
                                e.stopPropagation()
                                void handleOpenAuditDetails(run.id)
                              }}
                              title="View detailed audit metrics"
                            >
                              ⌕ Details
                            </button>
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  {totalAuditRuns > 0 && (
                    <div className="audit-history-pagination">
                      <span className="audit-pagination-info">
                        Showing {(safeReportsPage - 1) * reportsPageSize + 1}–
                        {Math.min(safeReportsPage * reportsPageSize, totalAuditRuns)} of{' '}
                        {totalAuditRuns} audits (Page {safeReportsPage} of {totalReportsPages})
                      </span>

                      <div className="audit-pagination-controls">
                        <label className="audit-page-size-label">
                          Per page:
                          <select
                            className="audit-page-size-select"
                            value={reportsPageSize}
                            onChange={(e) => {
                              const newSize = Number(e.target.value)
                              setReportsPageSize(newSize)
                              setReportsPage(1)
                            }}
                            disabled={isLoadingAuditRuns}
                          >
                            <option value={10}>10</option>
                            <option value={25}>25</option>
                            <option value={50}>50</option>
                          </select>
                        </label>

                        <button
                          className="btn-sm btn-secondary"
                          disabled={safeReportsPage <= 1 || isLoadingAuditRuns}
                          onClick={() => setReportsPage((prev) => Math.max(1, prev - 1))}
                          title="Go to previous page"
                        >
                          ← Previous
                        </button>
                        <button
                          className="btn-sm btn-secondary"
                          disabled={safeReportsPage >= totalReportsPages || isLoadingAuditRuns}
                          onClick={() => setReportsPage((prev) => Math.min(totalReportsPages, prev + 1))}
                          title="Go to next page"
                        >
                          Next →
                        </button>
                      </div>
                    </div>
                  )}
                </>
                ) : auditRuns.length === 0 ? (
                  <div className="empty-state">
                    <div className="empty-icon">▧</div>
                    <strong>No audits found</strong>
                    <p>
                      Start a website audit to generate technical SEO data and produce PDF reports.
                    </p>
                    <button onClick={() => setActivePage('Overview')}>
                      Go to Overview
                    </button>
                  </div>
                ) : (
                  <div className="empty-state">
                    <div className="empty-icon">▧</div>
                    <strong>No eligible completed audits found</strong>
                    <p>
                      PDF reports require audit runs whose status is completed or max pages reached.
                    </p>
                    <button onClick={() => setReportsFilterStatus('all')}>
                      Show All Audits
                    </button>
                  </div>
                )}
              </div>
            </section>
          )}

          {activePage === 'Site Audit' && (
            <SiteAuditWorkspace
              auditRuns={auditRuns}
              isLoadingAuditRuns={isLoadingAuditRuns}
              auditRunsError={auditRunsError}
              loadAuditRuns={loadAuditRuns}
              selectedAuditDetails={selectedAuditDetails}
              isLoadingAuditDetails={isLoadingAuditDetails}
              auditDetailsError={auditDetailsError}
              loadAuditDetails={loadAuditDetails}
              clearAuditDetails={clearAuditDetails}
              pagesData={pagesData}
              isLoadingPages={isLoadingPages}
              pagesError={pagesError}
              loadPages={loadPages}
              clearPages={clearPages}
              issuesData={issuesData}
              isLoadingIssues={isLoadingIssues}
              issuesError={issuesError}
              loadIssues={loadIssues}
              clearIssues={clearIssues}
              linksData={linksData}
              isLoadingLinks={isLoadingLinks}
              linksError={linksError}
              loadLinks={loadLinks}
              clearLinks={clearLinks}
              selectedPageDetails={selectedPageDetails}
              isLoadingPageDetails={isLoadingPageDetails}
              pageDetailsError={pageDetailsError}
              loadPageDetails={loadPageDetails}
              clearPageDetails={clearPageDetails}
              clearSiteAuditData={clearSiteAuditData}
              projects={projects}
              initialAuditRunId={workspaceInitialAuditRunId}
              initialProjectId={workspaceInitialProjectId}
              onNavigateToOverview={() => setActivePage('Overview')}
            />
          )}

          {activePage !== 'Overview' && activePage !== 'Projects' && activePage !== 'Reports' && activePage !== 'Site Audit' && (
            <section className="panel placeholder-panel">
              <div className="empty-icon">
                {activePage === 'Site Audit' ? '⌕' : '▧'}
              </div>
              <h2>{activePage}</h2>
              <p>This section will be developed and connected to the SEO engine.</p>
              <button onClick={() => setActivePage('Overview')}>
                Back to Overview
              </button>
            </section>
          )}

          {detailsAuditRunId && (
            <div className="modal-overlay" onClick={handleCloseAuditDetails}>
              <div
                className="modal-dialog"
                onClick={(e) => e.stopPropagation()}
                role="dialog"
                aria-modal="true"
              >
                <div className="modal-header">
                  <div>
                    <h3>Audit Run Details</h3>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)', fontFamily: 'ui-monospace, monospace' }}>
                      ID: {detailsAuditRunId}
                    </span>
                  </div>
                  <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                    <button
                      className="btn-sm btn-secondary"
                      onClick={() =>
                        handleInspectInSiteAudit(
                          detailsAuditRunId,
                          selectedAuditDetails?.project?.id ??
                            auditRuns.find((r) => r.id === detailsAuditRunId)?.project_id ??
                            null
                        )
                      }
                      title="Open and inspect this audit in Site Audit"
                    >
                      Inspect in Site Audit ↗
                    </button>
                    <button
                      className="modal-close-button"
                      onClick={handleCloseAuditDetails}
                      title="Close details"
                    >
                      ✕
                    </button>
                  </div>
                </div>

                <div className="modal-body">
                  {isLoadingAuditDetails ? (
                    <div className="panel-loading" style={{ padding: '60px 0' }}>
                      <span className="status-dot active-pulse"></span> Loading audit details...
                    </div>
                  ) : auditDetailsError ? (
                    <div className="notice error">
                      <span>⚠ Failed to load audit details: {auditDetailsError}</span>
                      <button
                        className="icon-button"
                        style={{ marginLeft: 'auto' }}
                        onClick={() => void loadAuditDetails(detailsAuditRunId)}
                      >
                        Retry
                      </button>
                    </div>
                  ) : selectedAuditDetails ? (
                    <>
                      <div className="details-summary-card">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '10px' }}>
                          <span className="details-url">{selectedAuditDetails.audit_run.seed_url}</span>
                          <span className={getStatusBadgeClass(selectedAuditDetails.audit_run.status)}>
                            {getStatusLabel(selectedAuditDetails.audit_run.status)}
                          </span>
                        </div>
                        <div className="details-meta-grid">
                          <div className="details-meta-item">
                            <span>Project:</span>
                            <strong>
                              {selectedAuditDetails.project
                                ? `${selectedAuditDetails.project.name} (${selectedAuditDetails.project.domain})`
                                : 'Standalone (No Project)'}
                            </strong>
                          </div>
                          <div className="details-meta-item">
                            <span>Started:</span>
                            <strong>{formatDate(selectedAuditDetails.audit_run.started_at)}</strong>
                          </div>
                          <div className="details-meta-item">
                            <span>Completed:</span>
                            <strong>{formatDate(selectedAuditDetails.audit_run.completed_at)}</strong>
                          </div>
                          <div className="details-meta-item">
                            <span>Discovered URLs:</span>
                            <strong>{selectedAuditDetails.audit_run.discovered_urls_count}</strong>
                          </div>
                        </div>
                      </div>

                      <div>
                        <h4 style={{ margin: '0 0 10px', fontSize: '12px', color: 'var(--text-secondary)', letterSpacing: '0.6px' }}>
                          CRAWL & LINK METRICS
                        </h4>
                        <div className="details-stats-grid">
                          <div className="details-stat-box">
                            <div className="details-stat-number">{selectedAuditDetails.pages_count}</div>
                            <div className="details-stat-label">Pages Crawled</div>
                          </div>
                          <div className="details-stat-box">
                            <div className="details-stat-number">{selectedAuditDetails.links_count.total}</div>
                            <div className="details-stat-label">Total Links</div>
                          </div>
                          <div className="details-stat-box">
                            <div className="details-stat-number">{selectedAuditDetails.links_count.internal}</div>
                            <div className="details-stat-label">Internal Links</div>
                          </div>
                          <div className="details-stat-box">
                            <div className="details-stat-number">{selectedAuditDetails.links_count.external}</div>
                            <div className="details-stat-label">External Links</div>
                          </div>
                        </div>
                      </div>

                      <div>
                        <h4 style={{ margin: '0 0 10px', fontSize: '12px', color: 'var(--text-secondary)', letterSpacing: '0.6px' }}>
                          SEO ISSUES BREAKDOWN ({selectedAuditDetails.issues_count.total} TOTAL)
                        </h4>
                        <div className="severity-breakdown">
                          <div className="severity-box critical">
                            <strong>{selectedAuditDetails.issues_count.by_severity.critical}</strong>
                            <span>Critical</span>
                          </div>
                          <div className="severity-box warning">
                            <strong>{selectedAuditDetails.issues_count.by_severity.warning}</strong>
                            <span>Warnings</span>
                          </div>
                          <div className="severity-box info">
                            <strong>{selectedAuditDetails.issues_count.by_severity.info}</strong>
                            <span>Notice / Info</span>
                          </div>
                        </div>
                      </div>

                      {Object.keys(selectedAuditDetails.issues_count.by_category).length > 0 && (
                        <div>
                          <h4 style={{ margin: '0 0 10px', fontSize: '12px', color: 'var(--text-secondary)', letterSpacing: '0.6px' }}>
                            ISSUES BY CATEGORY
                          </h4>
                          <div className="category-tags">
                            {Object.entries(selectedAuditDetails.issues_count.by_category).map(([cat, count]) => (
                              <span key={cat} className="category-tag">
                                {cat}: <strong>{count}</strong>
                              </span>
                            ))}
                          </div>
                        </div>
                      )}

                      {selectedAuditDetails.audit_run.errors.length > 0 && (
                        <div>
                          <h4 style={{ margin: '0 0 10px', fontSize: '12px', color: 'var(--danger)', letterSpacing: '0.6px' }}>
                            AUDIT LOGGED ERRORS ({selectedAuditDetails.audit_run.errors.length})
                          </h4>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                            {selectedAuditDetails.audit_run.errors.map((err, i) => (
                              <div
                                key={i}
                                className="notice error"
                                style={{ margin: 0, fontSize: '12px', wordBreak: 'break-all' }}
                              >
                                ⚠ {err}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  ) : null}
                </div>
              </div>
            </div>
          )}

          <footer className="page-footer">
            <span>SEO Audit Desktop</span>
            <span>Built for professional SEO analysis</span>
          </footer>
        </div>
      </main>
    </div>
  )
}

export default App
