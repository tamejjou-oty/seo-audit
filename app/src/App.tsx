import { useEffect, useState } from 'react'
import { useEngine } from './hooks/useEngine.ts'
import { saveReportFile } from './api/engine.ts'
import type { ReportType, ReportLanguage, ProjectSummary, AuditRunSummary, CrawlConfig } from './api/engine.ts'
import seoTopAuditIcon from './assets/seo-top-audit-icon.png'
import { SiteAuditWorkspace } from './components/SiteAudit/SiteAuditWorkspace.tsx'
import { CompareWorkspace } from './components/Compare/CompareWorkspace.tsx'
import { IntelligenceWorkspace } from './components/Intelligence/IntelligenceWorkspace.tsx'
import { ProSuiteWorkspace } from './components/ProSuite/ProSuiteWorkspace.tsx'
import './App.css'

function App() {
  const [activePage, setActivePage] = useState('Overview')
  const [website, setWebsite] = useState('')
  const [urlError, setUrlError] = useState<string | null>(null)
  const [isStarting, setIsStarting] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [cancelError, setCancelError] = useState<string | null>(null)
  const [selectedProjectId, setSelectedProjectId] = useState<string>('')
  const [hasUserChangedProject, setHasUserChangedProject] = useState<boolean>(false)
  const [detailsAuditRunId, setDetailsAuditRunId] = useState<string | null>(null)
  const [selectedReportAuditId, setSelectedReportAuditId] = useState<string | null>(null)
  const [reportTypeChoice, setReportTypeChoice] = useState<ReportType>('client')
  const [reportLanguage, setReportLanguage] = useState<ReportLanguage>(() => {
    const saved = window.localStorage.getItem('seo_top_audit_report_lang')
    return saved === 'fr' || saved === 'ar' ? saved : 'en'
  })
  const [openReportError, setOpenReportError] = useState<string | null>(null)
  const [savedReportNotice, setSavedReportNotice] = useState<string | null>(null)
  const [reportsFilterStatus, setReportsFilterStatus] = useState<'all' | 'eligible'>('all')
  const [reportElapsedSec, setReportElapsedSec] = useState<number>(0)
  const [reportProgressPct, setReportProgressPct] = useState<number>(0)

  // Light / Dark Mode Theme State (persisted locally)
  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    try {
      return localStorage.getItem('seo_top_audit_theme') === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    try {
      localStorage.setItem('seo_top_audit_theme', theme)
    } catch {
      // ignore storage quota errors
    }
  }, [theme])

  // Screaming Frog Crawl Configuration State
  const [showCrawlSettingsModal, setShowCrawlSettingsModal] = useState<boolean>(false)
  const [crawlSettings, setCrawlSettings] = useState<CrawlConfig>(() => {
    try {
      const saved = localStorage.getItem('seo_top_audit_crawl_settings')
      if (saved) return JSON.parse(saved)
    } catch {
      // fallback to standard defaults
    }
    return {
      max_pages: 100000,
      max_depth: 10,
      concurrency: 5,
      request_delay: 0.1,
      timeout: 15.0,
      max_retries: 2,
      respect_robots_txt: true,
      discover_sitemaps: true,
      avoid_url_traps: true,
      strip_tracking: true,
      render_js: false,
      user_agent: 'SEO-Top-Audit-Bot/1.0',
    }
  })

  // Deletion Confirmation Modal States
  const [confirmDeleteProject, setConfirmDeleteProject] = useState<ProjectSummary | null>(null)
  const [isDeletingProject, setIsDeletingProject] = useState<boolean>(false)
  const [deleteProjectError, setDeleteProjectError] = useState<string | null>(null)

  const [confirmDeleteRun, setConfirmDeleteRun] = useState<AuditRunSummary | null>(null)
  const [isDeletingRun, setIsDeletingRun] = useState<boolean>(false)
  const [deleteRunError, setDeleteRunError] = useState<string | null>(null)

  // Audit History Pagination State
  const [auditHistoryPage, setAuditHistoryPage] = useState<number>(1)
  const [auditHistoryPageSize, setAuditHistoryPageSize] = useState<number>(10)
  const [reportsPage, setReportsPage] = useState<number>(1)
  const [reportsPageSize, setReportsPageSize] = useState<number>(25)

  // Cross-view Site Audit Inspection State
  const [workspaceInitialAuditRunId, setWorkspaceInitialAuditRunId] = useState<string | null>(null)

  const {
    initStatus,
    initError,
    dbPath,
    systemStatus,
    isAuditRunning,
    isAuditPaused,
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
    pauseAudit: enginePauseAudit,
    resumeAudit: engineResumeAudit,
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
    exportData,
    openExportFile,
    deleteProject,
    deleteAuditRun,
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

  function handleSelectProject(projectId: string | null) {
    setHasUserChangedProject(true)
    const nextId = projectId || ''
    setSelectedProjectId(nextId)
    setWorkspaceInitialAuditRunId(null)
    setSelectedReportAuditId(null)
    clearSiteAuditData()
    clearAuditDetails()
    clearReportState()
    setAuditHistoryPage(1)
    setReportsPage(1)
  }

  // Auto-select latest project on initial load when projects become available
  useEffect(() => {
    if (!hasUserChangedProject && !selectedProjectId && projects.length > 0) {
      const defaultProj = projects[0]
      const timer = window.setTimeout(() => {
        setSelectedProjectId(defaultProj.id)
      }, 0)
      return () => window.clearTimeout(timer)
    }
  }, [projects, selectedProjectId, hasUserChangedProject])

  // Auto-activate the project and audit run when a crawl finishes successfully
  useEffect(() => {
    if (
      latestFinishedAudit &&
      (latestFinishedAudit.status === 'completed' || latestFinishedAudit.status === 'max_pages_reached')
    ) {
      const pid = latestFinishedAudit.project_id
      const runId = latestFinishedAudit.audit_run_id
      const timer = window.setTimeout(() => {
        if (pid) {
          setSelectedProjectId(pid)
        }
        setWorkspaceInitialAuditRunId(runId)
        setSelectedReportAuditId(runId)
        void loadProjects()
      }, 0)
      return () => window.clearTimeout(timer)
    }
  }, [latestFinishedAudit, loadProjects])

  async function handleConfirmDeleteProject(projectId: string) {
    if (isAuditRunning) {
      setDeleteProjectError('Cannot delete project while an audit crawl is running.')
      return
    }

    try {
      setIsDeletingProject(true)
      setDeleteProjectError(null)

      if (selectedProjectId === projectId) {
        clearSiteAuditData()
        clearAuditDetails()
        clearReportState()
      }

      await deleteProject(projectId)

      // If the deleted project was the active project, fallback cleanly
      if (selectedProjectId === projectId) {
        const remaining = projects.filter((p) => p.id !== projectId)
        const fallbackId = remaining.length > 0 ? remaining[0].id : ''
        handleSelectProject(fallbackId)
      } else {
        await loadProjects()
        await loadAuditRuns(selectedProjectId || undefined, 0, 0)
      }

      setConfirmDeleteProject(null)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setDeleteProjectError(`Failed to delete project: ${msg}`)
    } finally {
      setIsDeletingProject(false)
    }
  }

  async function handleConfirmDeleteRun(auditRunId: string) {
    if (isAuditRunning && activeAuditId === auditRunId) {
      setDeleteRunError('Cannot delete an audit run that is currently in progress.')
      return
    }

    try {
      setIsDeletingRun(true)
      setDeleteRunError(null)

      // Synchronously purge active selections and workspace queries BEFORE deletion
      if (selectedReportAuditId === auditRunId) {
        setSelectedReportAuditId(null)
      }
      if (workspaceInitialAuditRunId === auditRunId) {
        setWorkspaceInitialAuditRunId(null)
      }
      if (detailsAuditRunId === auditRunId) {
        handleCloseAuditDetails()
      }
      clearSiteAuditData()

      await deleteAuditRun(auditRunId)

      setConfirmDeleteRun(null)
      await loadAuditRuns(selectedProjectId || undefined, 0, 0)
      await loadProjects()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setDeleteRunError(`Failed to delete audit run: ${msg}`)
    } finally {
      setIsDeletingRun(false)
    }
  }

  async function handleDeleteAuditRunFromWorkspace(auditRunId: string): Promise<void> {
    // Synchronously purge active selections and workspace queries BEFORE deletion
    if (selectedReportAuditId === auditRunId) {
      setSelectedReportAuditId(null)
    }
    if (workspaceInitialAuditRunId === auditRunId) {
      setWorkspaceInitialAuditRunId(null)
    }
    if (detailsAuditRunId === auditRunId) {
      handleCloseAuditDetails()
    }
    clearSiteAuditData()

    await deleteAuditRun(auditRunId)
    await loadAuditRuns(selectedProjectId || undefined, 0, 0)
    await loadProjects()
  }

  function handleInspectInSiteAudit(auditRunId: string, projectId?: string | null) {
    if (projectId) {
      setSelectedProjectId(projectId)
    }
    setWorkspaceInitialAuditRunId(auditRunId)
    setDetailsAuditRunId(null)
    clearAuditDetails()
    setActivePage('Site Audit')
  }

  function isAuditEligibleForReport(status: string): boolean {
    const s = status.toLowerCase()
    return s === 'completed' || s === 'max_pages_reached'
  }

  function cleanDecorative(str?: string | null): string {
    if (!str) return ''
    return str.replace(/^[\s↗→▶►🔗🌐●•›»\-*–—"']+|[\s"']+$/gu, '')
  }

  function extractDomain(seedUrl: string): string {
    const cleaned = cleanDecorative(seedUrl)
    try {
      const parsed = new URL(cleaned.startsWith('http') ? cleaned : `https://${cleaned}`)
      return parsed.hostname || cleaned
    } catch {
      return cleaned
    }
  }

  // Smooth live progress bar & elapsed timer during PDF generation
  useEffect(() => {
    if (!isGeneratingReport) {
      const reset = window.setTimeout(() => {
        setReportElapsedSec(0)
        setReportProgressPct(0)
      }, 0)
      return () => window.clearTimeout(reset)
    }
    const targetAudit = auditRuns.find((r) => r.id === generatingAuditId)
    const pages = targetAudit?.pages_crawled ?? 0
    const isDev = reportTypeChoice === 'developer'
    // Realistic expected duration (seconds) scaled to audit size
    const estimatedSec =
      pages >= 5000 ? (isDev ? 160 : 35) :
      pages >= 1000 ? (isDev ? Math.max(45, pages * 0.022) : Math.max(15, pages * 0.006)) :
      pages >= 100 ? (isDev ? Math.max(15, pages * 0.035) : Math.max(8, pages * 0.018)) :
      (isDev ? 8 : 5)

    const startedAt = Date.now()
    const init = window.setTimeout(() => {
      setReportElapsedSec(0)
      setReportProgressPct(4)
    }, 0)

    const timer = window.setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000
      setReportElapsedSec(Math.floor(elapsed))
      // Asymptotic smooth curve capped at 95% until the PDF actually finishes
      const ratio = elapsed / Math.max(4, estimatedSec)
      const smooth = 95 * (1 - Math.exp(-2.1 * ratio))
      setReportProgressPct(Math.max(4, Math.min(95, Math.round(smooth))))
    }, 250)

    return () => {
      window.clearTimeout(init)
      window.clearInterval(timer)
    }
  }, [isGeneratingReport, generatingAuditId, reportTypeChoice, auditRuns])

  async function handleGenerateReport(auditRunId: string, type: ReportType, lang: ReportLanguage = reportLanguage) {
    setOpenReportError(null)
    setSelectedReportAuditId(auditRunId)
    setReportTypeChoice(type)
    try {
      await generateReport(auditRunId, type, undefined, lang)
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

  async function handleDownloadReport(sourcePath?: string) {
    const targetPath = sourcePath ?? latestGeneratedReport?.output_path
    if (!targetPath) return
    setOpenReportError(null)
    setSavedReportNotice(null)
    try {
      const savedPath = await saveReportFile(targetPath)
      if (savedPath) {
        setSavedReportNotice(`Report saved to: ${savedPath}`)
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      setOpenReportError(`Failed to save report PDF: ${msg}`)
    }
  }

  const projectScopedRuns = selectedProjectId
    ? auditRuns.filter((r) => r.project_id === selectedProjectId)
    : auditRuns
  const eligibleAudits = projectScopedRuns.filter((r) => isAuditEligibleForReport(r.status))
  const displayedReportAudits = reportsFilterStatus === 'eligible' ? eligibleAudits : projectScopedRuns
  const activeReportAudit =
    (selectedReportAuditId ? projectScopedRuns.find((r) => r.id === selectedReportAuditId) : null) ??
    eligibleAudits[0] ??
    null

  const hasCompletedAudit =
    latestFinishedAudit?.status === 'completed' ||
    latestFinishedAudit?.status === 'max_pages_reached'

  const navigation = [
    { name: 'Overview', icon: '◫' },
    { name: 'Site Audit', icon: '⌕' },
    { name: 'Compare', icon: '⇄' },
    { name: 'Intelligence', icon: '✦' },
    { name: 'Pro Suite v2', icon: '⚡' },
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

    // Sanitize input: strip quotes, brackets, and decorative characters (e.g. ↗, 🔗, bullets)
    let cleaned = website.trim().replace(/^['"<>()[\]]+|['"<>()[\]]+$/g, '')
    let scheme = ''
    if (/^https?:\/\//i.test(cleaned)) {
      const match = cleaned.match(/^https?:\/\//i)!
      scheme = match[0].toLowerCase()
      cleaned = cleaned.slice(scheme.length)
    }
    cleaned = cleaned.replace(/^[\s↗→▶►🔗🌐●•›»\-*–—]+|[\s↗→▶►🔗🌐●•›»\-*–—]+$/gu, '')
    const slashIdx = cleaned.indexOf('/')
    if (slashIdx !== -1) {
      cleaned = cleaned.slice(0, slashIdx).replace(/\s+/g, '') + cleaned.slice(slashIdx)
    } else {
      cleaned = cleaned.replace(/\s+/g, '')
    }

    if (!cleaned) {
      setUrlError('Please enter a website URL first.')
      return
    }

    const url = (scheme || 'https://') + cleaned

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
      const effectiveSettings: CrawlConfig = {
        ...crawlSettings,
        unlimited_pages: crawlSettings.max_pages === 0 || crawlSettings.unlimited_pages,
      }
      await engineStartAudit(url, undefined, effectiveSettings)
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
          <div className="brand-icon brand-icon-logo">
            <img
              src={seoTopAuditIcon}
              alt="SEO TOP AUDIT logo"
              className="brand-icon-img"
            />
          </div>
          <div>
            <h2>SEO TOP AUDIT</h2>
            <span>CRAWL · ANALYZE · OPTIMIZE</span>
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
          <button
            type="button"
            className="user-profile"
            onClick={() => setShowCrawlSettingsModal(true)}
            title="Open Workspace & Crawl Settings"
            style={{ width: '100%', textAlign: 'left', background: 'transparent', border: 'none', cursor: 'pointer', color: 'inherit' }}
          >
            <div className="avatar">A</div>
            <div>
              <strong>Administrator</strong>
              <span>Local workspace · Settings</span>
            </div>
            <span className="profile-menu">•••</span>
          </button>
          <div className="version">SEO TOP AUDIT v2.0.3</div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{activePage}</strong>
          </div>
          {projects.length > 0 && (
            <div className="topbar-project-container">
              <span className="topbar-project-label">Active Project:</span>
              <select
                className="topbar-project-select"
                value={selectedProjectId}
                onChange={(e) => handleSelectProject(e.target.value)}
                title="Select active project across workspace"
              >
                <option value="">All Projects ({projectsCount})</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {cleanDecorative(p.name)} ({cleanDecorative(p.domain)})
                  </option>
                ))}
              </select>
            </div>
          )}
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
            <button
              type="button"
              className="settings-button"
              onClick={() => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))}
              title={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
              aria-label={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
            >
              {theme === 'dark' ? '☀' : '☾'}
            </button>
            <button
              type="button"
              className="settings-button"
              onClick={() => setShowCrawlSettingsModal(true)}
              title="Settings"
              aria-label="Settings"
            >
              ⚙
            </button>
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
                            Analyze Website <span>→</span>
                          </>
                        )}
                    </button>
                    <button
                      type="button"
                      className="crawl-settings-toggle-btn"
                      onClick={() => setShowCrawlSettingsModal(true)}
                      title="Configure Crawl Parameters (Max Pages, Depth, Concurrency, Robots, Sitemaps)"
                    >
                      ⚙ Settings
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
                          <span className={`status-dot ${isAuditPaused ? 'warning' : 'active-pulse'}`}></span>
                          {isAuditPaused ? 'Crawl Paused' : 'Live Crawl in Progress'}
                        </div>
                        <div style={{ display: 'flex', gap: '8px' }}>
                          <button
                            type="button"
                            className="pause-resume-button"
                            onClick={() => void (isAuditPaused ? engineResumeAudit() : enginePauseAudit())}
                            title={isAuditPaused ? 'Resume crawler' : 'Pause crawler'}
                          >
                            {isAuditPaused ? '▶ Resume' : '⏸ Pause'}
                          </button>
                          <button
                            className="cancel-audit-button"
                            onClick={() => void handleCancelAudit()}
                            disabled={isCancelling}
                            title="Request cancellation of the active crawl run"
                          >
                            {isCancelling ? 'Cancelling...' : 'Cancel Audit ✕'}
                          </button>
                        </div>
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
                          {latestFinishedAudit.status === 'failed'
                            ? 'Crawl Failed'
                            : latestFinishedAudit.status === 'cancelled'
                            ? 'Crawl Cancelled'
                            : latestFinishedAudit.pages_crawled === 0
                            ? 'No Pages Crawled'
                            : latestFinishedAudit.health_score != null
                            ? `Health Score: ${latestFinishedAudit.health_score}/100`
                            : 'Crawl Completed'}
                        </span>
                      </div>

                      {(latestFinishedAudit.error_message || (latestFinishedAudit.errors && latestFinishedAudit.errors.length > 0)) && (
                        <div
                          style={{
                            padding: '8px 12px',
                            margin: '8px 0 12px 0',
                            background: 'rgba(239, 68, 68, 0.1)',
                            border: '1px solid rgba(239, 68, 68, 0.3)',
                            borderRadius: '4px',
                            color: '#ef4444',
                            fontSize: '12px',
                            lineHeight: '1.4',
                          }}
                        >
                          <strong>Diagnostic Error:</strong> {latestFinishedAudit.error_message || latestFinishedAudit.errors?.[0]}
                        </div>
                      )}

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
                          <span className="telemetry-label">HTTP / Crawl Errors</span>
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
                            handleSelectProject(e.target.value)
                          }}
                          title="Filter audits by project"
                        >
                          <option value="">All Projects ({projectsCount})</option>
                          {projects.map((p) => (
                            <option key={p.id} value={p.id}>
                              {cleanDecorative(p.name)} ({cleanDecorative(p.domain)})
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
                            <button
                              className="delete-row-btn"
                              onClick={(e) => {
                                e.stopPropagation()
                                setConfirmDeleteRun(run)
                                setDeleteRunError(null)
                              }}
                              title="Delete this audit run"
                            >
                              🗑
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
                      <button onClick={() => handleSelectProject('')}>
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
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                              <h3 className="project-card-name" style={{ margin: 0 }}>{cleanDecorative(p.name)}</h3>
                              {p.id === selectedProjectId && (
                                <span className="active-project-badge">✓ Active Project</span>
                              )}
                            </div>
                            <div className="project-card-domain">
                              <span style={{ userSelect: 'none' }} aria-hidden="true">↗ </span>
                              {cleanDecorative(p.domain)}
                            </div>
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
                        {p.id !== selectedProjectId && (
                          <button
                            className="btn-secondary"
                            onClick={() => handleSelectProject(p.id)}
                            title="Set as active project"
                          >
                            Set Active
                          </button>
                        )}
                        <button
                          className="btn-secondary"
                          onClick={() => {
                            handleSelectProject(p.id)
                            setActivePage('Site Audit')
                          }}
                          title="Open Site Audit workspace for this project"
                        >
                          Site Audit ⌕
                        </button>
                        <button
                          className="btn-secondary"
                          onClick={() => {
                            handleSelectProject(p.id)
                            setActivePage('Overview')
                          }}
                        >
                          View Audits →
                        </button>
                        <button
                          className="btn-primary"
                          onClick={() => {
                            handleSelectProject(p.id)
                            setWebsite(`https://${cleanDecorative(p.domain)}`)
                            setActivePage('Overview')
                          }}
                        >
                          Audit Domain
                        </button>
                        <button
                          className="delete-row-btn"
                          style={{ marginLeft: 'auto' }}
                          onClick={() => {
                            setConfirmDeleteProject(p)
                            setDeleteProjectError(null)
                          }}
                          title="Delete this project and all associated audits"
                        >
                          🗑 Delete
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

              {/* In-Progress Notification with Live Green Progress Bar */}
              {isGeneratingReport && (() => {
                const targetAudit = auditRuns.find((r) => r.id === generatingAuditId)
                const pagesCount = targetAudit?.pages_crawled ?? 0
                const mins = Math.floor(reportElapsedSec / 60)
                const secs = reportElapsedSec % 60
                const elapsedLabel = `${mins}:${secs.toString().padStart(2, '0')}`
                const stageText =
                  reportProgressPct < 20
                    ? 'Loading audit pages and issues from local database...'
                    : reportProgressPct < 50
                      ? 'Analyzing technical findings and priority groups...'
                      : reportProgressPct < 80
                        ? 'Rendering PDF layout, charts, and URL appendices...'
                        : reportProgressPct < 95
                          ? 'Finalizing PDF pages and writing file to disk...'
                          : 'Still finalizing a large report — almost ready...'
                const estimateText =
                  pagesCount >= 5000 && reportTypeChoice === 'developer'
                    ? `Large audit (${pagesCount.toLocaleString()} pages) — typically takes 2–3 minutes.`
                    : pagesCount >= 1000 && reportTypeChoice === 'developer'
                      ? `Large audit (${pagesCount.toLocaleString()} pages) — typically takes 1–2 minutes.`
                      : pagesCount >= 1000
                        ? `Large audit (${pagesCount.toLocaleString()} pages) — typically takes 15–40 seconds.`
                        : 'This typically takes 5–15 seconds.'

                return (
                  <div className="report-alert in-progress" role="status" aria-live="polite">
                    <span className="status-dot active-pulse"></span>
                    <div className="report-alert-body">
                      <div className="report-progress-header">
                        <strong>
                          Generating {reportTypeChoice === 'client' ? 'Client' : 'Developer'} PDF Report...
                        </strong>
                        <div className="report-progress-stats">
                          <span className="report-progress-elapsed">{elapsedLabel} elapsed</span>
                          <span className="report-progress-pct">{reportProgressPct}%</span>
                        </div>
                      </div>
                      <div
                        className="report-progress-track"
                        role="progressbar"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={reportProgressPct}
                        aria-label="PDF generation progress"
                      >
                        <div
                          className="report-progress-fill"
                          style={{ width: `${reportProgressPct}%` }}
                        />
                      </div>
                      <span className="report-progress-meta">
                        {stageText} {estimateText}
                      </span>
                    </div>
                  </div>
                )
              })()}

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
                      onClick={() => void handleDownloadReport()}
                      title="Save generated PDF to a chosen folder"
                    >
                      Download PDF
                    </button>
                    <button
                      className="btn-secondary"
                      onClick={() => void handleOpenReport()}
                      title="Open generated PDF with default system viewer"
                    >
                      Open PDF ↗
                    </button>
                    <button
                      className="btn-secondary"
                      onClick={() => {
                        setSavedReportNotice(null)
                        clearReportState()
                      }}
                      title="Dismiss notification"
                    >
                      ✕
                    </button>
                  </div>
                </div>
              )}

              {/* Saved PDF Notice */}
              {savedReportNotice && (
                <div className="notice success" style={{ margin: 0 }}>
                  <span>✓ {savedReportNotice}</span>
                  <button
                    className="icon-button"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => setSavedReportNotice(null)}
                  >
                    Dismiss
                  </button>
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
                      <span style={{ userSelect: 'none' }} aria-hidden="true">↗ </span>
                      {extractDomain(activeReportAudit.seed_url)}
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
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexShrink: 0 }}>
                      <select
                        className="filter-select"
                        aria-label="PDF report language"
                        title="Select PDF report language"
                        value={reportLanguage}
                        disabled={isGeneratingReport}
                        onChange={(e) => {
                          const next = e.target.value as ReportLanguage
                          setReportLanguage(next)
                          window.localStorage.setItem('seo_top_audit_report_lang', next)
                        }}
                        style={{ minWidth: '112px' }}
                      >
                        <option value="en">EN · English</option>
                        <option value="fr">FR · Français</option>
                        <option value="ar">AR · العربية</option>
                      </select>
                      <button
                        className="btn-primary report-generate-main-btn"
                        disabled={isGeneratingReport || !isAuditEligibleForReport(activeReportAudit.status) || initStatus !== 'ready'}
                        onClick={() => void handleGenerateReport(activeReportAudit.id, reportTypeChoice, reportLanguage)}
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
                        handleSelectProject(e.target.value)
                      }}
                      title="Filter audits by project"
                    >
                      <option value="">All Projects</option>
                      {projects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {cleanDecorative(p.name)} ({cleanDecorative(p.domain)})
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
                            <button
                              className="delete-row-btn"
                              onClick={(e) => {
                                e.stopPropagation()
                                setConfirmDeleteRun(run)
                                setDeleteRunError(null)
                              }}
                              title="Delete this audit run"
                            >
                              🗑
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
              initialProjectId={selectedProjectId || null}
              onNavigateToOverview={() => setActivePage('Overview')}
              exportData={exportData}
              openExportFile={openExportFile}
              onSelectProject={handleSelectProject}
              onDeleteAuditRun={handleDeleteAuditRunFromWorkspace}
            />
          )}

          {activePage === 'Compare' && (
            <CompareWorkspace
              auditRuns={auditRuns}
              projects={projects}
              onOpenExportFile={openExportFile}
            />
          )}

          {activePage === 'Intelligence' && (
            <IntelligenceWorkspace auditRuns={auditRuns} />
          )}

          {activePage === 'Pro Suite v2' && (
            <ProSuiteWorkspace auditRuns={auditRuns} />
          )}

          {activePage !== 'Overview' && activePage !== 'Projects' && activePage !== 'Reports' && activePage !== 'Site Audit' && activePage !== 'Compare' && activePage !== 'Intelligence' && activePage !== 'Pro Suite v2' && (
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
                                ? `${cleanDecorative(selectedAuditDetails.project.name)} (${cleanDecorative(selectedAuditDetails.project.domain)})`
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

          {/* Project Deletion Confirmation Modal */}
          {confirmDeleteProject && (
            <div className="modal-overlay" onClick={() => !isDeletingProject && setConfirmDeleteProject(null)}>
              <div
                className="modal-dialog"
                style={{ maxWidth: '520px' }}
                onClick={(e) => e.stopPropagation()}
                role="dialog"
                aria-modal="true"
              >
                <div className="modal-header">
                  <div>
                    <h3 style={{ color: 'var(--danger)' }}>Delete Project Permanently</h3>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                      Project ID: {confirmDeleteProject.id}
                    </span>
                  </div>
                  <button
                    className="modal-close-button"
                    onClick={() => !isDeletingProject && setConfirmDeleteProject(null)}
                    disabled={isDeletingProject}
                  >
                    ✕
                  </button>
                </div>

                <div className="modal-body">
                  <p style={{ margin: '0 0 12px', fontSize: '14px', lineHeight: 1.5 }}>
                    Are you sure you want to delete project <strong>{confirmDeleteProject.name}</strong> (<code>{confirmDeleteProject.domain}</code>)?
                  </p>
                  <div className="notice error" style={{ margin: '0 0 16px' }}>
                    <strong>Warning:</strong> Deleting this project will permanently remove all associated audit runs, crawled pages, links, subresources, and detected SEO issues ({confirmDeleteProject.audit_count} {confirmDeleteProject.audit_count === 1 ? 'audit' : 'audits'}). This action cannot be undone.
                  </div>

                  {deleteProjectError && (
                    <div className="notice error" style={{ margin: '0 0 16px' }}>
                      ⚠ {deleteProjectError}
                    </div>
                  )}

                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                    <button
                      className="btn-secondary"
                      onClick={() => setConfirmDeleteProject(null)}
                      disabled={isDeletingProject}
                    >
                      Cancel
                    </button>
                    <button
                      className="btn-danger"
                      onClick={() => void handleConfirmDeleteProject(confirmDeleteProject.id)}
                      disabled={isDeletingProject}
                    >
                      {isDeletingProject ? 'Deleting Project...' : 'Yes, Delete Project'}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Audit Run Deletion Confirmation Modal */}
          {confirmDeleteRun && (
            <div className="modal-overlay" onClick={() => !isDeletingRun && setConfirmDeleteRun(null)}>
              <div
                className="modal-dialog"
                style={{ maxWidth: '500px' }}
                onClick={(e) => e.stopPropagation()}
                role="dialog"
                aria-modal="true"
              >
                <div className="modal-header">
                  <div>
                    <h3 style={{ color: 'var(--danger)' }}>Delete Audit Run</h3>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                      Run ID: {confirmDeleteRun.id}
                    </span>
                  </div>
                  <button
                    className="modal-close-button"
                    onClick={() => !isDeletingRun && setConfirmDeleteRun(null)}
                    disabled={isDeletingRun}
                  >
                    ✕
                  </button>
                </div>

                <div className="modal-body">
                  <p style={{ margin: '0 0 12px', fontSize: '14px', lineHeight: 1.5 }}>
                    Are you sure you want to delete the audit run for <strong>{confirmDeleteRun.seed_url}</strong>?
                  </p>
                  <p style={{ margin: '0 0 12px', fontSize: '13px', color: 'var(--text-muted)' }}>
                    Crawl started on <strong>{formatDate(confirmDeleteRun.started_at)}</strong> with <strong>{confirmDeleteRun.pages_crawled}</strong> pages crawled and <strong>{confirmDeleteRun.errors_count}</strong> issues logged.
                  </p>
                  <div className="notice error" style={{ margin: '0 0 16px' }}>
                    <strong>Warning:</strong> All crawled pages, discovered links, and SEO issues associated with this run will be permanently removed.
                  </div>

                  {deleteRunError && (
                    <div className="notice error" style={{ margin: '0 0 16px' }}>
                      ⚠ {deleteRunError}
                    </div>
                  )}

                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                    <button
                      className="btn-secondary"
                      onClick={() => setConfirmDeleteRun(null)}
                      disabled={isDeletingRun}
                    >
                      Cancel
                    </button>
                    <button
                      className="btn-danger"
                      onClick={() => void handleConfirmDeleteRun(confirmDeleteRun.id)}
                      disabled={isDeletingRun}
                    >
                      {isDeletingRun ? 'Deleting Run...' : 'Yes, Delete Run'}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Crawl Settings Modal */}
          {showCrawlSettingsModal && (
            <div className="modal-overlay" onClick={() => setShowCrawlSettingsModal(false)}>
              <div
                className="modal-dialog"
                style={{ maxWidth: '520px' }}
                onClick={(e) => e.stopPropagation()}
                role="dialog"
                aria-modal="true"
              >
                <div className="modal-header">
                  <div>
                    <h3 style={{ margin: 0, color: 'var(--cyan)' }}>🕷 Crawl Settings</h3>
                    <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                      Configure crawler behavior, concurrency, and scope
                    </span>
                  </div>
                  <button
                    className="modal-close-button"
                    onClick={() => setShowCrawlSettingsModal(false)}
                  >
                    ✕
                  </button>
                </div>

                <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  {/* Preset Selector */}
                  <div>
                    <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                      Scale Preset:
                    </label>
                    <select
                      className="site-audit-input"
                      value={
                        crawlSettings.max_pages === 500 ? 'quick' :
                        crawlSettings.max_pages === 5000 ? 'standard' :
                        crawlSettings.max_pages === 50000 ? 'deep' :
                        crawlSettings.max_pages === 100000 ? 'enterprise' :
                        crawlSettings.max_pages === 0 ? 'unlimited' : 'custom'
                      }
                      onChange={(e) => {
                        const opt = e.target.value
                        if (opt === 'quick') setCrawlSettings((prev) => ({ ...prev, max_pages: 500, max_depth: 5 }))
                        else if (opt === 'standard') setCrawlSettings((prev) => ({ ...prev, max_pages: 5000, max_depth: 8 }))
                        else if (opt === 'deep') setCrawlSettings((prev) => ({ ...prev, max_pages: 50000, max_depth: 12 }))
                        else if (opt === 'enterprise') setCrawlSettings((prev) => ({ ...prev, max_pages: 100000, max_depth: 15 }))
                        else if (opt === 'unlimited') setCrawlSettings((prev) => ({ ...prev, max_pages: 0, max_depth: 20, unlimited_pages: true }))
                      }}
                      style={{ width: '100%', boxSizing: 'border-box' }}
                    >
                      <option value="quick">Quick Audit (500 pages)</option>
                      <option value="standard">Standard Website (5,000 pages)</option>
                      <option value="deep">Deep Site Audit (50,000 pages)</option>
                      <option value="enterprise">Enterprise Audit (100,000 pages)</option>
                      <option value="unlimited">Unlimited / Full Queue Exhaustion (0)</option>
                      <option value="custom">Custom Configuration</option>
                    </select>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Max Crawl Pages (0 = Unlimited):
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={0}
                        max={1000000}
                        value={crawlSettings.max_pages ?? 100000}
                        onChange={(e) => {
                          const val = parseInt(e.target.value, 10)
                          setCrawlSettings((prev) => ({
                            ...prev,
                            max_pages: isNaN(val) ? 100000 : Math.max(0, val),
                            unlimited_pages: val === 0,
                          }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Max Depth:
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={1}
                        max={50}
                        value={crawlSettings.max_depth ?? 10}
                        onChange={(e) => {
                          const val = parseInt(e.target.value, 10)
                          setCrawlSettings((prev) => ({ ...prev, max_depth: isNaN(val) ? 10 : val }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Concurrency (Threads):
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={1}
                        max={20}
                        value={crawlSettings.concurrency ?? 5}
                        onChange={(e) => {
                          const val = parseInt(e.target.value, 10)
                          setCrawlSettings((prev) => ({ ...prev, concurrency: isNaN(val) ? 5 : val }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Timeout per URL (Seconds):
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={2}
                        max={60}
                        step={1}
                        value={crawlSettings.timeout ?? 15.0}
                        onChange={(e) => {
                          const val = parseFloat(e.target.value)
                          setCrawlSettings((prev) => ({ ...prev, timeout: isNaN(val) ? 15.0 : val }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Request Delay (Seconds):
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={0}
                        max={10}
                        step={0.1}
                        value={crawlSettings.request_delay ?? 0.1}
                        onChange={(e) => {
                          const val = parseFloat(e.target.value)
                          setCrawlSettings((prev) => ({ ...prev, request_delay: isNaN(val) ? 0.1 : val }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                        Max Retries per URL:
                      </label>
                      <input
                        type="number"
                        className="site-audit-input"
                        min={0}
                        max={5}
                        value={crawlSettings.max_retries ?? 2}
                        onChange={(e) => {
                          const val = parseInt(e.target.value, 10)
                          setCrawlSettings((prev) => ({ ...prev, max_retries: isNaN(val) ? 2 : val }))
                        }}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                  </div>

                  <div>
                    <label style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                      User-Agent Header:
                    </label>
                    <input
                      type="text"
                      className="site-audit-input"
                      value={crawlSettings.user_agent ?? 'SEO-Top-Audit-Bot/1.0'}
                      onChange={(e) => setCrawlSettings((prev) => ({ ...prev, user_agent: e.target.value }))}
                      style={{ width: '100%', boxSizing: 'border-box' }}
                    />
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                      <input
                        type="checkbox"
                        checked={crawlSettings.respect_robots_txt ?? true}
                        onChange={(e) => setCrawlSettings((prev) => ({ ...prev, respect_robots_txt: e.target.checked }))}
                      />
                      <span>Respect robots.txt Directives</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                      <input
                        type="checkbox"
                        checked={crawlSettings.discover_sitemaps ?? true}
                        onChange={(e) => setCrawlSettings((prev) => ({ ...prev, discover_sitemaps: e.target.checked }))}
                      />
                      <span>Auto-Discover XML Sitemaps from robots.txt</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                      <input
                        type="checkbox"
                        checked={crawlSettings.avoid_url_traps ?? true}
                        onChange={(e) => setCrawlSettings((prev) => ({ ...prev, avoid_url_traps: e.target.checked }))}
                      />
                      <span>Prevent URL Traps & Recursive Loops</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                      <input
                        type="checkbox"
                        checked={crawlSettings.strip_tracking ?? true}
                        onChange={(e) => setCrawlSettings((prev) => ({ ...prev, strip_tracking: e.target.checked }))}
                      />
                      <span>Strip Marketing & Tracking Query Parameters (utm_*, fbclid)</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                      <input
                        type="checkbox"
                        checked={crawlSettings.render_js ?? false}
                        onChange={(e) => setCrawlSettings((prev) => ({ ...prev, render_js: e.target.checked }))}
                      />
                      <span>Render JavaScript (Optional — local Chrome/Edge or Playwright; static crawl continues for remaining pages)</span>
                    </label>
                    {crawlSettings.render_js && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', paddingLeft: '24px', fontSize: '12px' }}>
                        <label htmlFor="max-js-renders-input">Max JS-rendered pages:</label>
                        <input
                          id="max-js-renders-input"
                          type="number"
                          min={1}
                          max={500}
                          value={crawlSettings.max_js_renders ?? 25}
                          onChange={(e) =>
                            setCrawlSettings((prev) => ({
                              ...prev,
                              max_js_renders: Math.max(1, Math.min(500, Number(e.target.value) || 25)),
                            }))
                          }
                          style={{ width: '80px', padding: '4px 6px' }}
                        />
                      </div>
                    )}
                    <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap', fontSize: '12px', marginTop: '4px' }}>
                      <label htmlFor="target-country-input">Target Country (ISO-2):</label>
                      <input
                        id="target-country-input"
                        type="text"
                        maxLength={2}
                        placeholder="e.g. MA"
                        value={crawlSettings.target_country ?? ''}
                        onChange={(e) =>
                          setCrawlSettings((prev) => ({
                            ...prev,
                            target_country: e.target.value.toUpperCase() || null,
                          }))
                        }
                        style={{ width: '72px', padding: '4px 6px' }}
                      />
                      <label htmlFor="target-language-input">Language (ISO-639-1):</label>
                      <input
                        id="target-language-input"
                        type="text"
                        maxLength={2}
                        placeholder="e.g. fr"
                        value={crawlSettings.target_language ?? ''}
                        onChange={(e) =>
                          setCrawlSettings((prev) => ({
                            ...prev,
                            target_language: e.target.value.toLowerCase() || null,
                          }))
                        }
                        style={{ width: '72px', padding: '4px 6px' }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '8px' }}>
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => {
                        const defaults: CrawlConfig = {
                          max_pages: 100000,
                          max_depth: 10,
                          concurrency: 5,
                          request_delay: 0.1,
                          timeout: 15.0,
                          max_retries: 2,
                          respect_robots_txt: true,
                          discover_sitemaps: true,
                          avoid_url_traps: true,
                          strip_tracking: true,
                          render_js: false,
                          user_agent: 'SEO-Top-Audit-Bot/1.0',
                        }
                        setCrawlSettings(defaults)
                        try {
                          localStorage.setItem('seo_top_audit_crawl_settings', JSON.stringify(defaults))
                        } catch {
                          // Ignore localStorage quota/availability errors
                        }
                      }}
                    >
                      Reset Defaults
                    </button>
                    <div style={{ display: 'flex', gap: '8px' }}>
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => setShowCrawlSettingsModal(false)}
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        className="btn-primary"
                        onClick={() => {
                          try {
                            localStorage.setItem('seo_top_audit_crawl_settings', JSON.stringify(crawlSettings))
                          } catch {
                            // Ignore localStorage quota/availability errors
                          }
                          setShowCrawlSettingsModal(false)
                        }}
                      >
                        Save Settings
                      </button>
                    </div>
                  </div>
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
