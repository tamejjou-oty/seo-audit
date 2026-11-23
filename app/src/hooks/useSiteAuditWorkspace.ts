import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
  PageDetailsData,
  ListPagesData,
  ListIssuesData,
  ListLinksData,
} from '../api/engine.ts';

export type SiteAuditTab = 'overview' | 'issues' | 'pages' | 'links';

export interface UseSiteAuditWorkspaceProps {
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
  initialAuditRunId?: string | null;
  projectFilterId?: string;
  pageSize?: number;
}

export interface UseSiteAuditWorkspaceReturn {
  // Selected audit
  selectedAuditRunId: string | null;
  selectedAuditRun: AuditRunSummary | null;
  selectAudit: (auditRunId: string) => Promise<void>;
  filteredAuditRuns: AuditRunSummary[];

  // Tabs
  activeTab: SiteAuditTab;
  setActiveTab: (tab: SiteAuditTab) => void;

  // Issues explorer
  severityFilter: string;
  setSeverityFilter: (severity: string) => Promise<void>;
  categoryFilter: string;
  setCategoryFilter: (category: string) => Promise<void>;
  issuesPage: number;
  setIssuesPage: (page: number) => Promise<void>;
  issuesTotalPages: number;
  totalIssuesCount: number;
  resetIssuesFilters: () => Promise<void>;
  setIssuesFilters: (severity: string, category: string, page?: number) => Promise<void>;

  // Crawled pages explorer
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  applySearch: (queryOverride?: string) => Promise<void>;
  statusCodeFilter: number | undefined;
  setStatusCodeFilter: (code: number | undefined) => Promise<void>;
  pagesPage: number;
  setPagesPage: (page: number) => Promise<void>;
  pagesTotalPages: number;
  totalPagesCount: number;

  // Links explorer
  linksSearchQuery: string;
  setLinksSearchQuery: (query: string) => void;
  applyLinksSearch: (queryOverride?: string) => Promise<void>;
  linksIsInternalFilter: boolean | undefined;
  setLinksIsInternalFilter: (isInternal: boolean | undefined) => Promise<void>;
  linksIsNofollowFilter: boolean | undefined;
  setLinksIsNofollowFilter: (isNofollow: boolean | undefined) => Promise<void>;
  linksIsSponsoredFilter: boolean | undefined;
  setLinksIsSponsoredFilter: (isSponsored: boolean | undefined) => Promise<void>;
  linksIsUgcFilter: boolean | undefined;
  setLinksIsUgcFilter: (isUgc: boolean | undefined) => Promise<void>;
  linksSourcePageIdFilter: number | undefined;
  setLinksSourcePageIdFilter: (sourcePageId: number | undefined) => Promise<void>;
  linksTargetPageIdFilter: number | undefined;
  setLinksTargetPageIdFilter: (targetPageId: number | undefined) => Promise<void>;
  linksPage: number;
  setLinksPage: (page: number) => Promise<void>;
  linksTotalPages: number;
  totalLinksCount: number;
  refreshLinks: () => Promise<void>;

  // Page details
  selectedPageId: number | null;
  openPageDetails: (pageId: number) => Promise<void>;
  closePageDetails: () => void;

  // Refresh
  refreshActiveAudit: () => Promise<void>;
}

