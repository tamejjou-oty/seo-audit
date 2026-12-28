/**
 * useSiteAuditWorkspace.test.ts
 *
 * Deterministic unit tests for the Site Audit workspace state hook:
 * - Auto-selection of latest completed audit.
 * - Empty state when no audits exist.
 * - Selecting and switching audits: invalidates previous queries, clears state, resets filters.
 * - Navigation between overview, issues, pages tabs.
 * - Issues filtering (severity, category) and pagination.
 * - Crawled pages search and status filtering and pagination.
 * - Page details opening, closing, and switching.
 * - Stale query protection and error handling.
 */

import { describe, test } from 'node:test';
import assert from 'node:assert';
import React from 'react';
import {
  useSiteAuditWorkspace,
  type UseSiteAuditWorkspaceProps,
} from './useSiteAuditWorkspace.ts';
import type {
  AuditRunSummary,
  ListPagesData,
  ListIssuesData,
  ListLinksData,
  PageDetailsData,
  AuditRunDetailsData,
} from '../api/engine.ts';

// ---------------------------------------------------------------------------
// Controllable Test Harness
// ---------------------------------------------------------------------------

function createHookHarness<P, R>(hookFn: (props?: P) => R) {
  const stateSlots: unknown[] = [];
  const refSlots: Array<{ current: unknown }> = [];
  const callbacks: Array<{ fn: unknown; deps?: unknown[] }> = [];
  const memos: Array<{ val: unknown; deps?: unknown[] }> = [];
  let pendingEffects: Array<() => void | (() => void)> = [];
  const activeCleanups: Array<() => void> = [];

  let currentResult: R | undefined;
  let stateIdx = 0;
  let refIdx = 0;
  let callbackIdx = 0;
  let memoIdx = 0;
  let isRendering = false;
  let didScheduleRerender = false;

  const dispatcher = {
    useState<T>(initial: T | (() => T)): [T, (val: T | ((prev: T) => T)) => void] {
      const idx = stateIdx++;
      if (stateSlots.length <= idx) {
        const val = typeof initial === 'function' ? (initial as () => T)() : initial;
        stateSlots.push(val);
      }

      const setState = (action: T | ((prev: T) => T)) => {
        const prev = stateSlots[idx] as T;
        const next = typeof action === 'function' ? (action as (p: T) => T)(prev) : action;
        if (!Object.is(prev, next)) {
          stateSlots[idx] = next;
          if (isRendering) {
            didScheduleRerender = true;
          }
        }
      };

      return [stateSlots[idx] as T, setState];
    },

    useRef<T>(initialValue: T): { current: T } {
      const idx = refIdx++;
      if (refSlots.length <= idx) {
        refSlots.push({ current: initialValue });
      }
      return refSlots[idx] as { current: T };
    },

    useCallback<T extends (...args: never[]) => unknown>(fn: T, deps?: unknown[]): T {
      const idx = callbackIdx++;
      if (callbacks.length <= idx) {
        callbacks.push({ fn, deps });
        return fn;
      }

      const prev = callbacks[idx];
      let hasChanged = true;
      if (prev.deps && deps && prev.deps.length === deps.length) {
        hasChanged = deps.some((dep, i) => !Object.is(dep, prev.deps![i]));
      }

      if (hasChanged) {
        callbacks[idx] = { fn, deps };
        return fn;
      }
      return prev.fn as T;
    },

    useMemo<T>(factory: () => T, deps?: unknown[]): T {
      const idx = memoIdx++;
      if (memos.length <= idx) {
        const val = factory();
        memos.push({ val, deps });
        return val;
      }
      const prev = memos[idx];
      let hasChanged = true;
      if (prev.deps && deps && prev.deps.length === deps.length) {
        hasChanged = deps.some((dep, i) => !Object.is(dep, prev.deps![i]));
      }
      if (hasChanged) {
        const val = factory();
        memos[idx] = { val, deps };
        return val;
      }
      return prev.val as T;
    },

    useEffect(effect: () => void | (() => void)) {
      pendingEffects.push(effect);
    },
  };

  function render(props?: P): R {
    let passes = 0;
    while (passes++ < 25) {
      didScheduleRerender = false;
      isRendering = true;
      stateIdx = 0;
      refIdx = 0;
      callbackIdx = 0;
      memoIdx = 0;
      pendingEffects = [];

      const internals = (React as unknown as {
        __CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE: { H: unknown };
      }).__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE;

      const prevDispatcher = internals.H;
      internals.H = dispatcher;
      try {
        currentResult = hookFn(props);
      } finally {
        isRendering = false;
        internals.H = prevDispatcher;
      }

      if (!didScheduleRerender) {
        break;
      }
    }
    return currentResult as R;
  }

  function runEffects(): void {
    const effectsToRun = pendingEffects;
    pendingEffects = [];
    for (const effect of effectsToRun) {
      const cleanup = effect();
      if (typeof cleanup === 'function') {
        activeCleanups.push(cleanup);
      }
    }
  }

  function runCleanup(): void {
    while (activeCleanups.length > 0) {
      const cleanup = activeCleanups.pop();
      if (cleanup) {
        try {
          cleanup();
        } catch {
          // ignore
        }
      }
    }
  }

  return {
    render,
    runEffects,
    runCleanup,
    getResult: () => currentResult!,
  };
}

// ---------------------------------------------------------------------------
// Mock Data Helpers
// ---------------------------------------------------------------------------

