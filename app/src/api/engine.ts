/**
 * Typed React Engine API Client for SEO TOP AUDIT.
 *
 * Provides a type-safe interface to the Tauri IPC commands and real-time
 * NDJSON event stream emitted by the supervised Python desktop bridge.
 */

import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import type { UnlistenFn } from '@tauri-apps/api/event';

export type { UnlistenFn };

// ---------------------------------------------------------------------------
// Crawl Configuration Model
// ---------------------------------------------------------------------------

export interface CrawlConfig {
  max_pages?: number;
  max_depth?: number;
  timeout?: number;
  concurrency?: number;
  user_agent?: string;
  allow_subdomains?: boolean;
  respect_robots_txt?: boolean;
  request_delay?: number;
  crawl_non_html?: boolean;
  verify_ssl?: boolean;
  excluded_patterns?: string[];
  discover_sitemaps?: boolean;
  unlimited_pages?: boolean;
  max_retries?: number;
  strip_tracking?: boolean;
  avoid_url_traps?: boolean;
  render_js?: boolean;
  max_js_renders?: number;
  target_country?: string | null;
  target_language?: string | null;
  auth_username?: string | null;
  auth_password?: string | null;
  cookies?: string | null;
  custom_headers?: Record<string, string>;
  list_mode_urls?: string[];
}

// ---------------------------------------------------------------------------
// Engine Protocol Events & Payloads
// ---------------------------------------------------------------------------

export interface ReadyEvent {
  type: 'ready';
  request_id: string;
  db_path: string;
  recovered_audits: number;
  protocol_version: string;
}

export interface ActiveAuditInfo {
  audit_run_id: string | null;
  is_running: boolean;
}

export interface SystemStatusData {
  initialized: boolean;
  db_path: string | null;
  protocol_version: string;
  active_audit: ActiveAuditInfo | null;
  projects_count?: number | null;
  completed_audits_count?: number | null;
}

export interface AckEvent {
  type: 'ack';
  request_id: string;
  action: string;
  status: string;
  audit_run_id?: string;
  data?: unknown;
}

export interface StartAuditAck extends AckEvent {
  action: 'start_audit';
  status: 'starting';
}

export interface CancelAuditAck extends AckEvent {
  action: 'cancel_audit';
  status: 'cancelling';
  audit_run_id?: string;
}

export interface PauseAuditAck extends AckEvent {
  action: 'pause_audit';
  status: 'paused';
  audit_run_id?: string;
}

export interface ResumeAuditAck extends AckEvent {
  action: 'resume_audit';
  status: 'resumed';
  audit_run_id?: string;
}

export interface SystemStatusEvent extends AckEvent {
  action: 'get_system_status';
  status: 'ok';
  data: SystemStatusData;
}

export interface ProgressEvent {
  type: 'progress';
  request_id: string;
  audit_run_id: string | null;
  crawled_count: number;
  current_url: string | null;
  status_code: number | null;
  response_time_ms: number | null;
  success: boolean;
}

export interface AnalysisProgressEvent {
  type: 'analysis_progress';
  request_id?: string;
  audit_run_id?: string;
  rule?: string;
  issues_count?: number;
}

export type AuditStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'max_pages_reached'
  | 'cancelled'
  | 'failed'
  | 'interrupted';

export interface FinishedEvent {
  type: 'finished';
  request_id: string;
  audit_run_id: string | null;
  project_id?: string | null;
  status: AuditStatus;
  pages_crawled: number;
  discovered_count: number;
  errors_count: number;
  errors?: string[];
  error_message?: string | null;
  health_score: number | null;
  analysis_failed?: boolean;
  analysis_error?: string | null;
  rule_errors?: Record<string, string>;
  rule_errors_count?: number;
}

export type ReportType = 'client' | 'developer';

export interface ReportGeneratedEvent {
  type: 'report_generated';
  request_id: string;
  audit_run_id: string;
  report_type: ReportType;
  output_path: string;
  page_count: number;
  domain: string;
}

// ---------------------------------------------------------------------------
// Project & Audit History Models
// ---------------------------------------------------------------------------

export interface ProjectInfo {
  id: string;
  name: string;
  domain: string;
  created_at: string;
  updated_at: string;
  settings: Record<string, unknown>;
}

export interface ProjectSummary extends ProjectInfo {
  audit_count: number;
}

export interface ListProjectsData {
  projects: ProjectSummary[];
  count: number;
}

export interface ListProjectsAck extends AckEvent {
  action: 'list_projects';
  status: 'ok';
  data: ListProjectsData;
}

export interface AuditRunSummary {
  id: string;
  project_id: string;
  seed_url: string;
  status: AuditStatus;
  started_at: string;
  completed_at: string | null;
  stats: Record<string, unknown>;
  pages_crawled: number;
  discovered_count: number;
  errors_count: number;
}

export interface ListAuditRunsData {
  audit_runs: AuditRunSummary[];
  count: number;
  total?: number;
  limit?: number;
  offset?: number;
}

export interface ListAuditRunsAck extends AckEvent {
  action: 'list_audit_runs';
  status: 'ok';
  data: ListAuditRunsData;
}

export interface AuditRunRecord {
  id: string;
  project_id: string;
  seed_url: string;
  status: AuditStatus;
  started_at: string;
  completed_at: string | null;
  config: CrawlConfig | Record<string, unknown>;
  stats: Record<string, unknown>;
  errors: string[];
  discovered_urls_count: number;
  discovered_urls_complete?: boolean;
}

export interface LinksCountSummary {
  total: number;
  internal: number;
  external: number;
}

export interface IssuesSeveritySummary {
  critical: number;
  warning: number;
  info: number;
}

export interface IssuesCountSummary {
  total: number;
  by_severity: IssuesSeveritySummary;
  by_category: Record<string, number>;
}

export interface SiteArtifactSummary {
  artifact_type: string;
  url: string;
  status_code: number | null;
  content_type: string;
  parsed: Record<string, unknown>;
  fetched_at: string;
}

export interface AuditRunDetailsData {
  audit_run: AuditRunRecord;
  project: ProjectInfo | null;
  pages_count: number;
  health_score?: number | null;
  links_count: LinksCountSummary;
  issues_count: IssuesCountSummary;
  site_artifacts?: SiteArtifactSummary[];
}

export interface GetAuditDetailsAck extends AckEvent {
  action: 'get_audit_details';
  status: 'ok';
  audit_run_id: string;
  data: AuditRunDetailsData;
}

export interface GenerateReportAck extends AckEvent {
  action: 'generate_report';
  status: 'generating';
  audit_run_id: string;
}

export type ExportDatasetType = 'pages' | 'links' | 'issues' | 'workbook';
export type ExportFileFormat = 'csv' | 'tsv' | 'json' | 'xlsx' | 'html';

export interface ExportDataOptions {
  auditRunId: string;
  datasetType: ExportDatasetType;
  fileFormat?: ExportFileFormat;
  outputPath?: string;
  filters?: Record<string, unknown>;
}

