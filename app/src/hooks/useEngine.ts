/**
 * React Engine Lifecycle & Telemetry Hook for SEO TOP AUDIT.
 *
 * Manages the connection to the supervised Python desktop bridge,
 * guarantees single-flight idempotent database initialization across
 * React StrictMode mount/unmount/remount cycles, and provides reactive
 * real-time crawl telemetry and audit controls.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  cancelAudit as apiCancelAudit,
  deleteAuditRun as apiDeleteAuditRun,
  deleteProject as apiDeleteProject,
  exportData as apiExportData,
  generateReport as apiGenerateReport,
  getAuditDetails as apiGetAuditDetails,
  getPageDetails as apiGetPageDetails,
  getSystemStatus as defaultGetSystemStatus,
  initEngine as defaultInitEngine,
  isReportGeneratedEvent,
  isSystemStatusEvent,
  listAuditRuns as apiListAuditRuns,
  listIssues as apiListIssues,
  listLinks as apiListLinks,
  listPages as apiListPages,
  listProjects as apiListProjects,
  openExportFile as apiOpenExportFile,
  openReportFile as apiOpenReportFile,
  pauseAudit as apiPauseAudit,
  resumeAudit as apiResumeAudit,
  startAudit as apiStartAudit,
  subscribeToEngineEvents as defaultSubscribeToEngineEvents,
} from '../api/engine.ts';
import type {
  AuditRunDetailsData,
  AuditRunSummary,
  CancelAuditAck,
  CrawlConfig,
  DeleteAuditRunAck,
  DeleteProjectAck,
  EngineErrorEvent,
  EngineEvent,
  ExportDataAck,
  ExportDataOptions,
  FinishedEvent,
  GenerateReportAck,
  GetAuditDetailsAck,
  GetPageDetailsAck,
  IssueItemRecord,
  LinkItemRecord,
  ListAuditRunsAck,
  ListAuditRunsData,
  ListIssuesAck,
  ListIssuesData,
  ListIssuesOptions,
  ListLinksAck,
  ListLinksData,
  ListLinksOptions,
  ListPagesAck,
  ListPagesData,
  ListPagesOptions,
  ListProjectsAck,
  ListProjectsData,
  PageDetailsData,
  PageItemRecord,
  PauseAuditAck,
  ProgressEvent,
  ProjectSummary,
  ReadyEvent,
  ReportGeneratedEvent,
  ReportLanguage,
  ReportType,
  ResumeAuditAck,
  StartAuditAck,
  SystemStatusData,
} from '../api/engine.ts';

// ---------------------------------------------------------------------------
// Module-Level Single-Flight Initialization
// ---------------------------------------------------------------------------
// Under React 18 & 19 <StrictMode>, components mount, unmount immediately,
// and remount in development mode. Caching the in-flight initialization promise
// at the module level guarantees that initEngine() is invoked exactly once
// and never races or triggers duplicate migrations.

let initPromise: Promise<ReadyEvent> | null = null;

/**
 * Returns the current module-level initialization promise, if any.
 */
export function getEngineInitPromise(): Promise<ReadyEvent> | null {
  return initPromise;
}

/**
 * Invalidate the module-level initialization cache (e.g. on process termination
 * or explicit retry after failure).
 */
export function resetEngineInitPromise(): void {
  initPromise = null;
}

/**
 * Guarantees single-flight idempotent engine initialization.
 * If initialization is already in flight or succeeded, returns the existing promise.
 * If initialization rejects, clears the cache so subsequent attempts can retry.
 */
export function ensureEngineInitialized(
  customDbPath?: string,
  initFn: (path?: string) => Promise<ReadyEvent> = defaultInitEngine
): Promise<ReadyEvent> {
  if (!initPromise) {
    initPromise = initFn(customDbPath).catch((err: unknown) => {
      initPromise = null;
      throw err;
    });
  }
  return initPromise;
}

// ---------------------------------------------------------------------------
// Report Buffer Helper & Constants
// ---------------------------------------------------------------------------

export const MAX_EARLY_REPORT_BUFFER_SIZE = 20;

export function setBoundedEarlyEntry<K, V>(
  map: Map<K, V>,
  key: K,
  value: V,
  maxSize = MAX_EARLY_REPORT_BUFFER_SIZE
): void {
  if (map.size >= maxSize && !map.has(key)) {
    const oldestKey = map.keys().next().value;
    if (oldestKey !== undefined) {
      map.delete(oldestKey);
    }
  }
  map.set(key, value);
}

// ---------------------------------------------------------------------------
// Hook Types
// ---------------------------------------------------------------------------

export type EngineInitStatus = 'uninitialized' | 'initializing' | 'ready' | 'error';

export interface UseEngineOptions {
  customDbPath?: string;
  autoInit?: boolean;
  /** Internal test overrides */
  _testOverrides?: {
    initEngine?: (dbPath?: string) => Promise<ReadyEvent>;
    getSystemStatus?: typeof defaultGetSystemStatus;
    subscribeToEngineEvents?: typeof defaultSubscribeToEngineEvents;
    startAudit?: typeof apiStartAudit;
    cancelAudit?: typeof apiCancelAudit;
    pauseAudit?: typeof apiPauseAudit;
    resumeAudit?: typeof apiResumeAudit;
    listProjects?: typeof apiListProjects;
    listAuditRuns?: typeof apiListAuditRuns;
    getAuditDetails?: typeof apiGetAuditDetails;
    listPages?: typeof apiListPages;
    listIssues?: typeof apiListIssues;
    getPageDetails?: typeof apiGetPageDetails;
    listLinks?: typeof apiListLinks;
    generateReport?: typeof apiGenerateReport;
    openReportFile?: typeof apiOpenReportFile;
    exportData?: typeof apiExportData;
    openExportFile?: typeof apiOpenExportFile;
    deleteProject?: typeof apiDeleteProject;
    deleteAuditRun?: typeof apiDeleteAuditRun;
  };
}