function makeAuditRun(
  id: string,
  status: 'completed' | 'max_pages_reached' | 'failed' | 'cancelled' | 'running' = 'completed',
  seedUrl = 'https://example.com',
  projectId = 'proj-1'
): AuditRunSummary {
  return {
    id,
    project_id: projectId,
    seed_url: seedUrl,
    status,
    started_at: '2026-11-21T01:00:00Z',
    completed_at: '2026-11-21T01:05:00Z',
    stats: { pages_crawled: 50 },
    pages_crawled: 50,
    discovered_count: 70,
    errors_count: 0,
  };
}

function makePagesData(auditRunId: string, total = 50, count = 25): ListPagesData {
  return {
    audit_run_id: auditRunId,
    pages: Array.from({ length: count }, (_, i) => ({
      id: i + 1,
      audit_run_id: auditRunId,
      url: `https://example.com/page-${i + 1}`,
      final_url: `https://example.com/page-${i + 1}`,
      status_code: 200,
      depth: 1,
      content_type: 'text/html',
      response_time_ms: 45.0,
      content_length: 1024,
      success: true,
      is_html: true,
      is_redirect: false,
      redirect_count: 0,
      error: null,
      error_type: null,
      crawled_at: '2026-11-21T01:01:00Z',
    })),
    total,
    limit: 25,
    offset: 0,
  };
}

function makeIssuesData(auditRunId: string, total = 30, count = 25): ListIssuesData {
  return {
    audit_run_id: auditRunId,
    issues: Array.from({ length: count }, (_, i) => ({
      id: 100 + i,
      audit_run_id: auditRunId,
      page_id: i + 1,
      code: 'missing_title',
      category: 'content',
      severity: 'warning' as const,
      message: `Issue message ${i + 1}`,
      details: {},
      created_at: '2026-11-21T01:02:00Z',
    })),
    total,
    limit: 25,
    offset: 0,
  };
}

function makeLinksData(auditRunId: string, total = 40, count = 25): ListLinksData {
  return {
    audit_run_id: auditRunId,
    items: Array.from({ length: count }, (_, i) => ({
      id: 500 + i,
      audit_run_id: auditRunId,
      source_page_id: i + 1,
      source_url: `https://example.com/page-${i + 1}`,
      target_page_id: i % 2 === 0 ? i + 2 : null,
      url: `https://example.com/target-${i + 1}`,
      target_url: `https://example.com/target-${i + 1}`,
      raw_href: `/target-${i + 1}`,
      anchor_text: `Anchor Text ${i + 1}`,
      rel: i % 3 === 0 ? 'nofollow' : null,
      target_attr: null,
      is_internal: i % 2 === 0,
      is_nofollow: i % 3 === 0,
      is_sponsored: i % 5 === 0,
      is_ugc: i % 7 === 0,
      target_status_code: i % 2 === 0 ? 200 : null,
      target_final_url: null,
    })),
    total,
    limit: 25,
    offset: 0,
  };
}

function makePageDetails(auditRunId: string, pageId: number): PageDetailsData {
  return {
    audit_run_id: auditRunId,
    page_id: pageId,
    page: {
      id: pageId,
      audit_run_id: auditRunId,
      url: `https://example.com/page-${pageId}`,
      final_url: `https://example.com/page-${pageId}`,
      status_code: 200,
      depth: 1,
      content_type: 'text/html',
      response_time_ms: 50,
      content_length: 2048,
      success: true,
      is_html: true,
      is_redirect: false,
      redirect_count: 0,
      error: null,
      error_type: null,
      crawled_at: '2026-11-21T01:00:00Z',
      headers: { 'content-type': 'text/html' },
      redirect_history: [],
      discovered_links: [],
    },
    seo_metadata: {
      page_id: pageId,
      audit_run_id: auditRunId,
      title: 'Example Page Title',
      titles: ['Example Page Title'],
      meta_description: 'Example Description',
      meta_descriptions: ['Example Description'],
      canonical_url: `https://example.com/page-${pageId}`,
      canonical_urls: [`https://example.com/page-${pageId}`],
      headings: [{ tag: 'h1', text: 'Main Heading' }],
      h1_count: 1,
      h2_count: 2,
      h3_count: 0,
      meta_robots: ['index', 'follow'],
      robots_directives: [],
      images: [],
      images_count: 3,
      images_missing_alt_count: 1,
      images_empty_alt_count: 0,
      hreflangs: [],
      open_graph: {},
      twitter_card: {},
      lang: 'en',
      charset: 'utf-8',
      viewport: 'width=device-width',
      base_href: null,
      text_content: 'Sample text content',
      word_count: 150,
      text_sample: 'Sample text...',
    },
    issues: [],
    inlinks_count: 5,
    outlinks_count: 12,
    links_count: { inlinks: 5, outlinks: 12 },
  };
}