export interface ExportDataResult {
  file_path: string;
  filename: string;
  dataset_type: ExportDatasetType;
  file_format: ExportFileFormat;
  row_count: number;
  file_size_bytes: number;
  generated_at: string;
}

export interface ExportDataAck extends AckEvent {
  action: 'export_data';
  status: 'ok';
  audit_run_id: string;
  data: ExportDataResult;
}

// ---------------------------------------------------------------------------
// Crawl Comparison Models
// ---------------------------------------------------------------------------

export type ComparisonExportFormat = 'json' | 'csv' | 'pdf';

export type ComparisonComparabilityStatus =
  | 'comparable'
  | 'cross_mode'
  | 'partial_rendering'
  | 'mixed_ruleset'
  | 'unverified_ruleset';

export type ComparisonIssueClassification =
  | 'VERIFIED_FIXED'
  | 'POSSIBLY_FIXED'
  | 'NEW'
  | 'POSSIBLY_NEW'
  | 'PERSISTENT';

export interface ComparisonComparability {
  status: ComparisonComparabilityStatus;
  is_mode_compatible: boolean;
  is_ruleset_compatible: boolean;
  is_fully_comparable: boolean;
  reasons: string[];
  previous_mode: string;
  current_mode: string;
  previous_rendered_pages: number;
  previous_fallback_pages: number;
  current_rendered_pages: number;
  current_fallback_pages: number;
  previous_ruleset_version: string | null;
  current_ruleset_version: string | null;
}

export interface ComparisonRunSummary {
  id: string;
  domain: string;
  seed_url: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  crawl_mode: string;
  rendered_pages?: number;
  fallback_pages?: number;
  ruleset_version?: string | null;
  pages_crawled: number;
  health_score: number | null;
  total_issues: number;
  critical_issues: number;
  warning_issues: number;
  info_issues: number;
}

export interface ComparisonPageSnapshot {
  url: string;
  final_url: string;
  normalized_url: string;
  status_code: number | null;
  title: string;
  meta_description: string;
  h1: string;
  h1_count: number;
  canonical_url: string;
  robots_directives: string;
  indexability: string;
  indexability_status: string;
  word_count: number;
  internal_inlinks: number;
  internal_outlinks: number;
  structured_data_count: number;
  structured_data_types: string[];
}

export interface ComparisonPageDiff {
  url: string;
  normalized_url: string;
  change_type: 'new' | 'removed' | 'changed' | 'unchanged';
  changed_fields: string[];
  previous: ComparisonPageSnapshot | null;
  current: ComparisonPageSnapshot | null;
  word_count_delta: number;
  internal_inlinks_delta: number;
  internal_outlinks_delta: number;
}

export interface ComparisonIssueDiff {
  change_type: 'fixed' | 'new' | 'persistent';
  classification: ComparisonIssueClassification;
  is_uncertain: boolean;
  certainty_reason: string;
  code: string;
  name: string;
  category: string;
  severity: string;
  url: string;
  previous_url?: string;
  current_url?: string;
  previous_value?: string;
  current_value?: string;
  applicable_rule?: string;
  rule_threshold?: string;
  validation_status?: 'satisfied' | 'violated' | 'unverified';
  previous_evidence: string;
  current_evidence: string;
  explanation: string;
}

export interface ComparisonResult {
  domain: string;
  comparability: ComparisonComparability;
  previous_run: ComparisonRunSummary;
  current_run: ComparisonRunSummary;
  health_score: {
    previous: number | null;
    current: number | null;
    delta_points: number | null;
    direction: 'improved' | 'regressed' | 'unchanged' | 'unavailable';
    display_direction: 'improved' | 'regressed' | 'unchanged' | 'unavailable' | 'not_comparable';
    mode_compatible: boolean;
    is_comparable: boolean;
    warning: string | null;
  };
  summary: {
    new_pages: number;
    removed_pages: number;
    changed_pages: number;
    unchanged_pages: number;
    fixed_issues: number;
    new_issues: number;
    persistent_issues: number;
    confirmed_fixed_issues: number;
    verified_fixed_issues?: number;
    reclassified_persistent_issues?: number;
    possibly_fixed_issues: number;
    confirmed_new_issues: number;
    possibly_new_issues: number;
    uncertain_issues: number;
    total_compared_pages: number;
    total_compared_issues: number;
  };
  pages: ComparisonPageDiff[];
  issues: ComparisonIssueDiff[];
}

export interface CompareAuditRunsAck extends AckEvent {
  action: 'compare_audit_runs';
  status: 'ok';
  audit_run_id: string;
  data: ComparisonResult;
}

export interface ExportComparisonData {
  output_path: string;
  format: ComparisonExportFormat;
  file_size_bytes: number;
}

export interface ExportComparisonAck extends AckEvent {
  action: 'export_comparison';
  status: 'ok';
  audit_run_id: string;
  data: ExportComparisonData;
}

export interface DeleteProjectData {
  deleted: boolean;
  project_id: string;
}

export interface DeleteProjectAck extends AckEvent {
  action: 'delete_project';
  status: 'ok';
  data: DeleteProjectData;
}

export interface DeleteAuditRunData {
  deleted: boolean;
  audit_run_id: string;
}

export interface DeleteAuditRunAck extends AckEvent {
  action: 'delete_audit_run';
  status: 'ok';
  data: DeleteAuditRunData;
}

// ---------------------------------------------------------------------------
// Site Audit Models (Pages, Issues, Page Details)
// ---------------------------------------------------------------------------

export interface PageItemRecord {
  id: number | null;
  audit_run_id: string;
  url: string;
  final_url: string;
  status_code: number | null;
  depth: number;
  content_type: string;
  response_time_ms: number;
  content_length: number;
  success: boolean;
  is_html: boolean;
  is_redirect: boolean;
  redirect_count: number;
  error: string | null;
  error_type: string | null;
  crawled_at: string;
}

export interface ListPagesOptions {
  limit?: number;
  offset?: number;
  statusCode?: number;
  search?: string;
}