export interface UseEngineReturn {
  // Initialization State
  initStatus: EngineInitStatus;
  initError: string | null;
  dbPath: string | null;

  // Environment & Storage Status
  systemStatus: SystemStatusData | null;

  // Active Audit State
  isAuditRunning: boolean;
  isAuditPaused: boolean;
  activeAuditId: string | null;
  crawlProgress: ProgressEvent | null;

  // Terminal & Error State
  latestFinishedAudit: FinishedEvent | null;
  latestError: EngineErrorEvent | null;

  // Projects State
  projects: ProjectSummary[];
  projectsCount: number;
  projectsData: ListProjectsData | null;
  isLoadingProjects: boolean;
  projectsError: string | null;

  // Audit History State
  auditRuns: AuditRunSummary[];
  auditRunsCount: number;
  totalAuditRuns: number;
  auditRunsTotal: number;
  auditRunsData: ListAuditRunsData | null;
  isLoadingAuditRuns: boolean;
  auditRunsError: string | null;

  // Selected Audit Details State
  selectedAuditDetails: AuditRunDetailsData | null;
  auditDetails: AuditRunDetailsData | null;
  isLoadingAuditDetails: boolean;
  auditDetailsError: string | null;

  // Site Audit Pages State
  pages: PageItemRecord[];
  pagesCount: number;
  pagesData: ListPagesData | null;
  isLoadingPages: boolean;
  pagesError: string | null;

  // Site Audit Issues State
  issues: IssueItemRecord[];
  issuesCount: number;
  issuesData: ListIssuesData | null;
  isLoadingIssues: boolean;
  issuesError: string | null;

  // Selected Page Details State
  selectedPageDetails: PageDetailsData | null;
  pageDetails: PageDetailsData | null;
  isLoadingPageDetails: boolean;
  pageDetailsError: string | null;

  // Site Audit Links State
  links: LinkItemRecord[];
  linksCount: number;
  linksData: ListLinksData | null;
  isLoadingLinks: boolean;
  linksError: string | null;

  // Report Generation State
  isGeneratingReport: boolean;
  generatingAuditId: string | null;
  latestReportAck: GenerateReportAck | null;
  latestGeneratedReport: ReportGeneratedEvent | null;
  reportError: string | null;

  // Actions
  startAudit: (
    seedUrl: string,
    projectId?: string,
    config?: CrawlConfig
  ) => Promise<StartAuditAck>;
  cancelAudit: (auditRunId?: string) => Promise<CancelAuditAck>;
  pauseAudit: (auditRunId?: string) => Promise<PauseAuditAck>;
  resumeAudit: (auditRunId?: string) => Promise<ResumeAuditAck>;
  refreshStatus: () => Promise<void>;

  // Read Query Actions
  loadProjects: (limit?: number, offset?: number) => Promise<ListProjectsAck>;
  loadAuditRuns: (
    projectId?: string,
    limit?: number,
    offset?: number
  ) => Promise<ListAuditRunsAck>;
  loadAuditDetails: (auditRunId: string) => Promise<GetAuditDetailsAck>;
  clearAuditDetails: () => void;

  // Site Audit Actions
  loadPages: (
    auditRunId: string,
    options?: ListPagesOptions
  ) => Promise<ListPagesAck>;
  clearPages: () => void;
  loadIssues: (
    auditRunId: string,
    options?: ListIssuesOptions
  ) => Promise<ListIssuesAck>;
  clearIssues: () => void;
  loadPageDetails: (
    auditRunId: string,
    pageId: number
  ) => Promise<GetPageDetailsAck>;
  clearPageDetails: () => void;
  loadLinks: (
    auditRunId: string,
    options?: ListLinksOptions
  ) => Promise<ListLinksAck>;
  clearLinks: () => void;
  clearSiteAuditData: () => void;