export function useSiteAuditWorkspace(
  props: UseSiteAuditWorkspaceProps
): UseSiteAuditWorkspaceReturn {
  const {
    auditRuns,
    loadAuditDetails,
    clearAuditDetails,
    pagesData,
    loadPages,
    issuesData,
    loadIssues,
    linksData,
    loadLinks,
    loadPageDetails,
    clearPageDetails,
    clearSiteAuditData,
    initialAuditRunId = null,
    projectFilterId,
    pageSize = 25,
  } = props;

  const filteredAuditRuns = useMemo(() => {
    if (!projectFilterId) return auditRuns;
    return auditRuns.filter((r) => r.project_id === projectFilterId);
  }, [auditRuns, projectFilterId]);

  const [selectedAuditRunId, setSelectedAuditRunId] = useState<string | null>(() => {
    if (initialAuditRunId) return initialAuditRunId;
    const initialRuns = projectFilterId
      ? auditRuns.filter((r) => r.project_id === projectFilterId)
      : auditRuns;
    if (initialRuns.length === 0) return null;
    const eligible =
      initialRuns.find(
        (r) => r.status === 'completed' || r.status === 'max_pages_reached'
      ) ?? initialRuns[0];
    return eligible ? eligible.id : null;
  });
  const [activeTab, setActiveTab] = useState<SiteAuditTab>('overview');
  const [selectedPageId, setSelectedPageId] = useState<number | null>(null);

  // Issues filters & pagination
  const [severityFilter, setSeverityFilterState] = useState<string>('all');
  const [categoryFilter, setCategoryFilterState] = useState<string>('all');
  const [issuesPage, setIssuesPageState] = useState<number>(1);

  // Pages filters & pagination
  const [searchQuery, setSearchQueryState] = useState<string>('');
  const [statusCodeFilter, setStatusCodeFilterState] = useState<number | undefined>(undefined);
  const [pagesPage, setPagesPageState] = useState<number>(1);

  // Links filters & pagination
  const [linksSearchQuery, setLinksSearchQueryState] = useState<string>('');
  const [linksIsInternalFilter, setLinksIsInternalFilterState] = useState<boolean | undefined>(undefined);
  const [linksIsNofollowFilter, setLinksIsNofollowFilterState] = useState<boolean | undefined>(undefined);
  const [linksIsSponsoredFilter, setLinksIsSponsoredFilterState] = useState<boolean | undefined>(undefined);
  const [linksIsUgcFilter, setLinksIsUgcFilterState] = useState<boolean | undefined>(undefined);
  const [linksSourcePageIdFilter, setLinksSourcePageIdFilterState] = useState<number | undefined>(undefined);
  const [linksTargetPageIdFilter, setLinksTargetPageIdFilterState] = useState<number | undefined>(undefined);
  const [linksPage, setLinksPageState] = useState<number>(1);

  // Synchronous refs for filter and pagination state to eliminate race conditions and stale closures
  const severityFilterRef = useRef<string>(severityFilter);
  const categoryFilterRef = useRef<string>(categoryFilter);
  const issuesPageRef = useRef<number>(issuesPage);
  const searchQueryRef = useRef<string>(searchQuery);
  const statusCodeFilterRef = useRef<number | undefined>(statusCodeFilter);
  const pagesPageRef = useRef<number>(pagesPage);
  const linksSearchQueryRef = useRef<string>(linksSearchQuery);
  const linksIsInternalFilterRef = useRef<boolean | undefined>(linksIsInternalFilter);
  const linksIsNofollowFilterRef = useRef<boolean | undefined>(linksIsNofollowFilter);
  const linksIsSponsoredFilterRef = useRef<boolean | undefined>(linksIsSponsoredFilter);
  const linksIsUgcFilterRef = useRef<boolean | undefined>(linksIsUgcFilter);
  const linksSourcePageIdFilterRef = useRef<number | undefined>(linksSourcePageIdFilter);
  const linksTargetPageIdFilterRef = useRef<number | undefined>(linksTargetPageIdFilter);
  const linksPageRef = useRef<number>(linksPage);

  useEffect(() => {
    severityFilterRef.current = severityFilter;
    categoryFilterRef.current = categoryFilter;
    issuesPageRef.current = issuesPage;
    searchQueryRef.current = searchQuery;
    statusCodeFilterRef.current = statusCodeFilter;
    pagesPageRef.current = pagesPage;
    linksSearchQueryRef.current = linksSearchQuery;
    linksIsInternalFilterRef.current = linksIsInternalFilter;
    linksIsNofollowFilterRef.current = linksIsNofollowFilter;
    linksIsSponsoredFilterRef.current = linksIsSponsoredFilter;
    linksIsUgcFilterRef.current = linksIsUgcFilter;
    linksSourcePageIdFilterRef.current = linksSourcePageIdFilter;
    linksTargetPageIdFilterRef.current = linksTargetPageIdFilter;
    linksPageRef.current = linksPage;
  });

  // Resolve active AuditRunSummary
  const selectedAuditRun = useMemo<AuditRunSummary | null>(() => {
    if (!selectedAuditRunId) return null;
    return auditRuns.find((r) => r.id === selectedAuditRunId) ?? null;
  }, [auditRuns, selectedAuditRunId]);

  // Execute initial data fetch for an audit ID
  const fetchAuditData = useCallback(
    async (auditId: string) => {
      const p1 = loadAuditDetails(auditId).catch((err: unknown) => {
        console.warn(`Failed to load audit details for ${auditId}:`, err);
      });
      const p2 = loadPages(auditId, { limit: pageSize, offset: 0 }).catch((err: unknown) => {
        console.warn(`Failed to load pages for ${auditId}:`, err);
      });
      const p3 = loadIssues(auditId, { limit: pageSize, offset: 0 }).catch((err: unknown) => {
        console.warn(`Failed to load issues for ${auditId}:`, err);
      });
      const p4 = loadLinks
        ? loadLinks(auditId, { limit: pageSize, offset: 0 }).catch((err: unknown) => {
            console.warn(`Failed to load links for ${auditId}:`, err);
          })
        : Promise.resolve();

      await Promise.all([p1, p2, p3, p4]);
    },
    [loadAuditDetails, loadPages, loadIssues, loadLinks, pageSize]
  );

  // Initial load on mount or when selectedAuditRunId resolves
  const lastFetchedAuditIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (selectedAuditRunId) {
      if (lastFetchedAuditIdRef.current !== selectedAuditRunId) {
        lastFetchedAuditIdRef.current = selectedAuditRunId;
        void fetchAuditData(selectedAuditRunId);
      }
    } else {
      lastFetchedAuditIdRef.current = null;
    }
  }, [selectedAuditRunId, fetchAuditData]);

  // Select an audit run
  const selectAudit = useCallback(
    async (auditRunId: string): Promise<void> => {
      if (selectedAuditRunId === auditRunId) {
        return;
      }

      // 1. Clear previous audit state
      clearSiteAuditData();
      clearAuditDetails();

      // 2. Reset local filter and pagination states
      setSelectedAuditRunId(auditRunId);
      setSelectedPageId(null);

      severityFilterRef.current = 'all';
      categoryFilterRef.current = 'all';
      issuesPageRef.current = 1;
      setSeverityFilterState('all');
      setCategoryFilterState('all');
      setIssuesPageState(1);

      searchQueryRef.current = '';
      statusCodeFilterRef.current = undefined;
      pagesPageRef.current = 1;
      setSearchQueryState('');
      setStatusCodeFilterState(undefined);
      setPagesPageState(1);

      linksSearchQueryRef.current = '';
      linksIsInternalFilterRef.current = undefined;
      linksIsNofollowFilterRef.current = undefined;
      linksIsSponsoredFilterRef.current = undefined;
      linksIsUgcFilterRef.current = undefined;
      linksSourcePageIdFilterRef.current = undefined;
      linksTargetPageIdFilterRef.current = undefined;
      linksPageRef.current = 1;
      setLinksSearchQueryState('');
      setLinksIsInternalFilterState(undefined);
      setLinksIsNofollowFilterState(undefined);
      setLinksIsSponsoredFilterState(undefined);
      setLinksIsUgcFilterState(undefined);
      setLinksSourcePageIdFilterState(undefined);
      setLinksTargetPageIdFilterState(undefined);
      setLinksPageState(1);

      lastFetchedAuditIdRef.current = auditRunId;
      // 3. Load initial data for new audit
      await fetchAuditData(auditRunId);
    },
    [selectedAuditRunId, clearSiteAuditData, clearAuditDetails, fetchAuditData]
  );

  // Auto-select latest completed or first available audit run if initially null and audits become available
  const [prevAuditRunsCount, setPrevAuditRunsCount] = useState<number>(auditRuns.length);
  if (auditRuns.length > 0 && prevAuditRunsCount === 0 && !selectedAuditRunId) {
    setPrevAuditRunsCount(auditRuns.length);
    const runsForSelection = projectFilterId
      ? auditRuns.filter((r) => r.project_id === projectFilterId)
      : auditRuns;
    if (runsForSelection.length > 0) {
      const eligible =
        runsForSelection.find(
          (r) => r.status === 'completed' || r.status === 'max_pages_reached'
        ) ?? runsForSelection[0];
      if (eligible) {
        setSelectedAuditRunId(eligible.id);
      }
    }
  }

  // Adjust selectedAuditRunId during render when projectFilterId prop changes
  const [prevProjectFilterId, setPrevProjectFilterId] = useState<string | undefined>(projectFilterId);
  if (projectFilterId !== prevProjectFilterId) {
    setPrevProjectFilterId(projectFilterId);
    const runsForProject = projectFilterId
      ? auditRuns.filter((r) => r.project_id === projectFilterId)
      : auditRuns;

    const isCurrentInFiltered = selectedAuditRunId
      ? runsForProject.some((r) => r.id === selectedAuditRunId)
      : false;

    if (!isCurrentInFiltered) {
      clearSiteAuditData();
      clearAuditDetails();
      setSelectedPageId(null);
      setSeverityFilterState('all');
      setCategoryFilterState('all');
      setIssuesPageState(1);
      setSearchQueryState('');
      setStatusCodeFilterState(undefined);
      setPagesPageState(1);
      setLinksSearchQueryState('');
      setLinksIsInternalFilterState(undefined);
      setLinksIsNofollowFilterState(undefined);
      setLinksIsSponsoredFilterState(undefined);
      setLinksIsUgcFilterState(undefined);
      setLinksSourcePageIdFilterState(undefined);
      setLinksTargetPageIdFilterState(undefined);
      setLinksPageState(1);

      if (runsForProject.length > 0) {
        const nextRun =
          runsForProject.find(
            (r) => r.status === 'completed' || r.status === 'max_pages_reached'
          ) ?? runsForProject[0];
        setSelectedAuditRunId(nextRun.id);
      } else {
        setSelectedAuditRunId(null);
      }
    }
  }

  // Adjust selectedAuditRunId during render when initialAuditRunId prop changes
  const [prevInitialAuditRunId, setPrevInitialAuditRunId] = useState<string | null | undefined>(initialAuditRunId);
  if (initialAuditRunId && initialAuditRunId !== prevInitialAuditRunId) {
    setPrevInitialAuditRunId(initialAuditRunId);
    if (initialAuditRunId !== selectedAuditRunId) {
      clearSiteAuditData();
      clearAuditDetails();
      setSelectedAuditRunId(initialAuditRunId);
      setSelectedPageId(null);
      setSeverityFilterState('all');
      setCategoryFilterState('all');
      setIssuesPageState(1);
      setSearchQueryState('');
      setStatusCodeFilterState(undefined);
      setPagesPageState(1);
      setLinksSearchQueryState('');
      setLinksIsInternalFilterState(undefined);
      setLinksIsNofollowFilterState(undefined);
      setLinksIsSponsoredFilterState(undefined);
      setLinksIsUgcFilterState(undefined);
      setLinksSourcePageIdFilterState(undefined);
      setLinksTargetPageIdFilterState(undefined);
      setLinksPageState(1);
    }
  }

  // Core issues query dispatcher ensuring consistent state and synchronous refs
  const setIssuesFilters = useCallback(
    async (
      severity: string,
      category: string,
      page = 1
    ): Promise<void> => {
      const normalizedSeverity =
        !severity || severity.trim().toLowerCase() === 'all'
          ? 'all'
          : severity.trim();
      const normalizedCategory =
        !category || category.trim().toLowerCase() === 'all'
          ? 'all'
          : category.trim();
      const targetPage = Math.max(1, page);

      severityFilterRef.current = normalizedSeverity;
      categoryFilterRef.current = normalizedCategory;
      issuesPageRef.current = targetPage;

      setSeverityFilterState(normalizedSeverity);
      setCategoryFilterState(normalizedCategory);
      setIssuesPageState(targetPage);

      if (!selectedAuditRunId) return;

      const offset = (targetPage - 1) * pageSize;
      await loadIssues(selectedAuditRunId, {
        limit: pageSize,
        offset,
        severity: normalizedSeverity !== 'all' ? normalizedSeverity : undefined,
        category: normalizedCategory !== 'all' ? normalizedCategory : undefined,
      });
    },
    [selectedAuditRunId, loadIssues, pageSize]
  );

  // Severity filter handler
  const setSeverityFilter = useCallback(
    async (severity: string): Promise<void> => {
      return setIssuesFilters(severity, categoryFilterRef.current, 1);
    },
    [setIssuesFilters]
  );

  // Category filter handler
  const setCategoryFilter = useCallback(
    async (category: string): Promise<void> => {
      return setIssuesFilters(severityFilterRef.current, category, 1);
    },
    [setIssuesFilters]
  );

  // Reset filters handler
  const resetIssuesFilters = useCallback(async (): Promise<void> => {
    return setIssuesFilters('all', 'all', 1);
  }, [setIssuesFilters]);

  // Issues pagination handler
  const setIssuesPage = useCallback(
    async (page: number): Promise<void> => {
      return setIssuesFilters(
        severityFilterRef.current,
        categoryFilterRef.current,
        page
      );
    },
    [setIssuesFilters]
  );

  // Pages URL search handler
  const setSearchQuery = useCallback((query: string) => {
    setSearchQueryState(query);
  }, []);

  const applySearch = useCallback(
    async (queryOverride?: string): Promise<void> => {
      const q = queryOverride !== undefined ? queryOverride : searchQuery;
      const trimmed = q.trim();
      setSearchQueryState(trimmed);
      setPagesPageState(1);

      if (!selectedAuditRunId) return;

      await loadPages(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: trimmed ? trimmed : undefined,
        statusCode: statusCodeFilter,
      });
    },
    [selectedAuditRunId, searchQuery, statusCodeFilter, loadPages, pageSize]
  );

  // Pages status-code filter handler
  const setStatusCodeFilter = useCallback(
    async (code: number | undefined): Promise<void> => {
      setStatusCodeFilterState(code);
      setPagesPageState(1);

      if (!selectedAuditRunId) return;

      const q = searchQuery.trim();
      await loadPages(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        statusCode: code,
      });
    },
    [selectedAuditRunId, searchQuery, loadPages, pageSize]
  );

  // Pages pagination handler
  const setPagesPage = useCallback(
    async (page: number): Promise<void> => {
      const targetPage = Math.max(1, page);
      setPagesPageState(targetPage);

      if (!selectedAuditRunId) return;

      const q = searchQuery.trim();
      const offset = (targetPage - 1) * pageSize;

      await loadPages(selectedAuditRunId, {
        limit: pageSize,
        offset,
        search: q ? q : undefined,
        statusCode: statusCodeFilter,
      });
    },
    [selectedAuditRunId, searchQuery, statusCodeFilter, loadPages, pageSize]
  );

  // Links filter & pagination handlers
  const setLinksSearchQuery = useCallback((query: string) => {
    setLinksSearchQueryState(query);
  }, []);

  const applyLinksSearch = useCallback(
    async (queryOverride?: string): Promise<void> => {
      const q = queryOverride !== undefined ? queryOverride : linksSearchQuery;
      const trimmed = q.trim();
      setLinksSearchQueryState(trimmed);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: trimmed ? trimmed : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksIsInternalFilter = useCallback(
    async (isInternal: boolean | undefined): Promise<void> => {
      setLinksIsInternalFilterState(isInternal);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksIsNofollowFilter = useCallback(
    async (isNofollow: boolean | undefined): Promise<void> => {
      setLinksIsNofollowFilterState(isNofollow);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksIsSponsoredFilter = useCallback(
    async (isSponsored: boolean | undefined): Promise<void> => {
      setLinksIsSponsoredFilterState(isSponsored);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksIsUgcFilter = useCallback(
    async (isUgc: boolean | undefined): Promise<void> => {
      setLinksIsUgcFilterState(isUgc);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksSourcePageIdFilter = useCallback(
    async (sourcePageId: number | undefined): Promise<void> => {
      setLinksSourcePageIdFilterState(sourcePageId);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksTargetPageIdFilter = useCallback(
    async (targetPageId: number | undefined): Promise<void> => {
      setLinksTargetPageIdFilterState(targetPageId);
      setLinksPageState(1);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const setLinksPage = useCallback(
    async (page: number): Promise<void> => {
      const targetPage = Math.max(1, page);
      setLinksPageState(targetPage);

      if (!selectedAuditRunId || !loadLinks) return;

      const q = linksSearchQuery.trim();
      const offset = (targetPage - 1) * pageSize;

      await loadLinks(selectedAuditRunId, {
        limit: pageSize,
        offset,
        search: q ? q : undefined,
        isInternal: linksIsInternalFilter,
        isNofollow: linksIsNofollowFilter,
        isSponsored: linksIsSponsoredFilter,
        isUgc: linksIsUgcFilter,
        sourcePageId: linksSourcePageIdFilter,
        targetPageId: linksTargetPageIdFilter,
      });
    },
    [
      selectedAuditRunId,
      linksSearchQuery,
      linksIsInternalFilter,
      linksIsNofollowFilter,
      linksIsSponsoredFilter,
      linksIsUgcFilter,
      linksSourcePageIdFilter,
      linksTargetPageIdFilter,
      loadLinks,
      pageSize,
    ]
  );

  const refreshLinks = useCallback(async (): Promise<void> => {
    if (!selectedAuditRunId || !loadLinks) return;
    const q = linksSearchQuery.trim();
    const offset = (linksPage - 1) * pageSize;
    await loadLinks(selectedAuditRunId, {
      limit: pageSize,
      offset,
      search: q ? q : undefined,
      isInternal: linksIsInternalFilter,
      isNofollow: linksIsNofollowFilter,
      isSponsored: linksIsSponsoredFilter,
      isUgc: linksIsUgcFilter,
      sourcePageId: linksSourcePageIdFilter,
      targetPageId: linksTargetPageIdFilter,
    });
  }, [
    selectedAuditRunId,
    linksPage,
    linksSearchQuery,
    linksIsInternalFilter,
    linksIsNofollowFilter,
    linksIsSponsoredFilter,
    linksIsUgcFilter,
    linksSourcePageIdFilter,
    linksTargetPageIdFilter,
    loadLinks,
    pageSize,
  ]);

  // Page Details handlers
  const openPageDetails = useCallback(
    async (pageId: number): Promise<void> => {
      setSelectedPageId(pageId);
      if (!selectedAuditRunId) return;

      await loadPageDetails(selectedAuditRunId, pageId);
    },
    [selectedAuditRunId, loadPageDetails]
  );

  const closePageDetails = useCallback(() => {
    setSelectedPageId(null);
    clearPageDetails();
  }, [clearPageDetails]);


  // Refresh active audit data preserving active filters and pagination
  const refreshActiveAudit = useCallback(async (): Promise<void> => {
    if (!selectedAuditRunId) return;

    const p1 = loadAuditDetails(selectedAuditRunId).catch((err: unknown) => {
      console.warn(`Failed to reload audit details for ${selectedAuditRunId}:`, err);
    });

    const pagesOffset = (pagesPageRef.current - 1) * pageSize;
    const q = searchQueryRef.current.trim();
    const p2 = loadPages(selectedAuditRunId, {
      limit: pageSize,
      offset: pagesOffset,
      search: q ? q : undefined,
      statusCode: statusCodeFilterRef.current,
    }).catch((err: unknown) => {
      console.warn(`Failed to reload pages for ${selectedAuditRunId}:`, err);
    });

    const issuesOffset = (issuesPageRef.current - 1) * pageSize;
    const p3 = loadIssues(selectedAuditRunId, {
      limit: pageSize,
      offset: issuesOffset,
      severity: severityFilterRef.current !== 'all' ? severityFilterRef.current : undefined,
      category: categoryFilterRef.current !== 'all' ? categoryFilterRef.current : undefined,
    }).catch((err: unknown) => {
      console.warn(`Failed to reload issues for ${selectedAuditRunId}:`, err);
    });

    const p4 = loadLinks
      ? loadLinks(selectedAuditRunId, {
          limit: pageSize,
          offset: (linksPageRef.current - 1) * pageSize,
          isInternal: linksIsInternalFilterRef.current,
          isNofollow: linksIsNofollowFilterRef.current,
          isSponsored: linksIsSponsoredFilterRef.current,
          isUgc: linksIsUgcFilterRef.current,
          sourcePageId: linksSourcePageIdFilterRef.current,
          targetPageId: linksTargetPageIdFilterRef.current,
          search: linksSearchQueryRef.current.trim() ? linksSearchQueryRef.current.trim() : undefined,
        }).catch((err: unknown) => {
          console.warn(`Failed to reload links for ${selectedAuditRunId}:`, err);
        })
      : Promise.resolve();

    await Promise.all([p1, p2, p3, p4]);
  }, [selectedAuditRunId, loadAuditDetails, loadPages, loadIssues, loadLinks, pageSize]);

  // Total calculation helpers - scoped to active audit run to prevent cross-audit stale counts
  const isIssuesForCurrentAudit = issuesData?.audit_run_id === selectedAuditRunId;
  const currentIssuesData = isIssuesForCurrentAudit ? issuesData : null;
  const totalIssuesCount = currentIssuesData?.total ?? 0;
  const issuesTotalPages = Math.max(1, Math.ceil(totalIssuesCount / pageSize));

  const isPagesForCurrentAudit = pagesData?.audit_run_id === selectedAuditRunId;
  const currentPagesData = isPagesForCurrentAudit ? pagesData : null;
  const totalPagesCount = currentPagesData?.total ?? 0;
  const pagesTotalPages = Math.max(1, Math.ceil(totalPagesCount / pageSize));

  const isLinksForCurrentAudit = linksData?.audit_run_id === selectedAuditRunId;
  const currentLinksData = isLinksForCurrentAudit ? linksData : null;
  const totalLinksCount = currentLinksData?.total ?? 0;
  const linksTotalPages = Math.max(1, Math.ceil(totalLinksCount / pageSize));

  return {
    selectedAuditRunId,
    selectedAuditRun,
    selectAudit,
    filteredAuditRuns,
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
  };
}