export interface ListPagesData {
  audit_run_id: string;
  pages: PageItemRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface ListPagesAck extends AckEvent {
  action: 'list_pages';
  status: 'ok';
  audit_run_id: string;
  data: ListPagesData;
}

export type IssueSeverity = 'critical' | 'warning' | 'info';

export interface IssueItemRecord {
  id: number | null;
  audit_run_id: string;
  page_id: number | null;
  code: string;
  category: string;
  severity: IssueSeverity | string;
  message: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ListIssuesOptions {
  limit?: number;
  offset?: number;
  category?: string;
  severity?: IssueSeverity | string;
  pageId?: number;
}

export interface ListIssuesData {
  audit_run_id: string;
  issues: IssueItemRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface ListIssuesAck extends AckEvent {
  action: 'list_issues';
  status: 'ok';
  audit_run_id: string;
  data: ListIssuesData;
}

export interface PageRecordFull extends PageItemRecord {
  headers: Record<string, string>;
  redirect_history: Array<Record<string, unknown>>;
  discovered_links: string[];
}

export interface PageSeoMetadataRecord {
  page_id: number;
  audit_run_id: string;
  title: string | null;
  titles: string[];
  meta_description: string | null;
  meta_descriptions: string[];
  canonical_url: string | null;
  canonical_urls: string[];
  headings: Array<Record<string, unknown>>;
  h1_count: number;
  h2_count: number;
  h3_count: number;
  meta_robots: string[];
  robots_directives: string[];
  images: Array<Record<string, unknown>>;
  images_count: number;
  images_missing_alt_count: number;
  images_empty_alt_count: number;
  hreflangs: Array<Record<string, unknown>>;
  open_graph: Record<string, string>;
  twitter_card: Record<string, string>;
  lang: string | null;
  charset: string | null;
  viewport: string | null;
  base_href: string | null;
  text_content: string;
  word_count: number;
  text_sample: string;
}

export interface PageLinksCountSummary {
  inlinks: number;
  outlinks: number;
}

export interface PageDetailsData {
  audit_run_id: string;
  page_id: number;
  page: PageRecordFull;
  seo_metadata: PageSeoMetadataRecord | null;
  issues: IssueItemRecord[];
  inlinks_count: number;
  outlinks_count: number;
  links_count: PageLinksCountSummary;
}

export interface GetPageDetailsAck extends AckEvent {
  action: 'get_page_details';
  status: 'ok';
  audit_run_id: string;
  data: PageDetailsData;
}

// ---------------------------------------------------------------------------
// Link Explorer Models
// ---------------------------------------------------------------------------

export interface LinkItemRecord {
  id: number;
  audit_run_id: string;
  source_page_id: number;
  source_url: string;
  target_page_id: number | null;
  url: string;
  target_url: string;
  raw_href: string;
  anchor_text: string;
  rel: string | null;
  target_attr: string | null;
  is_internal: boolean;
  is_nofollow: boolean;
  is_sponsored: boolean;
  is_ugc: boolean;
  target_status_code: number | null;
  target_final_url: string | null;
}

export interface ListLinksOptions {
  limit?: number;
  offset?: number;
  sourcePageId?: number;
  targetPageId?: number;
  isInternal?: boolean;
  isNofollow?: boolean;
  isSponsored?: boolean;
  isUgc?: boolean;
  search?: string;
}

export interface ListLinksData {
  audit_run_id: string;
  items: LinkItemRecord[];
  links?: LinkItemRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface ListLinksAck extends AckEvent {
  action: 'list_links';
  status: 'ok';
  audit_run_id: string;
  data: ListLinksData;
}

export interface EngineErrorEvent {
  type: 'error';
  request_id: string | null;
  error_code: string;
  message: string;
  audit_run_id?: string;
}

export interface ProcessTerminatedEvent {
  type: 'process_terminated';
}

export type EngineEvent =
  | ReadyEvent
  | AckEvent
  | StartAuditAck
  | CancelAuditAck
  | GenerateReportAck
  | SystemStatusEvent
  | ListProjectsAck
  | ListAuditRunsAck
  | GetAuditDetailsAck
  | ListPagesAck
  | ListIssuesAck
  | GetPageDetailsAck
  | ListLinksAck
  | ExportDataAck
  | CompareAuditRunsAck
  | ExportComparisonAck
  | DeleteProjectAck
  | DeleteAuditRunAck
  | ProgressEvent
  | AnalysisProgressEvent
  | FinishedEvent
  | ReportGeneratedEvent
  | EngineErrorEvent
  | ProcessTerminatedEvent;

// ---------------------------------------------------------------------------
// Type Guards
// ---------------------------------------------------------------------------

/**
 * Type guard to check if an EngineEvent is a SystemStatusEvent.
 */
export function isSystemStatusEvent(event: EngineEvent): event is SystemStatusEvent {
  return event.type === 'ack' && (event as AckEvent).action === 'get_system_status';
}

/**
 * Type guard to check if an EngineEvent is a StartAuditAck.
 */
export function isStartAuditAck(event: EngineEvent): event is StartAuditAck {
  return event.type === 'ack' && (event as AckEvent).action === 'start_audit';
}

/**
 * Type guard to check if an EngineEvent is a CancelAuditAck.
 */
export function isCancelAuditAck(event: EngineEvent): event is CancelAuditAck {
  return event.type === 'ack' && (event as AckEvent).action === 'cancel_audit';
}

/**
 * Type guard to check if an EngineEvent is a ListProjectsAck.
 */
export function isListProjectsAck(event: EngineEvent): event is ListProjectsAck {
  return event.type === 'ack' && (event as AckEvent).action === 'list_projects';
}

/**
 * Type guard to check if an EngineEvent is a ListAuditRunsAck.
 */
export function isListAuditRunsAck(event: EngineEvent): event is ListAuditRunsAck {
  return event.type === 'ack' && (event as AckEvent).action === 'list_audit_runs';
}

/**
 * Type guard to check if an EngineEvent is a GetAuditDetailsAck.
 */
export function isGetAuditDetailsAck(event: EngineEvent): event is GetAuditDetailsAck {
  return event.type === 'ack' && (event as AckEvent).action === 'get_audit_details';
}

/**
 * Type guard to check if an EngineEvent is a ListPagesAck.
 */
export function isListPagesAck(event: EngineEvent): event is ListPagesAck {
  return event.type === 'ack' && (event as AckEvent).action === 'list_pages';
}

/**
 * Type guard to check if an EngineEvent is a ListIssuesAck.
 */
export function isListIssuesAck(event: EngineEvent): event is ListIssuesAck {
  return event.type === 'ack' && (event as AckEvent).action === 'list_issues';
}

/**
 * Type guard to check if an EngineEvent is a GetPageDetailsAck.
 */
export function isGetPageDetailsAck(event: EngineEvent): event is GetPageDetailsAck {
  return event.type === 'ack' && (event as AckEvent).action === 'get_page_details';
}

/**
 * Type guard to check if an EngineEvent is a ListLinksAck.
 */
export function isListLinksAck(event: EngineEvent): event is ListLinksAck {
  return event.type === 'ack' && (event as AckEvent).action === 'list_links';
}

/**
 * Type guard to check if an EngineEvent is a GenerateReportAck.
 */
export function isGenerateReportAck(event: EngineEvent): event is GenerateReportAck {
  return event.type === 'ack' && (event as AckEvent).action === 'generate_report';
}

/**
 * Type guard to check if an EngineEvent is an ExportDataAck.
 */
export function isExportDataAck(event: EngineEvent): event is ExportDataAck {
  return (
    event.type === 'ack' &&
    (event as AckEvent).action === 'export_data' &&
    (event as AckEvent).status === 'ok' &&
    typeof (event as AckEvent).data === 'object' &&
    (event as AckEvent).data !== null &&
    'file_path' in ((event as AckEvent).data as Record<string, unknown>) &&
    'row_count' in ((event as AckEvent).data as Record<string, unknown>)
  );
}

/**
 * Type guard to check if an EngineEvent is a DeleteProjectAck.
 */
export function isDeleteProjectAck(event: EngineEvent): event is DeleteProjectAck {
  return (
    event.type === 'ack' &&
    (event as AckEvent).action === 'delete_project' &&
    (event as AckEvent).status === 'ok' &&
    typeof (event as AckEvent).data === 'object' &&
    (event as AckEvent).data !== null &&
    'deleted' in ((event as AckEvent).data as Record<string, unknown>)
  );
}

/**
 * Type guard to check if an EngineEvent is a DeleteAuditRunAck.
 */
export function isDeleteAuditRunAck(event: EngineEvent): event is DeleteAuditRunAck {
  return (
    event.type === 'ack' &&
    (event as AckEvent).action === 'delete_audit_run' &&
    (event as AckEvent).status === 'ok' &&
    typeof (event as AckEvent).data === 'object' &&
    (event as AckEvent).data !== null &&
    'deleted' in ((event as AckEvent).data as Record<string, unknown>)
  );
}

/**
 * Type guard to check if an unknown value is a valid ReportGeneratedEvent.
 */
export function isReportGeneratedEvent(value: unknown): value is ReportGeneratedEvent {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    candidate.type === 'report_generated' &&
    typeof candidate.request_id === 'string' &&
    candidate.request_id.length > 0 &&
    typeof candidate.audit_run_id === 'string' &&
    candidate.audit_run_id.length > 0 &&
    (candidate.report_type === 'client' || candidate.report_type === 'developer') &&
    typeof candidate.output_path === 'string' &&
    candidate.output_path.length > 0 &&
    typeof candidate.page_count === 'number' &&
    !Number.isNaN(candidate.page_count) &&
    typeof candidate.domain === 'string'
  );
}

// ---------------------------------------------------------------------------
// Typed Command Wrappers (@tauri-apps/api/core)
// ---------------------------------------------------------------------------

/**
 * Initializes the SQLite database, applies pending schema migrations,
 * and recovers any interrupted audits from previous sessions.
 *
 * @param dbPath Optional path to the SQLite database file. If omitted, the native
 *               Windows %LOCALAPPDATA%\com.seoaudit.desktop\seo_audit.db is resolved.
 * @returns ReadyEvent containing initialization details.
 */
export async function initEngine(dbPath?: string): Promise<ReadyEvent> {
  const args = dbPath !== undefined && dbPath.trim().length > 0 ? { dbPath } : {};
  return invoke<ReadyEvent>('init_engine', args);
}

/**
 * Queries current engine state, database initialization status,
 * active audit run state, and project counts.
 *
 * @returns SystemStatusEvent containing status data.
 */
export async function getSystemStatus(): Promise<SystemStatusEvent> {
  return invoke<SystemStatusEvent>('get_system_status');
}

/**
 * Starts a new crawl and SEO analysis run in a background worker thread.
 *
 * @param seedUrl The initial URL to begin crawling.
 * @param projectId Optional target project ID (created/inferred from domain if omitted).
 * @param config Optional crawler configuration overrides.
 * @returns StartAuditAck confirming audit launch initiation.
 */
export async function startAudit(
  seedUrl: string,
  projectId?: string,
  config?: CrawlConfig
): Promise<StartAuditAck> {
  const args: Record<string, unknown> = { seedUrl };
  if (projectId !== undefined) {
    args.projectId = projectId;
  }
  if (config !== undefined) {
    args.config = config;
  }
  return invoke<StartAuditAck>('start_audit', args);
}

/**
 * Requests cancellation of the currently active audit.
 *
 * @param auditRunId Optional audit run ID to cancel (fails if mismatched).
 * @returns CancelAuditAck confirming cancellation has been requested.
 */
export async function cancelAudit(auditRunId?: string): Promise<CancelAuditAck> {
  const args: Record<string, unknown> = {};
  if (auditRunId !== undefined) {
    args.auditRunId = auditRunId;
  }
  return invoke<CancelAuditAck>('cancel_audit', args);
}

/**
 * Requests pause of the currently active audit.
 *
 * @param auditRunId Optional audit run ID to pause.
 * @returns PauseAuditAck confirming pause has been requested.
 */
export async function pauseAudit(auditRunId?: string): Promise<PauseAuditAck> {
  const args: Record<string, unknown> = {};
  if (auditRunId !== undefined) {
    args.auditRunId = auditRunId;
  }
  return invoke<PauseAuditAck>('pause_audit', args);
}

/**
 * Requests resumption of the currently paused audit.
 *
 * @param auditRunId Optional audit run ID to resume.
 * @returns ResumeAuditAck confirming resumption has been requested.
 */
export async function resumeAudit(auditRunId?: string): Promise<ResumeAuditAck> {
  const args: Record<string, unknown> = {};
  if (auditRunId !== undefined) {
    args.auditRunId = auditRunId;
  }
  return invoke<ResumeAuditAck>('resume_audit', args);
}

/**
 * Lists projects stored in the SQLite database with pagination.
 *
 * @param limit Optional maximum number of projects to return.
 * @param offset Optional offset for pagination.
 * @returns ListProjectsAck containing projects array and total count.
 */
export async function listProjects(
  limit?: number,
  offset?: number
): Promise<ListProjectsAck> {
  const args: Record<string, unknown> = {};
  if (limit !== undefined) {
    args.limit = limit;
  }
  if (offset !== undefined) {
    args.offset = offset;
  }
  return invoke<ListProjectsAck>('list_projects', args);
}

/**
 * Lists audit runs across all projects or filtered by a specific project ID, with pagination.
 *
 * @param projectId Optional project ID to filter audit runs.
 * @param limit Optional maximum number of audit runs to return.
 * @param offset Optional offset for pagination.
 * @returns ListAuditRunsAck containing audit runs array and total count.
 */
export async function listAuditRuns(
  projectId?: string,
  limit?: number,
  offset?: number
): Promise<ListAuditRunsAck> {
  const args: Record<string, unknown> = {};
  if (projectId !== undefined) {
    args.projectId = projectId;
  }
  if (limit !== undefined) {
    args.limit = limit;
  }
  if (offset !== undefined) {
    args.offset = offset;
  }
  return invoke<ListAuditRunsAck>('list_audit_runs', args);
}

/**
 * Retrieves detailed audit metadata, crawl statistics, page count,
 * link counts, and issue breakdowns for a specific audit run.
 *
 * @param auditRunId The unique identifier of the audit run.
 * @returns GetAuditDetailsAck containing the full audit run details.
 */
export async function getAuditDetails(
  auditRunId: string
): Promise<GetAuditDetailsAck> {
  return invoke<GetAuditDetailsAck>('get_audit_details', { auditRunId });
}

/**
 * Retrieves paginated crawled page records for a specific audit run with optional filtering.
 *
 * @param auditRunId The unique identifier of the target audit run.
 * @param options Optional pagination (limit, offset) and filter (statusCode, search) parameters.
 * @returns ListPagesAck containing the pages array, pagination metadata, and total count.
 */
export async function listPages(
  auditRunId: string,
  options?: ListPagesOptions
): Promise<ListPagesAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  const args: Record<string, unknown> = {
    auditRunId: trimmedId,
  };