  // Report Actions
  generateReport: (
    auditRunId: string,
    reportType?: ReportType,
    outputPath?: string,
    language?: ReportLanguage
  ) => Promise<GenerateReportAck>;
  openReport: (path?: string) => Promise<void>;
  clearReportState: () => void;
  exportData: (options: ExportDataOptions) => Promise<ExportDataAck>;
  openExportFile: (path: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<DeleteProjectAck>;
  deleteAuditRun: (auditRunId: string) => Promise<DeleteAuditRunAck>;

  // Query Aliases matching API function names
  listProjects: (limit?: number, offset?: number) => Promise<ListProjectsAck>;
  listAuditRuns: (
    projectId?: string,
    limit?: number,
    offset?: number
  ) => Promise<ListAuditRunsAck>;
  getAuditDetails: (auditRunId: string) => Promise<GetAuditDetailsAck>;
  listPages: (
    auditRunId: string,
    options?: ListPagesOptions
  ) => Promise<ListPagesAck>;
  listIssues: (
    auditRunId: string,
    options?: ListIssuesOptions
  ) => Promise<ListIssuesAck>;
  getPageDetails: (
    auditRunId: string,
    pageId: number
  ) => Promise<GetPageDetailsAck>;
  listLinks: (
    auditRunId: string,
    options?: ListLinksOptions
  ) => Promise<ListLinksAck>;
}

// ---------------------------------------------------------------------------
// Hook Implementation
// ---------------------------------------------------------------------------

export function useEngine(options?: UseEngineOptions): UseEngineReturn {
  const customDbPath = options?.customDbPath;
  const autoInit = options?.autoInit ?? true;
  const initEngineFn = options?._testOverrides?.initEngine ?? defaultInitEngine;
  const getSystemStatusFn = options?._testOverrides?.getSystemStatus ?? defaultGetSystemStatus;
  const subscribeFn = options?._testOverrides?.subscribeToEngineEvents ?? defaultSubscribeToEngineEvents;
  const startAuditFn = options?._testOverrides?.startAudit ?? apiStartAudit;
  const cancelAuditFn = options?._testOverrides?.cancelAudit ?? apiCancelAudit;
  const pauseAuditFn = options?._testOverrides?.pauseAudit ?? apiPauseAudit;
  const resumeAuditFn = options?._testOverrides?.resumeAudit ?? apiResumeAudit;
  const listProjectsFn = options?._testOverrides?.listProjects ?? apiListProjects;
  const listAuditRunsFn = options?._testOverrides?.listAuditRuns ?? apiListAuditRuns;
  const getAuditDetailsFn = options?._testOverrides?.getAuditDetails ?? apiGetAuditDetails;
  const listPagesFn = options?._testOverrides?.listPages ?? apiListPages;
  const listIssuesFn = options?._testOverrides?.listIssues ?? apiListIssues;
  const getPageDetailsFn = options?._testOverrides?.getPageDetails ?? apiGetPageDetails;
  const listLinksFn = options?._testOverrides?.listLinks ?? apiListLinks;
  const generateReportFn = options?._testOverrides?.generateReport ?? apiGenerateReport;
  const openReportFileFn = options?._testOverrides?.openReportFile ?? apiOpenReportFile;
  const exportDataFn = options?._testOverrides?.exportData ?? apiExportData;
  const openExportFileFn = options?._testOverrides?.openExportFile ?? apiOpenExportFile;
  const deleteProjectFn = options?._testOverrides?.deleteProject ?? apiDeleteProject;
  const deleteAuditRunFn = options?._testOverrides?.deleteAuditRun ?? apiDeleteAuditRun;

  const [initStatus, setInitStatus] = useState<EngineInitStatus>(() =>
    autoInit ? 'initializing' : 'uninitialized'
  );
  const [initError, setInitError] = useState<string | null>(null);
  const [dbPath, setDbPath] = useState<string | null>(null);

  const [systemStatus, setSystemStatus] = useState<SystemStatusData | null>(null);
  const [isAuditRunning, setIsAuditRunning] = useState<boolean>(false);
  const [activeAuditId, setActiveAuditId] = useState<string | null>(null);
  const [crawlProgress, setCrawlProgress] = useState<ProgressEvent | null>(null);
  const [latestFinishedAudit, setLatestFinishedAudit] = useState<FinishedEvent | null>(null);
  const [latestError, setLatestError] = useState<EngineErrorEvent | null>(null);

  // Read Query States (Slots 9-17)
  const [projectsData, setProjectsData] = useState<ListProjectsData | null>(null);
  const [isLoadingProjects, setIsLoadingProjects] = useState<boolean>(false);
  const [projectsError, setProjectsError] = useState<string | null>(null);

  const [auditRunsData, setAuditRunsData] = useState<ListAuditRunsData | null>(null);
  const [isLoadingAuditRuns, setIsLoadingAuditRuns] = useState<boolean>(false);
  const [auditRunsError, setAuditRunsError] = useState<string | null>(null);

  const [selectedAuditDetails, setSelectedAuditDetails] = useState<AuditRunDetailsData | null>(null);
  const [isLoadingAuditDetails, setIsLoadingAuditDetails] = useState<boolean>(false);
  const [auditDetailsError, setAuditDetailsError] = useState<string | null>(null);

  // Report Generation States (Slots 18-22)
  const [isGeneratingReport, setIsGeneratingReport] = useState<boolean>(false);
  const [generatingAuditId, setGeneratingAuditId] = useState<string | null>(null);
  const [latestReportAck, setLatestReportAck] = useState<GenerateReportAck | null>(null);
  const [latestGeneratedReport, setLatestGeneratedReport] = useState<ReportGeneratedEvent | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);

  // Site Audit States (Slots 23-31)
  const [pagesData, setPagesData] = useState<ListPagesData | null>(null);
  const [isLoadingPages, setIsLoadingPages] = useState<boolean>(false);
  const [pagesError, setPagesError] = useState<string | null>(null);

  const [issuesData, setIssuesData] = useState<ListIssuesData | null>(null);
  const [isLoadingIssues, setIsLoadingIssues] = useState<boolean>(false);
  const [issuesError, setIssuesError] = useState<string | null>(null);

