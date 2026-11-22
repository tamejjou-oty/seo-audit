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
  pageSize?: number;
}

export interface UseSiteAuditWorkspaceReturn {
  // Selected audit
  selectedAuditRunId: string | null;
  selectedAuditRun: AuditRunSummary | null;
  selectAudit: (auditRunId: string) => Promise<void>;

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
    pageSize = 25,
  } = props;

  const [selectedAuditRunId, setSelectedAuditRunId] = useState<string | null>(() => {
    if (initialAuditRunId) return initialAuditRunId;
    if (auditRuns.length === 0) return null;
    const eligible =
      auditRuns.find(
        (r) => r.status === 'completed' || r.status === 'max_pages_reached'
      ) ?? auditRuns[0];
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

  // Initial load on mount if selectedAuditRunId is resolved
  const initialFetchRef = useRef<boolean>(false);
  useEffect(() => {
    if (!initialFetchRef.current && selectedAuditRunId) {
      initialFetchRef.current = true;
      void fetchAuditData(selectedAuditRunId);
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

      // 3. Load initial data for new audit
      await fetchAuditData(auditRunId);
    },
    [selectedAuditRunId, clearSiteAuditData, clearAuditDetails, fetchAuditData]
  );

  // Auto-select latest completed or first available audit run if initially null and audits become available
  const [prevAuditRunsCount, setPrevAuditRunsCount] = useState<number>(auditRuns.length);
  if (auditRuns.length > 0 && prevAuditRunsCount === 0 && !selectedAuditRunId) {
    setPrevAuditRunsCount(auditRuns.length);
    const eligible =
      auditRuns.find(
        (r) => r.status === 'completed' || r.status === 'max_pages_reached'
      ) ?? auditRuns[0];
    if (eligible) {
      setSelectedAuditRunId(eligible.id);
    }
  }

  // Severity filter handler
  const setSeverityFilter = useCallback(
    async (severity: string): Promise<void> => {
      setSeverityFilterState(severity);
      setIssuesPageState(1);

      if (!selectedAuditRunId) return;

      await loadIssues(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        severity: severity !== 'all' ? severity : undefined,
        category: categoryFilter !== 'all' ? categoryFilter : undefined,
      });
    },
    [selectedAuditRunId, categoryFilter, loadIssues, pageSize]
  );

  // Category filter handler
  const setCategoryFilter = useCallback(
    async (category: string): Promise<void> => {
      setCategoryFilterState(category);
      setIssuesPageState(1);

      if (!selectedAuditRunId) return;

      await loadIssues(selectedAuditRunId, {
        limit: pageSize,
        offset: 0,
        severity: severityFilter !== 'all' ? severityFilter : undefined,
        category: category !== 'all' ? category : undefined,
      });
    },
    [selectedAuditRunId, severityFilter, loadIssues, pageSize]
  );

  // Issues pagination handler
  const setIssuesPage = useCallback(
    async (page: number): Promise<void> => {
      const targetPage = Math.max(1, page);
      setIssuesPageState(targetPage);

      if (!selectedAuditRunId) return;

      const offset = (targetPage - 1) * pageSize;
      await loadIssues(selectedAuditRunId, {
        limit: pageSize,
        offset,
        severity: severityFilter !== 'all' ? severityFilter : undefined,
        category: categoryFilter !== 'all' ? categoryFilter : undefined,
      });
    },
    [selectedAuditRunId, severityFilter, categoryFilter, loadIssues, pageSize]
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

  // Refresh active audit data
  const refreshActiveAudit = useCallback(async (): Promise<void> => {
    if (!selectedAuditRunId) return;
    await fetchAuditData(selectedAuditRunId);
  }, [selectedAuditRunId, fetchAuditData]);

  // Total calculation helpers
  const totalIssuesCount = issuesData?.total ?? 0;
  const issuesTotalPages = Math.max(1, Math.ceil(totalIssuesCount / pageSize));

  const totalPagesCount = pagesData?.total ?? 0;
  const pagesTotalPages = Math.max(1, Math.ceil(totalPagesCount / pageSize));

  const totalLinksCount = linksData?.total ?? 0;
  const linksTotalPages = Math.max(1, Math.ceil(totalLinksCount / pageSize));

  return {
    selectedAuditRunId,
    selectedAuditRun,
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
