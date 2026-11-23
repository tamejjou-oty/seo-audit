import { useState } from 'react';
import type {
  AuditRunDetailsData,
  AuditRunSummary,
  GetAuditDetailsAck,
  GetPageDetailsAck,
  ListAuditRunsAck,
  ListIssuesAck,
  ListIssuesOptions,
  ListPagesAck,
  ListPagesOptions,
  ListLinksAck,
  ListLinksOptions,
  ListPagesData,
  ListIssuesData,
  ListLinksData,
  PageDetailsData,
  ProjectInfo,
} from '../../api/engine.ts';
import {
  useSiteAuditWorkspace,
  type UseSiteAuditWorkspaceProps,
} from '../../hooks/useSiteAuditWorkspace.ts';
import './SiteAuditWorkspace.css';

export interface SiteAuditWorkspaceComponentProps {
  auditRuns: AuditRunSummary[];
  isLoadingAuditRuns?: boolean;
  auditRunsError?: string | null;
  loadAuditRuns?: (projectId?: string, limit?: number, offset?: number) => Promise<ListAuditRunsAck>;
  selectedAuditDetails?: AuditRunDetailsData | null;
  isLoadingAuditDetails?: boolean;
  auditDetailsError?: string | null;
  loadAuditDetails: (auditRunId: string) => Promise<GetAuditDetailsAck>;
  clearAuditDetails: () => void;
  pagesData: ListPagesData | null;
  isLoadingPages?: boolean;
  pagesError?: string | null;
  loadPages: (auditRunId: string, options?: ListPagesOptions) => Promise<ListPagesAck>;
  clearPages?: () => void;
  issuesData: ListIssuesData | null;
  isLoadingIssues?: boolean;
  issuesError?: string | null;
  loadIssues: (auditRunId: string, options?: ListIssuesOptions) => Promise<ListIssuesAck>;
  clearIssues?: () => void;
  linksData?: ListLinksData | null;
  isLoadingLinks?: boolean;
  linksError?: string | null;
  loadLinks?: (auditRunId: string, options?: ListLinksOptions) => Promise<ListLinksAck>;
  clearLinks?: () => void;
  selectedPageDetails: PageDetailsData | null;
  isLoadingPageDetails?: boolean;
  pageDetailsError?: string | null;
  loadPageDetails: (auditRunId: string, pageId: number) => Promise<GetPageDetailsAck>;
  clearPageDetails: () => void;
  clearSiteAuditData: () => void;
  projects?: ProjectInfo[];
  initialAuditRunId?: string | null;
  initialProjectId?: string | null;
  onNavigateToOverview?: () => void;
}