  const [selectedPageDetails, setSelectedPageDetails] = useState<PageDetailsData | null>(null);
  const [isLoadingPageDetails, setIsLoadingPageDetails] = useState<boolean>(false);
  const [pageDetailsError, setPageDetailsError] = useState<string | null>(null);

  const [linksData, setLinksData] = useState<ListLinksData | null>(null);
  const [isLoadingLinks, setIsLoadingLinks] = useState<boolean>(false);
  const [linksError, setLinksError] = useState<string | null>(null);

  // Crawler Pause/Resume State (Slot 32)
  const [isAuditPaused, setIsAuditPaused] = useState<boolean>(false);

  const isMountedRef = useRef<boolean>(true);
  const effectGenRef = useRef<number>(0);
  const statusRequestIdRef = useRef<number>(0);
  const projectsRequestIdRef = useRef<number>(0);
  const auditRunsRequestIdRef = useRef<number>(0);
  const auditDetailsRequestIdRef = useRef<number>(0);
  const pagesRequestIdRef = useRef<number>(0);
  const issuesRequestIdRef = useRef<number>(0);
  const pageDetailsRequestIdRef = useRef<number>(0);
  const linksRequestIdRef = useRef<number>(0);
  const activeSiteAuditIdRef = useRef<string | null>(null);

  const isGeneratingReportRef = useRef<boolean>(false);
  const generatingAuditIdRef = useRef<string | null>(null);
  const activeReportRequestIdRef = useRef<string | null>(null);
  const reportRequestSeqRef = useRef<number>(0);
  const earlyReportEventsRef = useRef<Map<string, ReportGeneratedEvent>>(new Map());
  const earlyReportErrorsRef = useRef<Map<string, string>>(new Map());

  const updateGeneratingReportState = useCallback((isGenerating: boolean, auditId: string | null) => {
    isGeneratingReportRef.current = isGenerating;
    generatingAuditIdRef.current = auditId;
    setIsGeneratingReport(isGenerating);
    setGeneratingAuditId(auditId);
  }, []);

  const projects = projectsData?.projects ?? [];
  const projectsCount = projectsData?.count ?? 0;

  const auditRuns = auditRunsData?.audit_runs ?? [];
  const auditRunsCount = auditRunsData?.count ?? 0;
  const auditRunsTotal = auditRunsData?.total ?? auditRunsCount;

  const pages = pagesData?.pages ?? [];
  const pagesCount = pagesData?.total ?? 0;

  const issues = issuesData?.issues ?? [];
  const issuesCount = issuesData?.total ?? 0;

  const links = linksData?.items ?? [];
  const linksCount = linksData?.total ?? 0;

  // Synchronize system status from the database.
  // Accepts an optional expected effect generation to prevent stale callbacks
  // from previous StrictMode effect generations or out-of-order responses from
  // overwriting newer state.
  const refreshStatus = useCallback(
    async (expectedGen?: number): Promise<void> => {
      const targetGen = expectedGen ?? effectGenRef.current;
      const reqId = ++statusRequestIdRef.current;

      try {
        const res = await getSystemStatusFn();
        if (!isMountedRef.current) return;
        if (effectGenRef.current !== targetGen) return;
        if (reqId !== statusRequestIdRef.current) return;

        setSystemStatus(res.data);
        if (res.data.active_audit) {
          setIsAuditRunning(res.data.active_audit.is_running);
          if (res.data.active_audit.audit_run_id) {
            setActiveAuditId(res.data.active_audit.audit_run_id);
          }
        }
      } catch (err: unknown) {
        if (!isMountedRef.current) return;
        if (effectGenRef.current !== targetGen) return;
        if (reqId !== statusRequestIdRef.current) return;

        const msg = err instanceof Error ? err.message : String(err);
        console.warn('Failed to refresh system status:', msg);
      }
    },
    [getSystemStatusFn]
  );

  // Handle incoming NDJSON protocol events
  const handleEvent = useCallback(
    (event: EngineEvent, gen?: number) => {
      if (!isMountedRef.current) return;
      if (gen !== undefined && effectGenRef.current !== gen) return;

      switch (event.type) {
        case 'ready':
          setInitStatus('ready');
          setDbPath(event.db_path);
          setInitError(null);
          break;

        case 'progress':
          setCrawlProgress(event);
          setIsAuditRunning(true);
          if (event.audit_run_id) {
            setActiveAuditId(event.audit_run_id);
          }
          break;

        case 'finished':
          setIsAuditRunning(false);
          setIsAuditPaused(false);
          setActiveAuditId(null);
          setLatestFinishedAudit(event);
          // Refresh project and audit counts after completion, preserving the active effect generation
          void refreshStatus(gen);
          break;

        case 'error':
          setLatestError(event);
          if (event.error_code === 'AUDIT_FAILED') {
            setIsAuditRunning(false);
            setIsAuditPaused(false);
            setActiveAuditId(null);
            void refreshStatus(gen);
          } else if (event.error_code === 'REPORT_FAILED') {
            if (activeReportRequestIdRef.current && activeReportRequestIdRef.current === event.request_id) {
              setReportError(event.message);
              updateGeneratingReportState(false, null);
              activeReportRequestIdRef.current = null;
            } else if (event.request_id) {
              setBoundedEarlyEntry(earlyReportErrorsRef.current, event.request_id, event.message);
            }
          }
          break;

        case 'report_generated':
          if (isReportGeneratedEvent(event)) {
            if (activeReportRequestIdRef.current && activeReportRequestIdRef.current === event.request_id) {
              setLatestGeneratedReport(event);
              updateGeneratingReportState(false, null);
              activeReportRequestIdRef.current = null;
            } else if (event.request_id) {
              setBoundedEarlyEntry(earlyReportEventsRef.current, event.request_id, event);
            }
          }
          break;

        case 'process_terminated':
          resetEngineInitPromise();
          setInitStatus('error');
          setInitError('Engine process terminated unexpectedly.');
          setIsAuditRunning(false);
          setActiveAuditId(null);
          break;

        case 'ack':
          if (isSystemStatusEvent(event)) {
            setSystemStatus(event.data);
            if (event.data.active_audit) {
              setIsAuditRunning(event.data.active_audit.is_running);
              if (event.data.active_audit.audit_run_id) {
                setActiveAuditId(event.data.active_audit.audit_run_id);
              }
            }
          }
          break;

        default:
          break;
      }
    },
    [refreshStatus, updateGeneratingReportState]
  );