  if (options) {
    if (options.limit !== undefined) {
      args.limit = options.limit;
    }
    if (options.offset !== undefined) {
      args.offset = options.offset;
    }
    if (options.statusCode !== undefined) {
      args.statusCode = options.statusCode;
    }
    if (options.search !== undefined) {
      const trimmedSearch = options.search.trim();
      if (trimmedSearch.length > 0) {
        args.search = trimmedSearch;
      }
    }
  }

  return invoke<ListPagesAck>('list_pages', args);
}

/**
 * Retrieves paginated diagnostic issues for a specific audit run with optional filtering.
 *
 * @param auditRunId The unique identifier of the target audit run.
 * @param options Optional pagination (limit, offset) and filter (category, severity, pageId) parameters.
 * @returns ListIssuesAck containing the issues array, pagination metadata, and total count.
 */
export async function listIssues(
  auditRunId: string,
  options?: ListIssuesOptions
): Promise<ListIssuesAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  const args: Record<string, unknown> = {
    auditRunId: trimmedId,
  };

  if (options) {
    if (options.limit !== undefined) {
      args.limit = options.limit;
    }
    if (options.offset !== undefined) {
      args.offset = options.offset;
    }
    if (options.category !== undefined) {
      const trimmedCategory = options.category.trim();
      if (trimmedCategory.length > 0 && trimmedCategory.toLowerCase() !== 'all') {
        args.category = trimmedCategory;
      }
    }
    if (options.severity !== undefined) {
      const trimmedSeverity = options.severity.trim();
      if (trimmedSeverity.length > 0 && trimmedSeverity.toLowerCase() !== 'all') {
        args.severity = trimmedSeverity;
      }
    }
    if (options.pageId !== undefined) {
      args.pageId = options.pageId;
    }
  }