function createMockProps(overrides: Partial<UseSiteAuditWorkspaceProps> = {}): {
  props: UseSiteAuditWorkspaceProps;
  calls: {
    loadAuditDetails: string[];
    loadPages: Array<{ auditRunId: string; options?: unknown }>;
    loadIssues: Array<{ auditRunId: string; options?: unknown }>;
    loadLinks: Array<{ auditRunId: string; options?: unknown }>;
    loadPageDetails: Array<{ auditRunId: string; pageId: number }>;
    clearAuditDetails: number;
    clearSiteAuditData: number;
    clearPageDetails: number;
    clearLinks: number;
  };
} {
  const calls = {
    loadAuditDetails: [] as string[],
    loadPages: [] as Array<{ auditRunId: string; options?: unknown }>,
    loadIssues: [] as Array<{ auditRunId: string; options?: unknown }>,
    loadLinks: [] as Array<{ auditRunId: string; options?: unknown }>,
    loadPageDetails: [] as Array<{ auditRunId: string; pageId: number }>,
    clearAuditDetails: 0,
    clearSiteAuditData: 0,
    clearPageDetails: 0,
    clearLinks: 0,
  };

  const defaultAuditRuns = [
    makeAuditRun('run-1', 'completed', 'https://alpha.com'),
    makeAuditRun('run-2', 'failed', 'https://beta.com'),
    makeAuditRun('run-3', 'max_pages_reached', 'https://gamma.com'),
  ];

  const props: UseSiteAuditWorkspaceProps = {
    auditRuns: defaultAuditRuns,
    pagesData: makePagesData('run-1'),
    issuesData: makeIssuesData('run-1'),
    linksData: makeLinksData('run-1'),
    selectedPageDetails: null,
    loadAuditDetails: async (id: string) => {
      calls.loadAuditDetails.push(id);
      return {
        type: 'ack',
        request_id: 'req-1',
        action: 'get_audit_details',
        status: 'ok',
        audit_run_id: id,
        data: {} as AuditRunDetailsData,
      };
    },
    clearAuditDetails: () => {
      calls.clearAuditDetails++;
    },
    loadPages: async (id: string, options?: unknown) => {
      calls.loadPages.push({ auditRunId: id, options });
      return {
        type: 'ack',
        request_id: 'req-2',
        action: 'list_pages',
        status: 'ok',
        audit_run_id: id,
        data: makePagesData(id),
      };
    },
    loadIssues: async (id: string, options?: unknown) => {
      calls.loadIssues.push({ auditRunId: id, options });
      return {
        type: 'ack',
        request_id: 'req-3',
        action: 'list_issues',
        status: 'ok',
        audit_run_id: id,
        data: makeIssuesData(id),
      };
    },
    loadLinks: async (id: string, options?: unknown) => {
      calls.loadLinks.push({ auditRunId: id, options });
      return {
        type: 'ack',
        request_id: 'req-link',
        action: 'list_links',
        status: 'ok',
        audit_run_id: id,
        data: makeLinksData(id),
      };
    },
    clearLinks: () => {
      calls.clearLinks++;
    },
    loadPageDetails: async (id: string, pageId: number) => {
      calls.loadPageDetails.push({ auditRunId: id, pageId });
      return {
        type: 'ack',
        request_id: 'req-4',
        action: 'get_page_details',
        status: 'ok',
        audit_run_id: id,
        data: makePageDetails(id, pageId),
      };
    },
    clearPageDetails: () => {
      calls.clearPageDetails++;
    },
    clearSiteAuditData: () => {
      calls.clearSiteAuditData++;
    },
    ...overrides,
  };

  return { props, calls };
}

// ---------------------------------------------------------------------------
// Unit Test Suite
// ---------------------------------------------------------------------------