  // Setup event subscription and engine initialization
  useEffect(() => {
    isMountedRef.current = true;
    const currentGen = ++effectGenRef.current;

    // 1. Subscribe to events FIRST so zero startup telemetry is lost.
    // Guard callback with generation check to prevent stale listeners from updating state.
    const unlisten = subscribeFn((event) => {
      if (!isMountedRef.current || effectGenRef.current !== currentGen) return;
      handleEvent(event, currentGen);
    });

    // 2. Perform single-flight idempotent engine initialization
    if (autoInit) {
      ensureEngineInitialized(customDbPath, initEngineFn)
        .then((readyEvent) => {
          if (!isMountedRef.current || effectGenRef.current !== currentGen) return;
          setInitStatus('ready');
          setDbPath(readyEvent.db_path);
          setInitError(null);

          // 3. Sync initial system status after ready, bound to currentGen
          return refreshStatus(currentGen);
        })
        .catch((err: unknown) => {
          if (!isMountedRef.current || effectGenRef.current !== currentGen) return;
          const msg = err instanceof Error ? err.message : String(err);
          setInitStatus('error');
          setInitError(msg);
        });
    }

    // Cleanup on unmount or StrictMode remount
    return () => {
      isMountedRef.current = false;
      unlisten();
    };
  }, [autoInit, customDbPath, handleEvent, initEngineFn, refreshStatus, subscribeFn]);