  return invoke<ListIssuesAck>('list_issues', args);
}

/**
 * Retrieves comprehensive page details including crawled page attributes,
 * extracted on-page SEO metadata, page-specific issues, and inlink/outlink counts.
 *
 * @param auditRunId The unique identifier of the audit run.
 * @param pageId The positive integer identifier of the target page.
 * @returns GetPageDetailsAck containing complete page details.
 */
export async function getPageDetails(
  auditRunId: string,
  pageId: number
): Promise<GetPageDetailsAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  if (typeof pageId !== 'number' || Number.isNaN(pageId) || !Number.isInteger(pageId) || pageId <= 0) {
    throw new Error('INVALID_PARAMETER: pageId must be a positive integer');
  }

  return invoke<GetPageDetailsAck>('get_page_details', {
    auditRunId: trimmedId,
    pageId,
  });
}

/**
 * Retrieves paginated link records for a specific audit run with optional filtering.
 *
 * @param auditRunId The unique identifier of the target audit run.
 * @param options Optional pagination (limit, offset) and filter (sourcePageId, targetPageId,
 *                isInternal, isNofollow, isSponsored, isUgc, search) parameters.
 * @returns ListLinksAck containing the items array, pagination metadata, and total count.
 */
export async function listLinks(
  auditRunId: string,
  options?: ListLinksOptions
): Promise<ListLinksAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  const args: Record<string, unknown> = {
    auditRunId: trimmedId,
  };

  if (options) {
    if (options.limit !== undefined) {
      if (
        typeof options.limit !== 'number' ||
        Number.isNaN(options.limit) ||
        !Number.isInteger(options.limit) ||
        options.limit < 1 ||
        options.limit > 200
      ) {
        throw new Error('INVALID_PARAMETER: limit must be an integer between 1 and 200');
      }
      args.limit = options.limit;
    }

    if (options.offset !== undefined) {
      if (
        typeof options.offset !== 'number' ||
        Number.isNaN(options.offset) ||
        !Number.isInteger(options.offset) ||
        options.offset < 0
      ) {
        throw new Error('INVALID_PARAMETER: offset must be a non-negative integer');
      }
      args.offset = options.offset;
    }

    if (options.sourcePageId !== undefined) {
      if (
        typeof options.sourcePageId !== 'number' ||
        Number.isNaN(options.sourcePageId) ||
        !Number.isInteger(options.sourcePageId) ||
        options.sourcePageId <= 0
      ) {
        throw new Error('INVALID_PARAMETER: sourcePageId must be a positive integer');
      }
      args.sourcePageId = options.sourcePageId;
    }

    if (options.targetPageId !== undefined) {
      if (
        typeof options.targetPageId !== 'number' ||
        Number.isNaN(options.targetPageId) ||
        !Number.isInteger(options.targetPageId) ||
        options.targetPageId <= 0
      ) {
        throw new Error('INVALID_PARAMETER: targetPageId must be a positive integer');
      }
      args.targetPageId = options.targetPageId;
    }

    if (options.isInternal !== undefined) {
      if (typeof options.isInternal !== 'boolean') {
        throw new Error('INVALID_PARAMETER: isInternal must be a boolean');
      }
      args.isInternal = options.isInternal;
    }

    if (options.isNofollow !== undefined) {
      if (typeof options.isNofollow !== 'boolean') {
        throw new Error('INVALID_PARAMETER: isNofollow must be a boolean');
      }
      args.isNofollow = options.isNofollow;
    }

    if (options.isSponsored !== undefined) {
      if (typeof options.isSponsored !== 'boolean') {
        throw new Error('INVALID_PARAMETER: isSponsored must be a boolean');
      }
      args.isSponsored = options.isSponsored;
    }

    if (options.isUgc !== undefined) {
      if (typeof options.isUgc !== 'boolean') {
        throw new Error('INVALID_PARAMETER: isUgc must be a boolean');
      }
      args.isUgc = options.isUgc;
    }

    if (options.search !== undefined) {
      const trimmedSearch = options.search.trim();
      if (trimmedSearch.length > 0) {
        args.search = trimmedSearch;
      }
    }
  }

  return invoke<ListLinksAck>('list_links', args);
}

export type ReportLanguage = 'en' | 'fr' | 'ar';

/**
 * Initiates generation of an executive Client or technical Developer PDF report
 * for an audit run in a background worker thread.
 *
 * @param auditRunId Unique identifier of the target audit run.
 * @param reportType Optional report type ('client' or 'developer'). Defaults to 'client' on the engine.
 * @param outputPath Optional custom file destination path for the generated PDF.
 * @param language Optional PDF report language ('en', 'fr', or 'ar'). Defaults to 'en'.
 * @returns GenerateReportAck confirming report generation initiation.
 */