export function SiteAuditWorkspace(props: SiteAuditWorkspaceComponentProps) {
  const {
    auditRuns,
    isLoadingAuditRuns = false,
    auditRunsError = null,
    loadAuditRuns,
    selectedAuditDetails,
    isLoadingAuditDetails = false,
    auditDetailsError = null,
    loadAuditDetails,
    clearAuditDetails,
    pagesData,
    isLoadingPages = false,
    pagesError = null,
    loadPages,
    clearPages,
    issuesData,
    isLoadingIssues = false,
    issuesError = null,
    loadIssues,
    clearIssues,
    linksData = null,
    isLoadingLinks = false,
    linksError = null,
    loadLinks,
    clearLinks,
    selectedPageDetails,
    isLoadingPageDetails = false,
    pageDetailsError = null,
    loadPageDetails,
    clearPageDetails,
    clearSiteAuditData,
    projects = [],
    initialAuditRunId = null,
    initialProjectId = null,
    onNavigateToOverview,
  } = props;

  // Selected project filter for the audit dropdown
  const [projectFilterId, setProjectFilterId] = useState<string>(initialProjectId ?? '');
  const [prevInitialProjectId, setPrevInitialProjectId] = useState<string | null | undefined>(initialProjectId);
  if (initialProjectId !== prevInitialProjectId) {
    setPrevInitialProjectId(initialProjectId);
    setProjectFilterId(initialProjectId ?? '');
  }

  const workspaceProps: UseSiteAuditWorkspaceProps = {
    auditRuns,
    isLoadingAuditRuns,
    auditRunsError,
    loadAuditRuns,
    selectedAuditDetails,
    isLoadingAuditDetails,
    auditDetailsError,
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
    initialAuditRunId,
    projectFilterId,
    pageSize: 25,
  };

  const {
    selectedAuditRunId,
    selectedAuditRun,
    filteredAuditRuns,
    selectAudit,
    activeTab,
    setActiveTab,
    severityFilter,
    setSeverityFilter,
    categoryFilter,
    setCategoryFilter,
    issuesPage,
    setIssuesPage,
    issuesTotalPages,
    totalIssuesCount,
    resetIssuesFilters,
    setIssuesFilters,
    searchQuery,
    setSearchQuery,
    applySearch,
    statusCodeFilter,
    setStatusCodeFilter,
    pagesPage,
    setPagesPage,
    pagesTotalPages,
    totalPagesCount,
    linksSearchQuery,
    setLinksSearchQuery,
    applyLinksSearch,
    linksIsInternalFilter,
    setLinksIsInternalFilter,
    linksIsNofollowFilter,
    setLinksIsNofollowFilter,
    linksIsSponsoredFilter,
    setLinksIsSponsoredFilter,
    linksIsUgcFilter,
    setLinksIsUgcFilter,
    linksSourcePageIdFilter,
    setLinksSourcePageIdFilter,
    linksTargetPageIdFilter,
    setLinksTargetPageIdFilter,
    linksPage,
    setLinksPage,
    linksTotalPages,
    totalLinksCount,
    refreshLinks,
    selectedPageId,
    openPageDetails,
    closePageDetails,
    refreshActiveAudit,
  } = useSiteAuditWorkspace(workspaceProps);

  // Heading level label helper (e.g. { level: 1 } -> 'H1', { tag: 'h2' } -> 'H2')
  function getHeadingTagLabel(h: Record<string, unknown>): string {
    if (h.tag && typeof h.tag === 'string' && h.tag.trim()) {
      return h.tag.trim().toUpperCase();
    }
    if (typeof h.level === 'number' && !isNaN(h.level)) {
      return `H${h.level}`;
    }
    if (typeof h.level === 'string' && h.level.trim()) {
      const num = parseInt(h.level, 10);
      return isNaN(num) ? h.level.trim().toUpperCase() : `H${num}`;
    }
    return 'H';
  }

  // Formatter helpers
  function formatDate(isoString: string | null | undefined): string {
    if (!isoString) return '—';
    try {
      const d = new Date(isoString);
      if (isNaN(d.getTime())) return isoString;
      return d.toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return isoString;
    }
  }

  function getStatusBadgeClass(status: string): string {
    switch (status.toLowerCase()) {
      case 'completed':
        return 'status-badge-success';
      case 'max_pages_reached':
        return 'status-badge-info';
      case 'failed':
        return 'status-badge-danger';
      case 'cancelled':
      case 'interrupted':
        return 'status-badge-warning';
      case 'running':
        return 'status-badge-running';
      default:
        return 'pending';
    }
  }

  function getStatusLabel(status: string): string {
    switch (status.toLowerCase()) {
      case 'max_pages_reached':
        return 'Max Pages';
      default:
        return status.charAt(0).toUpperCase() + status.slice(1);
    }
  }

  function getStatusCodeBadgeClass(code: number | null | undefined): string {
    if (code === null || code === undefined) return 'status-badge-danger';
    if (code >= 200 && code < 300) return 'status-badge-success';
    if (code >= 300 && code < 400) return 'status-badge-info';
    if (code >= 400 && code < 500) return 'status-badge-warning';
    return 'status-badge-danger';
  }

  function formatBytes(bytes: number): string {
    if (!bytes || bytes <= 0) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  // Handle empty state when no audits exist in database
  if (auditRuns.length === 0) {
    return (
      <div className="site-audit-workspace">
        <div className="site-audit-header-bar">
          <div className="site-audit-header-title">
            <h2>⌕ Site Audit</h2>
            <p>Technical SEO analysis, crawl diagnostics, and page inspection</p>
          </div>
        </div>

        <div className="panel placeholder-panel" style={{ padding: '60px 20px', textAlign: 'center' }}>
          <div className="empty-icon" style={{ fontSize: '38px', marginBottom: '16px' }}>⌕</div>
          <h2 style={{ margin: '0 0 10px', fontSize: '18px' }}>No audit runs found</h2>
          <p style={{ margin: '0 0 20px', color: 'var(--text-secondary)', maxWidth: '480px' }}>
            Start a website crawl from the Overview page to generate diagnostic SEO data, inspect issues, and explore crawled pages.
          </p>
          {onNavigateToOverview && (
            <button className="btn-primary" onClick={onNavigateToOverview}>
              Start an Audit
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="site-audit-workspace">
      {/* --------------------------------------------------------------------
          Header & Audit Selection Bar
          -------------------------------------------------------------------- */}
      <div className="site-audit-header-bar">
        <div className="site-audit-header-title">
          <h2>⌕ Site Audit</h2>
          <p>Technical SEO analysis, crawl diagnostics, and page inspection</p>
        </div>

        <div className="site-audit-header-actions">
          {projects.length > 0 && (
            <select
              className="filter-select"
              value={projectFilterId}
              onChange={(e) => setProjectFilterId(e.target.value)}
              title="Filter audit runs by project"
            >
              <option value="">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}

          {filteredAuditRuns.length === 0 ? (
            <select
              className="filter-select site-audit-selector"
              value=""
              disabled
              title="No audit runs available for this project"
            >
              <option value="">No audits for this project</option>
            </select>
          ) : (
            <select
              className="filter-select site-audit-selector"
              value={selectedAuditRunId ?? ''}
              onChange={(e) => {
                if (e.target.value) {
                  void selectAudit(e.target.value);
                }
              }}
              title="Select audit run to inspect"
            >
              {filteredAuditRuns.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.seed_url} — {getStatusLabel(r.status)} ({formatDate(r.started_at)})
                </option>
              ))}
            </select>
          )}

          <button
            className="icon-button"
            title="Refresh current audit data"
            disabled={!selectedAuditRunId || isLoadingAuditDetails || isLoadingPages || isLoadingIssues || isLoadingLinks}
            onClick={() => void refreshActiveAudit()}
          >
            ↻ Refresh
          </button>
        </div>
      </div>

      {filteredAuditRuns.length === 0 ? (
        <div className="panel placeholder-panel" style={{ padding: '60px 20px', textAlign: 'center', marginTop: '20px' }}>
          <div className="empty-icon" style={{ fontSize: '38px', marginBottom: '16px' }}>📁</div>
          <h2 style={{ margin: '0 0 10px', fontSize: '18px' }}>No audit runs found for this project</h2>
          <p style={{ margin: '0 0 20px', color: 'var(--text-secondary)', maxWidth: '480px', marginLeft: 'auto', marginRight: 'auto' }}>
            This project does not have any recorded audit runs yet. You can view all projects or start a new crawl from the Overview page.
          </p>
          <div style={{ display: 'flex', gap: '10px', justifyContent: 'center' }}>
            <button className="btn-secondary" onClick={() => setProjectFilterId('')}>
              View All Projects
            </button>
            {onNavigateToOverview && (
              <button className="btn-primary" onClick={onNavigateToOverview}>
                Start an Audit
              </button>
            )}
          </div>
        </div>
      ) : (
        <>
      {/* --------------------------------------------------------------------
          Sub-Navigation Tabs
          -------------------------------------------------------------------- */}
      <div className="site-audit-tabs" role="tablist">
        <button
          className={`site-audit-tab-btn ${activeTab === 'overview' ? 'active' : ''}`}
          onClick={() => setActiveTab('overview')}
          role="tab"
          aria-selected={activeTab === 'overview'}
        >
          Overview
        </button>
        <button
          className={`site-audit-tab-btn ${activeTab === 'issues' ? 'active' : ''}`}
          onClick={() => setActiveTab('issues')}
          role="tab"
          aria-selected={activeTab === 'issues'}
        >
          Issues
          <span className="site-audit-tab-count">{totalIssuesCount}</span>
        </button>
        <button
          className={`site-audit-tab-btn ${activeTab === 'pages' ? 'active' : ''}`}
          onClick={() => setActiveTab('pages')}
          role="tab"
          aria-selected={activeTab === 'pages'}
        >
          Crawled Pages
          <span className="site-audit-tab-count">{totalPagesCount}</span>
        </button>
        <button
          className={`site-audit-tab-btn ${activeTab === 'links' ? 'active' : ''}`}
          onClick={() => setActiveTab('links')}
          role="tab"
          aria-selected={activeTab === 'links'}
        >
          Discovered Links
          <span className="site-audit-tab-count">{totalLinksCount}</span>
        </button>
      </div>

      {/* --------------------------------------------------------------------
          TAB 1: Overview
          -------------------------------------------------------------------- */}
      {activeTab === 'overview' && (
        <div className="site-audit-overview-grid">
          {/* Top Summary Card */}
          <div className="site-audit-card">
            <div className="site-audit-card-title">
              <span>Audit Run Information</span>
              {selectedAuditRun && (
                <span className={getStatusBadgeClass(selectedAuditRun.status)}>
                  {getStatusLabel(selectedAuditRun.status)}
                </span>
              )}
            </div>

            <div className="site-audit-summary-top">
              <span className="site-audit-seed-url">
                {selectedAuditRun?.seed_url ?? '—'}
              </span>
            </div>

            <div className="site-audit-meta-columns">
              <div className="site-audit-meta-item">
                <span>Project</span>
                <strong>
                  {selectedAuditDetails?.project
                    ? `${selectedAuditDetails.project.name} (${selectedAuditDetails.project.domain})`
                    : selectedAuditRun?.project_id && projects.length > 0
                    ? (() => {
                        const p = projects.find((proj) => proj.id === selectedAuditRun.project_id);
                        return p ? `${p.name} (${p.domain})` : 'Standalone (No Project)';
                      })()
                    : 'Standalone (No Project)'}
                </strong>
              </div>
              <div className="site-audit-meta-item">
                <span>Started</span>
                <strong>{formatDate(selectedAuditRun?.started_at)}</strong>
              </div>
              <div className="site-audit-meta-item">
                <span>Completed</span>
                <strong>{formatDate(selectedAuditRun?.completed_at)}</strong>
              </div>
              <div className="site-audit-meta-item">
                <span>Discovered URLs</span>
                <strong>
                  {selectedAuditDetails?.audit_run.discovered_urls_count ??
                    selectedAuditRun?.discovered_count ??
                    0}
                </strong>
              </div>
              <div className="site-audit-meta-item">
                <span>Audit Run ID</span>
                <strong style={{ fontFamily: 'ui-monospace, monospace', fontSize: '11.5px' }}>
                  {selectedAuditRun?.id ?? '—'}
                </strong>
              </div>
            </div>
          </div>

          {/* Recorded Errors or Failure Notice */}
          {((selectedAuditDetails?.audit_run.errors && selectedAuditDetails.audit_run.errors.length > 0) ||
            ['failed', 'cancelled', 'interrupted'].includes(selectedAuditRun?.status?.toLowerCase() ?? '')) && (
            <div
              className="site-audit-card"
              style={{
                borderLeft: '4px solid var(--danger)',
                backgroundColor: 'rgba(239, 68, 68, 0.05)',
              }}
            >
              <div className="site-audit-card-title" style={{ color: 'var(--danger)', marginBottom: '8px' }}>
                <span>⚠ Recorded Audit Errors & Warnings</span>
                <span className={getStatusBadgeClass(selectedAuditRun?.status ?? 'failed')}>
                  {getStatusLabel(selectedAuditRun?.status ?? 'failed')}
                </span>
              </div>
              {selectedAuditDetails?.audit_run.errors && selectedAuditDetails.audit_run.errors.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {selectedAuditDetails.audit_run.errors.map((err, idx) => {
                    const message =
                      typeof err === 'string'
                        ? err
                        : (err as Record<string, unknown>).message ||
                          (err as Record<string, unknown>).error ||
                          JSON.stringify(err);
                    return (
                      <div
                        key={idx}
                        style={{
                          fontSize: '12.5px',
                          fontFamily: 'ui-monospace, monospace',
                          color: 'var(--text-primary)',
                          background: 'var(--bg-secondary)',
                          padding: '6px 10px',
                          borderRadius: '4px',
                          border: '1px solid var(--border-color)',
                          wordBreak: 'break-all',
                        }}
                      >
                        {String(message)}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p style={{ margin: 0, fontSize: '13px', color: 'var(--text-secondary)' }}>
                  This audit run ended with status &ldquo;{selectedAuditRun?.status}&rdquo;. No specific error messages were captured during the run.
                </p>
              )}
            </div>
          )}

          {/* Crawl & Links Metrics */}
          <div>
            <div className="site-audit-card-title" style={{ padding: '0 4px' }}>
              Crawl & Link Counts
            </div>
            <div className="site-audit-stats-row">
              <div className="site-audit-stat-card">
                <div className="site-audit-stat-value">
                  {selectedAuditDetails?.pages_count ?? selectedAuditRun?.pages_crawled ?? 0}
                </div>
                <div className="site-audit-stat-label">Pages Crawled</div>
              </div>
              <div
                className="site-audit-stat-card"
                style={{ cursor: 'pointer' }}
                onClick={() => {
                  void setLinksIsInternalFilter(undefined);
                  setActiveTab('links');
                }}
                title="Click to explore all discovered links"
              >
                <div className="site-audit-stat-value">
                  {selectedAuditDetails?.links_count.total ?? totalLinksCount}
                </div>
                <div className="site-audit-stat-label">Total Links Found ↗</div>
              </div>
              <div
                className="site-audit-stat-card"
                style={{ cursor: 'pointer' }}
                onClick={() => {
                  void setLinksIsInternalFilter(true);
                  setActiveTab('links');
                }}
                title="Click to explore internal links"
              >
                <div className="site-audit-stat-value">
                  {selectedAuditDetails?.links_count.internal ?? '—'}
                </div>
                <div className="site-audit-stat-label">Internal Links ↗</div>
              </div>
              <div
                className="site-audit-stat-card"
                style={{ cursor: 'pointer' }}
                onClick={() => {
                  void setLinksIsInternalFilter(false);
                  setActiveTab('links');
                }}
                title="Click to explore external links"
              >
                <div className="site-audit-stat-value">
                  {selectedAuditDetails?.links_count.external ?? '—'}
                </div>
                <div className="site-audit-stat-label">External Links ↗</div>
              </div>
            </div>
          </div>

          {/* Issues by Severity */}
          <div>
            <div className="site-audit-card-title" style={{ padding: '0 4px' }}>
              Issues by Severity ({selectedAuditDetails?.issues_count.total ?? totalIssuesCount} Total)
            </div>
            <div className="site-audit-severity-grid">
              <div
                className="site-audit-severity-card critical"
                onClick={() => {
                  void setIssuesFilters('critical', 'all');
                  setActiveTab('issues');
                }}
                style={{ cursor: 'pointer' }}
                title="Click to view critical issues"
              >
                <div className="site-audit-severity-top">
                  <span className="site-audit-severity-name">Critical</span>
                  <span className="site-audit-severity-number">
                    {selectedAuditDetails?.issues_count.by_severity.critical ?? 0}
                  </span>
                </div>
                <span className="site-audit-severity-desc">
                  High-priority issues requiring immediate technical attention
                </span>
              </div>

              <div
                className="site-audit-severity-card warning"
                onClick={() => {
                  void setIssuesFilters('warning', 'all');
                  setActiveTab('issues');
                }}
                style={{ cursor: 'pointer' }}
                title="Click to view warning issues"
              >
                <div className="site-audit-severity-top">
                  <span className="site-audit-severity-name">Warning</span>
                  <span className="site-audit-severity-number">
                    {selectedAuditDetails?.issues_count.by_severity.warning ?? 0}
                  </span>
                </div>
                <span className="site-audit-severity-desc">
                  Sub-optimal SEO configurations and recommended optimizations
                </span>
              </div>

              <div
                className="site-audit-severity-card info"
                onClick={() => {
                  void setIssuesFilters('info', 'all');
                  setActiveTab('issues');
                }}
                style={{ cursor: 'pointer' }}
                title="Click to view informational notices"
              >
                <div className="site-audit-severity-top">
                  <span className="site-audit-severity-name">Info</span>
                  <span className="site-audit-severity-number">
                    {selectedAuditDetails?.issues_count.by_severity.info ?? 0}
                  </span>
                </div>
                <span className="site-audit-severity-desc">
                  Advisory notices, crawl informational signals, and status notes
                </span>
              </div>
            </div>
          </div>

          {/* Quick Actions */}
          <div className="site-audit-quick-actions">
            <button
              className="btn-secondary"
              onClick={() => {
                void resetIssuesFilters();
                setActiveTab('issues');
              }}
            >
              Explore All Issues ({selectedAuditDetails?.issues_count.total ?? totalIssuesCount}) →
            </button>
            <button className="btn-secondary" onClick={() => setActiveTab('pages')}>
              Explore Crawled Pages ({totalPagesCount}) →
            </button>
            <button className="btn-secondary" onClick={() => setActiveTab('links')}>
              Explore Discovered Links ({totalLinksCount}) →
            </button>
          </div>
        </div>
      )}

      {/* --------------------------------------------------------------------
          TAB 2: Issues Explorer
          -------------------------------------------------------------------- */}
      {activeTab === 'issues' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {/* Filter Toolbar */}
          <div className="site-audit-toolbar">
            <div className="site-audit-toolbar-left">
              <label style={{ fontSize: '12px', color: 'var(--text-muted)' }}>Severity:</label>
              <select
                className="filter-select"
                value={severityFilter}
                onChange={(e) => void setSeverityFilter(e.target.value)}
                title="Filter issues by severity"
              >
                <option value="all">All Severities</option>
                <option value="critical">Critical</option>
                <option value="warning">Warning</option>
                <option value="info">Info</option>
              </select>

              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                Category:
              </label>
              <select
                className="filter-select"
                value={categoryFilter}
                onChange={(e) => void setCategoryFilter(e.target.value)}
                title="Filter issues by category"
              >
                <option value="all">All Categories</option>
                <option value="indexability">Indexability</option>
                <option value="content">Content</option>
                <option value="images">Images</option>
                <option value="links">Links</option>
                <option value="http">Status Codes & HTTP</option>
              </select>
            </div>

            <div className="site-audit-toolbar-right">
              <span className="project-count-pill">
                {totalIssuesCount} {totalIssuesCount === 1 ? 'Issue' : 'Issues'}
              </span>
            </div>
          </div>

          {/* Table Container */}
          <div className="site-audit-table-container">
            {isLoadingIssues && (!issuesData || issuesData.audit_run_id !== selectedAuditRunId || issuesData.issues.length === 0) ? (
              <div className="panel-loading" style={{ padding: '60px 0' }}>
                <span className="status-dot active-pulse"></span> Loading diagnostic issues...
              </div>
            ) : issuesError ? (
              <div className="notice error" style={{ margin: '18px' }}>
                <span>⚠ Failed to load issues: {issuesError}</span>
                <button
                  className="icon-button"
                  style={{ marginLeft: 'auto' }}
                  onClick={() => void resetIssuesFilters()}
                >
                  Retry
                </button>
              </div>
            ) : !issuesData || issuesData.audit_run_id !== selectedAuditRunId || issuesData.issues.length === 0 ? (
              <div className="empty-state" style={{ padding: '50px 20px' }}>
                <div className="empty-icon">✓</div>
                <strong>No issues found</strong>
                <p>No issues match the selected severity or category filter criteria.</p>
                {(severityFilter !== 'all' || categoryFilter !== 'all') && (
                  <button
                    className="btn-secondary"
                    onClick={() => {
                      void resetIssuesFilters();
                    }}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            ) : (
              <table className="site-audit-table">
                <thead>
                  <tr>
                    <th style={{ width: '90px' }}>Severity</th>
                    <th style={{ width: '130px' }}>Category</th>
                    <th style={{ width: '170px' }}>Code</th>
                    <th>Issue Description</th>
                    <th style={{ width: '120px' }}>Page</th>
                    <th style={{ width: '100px', textAlign: 'right' }}>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {issuesData.issues.map((issue, idx) => (
                    <tr key={issue.id ?? `issue-${idx}`}>
                      <td>
                        <span
                          className={
                            issue.severity === 'critical'
                              ? 'status-badge-danger'
                              : issue.severity === 'warning'
                              ? 'status-badge-warning'
                              : 'status-badge-info'
                          }
                        >
                          {issue.severity}
                        </span>
                      </td>
                      <td>
                        <span className="site-audit-category-tag">{issue.category}</span>
                      </td>
                      <td>
                        <span className="site-audit-code-badge">{issue.code}</span>
                      </td>
                      <td style={{ color: 'var(--text-main)', wordBreak: 'break-word' }}>
                        {issue.message}
                      </td>
                      <td>
                        {issue.page_id !== null ? (
                          <button
                            className="btn-sm btn-secondary"
                            onClick={() => void openPageDetails(issue.page_id!)}
                            title={`Inspect Page #${issue.page_id}`}
                          >
                            Page #{issue.page_id}
                          </button>
                        ) : (
                          <span style={{ color: 'var(--text-dim)', fontSize: '11px' }}>Global / Host</span>
                        )}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        {issue.page_id !== null ? (
                          <button
                            className="btn-sm icon-button"
                            onClick={() => void openPageDetails(issue.page_id!)}
                            title="Inspect page details and SEO metadata"
                          >
                            ⌕ Details
                          </button>
                        ) : (
                          <span style={{ color: 'var(--text-dim)' }}>—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Pagination Footer */}
          {totalIssuesCount > 0 && (
            <div className="site-audit-pagination">
              <span className="site-audit-pagination-info">
                Showing {(issuesPage - 1) * 25 + 1}–{Math.min(issuesPage * 25, totalIssuesCount)} of{' '}
                {totalIssuesCount} issues
              </span>

              <div className="site-audit-pagination-controls">
                <button
                  className="btn-sm btn-secondary"
                  disabled={issuesPage <= 1 || isLoadingIssues}
                  onClick={() => void setIssuesPage(issuesPage - 1)}
                >
                  ← Prev
                </button>
                <span style={{ fontSize: '12px', padding: '0 6px' }}>
                  Page {issuesPage} of {issuesTotalPages}
                </span>
                <button
                  className="btn-sm btn-secondary"
                  disabled={issuesPage >= issuesTotalPages || isLoadingIssues}
                  onClick={() => void setIssuesPage(issuesPage + 1)}
                >
                  Next →
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --------------------------------------------------------------------
          TAB 3: Crawled Pages Explorer
          -------------------------------------------------------------------- */}
      {activeTab === 'pages' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {/* Search & Filter Toolbar */}
          <div className="site-audit-toolbar">
            <div className="site-audit-toolbar-left">
              <div className="site-audit-search-box">
                <span>⌕</span>
                <input
                  type="text"
                  placeholder="Search crawled URL..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      void applySearch();
                    }
                  }}
                />
                {searchQuery && (
                  <button
                    className="site-audit-clear-btn"
                    title="Clear search"
                    onClick={() => {
                      setSearchQuery('');
                      void applySearch('');
                    }}
                  >
                    ✕
                  </button>
                )}
              </div>

              <button className="btn-sm btn-secondary" onClick={() => void applySearch()}>
                Search
              </button>

              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                Status:
              </label>
              <select
                className="filter-select"
                value={statusCodeFilter ?? ''}
                onChange={(e) => {
                  const val = e.target.value ? parseInt(e.target.value, 10) : undefined;
                  void setStatusCodeFilter(isNaN(val as number) ? undefined : val);
                }}
                title="Filter by HTTP response status code"
              >
                <option value="">All Status Codes</option>
                <option value="200">200 OK</option>
                <option value="301">301 Moved Permanently</option>
                <option value="302">302 Found</option>
                <option value="403">403 Forbidden</option>
                <option value="404">404 Not Found</option>
                <option value="500">500 Server Error</option>
              </select>
            </div>

            <div className="site-audit-toolbar-right">
              <span className="project-count-pill">
                {totalPagesCount} {totalPagesCount === 1 ? 'Page' : 'Pages'}
              </span>
            </div>
          </div>

          {/* Table Container */}
          <div className="site-audit-table-container">
            {isLoadingPages && (!pagesData || pagesData.pages.length === 0) ? (
              <div className="panel-loading" style={{ padding: '60px 0' }}>
                <span className="status-dot active-pulse"></span> Loading crawled pages...
              </div>
            ) : pagesError ? (
              <div className="notice error" style={{ margin: '18px' }}>
                <span>⚠ Failed to load pages: {pagesError}</span>
                <button
                  className="icon-button"
                  style={{ marginLeft: 'auto' }}
                  onClick={() => void applySearch()}
                >
                  Retry
                </button>
              </div>
            ) : !pagesData || pagesData.pages.length === 0 ? (
              <div className="empty-state" style={{ padding: '50px 20px' }}>
                <div className="empty-icon">▤</div>
                <strong>No pages found</strong>
                <p>No crawled pages match the current search query or status filter.</p>
                {(searchQuery || statusCodeFilter !== undefined) && (
                  <button
                    className="btn-secondary"
                    onClick={() => {
                      setSearchQuery('');
                      void setStatusCodeFilter(undefined);
                      void applySearch('');
                    }}
                  >
                    Clear Filters
                  </button>
                )}
              </div>
            ) : (
              <table className="site-audit-table">
                <thead>
                  <tr>
                    <th style={{ width: '60px' }}>ID</th>
                    <th>Crawled URL</th>
                    <th style={{ width: '90px' }}>Status</th>
                    <th style={{ width: '60px' }}>Depth</th>
                    <th style={{ width: '110px' }}>Content Type</th>
                    <th style={{ width: '85px' }}>Time</th>
                    <th style={{ width: '95px' }}>State</th>
                    <th style={{ width: '90px', textAlign: 'right' }}>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {pagesData.pages.map((page) => (
                    <tr key={page.id ?? page.url}>
                      <td style={{ color: 'var(--text-muted)', fontFamily: 'ui-monospace, monospace' }}>
                        {page.id !== null ? `#${page.id}` : '—'}
                      </td>
                      <td>
                        <div className="site-audit-url-cell" title={page.url}>
                          {page.url}
                        </div>
                        {page.final_url && page.final_url !== page.url && (
                          <div
                            style={{
                              fontSize: '11px',
                              color: 'var(--blue-400)',
                              marginTop: '2px',
                              fontFamily: 'ui-monospace, monospace',
                            }}
                            title={`Redirected to: ${page.final_url}`}
                          >
                            ↪ {page.final_url}
                          </div>
                        )}
                      </td>
                      <td>
                        <span className={getStatusCodeBadgeClass(page.status_code)}>
                          {page.status_code ?? '—'}
                        </span>
                      </td>
                      <td style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>
                        {page.depth}
                      </td>
                      <td style={{ fontSize: '11.5px', color: 'var(--text-muted)' }}>
                        {page.content_type.split(';')[0] || '—'}
                      </td>
                      <td style={{ fontSize: '12px', fontFeatureSettings: 'tnum' }}>
                        {page.response_time_ms.toFixed(0)} ms
                      </td>
                      <td>
                        {page.is_redirect ? (
                          <span style={{ fontSize: '11.5px', color: 'var(--blue-400)' }}>
                            Redirect ({page.redirect_count})
                          </span>
                        ) : page.success ? (
                          <span style={{ fontSize: '11.5px', color: 'var(--success)' }}>✓ OK</span>
                        ) : (
                          <span style={{ fontSize: '11.5px', color: 'var(--danger)' }}>✕ Error</span>
                        )}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        {page.id !== null ? (
                          <button
                            className="btn-sm icon-button"
                            onClick={() => {
                              if (page.id !== null) {
                                void openPageDetails(page.id);
                              }
                            }}
                            title="Inspect page SEO metadata and link graph"
                          >
                            ⌕ Details
                          </button>
                        ) : (
                          <span style={{ color: 'var(--text-dim)' }}>—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Pagination Footer */}
          {totalPagesCount > 0 && (
            <div className="site-audit-pagination">
              <span className="site-audit-pagination-info">
                Showing {(pagesPage - 1) * 25 + 1}–{Math.min(pagesPage * 25, totalPagesCount)} of{' '}
                {totalPagesCount} pages
              </span>

              <div className="site-audit-pagination-controls">
                <button
                  className="btn-sm btn-secondary"
                  disabled={pagesPage <= 1 || isLoadingPages}
                  onClick={() => void setPagesPage(pagesPage - 1)}
                >
                  ← Prev
                </button>
                <span style={{ fontSize: '12px', padding: '0 6px' }}>
                  Page {pagesPage} of {pagesTotalPages}
                </span>
                <button
                  className="btn-sm btn-secondary"
                  disabled={pagesPage >= pagesTotalPages || isLoadingPages}
                  onClick={() => void setPagesPage(pagesPage + 1)}
                >
                  Next →
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --------------------------------------------------------------------
          TAB 4: Discovered Links Explorer
          -------------------------------------------------------------------- */}
      {activeTab === 'links' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {/* Search & Filter Toolbar */}
          <div className="site-audit-toolbar">
            <div className="site-audit-toolbar-left">
              {/* Search Box */}
              <div className="site-audit-search-box">
                <span>⌕</span>
                <input
                  type="text"
                  placeholder="Search target URL or anchor..."
                  value={linksSearchQuery}
                  onChange={(e) => setLinksSearchQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      void applyLinksSearch();
                    }
                  }}
                />
                {linksSearchQuery && (
                  <button
                    className="site-audit-clear-btn"
                    title="Clear search"
                    onClick={() => {
                      setLinksSearchQuery('');
                      void applyLinksSearch('');
                    }}
                  >
                    ✕
                  </button>
                )}
              </div>

              <button className="btn-sm btn-secondary" onClick={() => void applyLinksSearch()}>
                Search
              </button>

              {/* Scope (Internal / External) */}
              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                Scope:
              </label>
              <select
                className="filter-select"
                value={
                  linksIsInternalFilter === undefined
                    ? 'all'
                    : linksIsInternalFilter
                    ? 'internal'
                    : 'external'
                }
                onChange={(e) => {
                  const val = e.target.value;
                  const boolVal = val === 'all' ? undefined : val === 'internal';
                  void setLinksIsInternalFilter(boolVal);
                }}
                title="Filter by link scope (internal vs external)"
              >
                <option value="all">All Scopes</option>
                <option value="internal">Internal Only</option>
                <option value="external">External Only</option>
              </select>

              {/* Follow / Nofollow */}
              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                Follow:
              </label>
              <select
                className="filter-select"
                value={
                  linksIsNofollowFilter === undefined
                    ? 'all'
                    : linksIsNofollowFilter
                    ? 'nofollow'
                    : 'follow'
                }
                onChange={(e) => {
                  const val = e.target.value;
                  const boolVal = val === 'all' ? undefined : val === 'nofollow';
                  void setLinksIsNofollowFilter(boolVal);
                }}
                title="Filter by follow/nofollow attribute"
              >
                <option value="all">All Relations</option>
                <option value="follow">Follow Only</option>
                <option value="nofollow">Nofollow Only</option>
              </select>

              {/* Sponsored */}
              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                Sponsored:
              </label>
              <select
                className="filter-select"
                value={
                  linksIsSponsoredFilter === undefined
                    ? 'all'
                    : linksIsSponsoredFilter
                    ? 'sponsored'
                    : 'normal'
                }
                onChange={(e) => {
                  const val = e.target.value;
                  const boolVal = val === 'all' ? undefined : val === 'sponsored';
                  void setLinksIsSponsoredFilter(boolVal);
                }}
                title="Filter by sponsored attribute"
              >
                <option value="all">All</option>
                <option value="sponsored">Sponsored Only</option>
                <option value="normal">Non-Sponsored</option>
              </select>

              {/* UGC */}
              <label style={{ fontSize: '12px', color: 'var(--text-muted)', marginLeft: '8px' }}>
                UGC:
              </label>
              <select
                className="filter-select"
                value={
                  linksIsUgcFilter === undefined
                    ? 'all'
                    : linksIsUgcFilter
                    ? 'ugc'
                    : 'normal'
                }
                onChange={(e) => {
                  const val = e.target.value;
                  const boolVal = val === 'all' ? undefined : val === 'ugc';
                  void setLinksIsUgcFilter(boolVal);
                }}
                title="Filter by user-generated content (UGC) attribute"
              >
                <option value="all">All</option>
                <option value="ugc">UGC Only</option>
                <option value="normal">Non-UGC</option>
              </select>

              {/* Active page filter indicator */}
              {(linksSourcePageIdFilter !== undefined || linksTargetPageIdFilter !== undefined) && (
                <button
                  className="btn-sm btn-secondary"
                  onClick={() => {
                    void setLinksSourcePageIdFilter(undefined);
                    void setLinksTargetPageIdFilter(undefined);
                  }}
                  title="Clear page-specific link filter"
                >
                  Clear Page #{linksSourcePageIdFilter ?? linksTargetPageIdFilter} Filter ✕
                </button>
              )}
            </div>

            <div className="site-audit-toolbar-right">
              <span className="project-count-pill">
                {totalLinksCount} {totalLinksCount === 1 ? 'Link' : 'Links'}
              </span>
            </div>
          </div>

          {/* Table Container */}
          <div className="site-audit-table-container">
            {isLoadingLinks && (!linksData || linksData.items.length === 0) ? (
              <div className="panel-loading" style={{ padding: '60px 0' }}>
                <span className="status-dot active-pulse"></span> Loading discovered links...
              </div>
            ) : linksError ? (
              <div className="notice error" style={{ margin: '18px' }}>
                <span>⚠ Failed to load links: {linksError}</span>
                <button
                  className="icon-button"
                  style={{ marginLeft: 'auto' }}
                  onClick={() => void refreshLinks()}
                >
                  Retry
                </button>
              </div>
            ) : !linksData || linksData.items.length === 0 ? (
              <div className="empty-state" style={{ padding: '50px 20px' }}>
                <div className="empty-icon">⇄</div>
                <strong>No links found</strong>
                <p>No discovered links match the current search query or filter criteria.</p>
                {(linksSearchQuery ||
                  linksIsInternalFilter !== undefined ||
                  linksIsNofollowFilter !== undefined ||
                  linksIsSponsoredFilter !== undefined ||
                  linksIsUgcFilter !== undefined ||
                  linksSourcePageIdFilter !== undefined ||
                  linksTargetPageIdFilter !== undefined) && (
                  <button
                    className="btn-secondary"
                    onClick={() => {
                      setLinksSearchQuery('');
                      void setLinksIsInternalFilter(undefined);
                      void setLinksIsNofollowFilter(undefined);
                      void setLinksIsSponsoredFilter(undefined);
                      void setLinksIsUgcFilter(undefined);
                      void setLinksSourcePageIdFilter(undefined);
                      void setLinksTargetPageIdFilter(undefined);
                      void applyLinksSearch('');
                    }}
                  >
                    Clear All Filters
                  </button>
                )}
              </div>
            ) : (
              <table className="site-audit-table">
                <thead>
                  <tr>
                    <th style={{ width: '85px' }}>Scope</th>
                    <th>Target URL</th>
                    <th style={{ width: '180px' }}>Anchor Text</th>
                    <th>Source URL</th>
                    <th style={{ width: '80px' }}>Status</th>
                    <th style={{ width: '150px' }}>Attributes</th>
                    <th style={{ width: '120px', textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {linksData.items.map((link) => (
                    <tr key={link.id}>
                      <td>
                        <span
                          className={
                            link.is_internal
                              ? 'status-badge-success'
                              : 'status-badge-info'
                          }
                        >
                          {link.is_internal ? 'Internal' : 'External'}
                        </span>
                      </td>
                      <td>
                        <div className="site-audit-url-cell" title={link.target_url}>
                          {link.target_url}
                        </div>
                      </td>
                      <td>
                        <div
                          className="site-audit-anchor-cell"
                          title={link.anchor_text || '(No anchor text)'}
                        >
                          {link.anchor_text ? (
                            link.anchor_text
                          ) : (
                            <span style={{ color: 'var(--text-dim)', fontStyle: 'italic' }}>
                              (Empty)
                            </span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="site-audit-url-cell" title={link.source_url}>
                          {link.source_url}
                        </div>
                      </td>
                      <td>
                        {link.target_status_code != null ? (
                          <span className={getStatusCodeBadgeClass(link.target_status_code)}>
                            {link.target_status_code}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--text-dim)', fontSize: '12px' }}>
                            {link.is_internal ? '—' : 'Ext'}
                          </span>
                        )}
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
                          {link.is_nofollow && (
                            <span className="site-audit-badge-nofollow" title="rel=nofollow">
                              nofollow
                            </span>
                          )}
                          {link.is_sponsored && (
                            <span className="site-audit-badge-sponsored" title="rel=sponsored">
                              sponsored
                            </span>
                          )}
                          {link.is_ugc && (
                            <span className="site-audit-badge-ugc" title="rel=ugc">
                              ugc
                            </span>
                          )}
                          {!link.is_nofollow && !link.is_sponsored && !link.is_ugc && (
                            <span style={{ color: 'var(--text-dim)', fontSize: '11px' }}>
                              follow
                            </span>
                          )}
                        </div>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '4px', justifyContent: 'flex-end' }}>
                          <button
                            className="btn-sm icon-button"
                            onClick={() => void openPageDetails(link.source_page_id)}
                            title={`Inspect source page #${link.source_page_id}`}
                          >
                            Src
                          </button>
                          {link.target_page_id != null && (
                            <button
                              className="btn-sm icon-button"
                              onClick={() => void openPageDetails(link.target_page_id!)}
                              title={`Inspect target page #${link.target_page_id}`}
                            >
                              Tgt
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Pagination Footer */}
          {totalLinksCount > 0 && (
            <div className="site-audit-pagination">
              <span className="site-audit-pagination-info">
                Showing {(linksPage - 1) * 25 + 1}–{Math.min(linksPage * 25, totalLinksCount)} of{' '}
                {totalLinksCount} links
              </span>

              <div className="site-audit-pagination-controls">
                <button
                  className="btn-sm btn-secondary"
                  disabled={linksPage <= 1 || isLoadingLinks}
                  onClick={() => void setLinksPage(linksPage - 1)}
                >
                  ← Prev
                </button>
                <span style={{ fontSize: '12px', padding: '0 6px' }}>
                  Page {linksPage} of {linksTotalPages}
                </span>
                <button
                  className="btn-sm btn-secondary"
                  disabled={linksPage >= linksTotalPages || isLoadingLinks}
                  onClick={() => void setLinksPage(linksPage + 1)}
                >
                  Next →
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* --------------------------------------------------------------------
          Page Details Modal Dialog
          -------------------------------------------------------------------- */}
      {selectedPageId !== null && (
        <div className="modal-overlay" onClick={closePageDetails}>
          <div
            className="modal-dialog site-audit-details-dialog"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
          >
            <div className="modal-header">
              <div>
                <h3>Page #{selectedPageId} Details</h3>
                <span className="site-audit-modal-subtitle">
                  Audit: {selectedAuditRunId}
                </span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                {selectedPageDetails && (
                  <span className={getStatusCodeBadgeClass(selectedPageDetails.page.status_code)}>
                    {selectedPageDetails.page.status_code}
                  </span>
                )}
                <button
                  className="modal-close-button"
                  onClick={closePageDetails}
                  title="Close details"
                >
                  ✕
                </button>
              </div>
            </div>

            <div className="modal-body">
              {isLoadingPageDetails ? (
                <div className="panel-loading" style={{ padding: '60px 0' }}>
                  <span className="status-dot active-pulse"></span> Loading page details and SEO metadata...
                </div>
              ) : pageDetailsError ? (
                <div className="notice error">
                  <span>⚠ Failed to load page details: {pageDetailsError}</span>
                  <button
                    className="icon-button"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => {
                      if (selectedPageId !== null) {
                        void openPageDetails(selectedPageId);
                      }
                    }}
                  >
                    Retry
                  </button>
                </div>
              ) : selectedPageDetails ? (
                <>
                  {/* URL and Quick Stats Card */}
                  <div className="details-summary-card">
                    <span className="details-url" title={selectedPageDetails.page.url}>
                      {selectedPageDetails.page.url}
                    </span>
                    {selectedPageDetails.page.final_url &&
                      selectedPageDetails.page.final_url !== selectedPageDetails.page.url && (
                        <div style={{ fontSize: '12px', color: 'var(--blue-400)', fontFamily: 'ui-monospace, monospace' }}>
                          Final URL: {selectedPageDetails.page.final_url}
                        </div>
                      )}

                    <div className="site-audit-modal-quick-stats" style={{ marginTop: '10px' }}>
                      <div className="site-audit-modal-stat-box">
                        <span>Response Time</span>
                        <strong>{selectedPageDetails.page.response_time_ms.toFixed(0)} ms</strong>
                      </div>
                      <div className="site-audit-modal-stat-box">
                        <span>Content Type</span>
                        <strong style={{ fontSize: '12.5px' }}>
                          {selectedPageDetails.page.content_type.split(';')[0]}
                        </strong>
                      </div>
                      <div className="site-audit-modal-stat-box">
                        <span>Content Size</span>
                        <strong>{formatBytes(selectedPageDetails.page.content_length)}</strong>
                      </div>
                      <div className="site-audit-modal-stat-box">
                        <span>Crawl Depth</span>
                        <strong>{selectedPageDetails.page.depth}</strong>
                      </div>
                      <div
                        className="site-audit-modal-stat-box"
                        style={{ cursor: 'pointer' }}
                        onClick={() => {
                          const pageId = selectedPageDetails.page_id;
                          closePageDetails();
                          setActiveTab('links');
                          void setLinksTargetPageIdFilter(pageId);
                        }}
                        title="Click to view all links targeting this page in Links Explorer"
                      >
                        <span>Inlinks ↗</span>
                        <strong>{selectedPageDetails.inlinks_count}</strong>
                      </div>
                      <div
                        className="site-audit-modal-stat-box"
                        style={{ cursor: 'pointer' }}
                        onClick={() => {
                          const pageId = selectedPageDetails.page_id;
                          closePageDetails();
                          setActiveTab('links');
                          void setLinksSourcePageIdFilter(pageId);
                        }}
                        title="Click to view all outgoing links from this page in Links Explorer"
                      >
                        <span>Outlinks ↗</span>
                        <strong>{selectedPageDetails.outlinks_count}</strong>
                      </div>
                    </div>
                  </div>

                  {/* SEO Metadata Section */}
                  <div className="site-audit-details-section">
                    <h4 className="site-audit-section-heading">SEO Metadata & Tags</h4>

                    {selectedPageDetails.seo_metadata ? (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                        {/* Title */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Title Tag</span>
                            <span>
                              {selectedPageDetails.seo_metadata.title
                                ? `${selectedPageDetails.seo_metadata.title.length} chars`
                                : 'Missing'}
                            </span>
                          </div>
                          <div
                            className={`site-audit-meta-row-value ${
                              !selectedPageDetails.seo_metadata.title ? 'empty' : ''
                            }`}
                          >
                            {selectedPageDetails.seo_metadata.title ?? 'No <title> tag detected on this page.'}
                          </div>
                        </div>

                        {/* Meta Description */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Meta Description</span>
                            <span>
                              {selectedPageDetails.seo_metadata.meta_description
                                ? `${selectedPageDetails.seo_metadata.meta_description.length} chars`
                                : 'Missing'}
                            </span>
                          </div>
                          <div
                            className={`site-audit-meta-row-value ${
                              !selectedPageDetails.seo_metadata.meta_description ? 'empty' : ''
                            }`}
                          >
                            {selectedPageDetails.seo_metadata.meta_description ??
                              'No meta description tag detected on this page.'}
                          </div>
                        </div>

                        {/* Canonical */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Canonical URL</span>
                            <span>
                              {selectedPageDetails.seo_metadata.canonical_url ===
                              selectedPageDetails.page.url
                                ? 'Self-referencing'
                                : selectedPageDetails.seo_metadata.canonical_url
                                ? 'Custom Canonical'
                                : 'None'}
                            </span>
                          </div>
                          <div
                            className={`site-audit-meta-row-value ${
                              !selectedPageDetails.seo_metadata.canonical_url ? 'empty' : ''
                            }`}
                          >
                            {selectedPageDetails.seo_metadata.canonical_url ??
                              'No canonical link tag specified.'}
                          </div>
                        </div>

                        {/* Meta Robots & Directives */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Robots Directives</span>
                            <span>
                              {selectedPageDetails.seo_metadata.meta_robots.length > 0
                                ? `${selectedPageDetails.seo_metadata.meta_robots.length} directive(s)`
                                : 'Default (Index, Follow)'}
                            </span>
                          </div>
                          <div className="site-audit-meta-row-value">
                            {selectedPageDetails.seo_metadata.meta_robots.length > 0
                              ? selectedPageDetails.seo_metadata.meta_robots.join(', ')
                              : 'None specified (defaults to index, follow)'}
                          </div>
                        </div>

                        {/* Headings Summary */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Headings Hierarchy</span>
                            <span>
                              H1: {selectedPageDetails.seo_metadata.h1_count} | H2:{' '}
                              {selectedPageDetails.seo_metadata.h2_count} | H3:{' '}
                              {selectedPageDetails.seo_metadata.h3_count}
                            </span>
                          </div>
                          {selectedPageDetails.seo_metadata.headings.length > 0 ? (
                            <div className="site-audit-headings-list">
                              {selectedPageDetails.seo_metadata.headings.map((h, i) => (
                                <div key={i} className="site-audit-heading-item">
                                  <span className="site-audit-heading-tag">
                                    {getHeadingTagLabel(h as Record<string, unknown>)}
                                  </span>
                                  <span>{String(h.text ?? '')}</span>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div className="site-audit-meta-row-value empty">
                              No heading tags detected.
                            </div>
                          )}
                        </div>

                        {/* Images & Alt Text */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Images & Accessibility</span>
                            <span>
                              {selectedPageDetails.seo_metadata.images_missing_alt_count > 0 ? (
                                <strong style={{ color: 'var(--danger)' }}>
                                  {selectedPageDetails.seo_metadata.images_missing_alt_count} missing alt
                                </strong>
                              ) : (
                                <span style={{ color: 'var(--success)' }}>All have alt text</span>
                              )}
                            </span>
                          </div>
                          <div className="site-audit-meta-row-value">
                            Total images: {selectedPageDetails.seo_metadata.images_count} | Missing alt
                            attributes: {selectedPageDetails.seo_metadata.images_missing_alt_count}
                          </div>
                        </div>

                        {/* Technical Meta (Lang, Charset, Viewport) */}
                        <div className="site-audit-meta-row">
                          <div className="site-audit-meta-row-label">
                            <span>Technical Meta</span>
                          </div>
                          <div className="site-audit-meta-row-value" style={{ fontSize: '12px' }}>
                            Language: {selectedPageDetails.seo_metadata.lang ?? '—'} | Charset:{' '}
                            {selectedPageDetails.seo_metadata.charset ?? '—'} | Viewport:{' '}
                            {selectedPageDetails.seo_metadata.viewport ?? '—'}
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="notice" style={{ margin: '4px 0' }}>
                        <span>
                          ℹ No SEO metadata extracted for this resource (resource was non-HTML or
                          encountered a crawl error).
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Page-Specific Issues */}
                  <div className="site-audit-details-section">
                    <h4 className="site-audit-section-heading">
                      Page Issues ({selectedPageDetails.issues.length})
                    </h4>
                    {selectedPageDetails.issues.length === 0 ? (
                      <div style={{ color: 'var(--success)', fontSize: '13px', padding: '6px 0' }}>
                        ✓ No diagnostic issues reported for this page.
                      </div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                        {selectedPageDetails.issues.map((iss, i) => (
                          <div
                            key={iss.id ?? i}
                            style={{
                              display: 'flex',
                              alignItems: 'baseline',
                              gap: '10px',
                              padding: '8px 12px',
                              backgroundColor: 'rgba(0, 0, 0, 0.2)',
                              borderRadius: '6px',
                              border: '1px solid var(--border-subtle)',
                            }}
                          >
                            <span
                              className={
                                iss.severity === 'critical'
                                  ? 'status-badge-danger'
                                  : iss.severity === 'warning'
                                  ? 'status-badge-warning'
                                  : 'status-badge-info'
                              }
                            >
                              {iss.severity}
                            </span>
                            <span className="site-audit-code-badge">{iss.code}</span>
                            <span style={{ fontSize: '12.5px', color: 'var(--text-main)', flex: 1 }}>
                              {iss.message}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Discovered Links */}
                  {selectedPageDetails.page.discovered_links.length > 0 && (
                    <div className="site-audit-details-section">
                      <h4 className="site-audit-section-heading">
                        Discovered Outlinks ({selectedPageDetails.page.discovered_links.length})
                      </h4>
                      <div
                        style={{
                          maxHeight: '140px',
                          overflowY: 'auto',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '4px',
                          fontSize: '12px',
                          fontFamily: 'ui-monospace, monospace',
                          color: 'var(--text-secondary)',
                        }}
                      >
                        {selectedPageDetails.page.discovered_links.map((link, i) => (
                          <div key={i} style={{ wordBreak: 'break-all' }}>
                            → {link}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Raw HTTP Headers (Collapsible) */}
                  {Object.keys(selectedPageDetails.page.headers).length > 0 && (
                    <details className="site-audit-headers-details">
                      <summary>
                        HTTP Response Headers ({Object.keys(selectedPageDetails.page.headers).length})
                      </summary>
                      <table className="site-audit-headers-table">
                        <tbody>
                          {Object.entries(selectedPageDetails.page.headers).map(([k, v]) => (
                            <tr key={k}>
                              <td>{k}</td>
                              <td>{v}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </details>
                  )}
                </>
              ) : null}
            </div>
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