  // Launch a new audit run
  const startAudit = useCallback(
    async (
      seedUrl: string,
      projectId?: string,
      config?: CrawlConfig
    ): Promise<StartAuditAck> => {
      const targetGen = effectGenRef.current;
      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setLatestError(null);
        setCrawlProgress(null);
      }
      try {
        const ack = await startAuditFn(seedUrl, projectId, config);
        if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
          setIsAuditRunning(true);
        }
        return ack;
      } catch (err: unknown) {
        if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
          const message = err instanceof Error ? err.message : String(err);
          const errorEvent: EngineErrorEvent = {
            type: 'error',
            request_id: null,
            error_code: 'START_AUDIT_FAILED',
            message,
          };
          setLatestError(errorEvent);
        }
        throw err;
      }
    },
    [startAuditFn]
  );

  // Cancel the active audit run
  const cancelAudit = useCallback(
    async (auditRunId?: string): Promise<CancelAuditAck> => {
      const targetGen = effectGenRef.current;
      try {
        const targetId = auditRunId ?? activeAuditId ?? undefined;
        const ack = await cancelAuditFn(targetId);
        setIsAuditPaused(false);
        return ack;
      } catch (err: unknown) {
        if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
          const message = err instanceof Error ? err.message : String(err);
          const errorEvent: EngineErrorEvent = {
            type: 'error',
            request_id: null,
            error_code: 'CANCEL_AUDIT_FAILED',
            message,
          };
          setLatestError(errorEvent);
        }
        throw err;
      }
    },
    [activeAuditId, cancelAuditFn]
  );

  // Pause the active audit run
  const pauseAudit = useCallback(
    async (auditRunId?: string): Promise<PauseAuditAck> => {
      const targetId = auditRunId ?? activeAuditId ?? undefined;
      const ack = await pauseAuditFn(targetId);
      if (isMountedRef.current) {
        setIsAuditPaused(true);
      }
      return ack;
    },
    [activeAuditId, pauseAuditFn]
  );

  // Resume the active audit run
  const resumeAudit = useCallback(
    async (auditRunId?: string): Promise<ResumeAuditAck> => {
      const targetId = auditRunId ?? activeAuditId ?? undefined;
      const ack = await resumeAuditFn(targetId);
      if (isMountedRef.current) {
        setIsAuditPaused(false);
      }
      return ack;
    },
    [activeAuditId, resumeAuditFn]
  );

  // Load projects with pagination
  const loadProjects = useCallback(
    async (limit?: number, offset?: number): Promise<ListProjectsAck> => {
      const targetGen = effectGenRef.current;
      const reqId = ++projectsRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingProjects(true);
        setProjectsError(null);
      }

      try {
        const ack = await listProjectsFn(limit, offset);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== projectsRequestIdRef.current
        ) {
          return ack;
        }

        setProjectsData(ack.data);
        setIsLoadingProjects(false);
        setProjectsError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === projectsRequestIdRef.current
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setProjectsError(message);
          setIsLoadingProjects(false);
        }
        throw err;
      }
    },
    [listProjectsFn]
  );

  // Load audit runs with optional project filter and pagination
  const loadAuditRuns = useCallback(
    async (
      projectId?: string,
      limit?: number,
      offset?: number
    ): Promise<ListAuditRunsAck> => {
      const targetGen = effectGenRef.current;
      const reqId = ++auditRunsRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingAuditRuns(true);
        setAuditRunsError(null);
      }

      try {
        const ack = await listAuditRunsFn(projectId, limit, offset);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== auditRunsRequestIdRef.current
        ) {
          return ack;
        }

        setAuditRunsData(ack.data);
        setIsLoadingAuditRuns(false);
        setAuditRunsError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === auditRunsRequestIdRef.current
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setAuditRunsError(message);
          setIsLoadingAuditRuns(false);
        }
        throw err;
      }
    },
    [listAuditRunsFn]
  );

  // Load detailed statistics and issue breakdowns for a specific audit run
  const loadAuditDetails = useCallback(
    async (auditRunId: string): Promise<GetAuditDetailsAck> => {
      const targetGen = effectGenRef.current;
      const reqId = ++auditDetailsRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingAuditDetails(true);
        setAuditDetailsError(null);
        setSelectedAuditDetails((prev) =>
          prev?.audit_run.id === auditRunId ? prev : null
        );
      }

      try {
        const ack = await getAuditDetailsFn(auditRunId);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== auditDetailsRequestIdRef.current
        ) {
          return ack;
        }

        setSelectedAuditDetails(ack.data);
        setIsLoadingAuditDetails(false);
        setAuditDetailsError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === auditDetailsRequestIdRef.current
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setAuditDetailsError(message);
          setIsLoadingAuditDetails(false);
        }
        throw err;
      }
    },
    [getAuditDetailsFn]
  );

  // Clear selected audit run details
  const clearAuditDetails = useCallback(() => {
    setSelectedAuditDetails(null);
    setAuditDetailsError(null);
    setIsLoadingAuditDetails(false);
  }, []);

  // Synchronize and validate active site audit identity across domains
  const ensureActiveSiteAudit = useCallback(
    (
      auditRunId: string,
      callerDomain: 'pages' | 'issues' | 'pageDetails' | 'links'
    ) => {
      if (activeSiteAuditIdRef.current === auditRunId) {
        return;
      }
      activeSiteAuditIdRef.current = auditRunId;

      const isMountedAndActive = isMountedRef.current && effectGenRef.current > 0;

      if (callerDomain !== 'pages') {
        pagesRequestIdRef.current += 1;
        if (isMountedAndActive) {
          setPagesData(null);
          setPagesError(null);
          setIsLoadingPages(false);
        }
      }
      if (callerDomain !== 'issues') {
        issuesRequestIdRef.current += 1;
        if (isMountedAndActive) {
          setIssuesData(null);
          setIssuesError(null);
          setIsLoadingIssues(false);
        }
      }
      if (callerDomain !== 'pageDetails') {
        pageDetailsRequestIdRef.current += 1;
        if (isMountedAndActive) {
          setSelectedPageDetails(null);
          setPageDetailsError(null);
          setIsLoadingPageDetails(false);
        }
      }
      if (callerDomain !== 'links') {
        linksRequestIdRef.current += 1;
        if (isMountedAndActive) {
          setLinksData(null);
          setLinksError(null);
          setIsLoadingLinks(false);
        }
      }
    },
    []
  );

  // Load crawled pages for a specific audit run with optional filtering and pagination
  const loadPages = useCallback(
    async (
      auditRunId: string,
      options?: ListPagesOptions
    ): Promise<ListPagesAck> => {
      ensureActiveSiteAudit(auditRunId, 'pages');
      const targetGen = effectGenRef.current;
      const reqId = ++pagesRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingPages(true);
        setPagesError(null);
        setPagesData((prev) =>
          prev?.audit_run_id === auditRunId ? prev : null
        );
      }

      try {
        const ack = await listPagesFn(auditRunId, options);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== pagesRequestIdRef.current ||
          activeSiteAuditIdRef.current !== auditRunId ||
          ack.data.audit_run_id !== auditRunId
        ) {
          return ack;
        }

        setPagesData(ack.data);
        setIsLoadingPages(false);
        setPagesError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === pagesRequestIdRef.current &&
          activeSiteAuditIdRef.current === auditRunId
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setPagesError(message);
          setIsLoadingPages(false);
        }
        throw err;
      }
    },
    [ensureActiveSiteAudit, listPagesFn]
  );

  // Clear pages state
  const clearPages = useCallback(() => {
    pagesRequestIdRef.current += 1;
    setPagesData(null);
    setPagesError(null);
    setIsLoadingPages(false);
  }, []);

  // Load diagnostic issues for a specific audit run with optional filtering and pagination
  const loadIssues = useCallback(
    async (
      auditRunId: string,
      options?: ListIssuesOptions
    ): Promise<ListIssuesAck> => {
      ensureActiveSiteAudit(auditRunId, 'issues');
      const targetGen = effectGenRef.current;
      const reqId = ++issuesRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingIssues(true);
        setIssuesError(null);
        setIssuesData((prev) =>
          prev?.audit_run_id === auditRunId ? prev : null
        );
      }

      try {
        const ack = await listIssuesFn(auditRunId, options);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== issuesRequestIdRef.current ||
          activeSiteAuditIdRef.current !== auditRunId ||
          ack.data.audit_run_id !== auditRunId
        ) {
          return ack;
        }

        setIssuesData(ack.data);
        setIsLoadingIssues(false);
        setIssuesError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === issuesRequestIdRef.current &&
          activeSiteAuditIdRef.current === auditRunId
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setIssuesError(message);
          setIsLoadingIssues(false);
        }
        throw err;
      }
    },
    [ensureActiveSiteAudit, listIssuesFn]
  );

  // Clear issues state
  const clearIssues = useCallback(() => {
    issuesRequestIdRef.current += 1;
    setIssuesData(null);
    setIssuesError(null);
    setIsLoadingIssues(false);
  }, []);

  // Load comprehensive page details including SEO metadata and issue breakdowns
  const loadPageDetails = useCallback(
    async (
      auditRunId: string,
      pageId: number
    ): Promise<GetPageDetailsAck> => {
      ensureActiveSiteAudit(auditRunId, 'pageDetails');
      const targetGen = effectGenRef.current;
      const reqId = ++pageDetailsRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingPageDetails(true);
        setPageDetailsError(null);
        setSelectedPageDetails((prev) =>
          prev && prev.audit_run_id === auditRunId && prev.page_id === pageId ? prev : null
        );
      }

      try {
        const ack = await getPageDetailsFn(auditRunId, pageId);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== pageDetailsRequestIdRef.current ||
          activeSiteAuditIdRef.current !== auditRunId ||
          ack.data.audit_run_id !== auditRunId
        ) {
          return ack;
        }

        setSelectedPageDetails(ack.data);
        setIsLoadingPageDetails(false);
        setPageDetailsError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === pageDetailsRequestIdRef.current &&
          activeSiteAuditIdRef.current === auditRunId
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setPageDetailsError(message);
          setIsLoadingPageDetails(false);
        }
        throw err;
      }
    },
    [ensureActiveSiteAudit, getPageDetailsFn]
  );

  // Clear selected page details
  const clearPageDetails = useCallback(() => {
    pageDetailsRequestIdRef.current += 1;
    setSelectedPageDetails(null);
    setPageDetailsError(null);
    setIsLoadingPageDetails(false);
  }, []);

  // Load paginated link records for a specific audit run with optional filtering
  const loadLinks = useCallback(
    async (
      auditRunId: string,
      options?: ListLinksOptions
    ): Promise<ListLinksAck> => {
      ensureActiveSiteAudit(auditRunId, 'links');
      const targetGen = effectGenRef.current;
      const reqId = ++linksRequestIdRef.current;

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        setIsLoadingLinks(true);
        setLinksError(null);
        setLinksData((prev) =>
          prev?.audit_run_id === auditRunId ? prev : null
        );
      }

      try {
        const ack = await listLinksFn(auditRunId, options);
        if (
          !isMountedRef.current ||
          effectGenRef.current !== targetGen ||
          reqId !== linksRequestIdRef.current ||
          activeSiteAuditIdRef.current !== auditRunId ||
          ack.data.audit_run_id !== auditRunId
        ) {
          return ack;
        }

        setLinksData(ack.data);
        setIsLoadingLinks(false);
        setLinksError(null);
        return ack;
      } catch (err: unknown) {
        if (
          isMountedRef.current &&
          targetGen > 0 &&
          effectGenRef.current === targetGen &&
          reqId === linksRequestIdRef.current &&
          activeSiteAuditIdRef.current === auditRunId
        ) {
          const message = err instanceof Error ? err.message : String(err);
          setLinksError(message);
          setIsLoadingLinks(false);
        }
        throw err;
      }
    },
    [ensureActiveSiteAudit, listLinksFn]
  );

  // Clear links state
  const clearLinks = useCallback(() => {
    linksRequestIdRef.current += 1;
    setLinksData(null);
    setLinksError(null);
    setIsLoadingLinks(false);
  }, []);

  // Clear all Site Audit data (pages, issues, page details, links)
  const clearSiteAuditData = useCallback(() => {
    activeSiteAuditIdRef.current = null;
    pagesRequestIdRef.current += 1;
    issuesRequestIdRef.current += 1;
    pageDetailsRequestIdRef.current += 1;
    linksRequestIdRef.current += 1;
    setPagesData(null);
    setPagesError(null);
    setIsLoadingPages(false);
    setIssuesData(null);
    setIssuesError(null);
    setIsLoadingIssues(false);
    setSelectedPageDetails(null);
    setPageDetailsError(null);
    setIsLoadingPageDetails(false);
    setLinksData(null);
    setLinksError(null);
    setIsLoadingLinks(false);
  }, []);

  // Generate a report for a specific audit run
  const generateReport = useCallback(
    async (
      auditRunId: string,
      reportType?: ReportType,
      outputPath?: string,
      language?: ReportLanguage
    ): Promise<GenerateReportAck> => {
      if (isGeneratingReportRef.current) {
        throw new Error('CONCURRENT_REPORT_REQUEST: Report generation already in progress');
      }

      const targetGen = effectGenRef.current;
      reportRequestSeqRef.current += 1;

      // Reset active correlation and clear stale early entries from previous sessions
      activeReportRequestIdRef.current = null;
      earlyReportEventsRef.current.clear();
      earlyReportErrorsRef.current.clear();

      if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
        updateGeneratingReportState(true, auditRunId);
        setReportError(null);
        setLatestGeneratedReport(null);
      }

      try {
        const ack = await generateReportFn(auditRunId, reportType, outputPath, language);

        if (!isMountedRef.current || effectGenRef.current !== targetGen) {
          return ack;
        }

        setLatestReportAck(ack);

        // Check if an asynchronous event or error arrived early
        const earlyEvent = earlyReportEventsRef.current.get(ack.request_id);
        if (earlyEvent) {
          earlyReportEventsRef.current.delete(ack.request_id);
          setLatestGeneratedReport(earlyEvent);
          updateGeneratingReportState(false, null);
          activeReportRequestIdRef.current = null;
        } else {
          const earlyError = earlyReportErrorsRef.current.get(ack.request_id);
          if (earlyError) {
            earlyReportErrorsRef.current.delete(ack.request_id);
            setReportError(earlyError);
            updateGeneratingReportState(false, null);
            activeReportRequestIdRef.current = null;
          } else {
            activeReportRequestIdRef.current = ack.request_id;
          }
        }

        return ack;
      } catch (err: unknown) {
        if (isMountedRef.current && targetGen > 0 && effectGenRef.current === targetGen) {
          const message = err instanceof Error ? err.message : String(err);
          setReportError(message);
          updateGeneratingReportState(false, null);
          activeReportRequestIdRef.current = null;
        }
        throw err;
      }
    },
    [generateReportFn, updateGeneratingReportState]
  );

  // Open a generated report file using desktop launcher
  const openReport = useCallback(
    async (path?: string): Promise<void> => {
      const targetPath =
        path !== undefined
          ? path.trim()
          : (latestGeneratedReport?.output_path ?? '');
      await openReportFileFn(targetPath);
    },
    [latestGeneratedReport?.output_path, openReportFileFn]
  );

  // Clear report generation state
  const clearReportState = useCallback(() => {
    updateGeneratingReportState(false, null);
    activeReportRequestIdRef.current = null;
    earlyReportEventsRef.current.clear();
    earlyReportErrorsRef.current.clear();
    setLatestReportAck(null);
    setLatestGeneratedReport(null);
    setReportError(null);
  }, [updateGeneratingReportState]);

  // Export dataset to CSV or TSV file
  const exportData = useCallback(
    async (opts: ExportDataOptions): Promise<ExportDataAck> => {
      return exportDataFn(opts);
    },
    [exportDataFn]
  );

  // Open exported file using desktop launcher
  const openExportFile = useCallback(
    async (path: string): Promise<void> => {
      return openExportFileFn(path);
    },
    [openExportFileFn]
  );

  // Delete project and cascade delete all its audit runs
  const deleteProject = useCallback(
    async (projectId: string): Promise<DeleteProjectAck> => {
      const ack = await deleteProjectFn(projectId);
      void loadProjects();
      void refreshStatus();
      return ack;
    },
    [deleteProjectFn, loadProjects, refreshStatus]
  );

  // Delete individual audit run and cascade delete its crawl data
  const deleteAuditRun = useCallback(
    async (auditRunId: string): Promise<DeleteAuditRunAck> => {
      const ack = await deleteAuditRunFn(auditRunId);
      void loadAuditRuns();
      void loadProjects();
      void refreshStatus();
      return ack;
    },
    [deleteAuditRunFn, loadAuditRuns, loadProjects, refreshStatus]
  );

  return {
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
    projectsData,
    isLoadingProjects,
    projectsError,
    auditRuns,
    auditRunsCount,
    totalAuditRuns: auditRunsTotal,
    auditRunsTotal,
    auditRunsData,
    isLoadingAuditRuns,
    auditRunsError,
    selectedAuditDetails,
    auditDetails: selectedAuditDetails,
    isLoadingAuditDetails,
    auditDetailsError,
    pages,
    pagesCount,
    pagesData,
    isLoadingPages,
    pagesError,
    issues,
    issuesCount,
    issuesData,
    isLoadingIssues,
    issuesError,
    selectedPageDetails,
    pageDetails: selectedPageDetails,
    isLoadingPageDetails,
    pageDetailsError,
    links,
    linksCount,
    linksData,
    isLoadingLinks,
    linksError,
    isGeneratingReport,
    generatingAuditId,
    latestReportAck,
    latestGeneratedReport,
    reportError,
    startAudit,
    cancelAudit,
    pauseAudit,
    resumeAudit,
    refreshStatus,
    loadProjects,
    loadAuditRuns,
    loadAuditDetails,
    clearAuditDetails,
    loadPages,
    clearPages,
    loadIssues,
    clearIssues,
    loadPageDetails,
    clearPageDetails,
    loadLinks,
    clearLinks,
    clearSiteAuditData,
    generateReport,
    openReport,
    clearReportState,
    exportData,
    openExportFile,
    deleteProject,
    deleteAuditRun,
    listProjects: loadProjects,
    listAuditRuns: loadAuditRuns,
    getAuditDetails: loadAuditDetails,
    listPages: loadPages,
    listIssues: loadIssues,
    getPageDetails: loadPageDetails,
    listLinks: loadLinks,
  };
}