export async function generateReport(
  auditRunId: string,
  reportType?: ReportType,
  outputPath?: string,
  language?: ReportLanguage
): Promise<GenerateReportAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  const args: Record<string, unknown> = {
    auditRunId: trimmedId,
  };

  if (reportType !== undefined) {
    args.reportType = reportType;
  }

  if (outputPath !== undefined) {
    const trimmedPath = outputPath.trim();
    if (trimmedPath.length > 0) {
      args.outputPath = trimmedPath;
    }
  }

  if (language !== undefined) {
    args.language = language;
  }

  return invoke<GenerateReportAck>('generate_report', args);
}

/**
 * Opens a generated report file using the host operating system's default viewer.
 *
 * @param path The filesystem path to the report PDF.
 * @returns Promise that resolves once the OS launcher command has executed.
 */
export async function openReportFile(path: string): Promise<void> {
  const trimmedPath = path.trim();
  if (trimmedPath.length === 0) {
    throw new Error('INVALID_PATH: Report path cannot be empty');
  }

  return invoke<void>('open_report_file', { path: trimmedPath });
}

/**
 * Opens a native Save File dialog to save a generated PDF report to a chosen location.
 * Returns the destination path, or null if the user cancelled.
 */
export async function saveReportFile(
  sourcePath: string,
  suggestedName?: string
): Promise<string | null> {
  const trimmedPath = sourcePath.trim();
  if (trimmedPath.length === 0) {
    throw new Error('INVALID_PATH: Report path cannot be empty');
  }
  const args: Record<string, unknown> = { sourcePath: trimmedPath };
  if (suggestedName && suggestedName.trim().length > 0) {
    args.suggestedName = suggestedName.trim();
  }
  return invoke<string | null>('save_report_file', args);
}

/**
 * Exports complete dataset (pages, links, issues) to CSV or TSV on disk.
 *
 * @param options Export configuration including auditRunId, datasetType, format, outputPath, and filters.
 * @returns Promise resolving with ExportDataAck containing file path and row count statistics.
 */
export async function exportData(
  options: ExportDataOptions
): Promise<ExportDataAck> {
  const { auditRunId, datasetType, fileFormat = 'csv', outputPath, filters } = options;
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }

  const cleanDatasetType = datasetType.trim().toLowerCase() as ExportDatasetType;
  if (!['pages', 'links', 'issues', 'workbook'].includes(cleanDatasetType)) {
    throw new Error(
      `INVALID_PARAMETER: datasetType must be 'pages', 'links', 'issues', or 'workbook', got '${datasetType}'`
    );
  }

  const cleanFormat = (fileFormat || 'csv').trim().toLowerCase() as ExportFileFormat;
  if (!['csv', 'tsv', 'json', 'xlsx', 'html'].includes(cleanFormat)) {
    throw new Error(
      `INVALID_PARAMETER: fileFormat must be 'csv', 'tsv', 'json', 'xlsx', or 'html', got '${fileFormat}'`
    );
  }

  const args: Record<string, unknown> = {
    auditRunId: trimmedId,
    datasetType: cleanDatasetType,
    fileFormat: cleanFormat,
  };

  if (outputPath !== undefined) {
    const trimmedPath = outputPath.trim();
    if (trimmedPath.length > 0) {
      args.outputPath = trimmedPath;
    }
  }

  if (filters && typeof filters === 'object' && Object.keys(filters).length > 0) {
    args.filters = filters;
  }

  return invoke<ExportDataAck>('export_data', args);
}

export const openExportFile = openReportFile;

/**
 * Deletes a project and cascade deletes all its associated audit runs and crawl data.
 *
 * @param projectId UUID string of the project to delete.
 * @returns Promise resolving with DeleteProjectAck.
 */
export async function deleteProject(projectId: string): Promise<DeleteProjectAck> {
  const trimmedId = projectId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: projectId cannot be empty');
  }
  return invoke<DeleteProjectAck>('delete_project', { projectId: trimmedId });
}

/**
 * Deletes an individual audit run and cascade deletes all its crawl data.
 *
 * @param auditRunId UUID string of the audit run to delete.
 * @returns Promise resolving with DeleteAuditRunAck.
 */
export async function deleteAuditRun(auditRunId: string): Promise<DeleteAuditRunAck> {
  const trimmedId = auditRunId.trim();
  if (trimmedId.length === 0) {
    throw new Error('MISSING_FIELD: auditRunId cannot be empty');
  }
  return invoke<DeleteAuditRunAck>('delete_audit_run', { auditRunId: trimmedId });
}

/**
 * Compares two persisted audit runs read-only and returns structured page & issue diffs.
 */
export async function compareAuditRuns(
  previousRunId: string,
  currentRunId: string,
  allowCrossDomain = false
): Promise<CompareAuditRunsAck> {
  const prev = previousRunId.trim();
  const curr = currentRunId.trim();
  if (!prev || !curr) {
    throw new Error('MISSING_FIELD: Both previousRunId and currentRunId are required');
  }
  if (prev === curr) {
    throw new Error('SAME_AUDIT_RUN: Cannot compare a crawl run with itself');
  }
  return invoke<CompareAuditRunsAck>('compare_audit_runs', {
    previousRunId: prev,
    currentRunId: curr,
    allowCrossDomain,
  });
}

/**
 * Exports a crawl comparison between two audit runs to JSON, CSV, or PDF.
 */
export async function exportComparison(
  previousRunId: string,
  currentRunId: string,
  format: ComparisonExportFormat,
  outputPath?: string
): Promise<ExportComparisonAck> {
  const prev = previousRunId.trim();
  const curr = currentRunId.trim();
  if (!prev || !curr) {
    throw new Error('MISSING_FIELD: Both previousRunId and currentRunId are required');
  }
  if (prev === curr) {
    throw new Error('SAME_AUDIT_RUN: Cannot compare a crawl run with itself');
  }
  const cleanFormat = format.trim().toLowerCase() as ComparisonExportFormat;
  if (!['json', 'csv', 'pdf'].includes(cleanFormat)) {
    throw new Error(
      `INVALID_PARAMETER: format must be 'json', 'csv', or 'pdf', got '${format}'`
    );
  }
  const args: Record<string, unknown> = {
    previousRunId: prev,
    currentRunId: curr,
    format: cleanFormat,
  };
  if (outputPath && outputPath.trim().length > 0) {
    args.outputPath = outputPath.trim();
  }
  return invoke<ExportComparisonAck>('export_comparison', args);
}

// ---------------------------------------------------------------------------
// Typed Subscription Helper (@tauri-apps/api/event)
// ---------------------------------------------------------------------------

/**
 * Subscribes to the "engine-event" stream emitted by the Tauri supervisor.
 *
 * Starts asynchronous event listener registration internally and returns an
 * UnlistenFn synchronously for idiomatic use in React useEffect cleanups.
 * If teardown occurs before listener registration resolves, the resolved
 * listener is torn down immediately and subsequent callbacks are prevented.
 *
 * @param callback Handler invoked whenever a typed EngineEvent is emitted.
 * @returns Synchronous UnlistenFn that tears down the subscription.
 */