describe('useSiteAuditWorkspace', () => {
  test('1. Auto-selects first completed audit on mount and dispatches initial loads', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');
    assert.strictEqual(harness.getResult().selectedAuditRun?.id, 'run-1');
    assert.strictEqual(harness.getResult().activeTab, 'overview');

    // Initial data fetch calls
    assert.strictEqual(calls.loadAuditDetails.length, 1);
    assert.strictEqual(calls.loadAuditDetails[0], 'run-1');
    assert.strictEqual(calls.loadPages.length, 1);
    assert.strictEqual(calls.loadPages[0].auditRunId, 'run-1');
    assert.strictEqual(calls.loadIssues.length, 1);
    assert.strictEqual(calls.loadIssues[0].auditRunId, 'run-1');
    assert.strictEqual(calls.loadLinks.length, 1);
    assert.strictEqual(calls.loadLinks[0].auditRunId, 'run-1');
  });

  test('2. Gracefully handles empty audit runs list', () => {
    const { props, calls } = createMockProps({ auditRuns: [] });
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, null);
    assert.strictEqual(harness.getResult().selectedAuditRun, null);
    assert.strictEqual(calls.loadAuditDetails.length, 0);
    assert.strictEqual(calls.loadPages.length, 0);
    assert.strictEqual(calls.loadIssues.length, 0);
    assert.strictEqual(calls.loadLinks.length, 0);
  });

  test('3. Switching audits clears previous data, resets state, and loads new audit', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Change some filter states first
    await harness.getResult().setSeverityFilter('critical');
    harness.getResult().setSearchQuery('test');
    await harness.getResult().openPageDetails(42);
    await harness.getResult().setLinksIsInternalFilter(true);
    harness.getResult().setLinksSearchQuery('target-domain');
    await harness.getResult().setLinksPage(2);
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageId, 42);
    assert.strictEqual(harness.getResult().linksPage, 2);

    // Now switch audit to 'run-3'
    await harness.getResult().selectAudit('run-3');
    harness.render();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-3');
    // Pre-switch cleanup must be triggered
    assert.strictEqual(calls.clearSiteAuditData > 0, true);
    assert.strictEqual(calls.clearAuditDetails > 0, true);

    // Filter and page states must be reset
    assert.strictEqual(harness.getResult().selectedPageId, null);
    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(harness.getResult().searchQuery, '');
    assert.strictEqual(harness.getResult().statusCodeFilter, undefined);
    assert.strictEqual(harness.getResult().pagesPage, 1);
    assert.strictEqual(harness.getResult().linksSearchQuery, '');
    assert.strictEqual(harness.getResult().linksIsInternalFilter, undefined);
    assert.strictEqual(harness.getResult().linksIsNofollowFilter, undefined);
    assert.strictEqual(harness.getResult().linksIsSponsoredFilter, undefined);
    assert.strictEqual(harness.getResult().linksIsUgcFilter, undefined);
    assert.strictEqual(harness.getResult().linksSourcePageIdFilter, undefined);
    assert.strictEqual(harness.getResult().linksTargetPageIdFilter, undefined);
    assert.strictEqual(harness.getResult().linksPage, 1);

    // New audit loads dispatched
    assert.strictEqual(calls.loadAuditDetails.includes('run-3'), true);
    assert.strictEqual(calls.loadPages.some((c) => c.auditRunId === 'run-3'), true);
    assert.strictEqual(calls.loadIssues.some((c) => c.auditRunId === 'run-3'), true);
    assert.strictEqual(calls.loadLinks.some((c) => c.auditRunId === 'run-3'), true);
  });

  test('4. Tab switching updates activeTab', () => {
    const { props } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    assert.strictEqual(harness.getResult().activeTab, 'overview');

    harness.getResult().setActiveTab('issues');
    harness.render();
    assert.strictEqual(harness.getResult().activeTab, 'issues');

    harness.getResult().setActiveTab('pages');
    harness.render();
    assert.strictEqual(harness.getResult().activeTab, 'pages');

    harness.getResult().setActiveTab('links');
    harness.render();
    assert.strictEqual(harness.getResult().activeTab, 'links');
  });

  test('5. Issues Explorer: filtering by severity and category re-queries with offset 0', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadIssues.length = 0;

    // Filter by severity
    await harness.getResult().setSeverityFilter('critical');
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'critical');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues.length, 1);
    assert.deepStrictEqual(calls.loadIssues[0], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: undefined },
    });

    // Filter by category: http
    await harness.getResult().setCategoryFilter('http');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'http');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues.length, 2);
    assert.deepStrictEqual(calls.loadIssues[1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: 'http' },
    });

    // Filter by category: images
    await harness.getResult().setCategoryFilter('images');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'images');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues.length, 3);
    assert.deepStrictEqual(calls.loadIssues[2], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: 'images' },
    });

    // Reset category filter to all
    await harness.getResult().setCategoryFilter('all');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues.length, 4);
    assert.deepStrictEqual(calls.loadIssues[3], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: undefined },
    });
  });

  test('6. Issues Explorer: pagination dispatches correct offset', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadIssues.length = 0;

    // Go to page 3
    await harness.getResult().setIssuesPage(3);
    harness.render();

    assert.strictEqual(harness.getResult().issuesPage, 3);
    assert.strictEqual(calls.loadIssues.length, 1);
    assert.deepStrictEqual(calls.loadIssues[0], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 50, severity: undefined, category: undefined },
    });
  });

  test('7. Crawled Pages Explorer: search and status-code filtering re-query with offset 0', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadPages.length = 0;

    // Apply URL search
    harness.getResult().setSearchQuery('docs');
    harness.render();
    await harness.getResult().applySearch();
    harness.render();

    assert.strictEqual(harness.getResult().searchQuery, 'docs');
    assert.strictEqual(harness.getResult().pagesPage, 1);
    assert.strictEqual(calls.loadPages.length, 1);
    assert.deepStrictEqual(calls.loadPages[0], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, search: 'docs', statusCode: undefined },
    });

    // Apply status code filter
    await harness.getResult().setStatusCodeFilter(404);
    harness.render();

    assert.strictEqual(harness.getResult().statusCodeFilter, 404);
    assert.strictEqual(harness.getResult().pagesPage, 1);
    assert.strictEqual(calls.loadPages.length, 2);
    assert.deepStrictEqual(calls.loadPages[1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, search: 'docs', statusCode: 404 },
    });
  });

  test('8. Crawled Pages Explorer: pagination dispatches correct offset', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadPages.length = 0;

    // Go to page 2
    await harness.getResult().setPagesPage(2);
    harness.render();

    assert.strictEqual(harness.getResult().pagesPage, 2);
    assert.strictEqual(calls.loadPages.length, 1);
    assert.deepStrictEqual(calls.loadPages[0], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 25, search: undefined, statusCode: undefined },
    });
  });

  test('9. Page details opening and closing', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Open page details for pageId 7
    await harness.getResult().openPageDetails(7);
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageId, 7);
    assert.strictEqual(calls.loadPageDetails.length, 1);
    assert.deepStrictEqual(calls.loadPageDetails[0], { auditRunId: 'run-1', pageId: 7 });

    // Close page details
    harness.getResult().closePageDetails();
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageId, null);
    assert.strictEqual(calls.clearPageDetails, 1);
  });

  test('10. Total counts and total pages calculation', () => {
    const { props } = createMockProps({
      pagesData: makePagesData('run-1', 77, 25),
      issuesData: makeIssuesData('run-1', 53, 25),
      linksData: makeLinksData('run-1', 85, 25),
    });
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();

    assert.strictEqual(harness.getResult().totalPagesCount, 77);
    assert.strictEqual(harness.getResult().pagesTotalPages, 4); // ceil(77 / 25)

    assert.strictEqual(harness.getResult().totalIssuesCount, 53);
    assert.strictEqual(harness.getResult().issuesTotalPages, 3); // ceil(53 / 25)

    assert.strictEqual(harness.getResult().totalLinksCount, 85);
    assert.strictEqual(harness.getResult().linksTotalPages, 4); // ceil(85 / 25)
  });

  test('11. refreshActiveAudit re-fetches overview, pages, issues, and links for current audit', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadAuditDetails.length = 0;
    calls.loadPages.length = 0;
    calls.loadIssues.length = 0;
    calls.loadLinks.length = 0;

    await harness.getResult().refreshActiveAudit();

    assert.strictEqual(calls.loadAuditDetails.length, 1);
    assert.strictEqual(calls.loadPages.length, 1);
    assert.strictEqual(calls.loadIssues.length, 1);
    assert.strictEqual(calls.loadLinks.length, 1);
  });

  test('12. Links Explorer: search filter applies trimmed query and resets to page 1', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadLinks.length = 0;

    harness.getResult().setLinksSearchQuery('  pricing-table  ');
    harness.render();
    assert.strictEqual(harness.getResult().linksSearchQuery, '  pricing-table  ');

    await harness.getResult().applyLinksSearch();
    harness.render();

    assert.strictEqual(harness.getResult().linksSearchQuery, 'pricing-table');
    assert.strictEqual(harness.getResult().linksPage, 1);
    assert.strictEqual(calls.loadLinks.length, 1);
    assert.deepStrictEqual(calls.loadLinks[0], {
      auditRunId: 'run-1',
      options: {
        limit: 25,
        offset: 0,
        search: 'pricing-table',
        isInternal: undefined,
        isNofollow: undefined,
        isSponsored: undefined,
        isUgc: undefined,
        sourcePageId: undefined,
        targetPageId: undefined,
      },
    });
  });

  test('13. Links Explorer: Scope filter correctly preserves boolean true, false, and undefined', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadLinks.length = 0;

    // Filter to internal only (true)
    await harness.getResult().setLinksIsInternalFilter(true);
    harness.render();

    assert.strictEqual(harness.getResult().linksIsInternalFilter, true);
    assert.strictEqual(calls.loadLinks.length, 1);
    assert.strictEqual(
      (calls.loadLinks[0].options as { isInternal: boolean | undefined }).isInternal,
      true
    );

    // Filter to external only (false) — MUST NOT be coerced to undefined
    await harness.getResult().setLinksIsInternalFilter(false);
    harness.render();

    assert.strictEqual(harness.getResult().linksIsInternalFilter, false);
    assert.strictEqual(calls.loadLinks.length, 2);
    assert.strictEqual(
      (calls.loadLinks[1].options as { isInternal: boolean | undefined }).isInternal,
      false
    );

    // Reset to all (undefined)
    await harness.getResult().setLinksIsInternalFilter(undefined);
    harness.render();

    assert.strictEqual(harness.getResult().linksIsInternalFilter, undefined);
    assert.strictEqual(calls.loadLinks.length, 3);
    assert.strictEqual(
      (calls.loadLinks[2].options as { isInternal: boolean | undefined }).isInternal,
      undefined
    );
  });

  test('14. Links Explorer: rel/attribute filters correctly preserve boolean values', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadLinks.length = 0;

    // nofollow filter
    await harness.getResult().setLinksIsNofollowFilter(true);
    harness.render();
    assert.strictEqual(harness.getResult().linksIsNofollowFilter, true);
    assert.strictEqual(
      (calls.loadLinks[0].options as { isNofollow: boolean | undefined }).isNofollow,
      true
    );

    // sponsored filter
    await harness.getResult().setLinksIsSponsoredFilter(true);
    harness.render();
    assert.strictEqual(harness.getResult().linksIsSponsoredFilter, true);
    assert.strictEqual(
      (calls.loadLinks[1].options as { isSponsored: boolean | undefined }).isSponsored,
      true
    );

    // ugc filter
    await harness.getResult().setLinksIsUgcFilter(false);
    harness.render();
    assert.strictEqual(harness.getResult().linksIsUgcFilter, false);
    assert.strictEqual(
      (calls.loadLinks[2].options as { isUgc: boolean | undefined }).isUgc,
      false
    );
  });

  test('15. Links Explorer: page ID filters forward sourcePageId and targetPageId', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadLinks.length = 0;

    await harness.getResult().setLinksSourcePageIdFilter(12);
    harness.render();
    assert.strictEqual(harness.getResult().linksSourcePageIdFilter, 12);
    assert.strictEqual(
      (calls.loadLinks[0].options as { sourcePageId: number | undefined }).sourcePageId,
      12
    );

    await harness.getResult().setLinksTargetPageIdFilter(34);
    harness.render();
    assert.strictEqual(harness.getResult().linksTargetPageIdFilter, 34);
    assert.strictEqual(
      (calls.loadLinks[1].options as { targetPageId: number | undefined }).targetPageId,
      34
    );
  });

  test('16. Links Explorer: pagination calculates offset from page number', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadLinks.length = 0;

    await harness.getResult().setLinksPage(3);
    harness.render();

    assert.strictEqual(harness.getResult().linksPage, 3);
    assert.strictEqual(calls.loadLinks.length, 1);
    assert.deepStrictEqual(calls.loadLinks[0], {
      auditRunId: 'run-1',
      options: {
        limit: 25,
        offset: 50,
        search: undefined,
        isInternal: undefined,
        isNofollow: undefined,
        isSponsored: undefined,
        isUgc: undefined,
        sourcePageId: undefined,
        targetPageId: undefined,
      },
    });
  });

  test('17. Links Explorer: refreshLinks re-queries active links with current filters and pagination', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    await harness.getResult().setLinksIsInternalFilter(true);
    await harness.getResult().setLinksPage(2);
    harness.render();

    calls.loadLinks.length = 0;

    await harness.getResult().refreshLinks();
    assert.strictEqual(calls.loadLinks.length, 1);
    assert.deepStrictEqual(calls.loadLinks[0], {
      auditRunId: 'run-1',
      options: {
        limit: 25,
        offset: 25,
        search: undefined,
        isInternal: true,
        isNofollow: undefined,
        isSponsored: undefined,
        isUgc: undefined,
        sourcePageId: undefined,
        targetPageId: undefined,
      },
    });
  });

  test('18. Links Explorer: filter changes reset page to 1', async () => {
    const { props } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Set page to 4
    await harness.getResult().setLinksPage(4);
    harness.render();
    assert.strictEqual(harness.getResult().linksPage, 4);

    // Apply a scope filter
    await harness.getResult().setLinksIsInternalFilter(false);
    harness.render();
    assert.strictEqual(harness.getResult().linksPage, 1);

    // Set page to 3
    await harness.getResult().setLinksPage(3);
    harness.render();
    assert.strictEqual(harness.getResult().linksPage, 3);

    // Apply a search filter
    await harness.getResult().applyLinksSearch('contact');
    harness.render();
    assert.strictEqual(harness.getResult().linksPage, 1);
  });

  test('19. Regression: Reset Filters restores all 26 issues from filtered state', async () => {
    const exampleRunId = 'ae266aa7-dabf-4293-a84f-0e141066eb30';
    const all26Issues = Array.from({ length: 26 }, (_, i) => ({
      id: 500 + i,
      audit_run_id: exampleRunId,
      page_id: (i % 10) + 1,
      code: 'h1_missing',
      category: 'content',
      severity: 'warning' as const,
      message: `Content warning issue #${i + 1}`,
      details: {},
      created_at: '2026-11-22T10:00:00Z',
    }));

    const initialData: ListIssuesData = {
      audit_run_id: exampleRunId,
      issues: all26Issues.slice(0, 25),
      total: 26,
      limit: 25,
      offset: 0,
    };

    const emptyFilterData: ListIssuesData = {
      audit_run_id: exampleRunId,
      issues: [],
      total: 0,
      limit: 25,
      offset: 0,
    };

    let currentIssuesData = initialData;
    const { props, calls } = createMockProps({
      initialAuditRunId: exampleRunId,
      auditRuns: [makeAuditRun(exampleRunId, 'completed', 'https://www.example.com/')],
      issuesData: initialData,
      loadIssues: async (id: string, options?: unknown) => {
        calls.loadIssues.push({ auditRunId: id, options });
        const opts = (options ?? {}) as { severity?: string; category?: string };
        if (opts.category === 'images' || opts.severity === 'critical') {
          currentIssuesData = emptyFilterData;
          return {
            type: 'ack',
            request_id: 'req-issues-filter',
            action: 'list_issues',
            status: 'ok',
            audit_run_id: id,
            data: emptyFilterData,
          };
        }
        currentIssuesData = initialData;
        return {
          type: 'ack',
          request_id: 'req-issues-all',
          action: 'list_issues',
          status: 'ok',
          audit_run_id: id,
          data: initialData,
        };
      },
    });

    const harness = createHookHarness(() =>
      useSiteAuditWorkspace({ ...props, issuesData: currentIssuesData })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().totalIssuesCount, 26);
    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');

    // Filter by images category -> returns 0 issues
    await harness.getResult().setCategoryFilter('images');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'images');
    assert.strictEqual(harness.getResult().totalIssuesCount, 0);

    // Call resetIssuesFilters() -> restores all 26 issues
    await harness.getResult().resetIssuesFilters();
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(harness.getResult().totalIssuesCount, 26);

    const lastCall = calls.loadIssues[calls.loadIssues.length - 1];
    assert.deepStrictEqual(lastCall, {
      auditRunId: exampleRunId,
      options: { limit: 25, offset: 0, severity: undefined, category: undefined },
    });
  });

  test('20. Regression: Switching between audits does not retain stale filters', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Set filters on run-1
    await harness.getResult().setSeverityFilter('warning');
    await harness.getResult().setCategoryFilter('content');
    await harness.getResult().setIssuesPage(2);
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'warning');
    assert.strictEqual(harness.getResult().categoryFilter, 'content');
    assert.strictEqual(harness.getResult().issuesPage, 2);

    calls.loadIssues.length = 0;

    // Switch to run-3
    await harness.getResult().selectAudit('run-3');
    harness.render();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-3');
    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().issuesPage, 1);

    // Initial load for run-3 must be unfiltered
    const run3IssuesCall = calls.loadIssues.find((c) => c.auditRunId === 'run-3');
    assert.ok(run3IssuesCall);
    assert.deepStrictEqual(run3IssuesCall.options, { limit: 25, offset: 0 });
  });

  test('21. Regression: Changing severity and category updates results correctly', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    calls.loadIssues.length = 0;

    // 1. Change severity to warning
    await harness.getResult().setSeverityFilter('warning');
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'warning');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.deepStrictEqual(calls.loadIssues[calls.loadIssues.length - 1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'warning', category: undefined },
    });

    // 2. Change category to content
    await harness.getResult().setCategoryFilter('content');
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'warning');
    assert.strictEqual(harness.getResult().categoryFilter, 'content');
    assert.deepStrictEqual(calls.loadIssues[calls.loadIssues.length - 1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'warning', category: 'content' },
    });

    // 3. Change severity to critical
    await harness.getResult().setSeverityFilter('critical');
    harness.render();

    assert.strictEqual(harness.getResult().severityFilter, 'critical');
    assert.strictEqual(harness.getResult().categoryFilter, 'content');
    assert.deepStrictEqual(calls.loadIssues[calls.loadIssues.length - 1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: 'content' },
    });
  });

  test('22. Regression: Returning to All Categories and All Severities restores the complete result set', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Start with filters applied
    await harness.getResult().setSeverityFilter('critical');
    await harness.getResult().setCategoryFilter('content');
    harness.render();

    calls.loadIssues.length = 0;

    // Return Category to All
    await harness.getResult().setCategoryFilter('all');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().severityFilter, 'critical');
    assert.deepStrictEqual(calls.loadIssues[0], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: 'critical', category: undefined },
    });

    // Return Severity to All
    await harness.getResult().setSeverityFilter('all');
    harness.render();

    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.deepStrictEqual(calls.loadIssues[1], {
      auditRunId: 'run-1',
      options: { limit: 25, offset: 0, severity: undefined, category: undefined },
    });
  });

  test('23. Regression: Pagination resets when filters change', async () => {
    const { props, calls } = createMockProps();
    const harness = createHookHarness(() => useSiteAuditWorkspace(props));

    harness.render();
    harness.runEffects();

    // Go to page 3
    await harness.getResult().setIssuesPage(3);
    harness.render();
    assert.strictEqual(harness.getResult().issuesPage, 3);

    calls.loadIssues.length = 0;

    // Change severity -> page resets to 1, offset 0
    await harness.getResult().setSeverityFilter('warning');
    harness.render();

    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues[0].options && (calls.loadIssues[0].options as { offset: number }).offset, 0);

    // Go to page 2
    await harness.getResult().setIssuesPage(2);
    harness.render();
    assert.strictEqual(harness.getResult().issuesPage, 2);

    // Change category -> page resets to 1, offset 0
    await harness.getResult().setCategoryFilter('content');
    harness.render();

    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues[calls.loadIssues.length - 1].options && (calls.loadIssues[calls.loadIssues.length - 1].options as { offset: number }).offset, 0);

    // Go to page 4
    await harness.getResult().setIssuesPage(4);
    harness.render();
    assert.strictEqual(harness.getResult().issuesPage, 4);

    // Reset filters -> page resets to 1, offset 0
    await harness.getResult().resetIssuesFilters();
    harness.render();

    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(calls.loadIssues[calls.loadIssues.length - 1].options && (calls.loadIssues[calls.loadIssues.length - 1].options as { offset: number }).offset, 0);
  });

  test('24. Regression: Scopes issues count to selectedAuditRunId to prevent cross-audit stale counts', () => {
    const { props } = createMockProps({
      issuesData: {
        audit_run_id: 'other-run',
        issues: [],
        total: 99,
        limit: 25,
        offset: 0,
      },
    });

    const harness = createHookHarness(() => useSiteAuditWorkspace(props));
    harness.render();

    // selectedAuditRunId is 'run-1', but issuesData belongs to 'other-run'
    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');
    assert.strictEqual(harness.getResult().totalIssuesCount, 0);
  });

  test('25. Site Audit Workspace: can select and load an audit run older than the latest 100', async () => {
    // 120 audit runs, where run-115 is at index 114
    const historicalRuns = Array.from({ length: 120 }, (_, i) => ({
      id: `run-${i + 1}`,
      project_id: 'p-1',
      seed_url: `https://site.com/${i + 1}`,
      status: 'completed' as const,
      started_at: new Date(Date.now() - i * 3600000).toISOString(),
      completed_at: null,
      stats: {},
      pages_crawled: 0,
      discovered_count: 0,
      errors_count: 0,
    }));

    const { props, calls } = createMockProps({
      auditRuns: historicalRuns,
    });

    const harness = createHookHarness(() => useSiteAuditWorkspace(props));
    harness.render();

    // Default selection is run-1 (index 0)
    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');

    // Select audit run #115 (older than the latest 100)
    await harness.getResult().selectAudit('run-115');
    harness.render();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-115');
    assert.strictEqual(harness.getResult().selectedAuditRun?.id, 'run-115');
    assert.strictEqual(harness.getResult().selectedAuditRun?.seed_url, 'https://site.com/115');

    // Verifies that data loading was dispatched for run-115 across all domains
    assert.strictEqual(calls.loadAuditDetails[calls.loadAuditDetails.length - 1], 'run-115');
    assert.strictEqual(calls.loadPages[calls.loadPages.length - 1].auditRunId, 'run-115');
    assert.strictEqual(calls.loadIssues[calls.loadIssues.length - 1].auditRunId, 'run-115');
    assert.strictEqual(calls.loadLinks[calls.loadLinks.length - 1].auditRunId, 'run-115');
  });

  test('26. Phase 8.2: Project filter synchronization selects first audit of new project and dispatches data fetch', () => {
    const runs = [
      makeAuditRun('run-a1', 'completed', 'https://a1.com', 'p-a'),
      makeAuditRun('run-a2', 'completed', 'https://a2.com', 'p-a'),
      makeAuditRun('run-b1', 'completed', 'https://b1.com', 'p-b'),
      makeAuditRun('run-b2', 'failed', 'https://b2.com', 'p-b'),
    ];

    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: runs,
      projectFilterId: 'p-a',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    // Initial state: project p-a filtered, run-a1 selected
    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-a1');
    assert.strictEqual(harness.getResult().filteredAuditRuns.length, 2);
    assert.strictEqual(harness.getResult().filteredAuditRuns[0].id, 'run-a1');
    assert.strictEqual(harness.getResult().filteredAuditRuns[1].id, 'run-a2');

    // Now switch projectFilterId to 'p-b'
    currentProps = { ...props, projectFilterId: 'p-b' };
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-b1');
    assert.strictEqual(harness.getResult().filteredAuditRuns.length, 2);
    assert.strictEqual(harness.getResult().filteredAuditRuns[0].id, 'run-b1');
    assert.strictEqual(harness.getResult().filteredAuditRuns[1].id, 'run-b2');

    // Data fetch should have been dispatched for run-b1
    assert.strictEqual(calls.loadAuditDetails[calls.loadAuditDetails.length - 1], 'run-b1');
  });

  test('27. Phase 8.2: Project filter synchronization when switching to project with 0 audits clears selection and site audit data', () => {
    const runs = [
      makeAuditRun('run-a1', 'completed', 'https://a1.com', 'p-a'),
    ];

    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: runs,
      projectFilterId: 'p-a',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-a1');

    // Switch to empty project 'p-empty'
    const initialClearCalls = calls.clearSiteAuditData;
    currentProps = { ...props, projectFilterId: 'p-empty' };
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, null);
    assert.strictEqual(harness.getResult().filteredAuditRuns.length, 0);
    assert.ok(calls.clearSiteAuditData > initialClearCalls);
  });

  test('28. Phase 8.2: Synchronous stale data and filter purge when project filter changes', () => {
    const runs = [
      makeAuditRun('run-a1', 'completed', 'https://a1.com', 'p-a'),
      makeAuditRun('run-b1', 'completed', 'https://b1.com', 'p-b'),
    ];

    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: runs,
      projectFilterId: 'p-a',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    // Verify clear was called when switching project
    const clearSiteAuditBefore = calls.clearSiteAuditData;
    const clearDetailsBefore = calls.clearAuditDetails;

    currentProps = { ...props, projectFilterId: 'p-b' };
    harness.render();

    assert.strictEqual(calls.clearSiteAuditData, clearSiteAuditBefore + 1);
    assert.strictEqual(calls.clearAuditDetails, clearDetailsBefore + 1);
    assert.strictEqual(harness.getResult().severityFilter, 'all');
    assert.strictEqual(harness.getResult().categoryFilter, 'all');
    assert.strictEqual(harness.getResult().issuesPage, 1);
    assert.strictEqual(harness.getResult().pagesPage, 1);
    assert.strictEqual(harness.getResult().linksPage, 1);
  });

  test('29. Phase 8.2: initialAuditRunId prop changes select and fetch historical audit', () => {
    const runs = [
      makeAuditRun('run-1', 'completed', 'https://site1.com', 'p-1'),
      makeAuditRun('run-2', 'completed', 'https://site2.com', 'p-1'),
    ];

    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: runs,
      initialAuditRunId: 'run-1',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');

    // Now update initialAuditRunId to 'run-2'
    currentProps = { ...props, initialAuditRunId: 'run-2' };
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-2');
    assert.strictEqual(calls.loadAuditDetails[calls.loadAuditDetails.length - 1], 'run-2');
  });

  test('30. Phase 8.2: Headings level and tag formatting logic', () => {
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

    assert.strictEqual(getHeadingTagLabel({ tag: 'h1' }), 'H1');
    assert.strictEqual(getHeadingTagLabel({ tag: 'H2' }), 'H2');
    assert.strictEqual(getHeadingTagLabel({ level: 1 }), 'H1');
    assert.strictEqual(getHeadingTagLabel({ level: 2 }), 'H2');
    assert.strictEqual(getHeadingTagLabel({ level: 3 }), 'H3');
    assert.strictEqual(getHeadingTagLabel({ level: '4' }), 'H4');
    assert.strictEqual(getHeadingTagLabel({ level: 'h5' }), 'H5');
    assert.strictEqual(getHeadingTagLabel({}), 'H');
    assert.strictEqual(getHeadingTagLabel({ tag: '', level: null }), 'H');
  });

  test('31. Phase 8.3: When active audit run is deleted, automatically falls back to next remaining completed run and purges stale data', () => {
    const run1 = makeAuditRun('run-1', 'completed', 'https://example.test/1', 'p-example');
    const run2 = makeAuditRun('run-2', 'completed', 'https://example.test/2', 'p-example');
    const runs = [run1, run2];

    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: runs,
      projectFilterId: 'p-example',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');

    // Simulate deleting 'run-1': auditRuns now only has 'run-2'
    const clearSiteAuditBefore = calls.clearSiteAuditData;
    const clearDetailsBefore = calls.clearAuditDetails;

    currentProps = { ...props, auditRuns: [run2], projectFilterId: 'p-example' };
    harness.render();
    harness.runEffects();

    // Verify stale data and details were cleared
    assert.strictEqual(calls.clearSiteAuditData, clearSiteAuditBefore + 1);
    assert.strictEqual(calls.clearAuditDetails, clearDetailsBefore + 1);

    // Verify automatic fallback to run-2
    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-2');
    assert.strictEqual(harness.getResult().filteredAuditRuns.length, 1);
    assert.strictEqual(harness.getResult().filteredAuditRuns[0].id, 'run-2');

    // Verify data fetch was triggered for run-2
    assert.strictEqual(calls.loadAuditDetails[calls.loadAuditDetails.length - 1], 'run-2');
  });

  test('32. Phase 8.3: When all audit runs are deleted for active project, selection clears cleanly to null without errors', () => {
    const run1 = makeAuditRun('run-1', 'completed', 'https://example.test/1', 'p-example');
    let currentProps: UseSiteAuditWorkspaceProps;
    const { props, calls } = createMockProps({
      auditRuns: [run1],
      projectFilterId: 'p-example',
    });
    currentProps = props;

    const harness = createHookHarness(() => useSiteAuditWorkspace(currentProps));
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, 'run-1');

    // Delete the only run
    const clearSiteAuditBefore = calls.clearSiteAuditData;
    currentProps = { ...props, auditRuns: [], projectFilterId: 'p-example' };
    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditRunId, null);
    assert.strictEqual(harness.getResult().filteredAuditRuns.length, 0);
    assert.ok(calls.clearSiteAuditData > clearSiteAuditBefore);
  });
});