export function subscribeToEngineEvents(
  callback: (event: EngineEvent) => void
): UnlistenFn {
  let isCleanedUp = false;
  let rawUnlisten: UnlistenFn | null = null;

  listen<EngineEvent>('engine-event', (event) => {
    if (!isCleanedUp) {
      callback(event.payload);
    }
  })
    .then((unlisten) => {
      if (isCleanedUp) {
        unlisten();
      } else {
        rawUnlisten = unlisten;
      }
    })
    .catch((err: unknown) => {
      console.error('Failed to subscribe to engine-event:', err);
    });

  return () => {
    isCleanedUp = true;
    if (rawUnlisten) {
      rawUnlisten();
      rawUnlisten = null;
    }
  };
}

// ---------------------------------------------------------------------------
// Intelligence Suite API Client (Phases 06-14)
// ---------------------------------------------------------------------------

export interface KeywordMetrics {
  search_volume: number | null;
  keyword_difficulty: number | null;
  competition: number | null;
  cpc: number | null;
  trend: number[];
  source: string;
  availability_status: 'verified_external' | 'imported_provider' | 'local_estimate' | 'unavailable';
  confidence: 'high' | 'medium' | 'low' | 'none';
  fetched_at: string | null;
}

export interface KeywordItem {
  id?: number;
  term: string;
  normalized_term: string;
  origin: string;
  extractor: string;
  source_fields: string[];
  page_urls: string[];
  page_count: number;
  frequency: number;
  relevance_score: number;
  cluster: string;
  intent: string;
  country: string | null;
  language: string | null;
  is_cannibalized: boolean;
  metrics: KeywordMetrics;
}

export interface DiscoverKeywordsResult {
  audit_run_id: string;
  country: string | null;
  language: string | null;
  extractor: string;
  pages_analyzed: number;
  total_keywords: number;
  cannibalized_count: number;
  missing_seed_count: number;
  intent_distribution: Record<string, number>;
  clusters_count: number;
  provenance_note: string;
  items: KeywordItem[];
}

export function unwrapAckData<T>(response: unknown): T {
  if (
    response !== null &&
    typeof response === 'object' &&
    'type' in response &&
    (response as { type?: unknown }).type === 'ack' &&
    'data' in response
  ) {
    return (response as { data: T }).data;
  }
  return response as T;
}

export async function discoverKeywords(params: {
  auditRunId: string;
  seedKeywords?: string[];
  country?: string;
  language?: string;
  maxKeywords?: number;
  persist?: boolean;
}): Promise<DiscoverKeywordsResult> {
  const res = await invoke<unknown>('discover_keywords', {
    auditRunId: params.auditRunId.trim(),
    seedKeywords: params.seedKeywords,
    country: params.country,
    language: params.language,
    maxKeywords: params.maxKeywords,
    persist: params.persist ?? true,
  });
  return unwrapAckData<DiscoverKeywordsResult>(res);
}

export async function listKeywords(params: {
  auditRunId: string;
  search?: string;
  intent?: string;
  origin?: string;
  cluster?: string;
  cannibalizedOnly?: boolean;
  limit?: number;
  offset?: number;
}): Promise<{ audit_run_id: string; total: number; items: KeywordItem[] }> {
  const res = await invoke<unknown>('list_keywords', {
    auditRunId: params.auditRunId.trim(),
    search: params.search,
    intent: params.intent,
    origin: params.origin,
    cluster: params.cluster,
    cannibalizedOnly: params.cannibalizedOnly,
    limit: params.limit ?? 200,
    offset: params.offset ?? 0,
  });
  return unwrapAckData<{ audit_run_id: string; total: number; items: KeywordItem[] }>(res);
}

export async function exportKeywords(
  auditRunId: string,
  format: 'csv' | 'json' | 'xlsx',
  outputPath?: string
): Promise<{ output_path: string; format: string; file_size_bytes: number }> {
  const res = await invoke<unknown>('export_keywords', {
    auditRunId: auditRunId.trim(),
    format,
    outputPath,
  });
  return unwrapAckData<{ output_path: string; format: string; file_size_bytes: number }>(res);
}

export async function analyzeSerp(
  projectId: string,
  targetDomain: string,
  keyword?: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('analyze_serp', {
    projectId: projectId.trim(),
    targetDomain: targetDomain.trim(),
    keyword,
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function computeOrganicVisibility(
  auditRunId: string,
  targetDomain: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('compute_organic_visibility', {
    auditRunId: auditRunId.trim(),
    targetDomain: targetDomain.trim(),
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function addCompetitor(
  projectId: string,
  domain: string,
  auditRunId?: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('add_competitor', {
    projectId: projectId.trim(),
    domain: domain.trim(),
    auditRunId,
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function analyzeCompetitors(
  projectId: string,
  auditRunId: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('analyze_competitors', {
    projectId: projectId.trim(),
    auditRunId: auditRunId.trim(),
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function analyzeKeywordGap(
  projectId: string,
  auditRunId: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('analyze_keyword_gap', {
    projectId: projectId.trim(),
    auditRunId: auditRunId.trim(),
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function analyzeBacklinks(
  projectId: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('analyze_backlinks', {
    projectId: projectId.trim(),
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function buildSeoStrategy(
  auditRunId: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('build_seo_strategy', {
    auditRunId: auditRunId.trim(),
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function optimizePageContent(
  auditRunId: string,
  pageId: number,
  targetKeyword?: string
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('optimize_page_content', {
    auditRunId: auditRunId.trim(),
    pageId,
    targetKeyword,
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

export async function checkOllamaStatus(
  baseUrl?: string
): Promise<{ available: boolean; base_url: string; models: string[]; error?: string }> {
  const res = await invoke<unknown>('check_ollama_status', { baseUrl });
  return unwrapAckData<{ available: boolean; base_url: string; models: string[]; error?: string }>(res);
}

export async function importKeywordMetrics(params: {
  auditRunId: string;
  records: Array<Record<string, unknown>>;
  source?: string;
  country?: string;
  language?: string;
}): Promise<{ audit_run_id: string; imported_metrics: number; created_keywords: number; source: string }> {
  const res = await invoke<unknown>('import_keyword_metrics', {
    auditRunId: params.auditRunId.trim(),
    records: params.records,
    source: params.source,
    country: params.country,
    language: params.language,
  });
  return unwrapAckData<{ audit_run_id: string; imported_metrics: number; created_keywords: number; source: string }>(res);
}

export async function importSerpSnapshots(params: {
  projectId: string;
  snapshots: Array<Record<string, unknown>>;
  auditRunId?: string;
  source?: string;
}): Promise<{ project_id: string; inserted_snapshots: number; source: string }> {
  const res = await invoke<unknown>('import_serp_snapshots', {
    projectId: params.projectId.trim(),
    snapshots: params.snapshots,
    auditRunId: params.auditRunId,
    source: params.source,
  });
  return unwrapAckData<{ project_id: string; inserted_snapshots: number; source: string }>(res);
}

export async function importBacklinks(params: {
  projectId: string;
  records: Array<Record<string, unknown>>;
  source?: string;
}): Promise<{ project_id: string; imported_backlinks: number; source: string }> {
  const res = await invoke<unknown>('import_backlinks', {
    projectId: params.projectId.trim(),
    records: params.records,
    source: params.source,
  });
  return unwrapAckData<{ project_id: string; imported_backlinks: number; source: string }>(res);
}

export async function extractPageKeywords(
  auditRunId: string,
  pageId: number,
  maxKeywords?: number
): Promise<Record<string, unknown>> {
  const res = await invoke<unknown>('extract_page_keywords', {
    auditRunId: auditRunId.trim(),
    pageId,
    maxKeywords,
  });
  return unwrapAckData<Record<string, unknown>>(res);
}

// ---------------------------------------------------------------------------
// v2 Pro Suite API Helpers
// ---------------------------------------------------------------------------

export async function callV2Action<T = Record<string, unknown>>(
  action: string,
  payload?: Record<string, unknown>
): Promise<T> {
  const res = await invoke<unknown>('v2_engine_action', {
    action,
    payload: payload ?? {},
  });
  return unwrapAckData<T>(res);
}

export const generateXmlSitemapV2 = (auditRunId: string, onlyIndexable = true) =>
  callV2Action<{
    audit_run_id: string;
    files: string[];
    primary_file: string;
    url_count: number;
    skipped_count: number;
    is_index: boolean;
  }>('generate_xml_sitemap', { audit_run_id: auditRunId, only_indexable: onlyIndexable });

export const detectNearDuplicatesV2 = (auditRunId: string, minSimilarity = 85) =>
  callV2Action<{
    pages_analyzed: number;
    pair_count: number;
    cluster_count: number;
    pairs: Array<{
      url_a: string;
      url_b: string;
      similarity_percent: number;
      hamming_distance: number;
      is_exact: boolean;
    }>;
    clusters: Array<{ cluster_id: number; urls: string[]; size: number }>;
  }>('detect_near_duplicates', { audit_run_id: auditRunId, min_similarity: minSimilarity });

export const computeSegmentationV2 = (
  auditRunId: string,
  segments?: Array<{ name: string; pattern: string; match_type: string }>
) =>
  callV2Action<{
    total_pages: number;
    segment_count: number;
    auto_detected: boolean;
    segments: Array<{
      name: string;
      pattern: string;
      color: string;
      page_count: number;
      share_percent: number;
      status_200: number;
      errors_4xx: number;
      critical_issues: number;
      warning_issues: number;
      health_score: number;
    }>;
  }>('compute_segmentation', { audit_run_id: auditRunId, segments });

export const analyzeSemanticClustersV2 = (auditRunId: string, minSimilarity = 0.35) =>
  callV2Action<{
    pages_analyzed: number;
    pair_count: number;
    cluster_count: number;
    similar_pairs: Array<{
      url_a: string;
      url_b: string;
      similarity: number;
      shared_terms: string[];
    }>;
    clusters: Array<{
      cluster_id: number;
      topic_label: string;
      size: number;
      top_terms: string[];
      urls: string[];
    }>;
  }>('analyze_semantic_clusters', { audit_run_id: auditRunId, min_similarity: minSimilarity });

export const auditSpellingV2 = (auditRunId: string, languagetoolEndpoint?: string) =>
  callV2Action<{
    engine: string;
    pages_checked: number;
    pages_with_issues: number;
    total_issues: number;
    languagetool_error?: string | null;
    findings: Array<{
      url: string;
      title: string;
      issue_count: number;
      issues: Array<{ type: string; message: string; match: string; suggestion: string }>;
    }>;
  }>('audit_spelling', {
    audit_run_id: auditRunId,
    languagetool_endpoint: languagetoolEndpoint || undefined,
  });

export const exportLookerDatasetV2 = (auditRunId: string, format: 'csv' | 'json' = 'csv') =>
  callV2Action<{ file_path: string; row_count: number; format: string }>(
    'export_looker_dataset',
    { audit_run_id: auditRunId, format }
  );

export const listSchedulesV2 = () =>
  callV2Action<{
    schedules: Array<{
      id: string;
      name: string;
      url: string;
      frequency: string;
      enabled: boolean;
      next_run_at: string;
      last_status: string;
    }>;
  }>('list_schedules');

export const addScheduleV2 = (payload: {
  url: string;
  frequency: string;
  name?: string;
  max_pages?: number;
  render_js?: boolean;
  notify_email?: string;
  webhook_url?: string;
}) => callV2Action('add_schedule', payload);

export const removeScheduleV2 = (scheduleId: string) =>
  callV2Action('remove_schedule', { schedule_id: scheduleId });

export const getIntegrationsSettingsV2 = () =>
  callV2Action<Record<string, unknown>>('get_integrations_settings');

export const saveIntegrationsSettingsV2 = (settings: Record<string, unknown>) =>
  callV2Action<Record<string, unknown>>('save_integrations_settings', { settings });

export const disconnectGoogleV2 = () =>
  callV2Action<Record<string, unknown>>('disconnect_google');

export const getGoogleStatusV2 = () =>
  callV2Action<{
    connected: boolean;
    connected_email: string | null;
    ga4: { ready: boolean; property_id: string | null; status: string };
    gsc: { ready: boolean; site_url: string | null; status: string };
    pagespeed: { ready: boolean; api_key_configured: boolean; status: string };
  }>('google_status');

export const runPageSpeedV2 = (url: string, strategy: 'mobile' | 'desktop' = 'mobile') =>
  callV2Action<Record<string, unknown>>('google_pagespeed', { url, strategy });

export const getAiProviderStatusV2 = () =>
  callV2Action<{
    active_provider: string;
    providers: Record<
      string,
      { name: string; configured: boolean; available: boolean; model: string }
    >;
  }>('ai_provider_status');

export const runAiGenerateV2 = (prompt: string, provider?: string) =>
  callV2Action<{ ok: boolean; provider: string; model?: string; text?: string; error?: string }>(
    'ai_generate',
    { prompt, provider }
  );

export const runCustomExtractionV2 = (
  pages: Array<{ url: string; html: string }>,
  rules: Array<{ name: string; extractor_type: string; expression: string; extract_mode?: string }>
) => callV2Action<Record<string, unknown>>('run_custom_extraction', { pages, rules });

export const executeCustomJsV2 = (url: string, script: string) =>
  callV2Action<{ ok: boolean; url: string; result: unknown; error: string | null }>(
    'execute_custom_js',
    { url, script }
  );

export const sendNotificationTestV2 = (channel: 'email' | 'webhook') =>
  callV2Action<{ ok: boolean; error?: string; status_code?: number }>(
    'send_notification_test',
    { channel }
  );

export const getSitebulbParityV2 = (auditRunId: string) =>
  callV2Action<{ available: boolean; parity: Record<string, unknown> | null }>(
    'get_sitebulb_parity_diagnostics',
    { audit_run_id: auditRunId }
  );
