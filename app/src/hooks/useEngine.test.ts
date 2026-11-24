/**
 * Unit & Integration Tests for useEngine React Hook under StrictMode.
 *
 * Verifies:
 * 1. StrictMode setup -> cleanup -> setup lifecycle replay.
 * 2. Old initialization Promise resolving after cleanup.
 * 3. Old refreshStatus() request resolving after cleanup and out-of-order responses.
 * 4. Old initialization Promise rejecting after cleanup.
 * 5. Second setup receiving and processing engine events.
 * 6. Real unmount / remount lifecycle.
 * 7. Stale callbacks from setup 1 cannot mutate state during setup 2.
 */

import test, { describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import * as React from 'react';
import {
  useEngine,
  resetEngineInitPromise,
  ensureEngineInitialized,
  MAX_EARLY_REPORT_BUFFER_SIZE,
  setBoundedEarlyEntry,
} from './useEngine.ts';
import type {
  UseEngineOptions,
} from './useEngine.ts';
import type {
  CancelAuditAck,
  EngineErrorEvent,
  EngineEvent,
  ExportDataAck,
  ExportDataOptions,
  GenerateReportAck,
  GetAuditDetailsAck,
  GetPageDetailsAck,
  ListAuditRunsAck,
  ListIssuesAck,
  ListIssuesOptions,
  ListLinksAck,
  ListLinksOptions,
  ListPagesAck,
  ListPagesOptions,
  ListProjectsAck,
  ListProjectsData,
  ProgressEvent,
  ReadyEvent,
  ReportGeneratedEvent,
  ReportType,
  StartAuditAck,
  SystemStatusEvent,
  UnlistenFn,
} from '../api/engine.ts';

// ---------------------------------------------------------------------------
// Controllable Deferred Helper
// ---------------------------------------------------------------------------

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

// ---------------------------------------------------------------------------
// Deterministic React Hook Test Harness
// ---------------------------------------------------------------------------

interface HarnessStateMutation {
  slot: number;
  oldValue: unknown;
  newValue: unknown;
}

function createHookHarness<P, R>(hookFn: (props?: P) => R) {
  const stateSlots: unknown[] = [];
  const refSlots: Array<{ current: unknown }> = [];
  const callbacks: Array<{ fn: unknown; deps?: unknown[] }> = [];
  let pendingEffects: Array<() => void | (() => void)> = [];
  const activeCleanups: Array<() => void> = [];

  const mutations: HarnessStateMutation[] = [];
  let currentResult: R | undefined;

  let stateIdx = 0;
  let refIdx = 0;
  let callbackIdx = 0;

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
        stateSlots[idx] = next;
        mutations.push({ slot: idx, oldValue: prev, newValue: next });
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

    useEffect(effect: () => void | (() => void)) {
      pendingEffects.push(effect);
    },
  };

  function render(props?: P): R {
    stateIdx = 0;
    refIdx = 0;
    callbackIdx = 0;
    pendingEffects = [];

    // Attach mock dispatcher to React internals
    const internals = (React as unknown as {
      __CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE: { H: unknown };
    }).__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE;

    const prevDispatcher = internals.H;
    internals.H = dispatcher;
    try {
      currentResult = hookFn(props);
      return currentResult;
    } finally {
      internals.H = prevDispatcher;
    }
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
        cleanup();
      }
    }
  }

  return {
    render,
    runEffects,
    runCleanup,
    getResult: () => currentResult!,
    getMutations: () => [...mutations],
    clearMutations: () => {
      mutations.length = 0;
    },
    getStateSlot: (idx: number) => stateSlots[idx],
  };
}

// ---------------------------------------------------------------------------
// Mock Data Helpers
// ---------------------------------------------------------------------------

function makeReadyEvent(dbPath = 'C:\\data\\seo_audit.db'): ReadyEvent {
  return {
    type: 'ready',
    request_id: 'req-ready-1',
    db_path: dbPath,
    recovered_audits: 0,
    protocol_version: '1.0.0',
  };
}

function makeSystemStatusEvent(count = 1, completedAuditsCount = 0): SystemStatusEvent {
  return {
    type: 'ack',
    request_id: 'req-status-1',
    action: 'get_system_status',
    status: 'ok',
    data: {
      initialized: true,
      db_path: 'C:\\data\\seo_audit.db',
      protocol_version: '1.0.0',
      active_audit: null,
      projects_count: count,
      completed_audits_count: completedAuditsCount,
    },
  };
}

function makeStartAuditAck(auditRunId = 'audit-test-1'): StartAuditAck {
  return {
    type: 'ack',
    request_id: 'req-start-1',
    action: 'start_audit',
    status: 'starting',
    audit_run_id: auditRunId,
  };
}

function makeCancelAuditAck(auditRunId = 'audit-test-1'): CancelAuditAck {
  return {
    type: 'ack',
    request_id: 'req-cancel-1',
    action: 'cancel_audit',
    status: 'cancelling',
    audit_run_id: auditRunId,
  };
}

function makeListProjectsAck(count = 2): ListProjectsAck {
  return {
    type: 'ack',
    request_id: 'req-proj-1',
    action: 'list_projects',
    status: 'ok',
    data: {
      projects: [
        {
          id: 'proj-1',
          name: 'Project Alpha',
          domain: 'alpha.com',
          created_at: '2026-11-21T00:00:00Z',
          updated_at: '2026-11-21T00:00:00Z',
          settings: {},
          audit_count: 5,
        },
        {
          id: 'proj-2',
          name: 'Project Beta',
          domain: 'beta.com',
          created_at: '2026-11-21T01:00:00Z',
          updated_at: '2026-11-21T01:00:00Z',
          settings: {},
          audit_count: 2,
        },
      ].slice(0, count),
      count,
    },
  };
}

function makeListAuditRunsAck(count = 2, projectId = 'proj-1'): ListAuditRunsAck {
  return {
    type: 'ack',
    request_id: 'req-runs-1',
    action: 'list_audit_runs',
    status: 'ok',
    data: {
      audit_runs: [
        {
          id: 'run-1',
          project_id: projectId,
          seed_url: 'https://alpha.com',
          status: 'completed' as const,
          started_at: '2026-11-21T02:00:00Z',
          completed_at: '2026-11-21T02:05:00Z',
          stats: { pages_crawled: 42 },
          pages_crawled: 42,
          discovered_count: 60,
          errors_count: 0,
        },
        {
          id: 'run-2',
          project_id: projectId,
          seed_url: 'https://alpha.com/docs',
          status: 'failed' as const,
          started_at: '2026-11-21T03:00:00Z',
          completed_at: '2026-11-21T03:01:00Z',
          stats: { pages_crawled: 4 },
          pages_crawled: 4,
          discovered_count: 8,
          errors_count: 1,
        },
        {
          id: 'run-3',
          project_id: projectId,
          seed_url: 'https://alpha.com/blog',
          status: 'completed' as const,
          started_at: '2026-11-21T04:00:00Z',
          completed_at: '2026-11-21T04:02:00Z',
          stats: { pages_crawled: 15 },
          pages_crawled: 15,
          discovered_count: 20,
          errors_count: 0,
        },
      ].slice(0, count),
      count,
      total: count,
    },
  };
}

function makeGetAuditDetailsAck(auditRunId = 'run-1', projectId = 'proj-1'): GetAuditDetailsAck {
  return {
    type: 'ack',
    request_id: 'req-details-1',
    action: 'get_audit_details',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      audit_run: {
        id: auditRunId,
        project_id: projectId,
        seed_url: 'https://alpha.com',
        status: 'completed' as const,
        started_at: '2026-11-21T02:00:00Z',
        completed_at: '2026-11-21T02:05:00Z',
        config: {},
        stats: { pages_crawled: 42 },
        errors: [],
        discovered_urls_count: 60,
      },
      project: {
        id: projectId,
        name: 'Project Alpha',
        domain: 'alpha.com',
        created_at: '2026-11-21T00:00:00Z',
        updated_at: '2026-11-21T00:00:00Z',
        settings: {},
      },
      pages_count: 42,
      links_count: {
        total: 140,
        internal: 120,
        external: 20,
      },
      issues_count: {
        total: 7,
        by_severity: {
          critical: 1,
          warning: 4,
          info: 2,
        },
        by_category: {
          seo: 5,
          security: 2,
        },
      },
    },
  };
}

function makeGenerateReportAck(
  auditRunId = 'run-1',
  requestId = 'req-report-ack-1'
): GenerateReportAck {
  return {
    type: 'ack',
    request_id: requestId,
    action: 'generate_report',
    status: 'generating',
    audit_run_id: auditRunId,
  };
}

function makeReportGeneratedEvent(
  auditRunId = 'run-1',
  reportType: ReportType = 'client',
  requestId = 'req-report-ack-1',
  outputPath = 'C:\\reports\\audit-run-1.pdf'
): ReportGeneratedEvent {
  return {
    type: 'report_generated',
    request_id: requestId,
    audit_run_id: auditRunId,
    report_type: reportType,
    output_path: outputPath,
    page_count: 5,
    domain: 'example.com',
  };
}

function makeExportDataAck(
  auditRunId = 'run-1',
  requestId = 'req-export-ack-1'
): ExportDataAck {
  return {
    type: 'ack',
    request_id: requestId,
    action: 'export_data',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      file_path: 'C:\\exports\\pages.csv',
      filename: 'pages.csv',
      dataset_type: 'pages',
      file_format: 'csv',
      row_count: 50,
      file_size_bytes: 2048,
      generated_at: '2026-11-23T12:00:00Z',
    },
  };
}

function makeListPagesAck(
  auditRunId = 'run-1',
  count = 2,
  total = 2,
  limit = 50,
  offset = 0
): ListPagesAck {
  return {
    type: 'ack',
    request_id: 'req-pages-1',
    action: 'list_pages',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      audit_run_id: auditRunId,
      pages: [
        {
          id: 1,
          audit_run_id: auditRunId,
          url: 'https://example.com/page-1',
          final_url: 'https://example.com/page-1',
          status_code: 200,
          depth: 0,
          content_type: 'text/html',
          response_time_ms: 50.0,
          content_length: 1024,
          success: true,
          is_html: true,
          is_redirect: false,
          redirect_count: 0,
          error: null,
          error_type: null,
          crawled_at: '2026-11-21T00:00:00Z',
        },
        {
          id: 2,
          audit_run_id: auditRunId,
          url: 'https://example.com/page-2',
          final_url: 'https://example.com/page-2',
          status_code: 404,
          depth: 1,
          content_type: 'text/html',
          response_time_ms: 120.0,
          content_length: 512,
          success: true,
          is_html: true,
          is_redirect: false,
          redirect_count: 0,
          error: null,
          error_type: null,
          crawled_at: '2026-11-21T00:01:00Z',
        },
        {
          id: 3,
          audit_run_id: auditRunId,
          url: 'https://example.com/page-3',
          final_url: 'https://example.com/page-3',
          status_code: 200,
          depth: 1,
          content_type: 'text/html',
          response_time_ms: 75.0,
          content_length: 2048,
          success: true,
          is_html: true,
          is_redirect: false,
          redirect_count: 0,
          error: null,
          error_type: null,
          crawled_at: '2026-11-21T00:02:00Z',
        },
      ].slice(0, count),
      total,
      limit,
      offset,
    },
  };
}

function makeListIssuesAck(
  auditRunId = 'run-1',
  count = 2,
  total = 2,
  limit = 50,
  offset = 0
): ListIssuesAck {
  return {
    type: 'ack',
    request_id: 'req-issues-1',
    action: 'list_issues',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      audit_run_id: auditRunId,
      issues: [
        {
          id: 101,
          audit_run_id: auditRunId,
          page_id: 1,
          code: 'missing_title',
          category: 'content',
          severity: 'critical',
          message: 'Page is missing title tag',
          details: {},
          created_at: '2026-11-21T00:00:00Z',
        },
        {
          id: 102,
          audit_run_id: auditRunId,
          page_id: 2,
          code: 'status_404',
          category: 'http',
          severity: 'warning',
          message: 'Page returned 404',
          details: {},
          created_at: '2026-11-21T00:01:00Z',
        },
        {
          id: 103,
          audit_run_id: auditRunId,
          page_id: null,
          code: 'robots_txt_unreachable',
          category: 'crawl',
          severity: 'info',
          message: 'Robots.txt unreachable',
          details: {},
          created_at: '2026-11-21T00:02:00Z',
        },
      ].slice(0, count),
      total,
      limit,
      offset,
    },
  };
}

function makeListLinksAck(
  auditRunId = 'run-1',
  count = 2,
  total = 2,
  limit = 50,
  offset = 0
): ListLinksAck {
  return {
    type: 'ack',
    request_id: 'req-links-1',
    action: 'list_links',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      audit_run_id: auditRunId,
      items: [
        {
          id: 1,
          audit_run_id: auditRunId,
          source_page_id: 1,
          source_url: 'https://example.com/page-1',
          target_page_id: 2,
          url: 'https://example.com/page-2',
          target_url: 'https://example.com/page-2',
          raw_href: '/page-2',
          anchor_text: 'Go to page 2',
          rel: null,
          target_attr: null,
          is_internal: true,
          is_nofollow: false,
          is_sponsored: false,
          is_ugc: false,
          target_status_code: 200,
          target_final_url: 'https://example.com/page-2',
        },
        {
          id: 2,
          audit_run_id: auditRunId,
          source_page_id: 1,
          source_url: 'https://example.com/page-1',
          target_page_id: null,
          url: 'https://external.com/partner',
          target_url: 'https://external.com/partner',
          raw_href: 'https://external.com/partner',
          anchor_text: 'External Partner',
          rel: 'nofollow',
          target_attr: '_blank',
          is_internal: false,
          is_nofollow: true,
          is_sponsored: false,
          is_ugc: false,
          target_status_code: null,
          target_final_url: null,
        },
        {
          id: 3,
          audit_run_id: auditRunId,
          source_page_id: 2,
          source_url: 'https://example.com/page-2',
          target_page_id: 1,
          url: 'https://example.com/page-1',
          target_url: 'https://example.com/page-1',
          raw_href: '/',
          anchor_text: 'Home',
          rel: null,
          target_attr: null,
          is_internal: true,
          is_nofollow: false,
          is_sponsored: false,
          is_ugc: false,
          target_status_code: 200,
          target_final_url: 'https://example.com/page-1',
        },
      ].slice(0, count),
      links: [],
      total,
      limit,
      offset,
    },
  };
}

function makeGetPageDetailsAck(
  auditRunId = 'run-1',
  pageId = 1
): GetPageDetailsAck {
  return {
    type: 'ack',
    request_id: 'req-pagedetails-1',
    action: 'get_page_details',
    status: 'ok',
    audit_run_id: auditRunId,
    data: {
      audit_run_id: auditRunId,
      page_id: pageId,
      page: {
        id: pageId,
        audit_run_id: auditRunId,
        url: `https://example.com/page-${pageId}`,
        final_url: `https://example.com/page-${pageId}`,
        status_code: 200,
        depth: 0,
        content_type: 'text/html',
        response_time_ms: 45.0,
        content_length: 3400,
        success: true,
        is_html: true,
        is_redirect: false,
        redirect_count: 0,
        error: null,
        error_type: null,
        headers: { 'content-type': 'text/html' },
        redirect_history: [],
        discovered_links: [`https://example.com/page-${pageId + 1}`],
        crawled_at: '2026-11-21T00:00:00Z',
      },
      seo_metadata: {
        page_id: pageId,
        audit_run_id: auditRunId,
        title: `Page Title ${pageId}`,
        titles: [`Page Title ${pageId}`],
        meta_description: `Meta Description ${pageId}`,
        meta_descriptions: [`Meta Description ${pageId}`],
        canonical_url: `https://example.com/page-${pageId}`,
        canonical_urls: [`https://example.com/page-${pageId}`],
        headings: [{ level: 1, text: `Main Heading ${pageId}` }],
        h1_count: 1,
        h2_count: 0,
        h3_count: 0,
        meta_robots: ['index', 'follow'],
        robots_directives: ['index', 'follow'],
        images: [],
        images_count: 0,
        images_missing_alt_count: 0,
        images_empty_alt_count: 0,
        hreflangs: [],
        open_graph: { 'og:title': `Page Title ${pageId}` },
        twitter_card: {},
        lang: 'en',
        charset: 'utf-8',
        viewport: 'width=device-width',
        base_href: null,
        text_content: `Page content for ${pageId}`,
        word_count: 4,
        text_sample: `Page content for ${pageId}`,
      },
      issues: [
        {
          id: 201,
          audit_run_id: auditRunId,
          page_id: pageId,
          code: 'h1_missing_subheadings',
          category: 'content',
          severity: 'info',
          message: 'No H2 tags found',
          details: {},
          created_at: '2026-11-21T00:00:00Z',
        },
      ],
      inlinks_count: 4,
      outlinks_count: 6,
      links_count: {
        inlinks: 4,
        outlinks: 6,
      },
    },
  };
}

// ---------------------------------------------------------------------------
// Test Suite
// ---------------------------------------------------------------------------

describe('useEngine React StrictMode Lifecycle & Race Conditions', () => {
  beforeEach(() => {
    resetEngineInitPromise();
  });

  test('1. StrictMode setup -> cleanup -> setup lifecycle replay', async () => {
    let subscribeCount = 0;
    let unlistenCount = 0;

    const mockSubscribe = (): UnlistenFn => {
      subscribeCount++;
      return () => {
        unlistenCount++;
      };
    };

    const mockInitEngine = async () => makeReadyEvent();
    const mockGetSystemStatus = async () => makeSystemStatusEvent();

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        _testOverrides: {
          initEngine: mockInitEngine,
          getSystemStatus: mockGetSystemStatus,
          subscribeToEngineEvents: mockSubscribe,
        },
      })
    );

    // Initial Render & Setup 1
    harness.render();
    assert.strictEqual(harness.getResult().initStatus, 'initializing');
    harness.runEffects(); // Setup 1 runs
    assert.strictEqual(subscribeCount, 1);
    assert.strictEqual(unlistenCount, 0);

    // StrictMode Cleanup 1
    harness.runCleanup();
    assert.strictEqual(unlistenCount, 1);

    // StrictMode Setup 2 (Same component instance replay)
    harness.render();
    harness.runEffects(); // Setup 2 runs
    assert.strictEqual(subscribeCount, 2);
    assert.strictEqual(unlistenCount, 1);

    // Allow async initialization to settle
    await Promise.resolve();
    await Promise.resolve();

    // Verify final state is ready and subscribed
    assert.strictEqual(harness.getStateSlot(0), 'ready'); // initStatus
    assert.strictEqual(harness.getStateSlot(2), 'C:\\data\\seo_audit.db'); // dbPath
    assert.strictEqual(harness.getStateSlot(1), null); // initError
  });

  test('2. Old initialization Promise resolving after cleanup does not update stale generation', async () => {
    const initDeferred = createDeferred<ReadyEvent>();
    const statusDeferred = createDeferred<SystemStatusEvent>();

    const harness = createHookHarness(() =>
      useEngine({
        _testOverrides: {
          initEngine: () => initDeferred.promise,
          getSystemStatus: () => statusDeferred.promise,
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Setup 1
    harness.render();
    harness.runEffects();
    assert.strictEqual(harness.getStateSlot(0), 'initializing');

    // StrictMode Cleanup 1
    harness.runCleanup();

    // StrictMode Setup 2 (effectGen incremented to 2)
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Now resolve the single-flight initialization promise
    initDeferred.resolve(makeReadyEvent('C:\\path\\prod.db'));
    await Promise.resolve();
    await Promise.resolve();

    // Verify mutations: Only Setup 2 should have applied the ready state
    // Slot 0 (initStatus) set to 'ready', Slot 2 (dbPath) set to 'C:\path\prod.db', Slot 1 (initError) set to null
    const statusMutations = harness.getMutations().filter((m) => m.slot === 0);
    // There should be exactly ONE transition to 'ready', not duplicate from setup 1 and setup 2
    assert.strictEqual(statusMutations.length, 1);
    assert.strictEqual(statusMutations[0].newValue, 'ready');
    assert.strictEqual(harness.getStateSlot(2), 'C:\\path\\prod.db');
  });

  test('3. Old refreshStatus() request resolving after cleanup is discarded', async () => {
    let statusCallCount = 0;
    const statusDeferred1 = createDeferred<SystemStatusEvent>();
    const statusDeferred2 = createDeferred<SystemStatusEvent>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false, // Control status directly
        _testOverrides: {
          getSystemStatus: async () => {
            statusCallCount++;
            return statusCallCount === 1 ? statusDeferred1.promise : statusDeferred2.promise;
          },
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Setup 1
    harness.render();
    harness.runEffects();

    // Trigger refreshStatus from Setup 1
    void harness.getResult().refreshStatus();
    assert.strictEqual(statusCallCount, 1);

    // StrictMode Cleanup 1 & Setup 2
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    // Trigger refreshStatus from Setup 2
    void harness.getResult().refreshStatus();
    assert.strictEqual(statusCallCount, 2);

    harness.clearMutations();

    // Resolve Setup 1 with OLD data (projects_count: 5)
    statusDeferred1.resolve(makeSystemStatusEvent(5));
    await Promise.resolve();
    await Promise.resolve();

    // State slot 3 is systemStatus. Verify setup 1 response was dropped!
    const slot3MutationsAfter1 = harness.getMutations().filter((m) => m.slot === 3);
    assert.strictEqual(slot3MutationsAfter1.length, 0);

    // Resolve Setup 2 with NEW data (projects_count: 10)
    statusDeferred2.resolve(makeSystemStatusEvent(10));
    await Promise.resolve();
    await Promise.resolve();

    // Verify Setup 2 response updated state
    const slot3MutationsAfter2 = harness.getMutations().filter((m) => m.slot === 3);
    assert.strictEqual(slot3MutationsAfter2.length, 1);
    const updatedStatus = slot3MutationsAfter2[0].newValue as SystemStatusEvent['data'];
    assert.strictEqual(updatedStatus.projects_count, 10);
  });

  test('3b. Out-of-order refreshStatus() within the same generation discards older response', async () => {
    const req1Deferred = createDeferred<SystemStatusEvent>();
    const req2Deferred = createDeferred<SystemStatusEvent>();
    let callIdx = 0;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getSystemStatus: () => {
            callIdx++;
            return callIdx === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Issue Request 1 then Request 2
    void harness.getResult().refreshStatus();
    void harness.getResult().refreshStatus();
    assert.strictEqual(callIdx, 2);

    harness.clearMutations();

    // Request 2 completes FIRST with projects_count = 99
    req2Deferred.resolve(makeSystemStatusEvent(99));
    await new Promise((r) => setTimeout(r, 10));

    const currentStatus = harness.getStateSlot(3) as SystemStatusEvent['data'];
    assert.strictEqual(currentStatus?.projects_count, 99);

    // Request 1 completes LATER with stale projects_count = 1
    req1Deferred.resolve(makeSystemStatusEvent(1));
    await new Promise((r) => setTimeout(r, 10));

    // Stale Request 1 should be completely discarded!
    const statusAfterStale = harness.getStateSlot(3) as SystemStatusEvent['data'];
    assert.strictEqual(statusAfterStale?.projects_count, 99);
  });

  test('4. Old initialization Promise rejecting after cleanup does not set error state in setup 2', async () => {
    const initDeferred = createDeferred<ReadyEvent>();

    const harness = createHookHarness(() =>
      useEngine({
        _testOverrides: {
          initEngine: () => initDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Setup 1
    harness.render();
    harness.runEffects();

    // Cleanup 1
    harness.runCleanup();

    // Setup 2
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Now Setup 1's promise rejects
    initDeferred.reject(new Error('Initial connection failed'));
    await Promise.resolve();
    await Promise.resolve();

    // Verify Setup 1's error was NOT applied to the replayed instance
    // Slot 0 is initStatus, Slot 1 is initError
    assert.notStrictEqual(harness.getStateSlot(0), 'error');
    assert.strictEqual(harness.getStateSlot(1), null);
  });

  test('5. Second setup receiving and processing engine events', async () => {
    let capturedListener: ((event: EngineEvent) => void) | null = null;
    let listenerGen = 0;

    const mockSubscribe = (cb: (event: EngineEvent) => void): UnlistenFn => {
      listenerGen++;
      capturedListener = cb;
      return () => {
        if (capturedListener === cb) {
          capturedListener = null;
        }
      };
    };

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: mockSubscribe,
        },
      })
    );

    // StrictMode Setup 1 -> Cleanup 1 -> Setup 2
    harness.render();
    harness.runEffects();
    assert.strictEqual(listenerGen, 1);

    harness.runCleanup();
    assert.strictEqual(capturedListener, null); // Setup 1 listener cleaned up

    harness.render();
    harness.runEffects();
    assert.strictEqual(listenerGen, 2);
    const listenerAfterReplay = capturedListener as ((event: EngineEvent) => void) | null;
    assert.ok(listenerAfterReplay !== null);

    // Emit progress event to Setup 2
    const progressEvent: ProgressEvent = {
      type: 'progress',
      request_id: 'req-prog-1',
      audit_run_id: 'audit-run-777',
      crawled_count: 42,
      current_url: 'https://example.com/page1',
      status_code: 200,
      response_time_ms: 120,
      success: true,
    };
    listenerAfterReplay(progressEvent);

    // Verify reactive state updates in Setup 2
    // Slot 4: isAuditRunning, Slot 5: activeAuditId, Slot 6: crawlProgress
    assert.strictEqual(harness.getStateSlot(4), true); // isAuditRunning
    assert.strictEqual(harness.getStateSlot(5), 'audit-run-777'); // activeAuditId
    assert.deepStrictEqual(harness.getStateSlot(6), progressEvent); // crawlProgress
  });

  test('6. Real unmount / remount lifecycle safety', async () => {
    const readyDeferred = createDeferred<ReadyEvent>();
    let activeListener: ((event: EngineEvent) => void) | null = null;

    const harness = createHookHarness(() =>
      useEngine({
        _testOverrides: {
          initEngine: () => readyDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (cb) => {
            activeListener = cb;
            return () => {
              activeListener = null;
            };
          },
        },
      })
    );

    // Initial mount and effect setup
    harness.render();
    harness.runEffects();

    // Real unmount
    harness.runCleanup();
    assert.strictEqual(activeListener, null);

    harness.clearMutations();

    // Settle promise AFTER unmount
    readyDeferred.resolve(makeReadyEvent());
    await new Promise((r) => setTimeout(r, 10));

    // Verify zero mutations after unmount
    assert.strictEqual(harness.getMutations().length, 0);

    // Real remount with reset (simulating fresh session or termination recovery)
    resetEngineInitPromise();

    const remountHarness = createHookHarness(() =>
      useEngine({
        _testOverrides: {
          initEngine: async () => makeReadyEvent('C:\\remount\\seo.db'),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    remountHarness.render();
    remountHarness.runEffects();
    await new Promise((r) => setTimeout(r, 10));

    assert.strictEqual(remountHarness.getStateSlot(0), 'ready');
    assert.strictEqual(remountHarness.getStateSlot(2), 'C:\\remount\\seo.db');
  });

  test('7. Verify no stale callback from setup 1 updates state during setup 2', async () => {
    const initDeferred = createDeferred<ReadyEvent>();
    const statusDeferred = createDeferred<SystemStatusEvent>();

    let listenersRegistered = 0;
    const listeners: Array<(event: EngineEvent) => void> = [];

    const harness = createHookHarness(() =>
      useEngine({
        _testOverrides: {
          initEngine: () => initDeferred.promise,
          getSystemStatus: () => statusDeferred.promise,
          subscribeToEngineEvents: (cb) => {
            listenersRegistered++;
            listeners.push(cb);
            return () => {};
          },
        },
      })
    );

    // 1. Setup 1 executes
    harness.render();
    harness.runEffects();
    assert.strictEqual(listenersRegistered, 1);

    // 2. StrictMode Cleanup 1
    harness.runCleanup();

    // 3. Setup 2 executes
    harness.render();
    harness.runEffects();
    assert.strictEqual(listenersRegistered, 2);

    harness.clearMutations();

    // 4. Stale event dispatched directly to Listener 1 from Setup 1
    listeners[0]({
      type: 'progress',
      request_id: 'stale-req',
      audit_run_id: 'stale-audit',
      crawled_count: 999,
      current_url: 'https://stale.com',
      status_code: 200,
      response_time_ms: 50,
      success: true,
    });

    // Verify that Listener 1 was dropped and caused 0 state mutations!
    assert.strictEqual(harness.getMutations().length, 0);

    // 5. Now dispatch the event to Listener 2 from Setup 2
    listeners[1]({
      type: 'progress',
      request_id: 'valid-req',
      audit_run_id: 'valid-audit',
      crawled_count: 100,
      current_url: 'https://valid.com',
      status_code: 200,
      response_time_ms: 50,
      success: true,
    });

    // Verify that Listener 2 mutated state as expected
    assert.ok(harness.getMutations().length > 0);
    assert.strictEqual(harness.getStateSlot(4), true); // isAuditRunning
    assert.strictEqual(harness.getStateSlot(5), 'valid-audit');
  });

  test('8. Single-flight ensureEngineInitialized idempotency preserved', async () => {
    let callCount = 0;
    const mockInit = async () => {
      callCount++;
      return makeReadyEvent();
    };

    const p1 = ensureEngineInitialized(undefined, mockInit);
    const p2 = ensureEngineInitialized(undefined, mockInit);

    assert.strictEqual(p1, p2);
    const res1 = await p1;
    const res2 = await p2;
    assert.strictEqual(res1, res2);
    assert.strictEqual(callCount, 1);
  });

  test('9. startAudit() resolving after captured generation becomes stale cannot update state', async () => {
    const startDeferred = createDeferred<StartAuditAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          startAudit: () => startDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Mount in generation 1
    harness.render();
    harness.runEffects();

    // Call startAudit in generation 1
    const startPromise = harness.getResult().startAudit('https://example.com');

    // Simulate StrictMode replay: cleanup 1 -> setup 2 (generation becomes 2)
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Resolve startAudit promise from generation 1
    const ack = makeStartAuditAck('audit-gen1');
    startDeferred.resolve(ack);

    // Verify caller receives the resolved promise
    const resultAck = await startPromise;
    assert.strictEqual(resultAck.audit_run_id, 'audit-gen1');

    // Verify component state was NOT updated (isAuditRunning remains false in slot 4)
    assert.strictEqual(harness.getStateSlot(4), false);
    // Verify zero state mutations occurred after resolve
    const slot4Mutations = harness.getMutations().filter((m) => m.slot === 4);
    assert.strictEqual(slot4Mutations.length, 0);
  });

  test('10. startAudit() rejecting after captured generation becomes stale cannot update state', async () => {
    const startDeferred = createDeferred<StartAuditAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          startAudit: () => startDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Mount in generation 1
    harness.render();
    harness.runEffects();

    // Call startAudit in generation 1
    const startPromise = harness.getResult().startAudit('https://example.com');

    // Simulate StrictMode replay: cleanup 1 -> setup 2 (generation becomes 2)
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Reject startAudit promise from generation 1
    const expectedErr = new Error('Network error on launch');
    startDeferred.reject(expectedErr);

    // Verify error is NOT suppressed and is thrown to caller
    await assert.rejects(startPromise, /Network error on launch/);

    // Verify component state was NOT updated (latestError in slot 8 remains null)
    assert.strictEqual(harness.getStateSlot(8), null);
    const slot8Mutations = harness.getMutations().filter((m) => m.slot === 8);
    assert.strictEqual(slot8Mutations.length, 0);
  });

  test('11. cancelAudit() rejecting after captured generation becomes stale cannot update state', async () => {
    const cancelDeferred = createDeferred<CancelAuditAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          cancelAudit: () => cancelDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Mount in generation 1
    harness.render();
    harness.runEffects();

    // Call cancelAudit in generation 1
    const cancelPromise = harness.getResult().cancelAudit('audit-old');

    // Simulate StrictMode replay: cleanup 1 -> setup 2 (generation becomes 2)
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Reject cancelAudit promise from generation 1
    cancelDeferred.reject(new Error('IPC cancel failure'));

    // Verify error is thrown to caller
    await assert.rejects(cancelPromise, /IPC cancel failure/);

    // Verify component state was NOT updated (latestError in slot 8 remains null)
    assert.strictEqual(harness.getStateSlot(8), null);
    const slot8Mutations = harness.getMutations().filter((m) => m.slot === 8);
    assert.strictEqual(slot8Mutations.length, 0);
  });

  test('12. Current-generation startAudit and cancelAudit update state normally', async () => {
    const startDeferred = createDeferred<StartAuditAck>();
    const cancelDeferred = createDeferred<CancelAuditAck>();
    const cancelFailDeferred = createDeferred<CancelAuditAck>();
    let cancelCallCount = 0;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          startAudit: () => startDeferred.promise,
          cancelAudit: () => {
            cancelCallCount++;
            return cancelCallCount === 1 ? cancelDeferred.promise : cancelFailDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Mount and replay StrictMode (settling on active generation 2)
    harness.render();
    harness.runEffects();
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    // 1. Current-generation startAudit resolves
    const startPromise = harness.getResult().startAudit('https://example.com');
    startDeferred.resolve(makeStartAuditAck('audit-active'));
    const ack = await startPromise;
    assert.strictEqual(ack.audit_run_id, 'audit-active');

    // Slot 4: isAuditRunning should now be true
    assert.strictEqual(harness.getStateSlot(4), true);

    // 2. Current-generation cancelAudit resolves normally
    const cancelPromise = harness.getResult().cancelAudit('audit-active');
    cancelDeferred.resolve(makeCancelAuditAck('audit-active'));
    const cancelAck = await cancelPromise;
    assert.strictEqual(cancelAck.audit_run_id, 'audit-active');

    // 3. Current-generation cancelAudit rejecting updates latestError
    const cancelFailPromise = harness.getResult().cancelAudit('audit-active');
    cancelFailDeferred.reject(new Error('Engine cancel rejected'));
    await assert.rejects(cancelFailPromise, /Engine cancel rejected/);

    // Slot 8: latestError should be updated with CANCEL_AUDIT_FAILED
    const latestError = harness.getStateSlot(8) as { error_code: string; message: string };
    assert.ok(latestError !== null);
    assert.strictEqual(latestError.error_code, 'CANCEL_AUDIT_FAILED');
    assert.strictEqual(latestError.message, 'Engine cancel rejected');
  });

  test('13. startAudit() called after unmount does not trigger synchronous or asynchronous state updates', async () => {
    const startDeferred = createDeferred<StartAuditAck>();
    const cancelDeferred = createDeferred<CancelAuditAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          startAudit: () => startDeferred.promise,
          cancelAudit: () => cancelDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // 1. Mount in active generation
    harness.render();
    harness.runEffects();

    // 2. Cause latestError to be populated via cancelAudit failure
    const cancelPromise = harness.getResult().cancelAudit('audit-err');
    cancelDeferred.reject(new Error('Simulated failure'));
    await assert.rejects(cancelPromise, /Simulated failure/);
    assert.ok(harness.getStateSlot(8) !== null);

    // 3. Unmount the component completely
    harness.runCleanup();
    harness.clearMutations();

    // 4. Call startAudit on the unmounted instance
    const startPromise = harness.getResult().startAudit('https://example.com');

    // Assert: synchronous setLatestError(null) and setCrawlProgress(null) were NOT executed!
    assert.strictEqual(harness.getMutations().length, 0);
    assert.ok(harness.getStateSlot(8) !== null);

    // 5. Resolve the in-flight startAudit promise
    startDeferred.resolve(makeStartAuditAck('audit-after-unmount'));
    const ack = await startPromise;
    assert.strictEqual(ack.audit_run_id, 'audit-after-unmount');

    // Assert: asynchronous setIsAuditRunning(true) was NOT executed!
    assert.strictEqual(harness.getMutations().length, 0);
    assert.strictEqual(harness.getStateSlot(4), false);
  });
});

describe('useEngine Read Query Methods & State Management', () => {
  beforeEach(() => {
    resetEngineInitPromise();
  });

  test('14. loadProjects() successfully populates projects and counts', async () => {
    const mockListProjects = async () => makeListProjectsAck(2);

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: mockListProjects,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingProjects, false);
    assert.strictEqual(harness.getResult().projects.length, 0);
    assert.strictEqual(harness.getResult().projectsCount, 0);

    const ack = await harness.getResult().loadProjects(10, 0);
    harness.render();

    assert.strictEqual(ack.action, 'list_projects');
    assert.strictEqual(harness.getResult().projects.length, 2);
    assert.strictEqual(harness.getResult().projects[0].name, 'Project Alpha');
    assert.strictEqual(harness.getResult().projectsCount, 2);
    assert.strictEqual(harness.getResult().isLoadingProjects, false);
    assert.strictEqual(harness.getResult().projectsError, null);
    assert.strictEqual((harness.getStateSlot(9) as ListProjectsData).count, 2);
  });

  test('15. loadProjects() tracks loading state transitions and handles API rejection', async () => {
    const deferred = createDeferred<ListProjectsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: () => deferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const promise = harness.getResult().loadProjects();
    assert.strictEqual(harness.getStateSlot(10), true);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingProjects, true);
    assert.strictEqual(harness.getResult().projectsError, null);

    deferred.reject(new Error('Database connection failed'));
    await assert.rejects(promise, /Database connection failed/);

    harness.render();
    assert.strictEqual(harness.getResult().isLoadingProjects, false);
    assert.strictEqual(harness.getResult().projectsError, 'Database connection failed');
  });

  test('16. loadProjects() discards out-of-order stale responses', async () => {
    const req1Deferred = createDeferred<ListProjectsAck>();
    const req2Deferred = createDeferred<ListProjectsAck>();
    let callCount = 0;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: async () => {
            callCount++;
            return callCount === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Trigger request 1 then request 2
    const p1 = harness.getResult().loadProjects(10, 0);
    const p2 = harness.getResult().loadProjects(20, 0);
    assert.strictEqual(callCount, 2);

    // Request 2 finishes FIRST with 2 projects
    req2Deferred.resolve(makeListProjectsAck(2));
    await p2;
    harness.render();
    assert.strictEqual(harness.getResult().projectsCount, 2);

    // Request 1 finishes LATER with 1 project (stale)
    req1Deferred.resolve(makeListProjectsAck(1));
    await p1;
    harness.render();

    // Stale response from req1 was discarded; state remains req2 (count: 2)
    assert.strictEqual(harness.getResult().projectsCount, 2);
  });

  test('17. loadAuditRuns() successfully populates audit history', async () => {
    const mockListAuditRuns = async () => makeListAuditRunsAck(2, 'proj-1');

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listAuditRuns: mockListAuditRuns,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingAuditRuns, false);
    assert.strictEqual(harness.getResult().auditRuns.length, 0);

    const ack = await harness.getResult().loadAuditRuns();
    harness.render();

    assert.strictEqual(ack.action, 'list_audit_runs');
    assert.strictEqual(harness.getResult().auditRuns.length, 2);
    assert.strictEqual(harness.getResult().auditRuns[0].seed_url, 'https://alpha.com');
    assert.strictEqual(harness.getResult().auditRunsCount, 2);
    assert.strictEqual(harness.getResult().totalAuditRuns, 2);
    assert.strictEqual(harness.getResult().auditRunsTotal, 2);
    assert.strictEqual(harness.getResult().isLoadingAuditRuns, false);
    assert.strictEqual(harness.getResult().auditRunsError, null);
  });

  test('18. loadAuditRuns() filters by project ID and propagates pagination', async () => {
    let capturedProjectId: string | undefined;
    let capturedLimit: number | undefined;
    let capturedOffset: number | undefined;

    const mockListAuditRuns = async (projectId?: string, limit?: number, offset?: number) => {
      capturedProjectId = projectId;
      capturedLimit = limit;
      capturedOffset = offset;
      return makeListAuditRunsAck(1, projectId ?? 'proj-filtered');
    };

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listAuditRuns: mockListAuditRuns,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().loadAuditRuns('proj-special-99', 50, 10);
    harness.render();

    assert.strictEqual(capturedProjectId, 'proj-special-99');
    assert.strictEqual(capturedLimit, 50);
    assert.strictEqual(capturedOffset, 10);
    assert.strictEqual(harness.getResult().auditRuns[0].project_id, 'proj-special-99');
  });

  test('19. loadAuditRuns() discards out-of-order responses and handles rejections', async () => {
    const req1Deferred = createDeferred<ListAuditRunsAck>();
    const req2Deferred = createDeferred<ListAuditRunsAck>();
    let callCount = 0;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listAuditRuns: async () => {
            callCount++;
            return callCount === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const p1 = harness.getResult().loadAuditRuns();
    const p2 = harness.getResult().loadAuditRuns();

    // Resolve req2 first
    req2Deferred.resolve(makeListAuditRunsAck(2));
    await p2;
    harness.render();
    assert.strictEqual(harness.getResult().auditRunsCount, 2);

    // Reject older req1 later
    req1Deferred.reject(new Error('Older network error'));
    await assert.rejects(p1, /Older network error/);
    harness.render();

    // Older rejection was discarded and did not overwrite auditRunsError
    assert.strictEqual(harness.getResult().auditRunsError, null);
    assert.strictEqual(harness.getResult().auditRunsCount, 2);
  });

  test('20. loadAuditDetails() loads details and clears on switching audit run', async () => {
    const mockGetAuditDetails = async (auditRunId: string) => makeGetAuditDetailsAck(auditRunId);

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getAuditDetails: mockGetAuditDetails,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().selectedAuditDetails, null);

    // Load audit 1
    await harness.getResult().loadAuditDetails('audit-1');
    harness.render();
    assert.strictEqual(harness.getResult().selectedAuditDetails?.audit_run.id, 'audit-1');
    assert.strictEqual(harness.getResult().selectedAuditDetails?.pages_count, 42);
    assert.strictEqual(harness.getResult().selectedAuditDetails?.issues_count.total, 7);

    // clearAuditDetails() resets selected details
    harness.getResult().clearAuditDetails();
    harness.render();
    assert.strictEqual(harness.getResult().selectedAuditDetails, null);

    // Load audit 2
    await harness.getResult().loadAuditDetails('audit-2');
    harness.render();
    assert.strictEqual(harness.getResult().selectedAuditDetails?.audit_run.id, 'audit-2');
  });

  test('21. loadAuditDetails() handles rejection and updates auditDetailsError', async () => {
    const deferred = createDeferred<GetAuditDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getAuditDetails: () => deferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const promise = harness.getResult().loadAuditDetails('audit-fail');
    assert.strictEqual(harness.getStateSlot(16), true);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingAuditDetails, true);

    deferred.reject(new Error('AUDIT_NOT_FOUND: Audit run not found'));
    await assert.rejects(promise, /AUDIT_NOT_FOUND/);

    harness.render();
    assert.strictEqual(harness.getResult().isLoadingAuditDetails, false);
    assert.strictEqual(harness.getResult().auditDetailsError, 'AUDIT_NOT_FOUND: Audit run not found');
  });

  test('22. Stale responses from previous lifecycle generation do not update state', async () => {
    const projDeferred = createDeferred<ListProjectsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: () => projDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Setup 1 (Gen 1)
    harness.render();
    harness.runEffects();
    const p1 = harness.getResult().loadProjects();

    // StrictMode cleanup and Setup 2 (Gen 2)
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    // Resolve gen 1 promise
    projDeferred.resolve(makeListProjectsAck(5));
    await p1;

    harness.render();
    // Slot 9 (projectsData) in Setup 2 remains null!
    assert.strictEqual(harness.getResult().projects.length, 0);
    assert.strictEqual(harness.getResult().projectsCount, 0);
  });

  test('23. Queries invoked after unmount do not execute synchronous or asynchronous state mutations', async () => {
    const deferred = createDeferred<ListProjectsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: () => deferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Unmount
    harness.runCleanup();
    harness.clearMutations();

    // Call after unmount
    const p = harness.getResult().loadProjects();
    assert.strictEqual(harness.getMutations().length, 0);

    deferred.resolve(makeListProjectsAck(3));
    await p;

    // Asynchronous resolution also ignored
    assert.strictEqual(harness.getMutations().length, 0);
  });

  test('24. Concurrent queries (projects, audit runs, details) execute independently without cross-talk', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listProjects: async () => makeListProjectsAck(2),
          listAuditRuns: async () => makeListAuditRunsAck(3, 'proj-1'),
          getAuditDetails: async (id) => makeGetAuditDetailsAck(id),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Launch all three queries concurrently
    const [projAck, runsAck, detailsAck] = await Promise.all([
      harness.getResult().loadProjects(),
      harness.getResult().loadAuditRuns('proj-1'),
      harness.getResult().loadAuditDetails('run-concurrent-1'),
    ]);

    harness.render();

    assert.strictEqual(projAck.action, 'list_projects');
    assert.strictEqual(runsAck.action, 'list_audit_runs');
    assert.strictEqual(detailsAck.action, 'get_audit_details');

    // Verify all 3 independent states are populated properly
    assert.strictEqual(harness.getResult().projects.length, 2);
    assert.strictEqual(harness.getResult().auditRuns.length, 3);
    assert.strictEqual(harness.getResult().selectedAuditDetails?.audit_run.id, 'run-concurrent-1');
    assert.strictEqual(harness.getResult().isLoadingProjects, false);
    assert.strictEqual(harness.getResult().isLoadingAuditRuns, false);
    assert.strictEqual(harness.getResult().isLoadingAuditDetails, false);
    assert.strictEqual(harness.getResult().projectsError, null);
    assert.strictEqual(harness.getResult().auditRunsError, null);
    assert.strictEqual(harness.getResult().auditDetailsError, null);
  });

  test('25. refreshStatus updates systemStatus including completed_audits_count and projects_count', async () => {
    let statusCount = 0;
    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => {
            statusCount++;
            return makeSystemStatusEvent(statusCount, statusCount * 5);
          },
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().systemStatus, null);

    await harness.getResult().refreshStatus();
    harness.render();

    assert.strictEqual(harness.getResult().systemStatus?.projects_count, 1);
    assert.strictEqual(harness.getResult().systemStatus?.completed_audits_count, 5);

    await harness.getResult().refreshStatus();
    harness.render();

    assert.strictEqual(harness.getResult().systemStatus?.projects_count, 2);
    assert.strictEqual(harness.getResult().systemStatus?.completed_audits_count, 10);
  });
});

describe('useEngine Report Generation Integration', () => {
  beforeEach(() => {
    resetEngineInitPromise();
  });

  test('1. Successful client report generation updates state and acknowledges request', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;
    let generateCalledWith: { auditRunId: string; reportType?: ReportType; outputPath?: string } | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId, reportType, outputPath) => {
            generateCalledWith = { auditRunId, reportType, outputPath };
            return makeGenerateReportAck(auditRunId, 'req-client-1');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestReportAck, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);
    assert.strictEqual(harness.getResult().reportError, null);

    const ackPromise = harness.getResult().generateReport('run-client-1', 'client');
    harness.render();

    const ack = await ackPromise;
    harness.render();

    assert.deepStrictEqual(generateCalledWith, {
      auditRunId: 'run-client-1',
      reportType: 'client',
      outputPath: undefined,
    });
    assert.strictEqual(ack.action, 'generate_report');
    assert.strictEqual(ack.status, 'generating');
    assert.strictEqual(ack.request_id, 'req-client-1');
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-client-1');
    assert.strictEqual(harness.getResult().latestReportAck?.request_id, 'req-client-1');

    // Deliver asynchronous report_generated event
    const reportEvent = makeReportGeneratedEvent(
      'run-client-1',
      'client',
      'req-client-1',
      'C:\\reports\\client.pdf'
    );
    capturedListener!(reportEvent);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.deepStrictEqual(harness.getResult().latestGeneratedReport, reportEvent);
    assert.strictEqual(harness.getResult().reportError, null);
  });

  test('2. Successful developer report generation with custom output path', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;
    let generateCalledWith: { auditRunId: string; reportType?: ReportType; outputPath?: string } | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId, reportType, outputPath) => {
            generateCalledWith = { auditRunId, reportType, outputPath };
            return makeGenerateReportAck(auditRunId, 'req-dev-1');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ackPromise = harness.getResult().generateReport(
      'run-dev-1',
      'developer',
      'D:\\exports\\developer.pdf'
    );
    const ack = await ackPromise;
    harness.render();

    assert.deepStrictEqual(generateCalledWith, {
      auditRunId: 'run-dev-1',
      reportType: 'developer',
      outputPath: 'D:\\exports\\developer.pdf',
    });
    assert.strictEqual(ack.request_id, 'req-dev-1');
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-dev-1');

    const reportEvent = makeReportGeneratedEvent(
      'run-dev-1',
      'developer',
      'req-dev-1',
      'D:\\exports\\developer.pdf'
    );
    capturedListener!(reportEvent);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.report_type, 'developer');
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'D:\\exports\\developer.pdf');
  });

  test('3. Correct pending state while generation is in flight', async () => {
    const deferred = createDeferred<GenerateReportAck>();
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async () => deferred.promise,
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ackPromise = harness.getResult().generateReport('run-pending-1', 'client');
    harness.render();

    // While promise is in flight
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-pending-1');
    assert.strictEqual(harness.getResult().latestReportAck, null);

    // Resolve acknowledgment
    deferred.resolve(makeGenerateReportAck('run-pending-1', 'req-pending-1'));
    await ackPromise;
    harness.render();

    // Still pending event arrival
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-pending-1');
    assert.strictEqual(harness.getResult().latestReportAck?.request_id, 'req-pending-1');

    // Deliver event
    capturedListener!(makeReportGeneratedEvent('run-pending-1', 'client', 'req-pending-1'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
  });

  test('4. Successful report_generated event handling populates all report fields', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-event-1'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().generateReport('run-fields-1');
    harness.render();

    const fullEvent: ReportGeneratedEvent = {
      type: 'report_generated',
      request_id: 'req-event-1',
      audit_run_id: 'run-fields-1',
      report_type: 'client',
      output_path: 'C:\\reports\\audit-fields.pdf',
      page_count: 14,
      domain: 'mysite.org',
    };
    capturedListener!(fullEvent);
    harness.render();

    const report = harness.getResult().latestGeneratedReport;
    assert.ok(report);
    assert.strictEqual(report.type, 'report_generated');
    assert.strictEqual(report.request_id, 'req-event-1');
    assert.strictEqual(report.audit_run_id, 'run-fields-1');
    assert.strictEqual(report.report_type, 'client');
    assert.strictEqual(report.output_path, 'C:\\reports\\audit-fields.pdf');
    assert.strictEqual(report.page_count, 14);
    assert.strictEqual(report.domain, 'mysite.org');
  });

  test('5. Request correlation correctly pairs request_id between ack and event', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-corr-match'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().generateReport('run-corr-1');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);

    // Event with matching request_id
    capturedListener!(makeReportGeneratedEvent('run-corr-1', 'client', 'req-corr-match'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.request_id, 'req-corr-match');
  });

  test('6. REPORT_FAILED handling updates reportError and resets pending state', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-fail-1'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().generateReport('run-fail-1');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);

    const errorEvent: EngineErrorEvent = {
      type: 'error',
      request_id: 'req-fail-1',
      audit_run_id: 'run-fail-1',
      error_code: 'REPORT_FAILED',
      message: 'Failed to compile WeasyPrint HTML to PDF',
    };
    capturedListener!(errorEvent);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().reportError, 'Failed to compile WeasyPrint HTML to PDF');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);
  });

  test('7. Unrelated report events do not corrupt pending state', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-primary'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().generateReport('run-primary');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-primary');

    // Unrelated event arrives with different request_id and different audit_run_id
    const unrelatedEvent = makeReportGeneratedEvent('run-other', 'developer', 'req-other', 'C:\\other.pdf');
    capturedListener!(unrelatedEvent);
    harness.render();

    // Pending state must NOT be corrupted or cleared
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-primary');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);

    // Unrelated REPORT_FAILED error also does not corrupt
    const unrelatedError: EngineErrorEvent = {
      type: 'error',
      request_id: 'req-other-fail',
      audit_run_id: 'run-other',
      error_code: 'REPORT_FAILED',
      message: 'Unrelated error',
    };
    capturedListener!(unrelatedError);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().reportError, null);

    // Now matching event arrives
    const matchingEvent = makeReportGeneratedEvent('run-primary', 'client', 'req-primary', 'C:\\primary.pdf');
    capturedListener!(matchingEvent);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\primary.pdf');
  });

  test('8. Event arriving before acknowledgment processing is resolved immediately', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => {
            // Simulate asynchronous event arriving while generateReport invoke is finishing
            const earlyEvent = makeReportGeneratedEvent(
              auditRunId,
              'client',
              'req-early-1',
              'C:\\reports\\early.pdf'
            );
            capturedListener!(earlyEvent);
            return makeGenerateReportAck(auditRunId, 'req-early-1');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ack = await harness.getResult().generateReport('run-early-1', 'client');
    harness.render();

    assert.strictEqual(ack.request_id, 'req-early-1');
    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\reports\\early.pdf');
    assert.strictEqual(harness.getResult().reportError, null);
  });

  test('9. openReport uses generated report path, allows override, and validates empty path', async () => {
    let openedPath: string | null = null;
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-open-1'),
          openReportFile: async (path: string) => {
            if (!path.trim()) {
              throw new Error('INVALID_PATH: Report path cannot be empty');
            }
            openedPath = path;
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 9a. Calling openReport when no report was generated throws INVALID_PATH
    await assert.rejects(
      async () => {
        await harness.getResult().openReport();
      },
      (err: Error) => err.message.includes('INVALID_PATH')
    );

    // Generate a report
    await harness.getResult().generateReport('run-open-1');
    capturedListener!(
      makeReportGeneratedEvent('run-open-1', 'client', 'req-open-1', 'C:\\reports\\report-open.pdf')
    );
    harness.render();

    // 9b. Calling openReport() without arguments uses latestGeneratedReport.output_path
    await harness.getResult().openReport();
    assert.strictEqual(openedPath, 'C:\\reports\\report-open.pdf');

    // 9c. Calling openReport() with a custom path overrides the default
    await harness.getResult().openReport('D:\\custom\\other.pdf');
    assert.strictEqual(openedPath, 'D:\\custom\\other.pdf');

    // 9d. Calling openReport() with empty whitespace string throws INVALID_PATH
    await assert.rejects(
      async () => {
        await harness.getResult().openReport('   ');
      },
      (err: Error) => err.message.includes('INVALID_PATH')
    );
  });

  test('10. API rejection and error-state handling', async () => {
    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          generateReport: async () => {
            throw new Error('Tauri command invoke failed: process exited');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      async () => {
        await harness.getResult().generateReport('run-reject-1');
      },
      (err: Error) => err.message.includes('Tauri command invoke failed')
    );
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().reportError, 'Tauri command invoke failed: process exited');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);
  });

  test('11. Unmount during report generation prevents post-unmount mutations and leaks', async () => {
    const deferred = createDeferred<GenerateReportAck>();
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async () => deferred.promise,
        },
      })
    );

    harness.render();
    harness.runEffects();

    const generatePromise = harness.getResult().generateReport('run-unmount-1');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);

    // Unmount before completion
    harness.runCleanup();
    harness.clearMutations();

    // Deferred resolves after unmount
    deferred.resolve(makeGenerateReportAck('run-unmount-1', 'req-unmount-1'));
    await generatePromise;

    // Async event arrives after unmount
    if (capturedListener) {
      capturedListener(makeReportGeneratedEvent('run-unmount-1', 'client', 'req-unmount-1'));
    }

    // No state mutations must be recorded after cleanup
    assert.strictEqual(harness.getMutations().length, 0);
  });

  test('12. Stale event protection after hook lifecycle changes (targetGen guard)', async () => {
    let listenerGen1: ((event: EngineEvent) => void) | undefined;
    let listenerGen2: ((event: EngineEvent) => void) | undefined;
    let subCalls = 0;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            subCalls++;
            if (subCalls === 1) {
              listenerGen1 = listener;
            } else {
              listenerGen2 = listener;
            }
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-gen2'),
        },
      })
    );

    // Setup 1 (Effect gen 1)
    harness.render();
    harness.runEffects();

    // Trigger StrictMode cleanup and second setup (Effect gen 2)
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    // Now start a report generation in setup 2
    await harness.getResult().generateReport('run-gen2-1');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);

    // Stale listener from Gen 1 fires an event with different data
    const staleEvent = makeReportGeneratedEvent('run-gen1-stale', 'client', 'req-stale', 'C:\\stale.pdf');
    listenerGen1!(staleEvent);
    harness.render();

    // Gen 1 listener was bound to gen 1; effectGenRef is now 2, so handleEvent discards it
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-gen2-1');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);

    // Active listener from Gen 2 fires matching event
    const activeEvent = makeReportGeneratedEvent('run-gen2-1', 'client', 'req-gen2', 'C:\\gen2.pdf');
    listenerGen2!(activeEvent);
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\gen2.pdf');
  });

  test('13. clearReportState resets report state to idle defaults', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-clear-1'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().generateReport('run-clear-1');
    capturedListener!(makeReportGeneratedEvent('run-clear-1', 'client', 'req-clear-1'));
    harness.render();

    assert.ok(harness.getResult().latestGeneratedReport);
    assert.ok(harness.getResult().latestReportAck);

    harness.getResult().clearReportState();
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestReportAck, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);
    assert.strictEqual(harness.getResult().reportError, null);
  });

  test('14. Report generation maintains audit independence', async () => {
    let statusRefreshCalls = 0;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => {
            statusRefreshCalls++;
            return makeSystemStatusEvent();
          },
          subscribeToEngineEvents: () => () => {},
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-indep-1'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    const initialStatusCalls = statusRefreshCalls;

    await harness.getResult().generateReport('run-indep-1');
    harness.render();

    // Verify report generation does not alter audit state
    assert.strictEqual(harness.getResult().isAuditRunning, false);
    assert.strictEqual(harness.getResult().activeAuditId, null);
    assert.strictEqual(harness.getResult().crawlProgress, null);
    assert.strictEqual(harness.getResult().latestFinishedAudit, null);

    // Verify report generation does not trigger system status refreshes
    assert.strictEqual(statusRefreshCalls, initialStatusCalls);
  });

  test('15. Concurrent generateReport() invocation rejects immediately without corrupting active request', async () => {
    const deferred = createDeferred<GenerateReportAck>();
    let capturedListener: ((event: EngineEvent) => void) | undefined;
    let generateCalls = 0;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async () => {
            generateCalls++;
            return deferred.promise;
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    // First request initiates report generation
    const promise1 = harness.getResult().generateReport('run-concurrent-1', 'client');
    harness.render();

    assert.strictEqual(generateCalls, 1);
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-concurrent-1');

    // Second concurrent request must reject immediately
    await assert.rejects(
      async () => {
        await harness.getResult().generateReport('run-concurrent-2', 'developer');
      },
      (err: Error) => {
        assert.ok(err.message.includes('CONCURRENT_REPORT_REQUEST'));
        return true;
      }
    );

    // Verify first request's in-flight state is completely intact
    assert.strictEqual(generateCalls, 1);
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-concurrent-1');
    assert.strictEqual(harness.getResult().reportError, null);

    // Complete first request
    deferred.resolve(makeGenerateReportAck('run-concurrent-1', 'req-conc-1'));
    await promise1;
    capturedListener!(makeReportGeneratedEvent('run-concurrent-1', 'client', 'req-conc-1', 'C:\\reports\\conc.pdf'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\reports\\conc.pdf');
    assert.strictEqual(harness.getResult().reportError, null);
  });

  test('16. Two sequential requests for the same audit execute and correlate independently', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;
    const seqCalls: Array<{ auditRunId: string; reportType?: ReportType }> = [];

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId, reportType) => {
            seqCalls.push({ auditRunId, reportType });
            const reqId = `req-seq-${seqCalls.length}`;
            return makeGenerateReportAck(auditRunId, reqId);
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    // First request: client report for run-same-1
    await harness.getResult().generateReport('run-same-1', 'client');
    harness.render();
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-same-1');

    capturedListener!(makeReportGeneratedEvent('run-same-1', 'client', 'req-seq-1', 'C:\\reports\\client.pdf'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.report_type, 'client');
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\reports\\client.pdf');

    // Second request: developer report for SAME run-same-1
    await harness.getResult().generateReport('run-same-1', 'developer');
    harness.render();
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-same-1');

    capturedListener!(makeReportGeneratedEvent('run-same-1', 'developer', 'req-seq-2', 'C:\\reports\\dev.pdf'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.report_type, 'developer');
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\reports\\dev.pdf');
  });

  test('17. Old delayed event from a previous request cannot complete or corrupt a subsequent request for the same audit', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;
    let callCount = 0;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => {
            callCount++;
            return makeGenerateReportAck(auditRunId, `req-stale-test-${callCount}`);
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Request 1 starts for run-stale-1 with req-stale-test-1
    await harness.getResult().generateReport('run-stale-1', 'client');
    harness.render();

    // Suppose Request 1 is cleared or times out without receiving its event
    harness.getResult().clearReportState();
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);

    // Request 2 starts for the SAME audit run-stale-1 with req-stale-test-2
    await harness.getResult().generateReport('run-stale-1', 'developer');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-stale-1');
    assert.strictEqual(harness.getResult().latestReportAck?.request_id, 'req-stale-test-2');

    // Delayed event from Request 1 arrives now with req-stale-test-1
    const oldDelayedEvent = makeReportGeneratedEvent('run-stale-1', 'client', 'req-stale-test-1', 'C:\\old.pdf');
    capturedListener!(oldDelayedEvent);
    harness.render();

    // Must NOT complete Request 2! Request 2 is still waiting for req-stale-test-2
    assert.strictEqual(harness.getResult().isGeneratingReport, true);
    assert.strictEqual(harness.getResult().generatingAuditId, 'run-stale-1');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);

    // Active event for Request 2 arrives
    const activeEvent = makeReportGeneratedEvent('run-stale-1', 'developer', 'req-stale-test-2', 'C:\\new.pdf');
    capturedListener!(activeEvent);
    harness.render();

    // Now Request 2 completes cleanly with new report
    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.output_path, 'C:\\new.pdf');
  });

  test('18. Unmatched early events are cleaned up on new requests and bounded in capacity', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => makeGenerateReportAck(auditRunId, 'req-clean-active'),
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Deliver 25 stray unmatched events while idle
    for (let i = 1; i <= 25; i++) {
      capturedListener!(makeReportGeneratedEvent(`run-stray-${i}`, 'client', `req-stray-${i}`));
    }

    // Verify setBoundedEarlyEntry bounds early entry map
    assert.strictEqual(MAX_EARLY_REPORT_BUFFER_SIZE, 20);
    const testMap = new Map<string, string>();
    for (let i = 1; i <= 25; i++) {
      setBoundedEarlyEntry(testMap, `req-${i}`, `val-${i}`, MAX_EARLY_REPORT_BUFFER_SIZE);
    }
    assert.strictEqual(testMap.size, 20);
    assert.strictEqual(testMap.has('req-1'), false); // evicted oldest
    assert.strictEqual(testMap.has('req-5'), false); // evicted oldest
    assert.strictEqual(testMap.has('req-6'), true);
    assert.strictEqual(testMap.has('req-25'), true);

    // Starting a new generateReport() call clears unmatched stale entries
    await harness.getResult().generateReport('run-clean-active');
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, true);

    // Deliver active event
    capturedListener!(makeReportGeneratedEvent('run-clean-active', 'client', 'req-clean-active'));
    harness.render();

    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().latestGeneratedReport?.request_id, 'req-clean-active');
  });

  test('19. Early failure (REPORT_FAILED) arriving before acknowledgment resolves correctly upon ack', async () => {
    let capturedListener: ((event: EngineEvent) => void) | undefined;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: (listener) => {
            capturedListener = listener;
            return () => {};
          },
          generateReport: async (auditRunId) => {
            // Early error arrives while invoke is settling
            capturedListener!({
              type: 'error',
              request_id: 'req-early-fail-1',
              audit_run_id: auditRunId,
              error_code: 'REPORT_FAILED',
              message: 'Early worker failure before ack processing',
            });
            return makeGenerateReportAck(auditRunId, 'req-early-fail-1');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ack = await harness.getResult().generateReport('run-early-fail-1', 'client');
    harness.render();

    assert.strictEqual(ack.request_id, 'req-early-fail-1');
    assert.strictEqual(harness.getResult().isGeneratingReport, false);
    assert.strictEqual(harness.getResult().generatingAuditId, null);
    assert.strictEqual(harness.getResult().reportError, 'Early worker failure before ack processing');
    assert.strictEqual(harness.getResult().latestGeneratedReport, null);
  });
});

describe('useEngine Export Data Integration', () => {
  test('exportData() passes options to export handler and returns ExportDataAck', async () => {
    let capturedOptions: ExportDataOptions | null = null;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          exportData: async (options: ExportDataOptions) => {
            capturedOptions = options;
            return makeExportDataAck(options.auditRunId, 'req-exp-test-1');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const options: ExportDataOptions = {
      auditRunId: 'run-export-test',
      datasetType: 'pages',
      fileFormat: 'csv',
      outputPath: 'C:\\exports\\test.csv',
      filters: { statusCode: 200 },
    };

    const ack = await harness.getResult().exportData(options);
    assert.deepStrictEqual(capturedOptions, options);
    assert.strictEqual(ack.action, 'export_data');
    assert.strictEqual(ack.status, 'ok');
    assert.strictEqual(ack.audit_run_id, 'run-export-test');
    assert.strictEqual(ack.data.row_count, 50);
  });

  test('exportData() propagates rejection from underlying handler', async () => {
    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          exportData: async () => {
            throw new Error('EXPORT_FAILED: Disk is full');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      async () => {
        await harness.getResult().exportData({
          auditRunId: 'run-fail',
          datasetType: 'issues',
        });
      },
      /EXPORT_FAILED: Disk is full/
    );
  });

  test('openExportFile() calls underlying launcher and propagates errors', async () => {
    let openedPath = '';

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          openExportFile: async (path: string) => {
            if (!path.trim()) {
              throw new Error('INVALID_PATH: Path cannot be empty');
            }
            openedPath = path;
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().openExportFile('C:\\exports\\test.tsv');
    assert.strictEqual(openedPath, 'C:\\exports\\test.tsv');

    await assert.rejects(
      async () => {
        await harness.getResult().openExportFile('');
      },
      /INVALID_PATH/
    );
  });
});

describe('useEngine Deletion Actions Integration', () => {
  test('deleteProject() invokes handler, reloads projects/status, and returns ack', async () => {
    let deletedId = '';
    let loadProjectsCalled = false;
    let refreshStatusCalled = false;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => {
            refreshStatusCalled = true;
            return makeSystemStatusEvent();
          },
          subscribeToEngineEvents: () => () => {},
          listProjects: async () => {
            loadProjectsCalled = true;
            return {
              type: 'ack',
              request_id: 'req-lp',
              action: 'list_projects',
              status: 'ok',
              data: { projects: [], count: 0 },
            };
          },
          deleteProject: async (projectId: string) => {
            deletedId = projectId;
            return {
              type: 'ack',
              request_id: 'req-dp',
              action: 'delete_project',
              status: 'ok',
              data: { deleted: true, project_id: projectId },
            };
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ack = await harness.getResult().deleteProject('proj-to-delete');
    assert.strictEqual(deletedId, 'proj-to-delete');
    assert.strictEqual(ack.action, 'delete_project');
    assert.strictEqual(ack.data.deleted, true);
    assert.strictEqual(loadProjectsCalled, true);
    assert.strictEqual(refreshStatusCalled, true);
  });

  test('deleteAuditRun() invokes handler, reloads runs/projects/status, and returns ack', async () => {
    let deletedRunId = '';
    let loadAuditRunsCalled = false;
    let loadProjectsCalled = false;

    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          listProjects: async () => {
            loadProjectsCalled = true;
            return {
              type: 'ack',
              request_id: 'req-lp',
              action: 'list_projects',
              status: 'ok',
              data: { projects: [], count: 0 },
            };
          },
          listAuditRuns: async () => {
            loadAuditRunsCalled = true;
            return {
              type: 'ack',
              request_id: 'req-lar',
              action: 'list_audit_runs',
              status: 'ok',
              data: { audit_runs: [], count: 0 },
            };
          },
          deleteAuditRun: async (auditRunId: string) => {
            deletedRunId = auditRunId;
            return {
              type: 'ack',
              request_id: 'req-dar',
              action: 'delete_audit_run',
              status: 'ok',
              data: { deleted: true, audit_run_id: auditRunId },
            };
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    const ack = await harness.getResult().deleteAuditRun('run-to-delete');
    assert.strictEqual(deletedRunId, 'run-to-delete');
    assert.strictEqual(ack.action, 'delete_audit_run');
    assert.strictEqual(ack.data.deleted, true);
    assert.strictEqual(loadAuditRunsCalled, true);
    assert.strictEqual(loadProjectsCalled, true);
  });

  test('delete operations propagate rejections', async () => {
    const harness = createHookHarness((opts?: UseEngineOptions) =>
      useEngine({
        ...opts,
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
          deleteProject: async () => {
            throw new Error('AUDIT_RUNNING: Cannot delete project during crawl');
          },
          deleteAuditRun: async () => {
            throw new Error('AUDIT_NOT_FOUND: Run does not exist');
          },
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      async () => harness.getResult().deleteProject('proj-active'),
      /AUDIT_RUNNING/
    );

    await assert.rejects(
      async () => harness.getResult().deleteAuditRun('run-missing'),
      /AUDIT_NOT_FOUND/
    );
  });
});

describe('useEngine Site Audit Data Integration', () => {
  beforeEach(() => {
    resetEngineInitPromise();
  });

  test('26. loadPages() successfully populates pagesData, pages, and pagesCount with loading transitions', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pages.length, 0);
    assert.strictEqual(harness.getResult().pagesCount, 0);
    assert.strictEqual(harness.getResult().pagesData, null);

    const loadPromise = harness.getResult().loadPages('run-1');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().pagesError, null);

    pagesDeferred.resolve(makeListPagesAck('run-1', 2, 2));
    const ack = await loadPromise;
    harness.render();

    assert.strictEqual(ack.data.audit_run_id, 'run-1');
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pages.length, 2);
    assert.strictEqual(harness.getResult().pagesCount, 2);
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'run-1');
    assert.strictEqual(harness.getResult().pages[0].url, 'https://example.com/page-1');
    assert.strictEqual(harness.getResult().pages[1].status_code, 404);
  });

  test('27. loadPages() correctly forwards options (limit, offset, statusCode, search)', async () => {
    let capturedAuditId = '';
    let capturedOptions: ListPagesOptions | undefined;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async (auditRunId, options) => {
            capturedAuditId = auditRunId;
            capturedOptions = options;
            return makeListPagesAck(auditRunId, 1, 1);
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const opts: ListPagesOptions = {
      limit: 10,
      offset: 20,
      statusCode: 404,
      search: 'blog',
    };

    await harness.getResult().loadPages('run-opts', opts);

    assert.strictEqual(capturedAuditId, 'run-opts');
    assert.deepStrictEqual(capturedOptions, opts);
  });

  test('28. loadPages() handles API rejection and updates pagesError', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => {
            throw new Error('DATABASE_LOCKED: SQLite query timed out');
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      harness.getResult().loadPages('run-fail'),
      /DATABASE_LOCKED/
    );
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pagesError, 'DATABASE_LOCKED: SQLite query timed out');
    assert.strictEqual(harness.getResult().pagesData, null);
  });

  test('29. loadPages() discards older audit response arriving after newer audit response', async () => {
    const oldDeferred = createDeferred<ListPagesAck>();
    const newDeferred = createDeferred<ListPagesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => {
            callCount++;
            return callCount === 1 ? oldDeferred.promise : newDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const reqOld = harness.getResult().loadPages('run-old');
    const reqNew = harness.getResult().loadPages('run-new');

    // Newer request resolves first
    newDeferred.resolve(makeListPagesAck('run-new', 1, 1));
    await reqNew;
    harness.render();

    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'run-new');
    assert.strictEqual(harness.getResult().pages.length, 1);

    // Older request resolves later
    oldDeferred.resolve(makeListPagesAck('run-old', 3, 3));
    await reqOld;
    harness.render();

    // Verify older response did NOT overwrite run-new
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'run-new');
    assert.strictEqual(harness.getResult().pages.length, 1);
  });

  test('30. loadPages() discards older filter response arriving after newer filter response', async () => {
    const oldFilterDeferred = createDeferred<ListPagesAck>();
    const newFilterDeferred = createDeferred<ListPagesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => {
            callCount++;
            return callCount === 1 ? oldFilterDeferred.promise : newFilterDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const reqOldFilter = harness.getResult().loadPages('run-1', { search: 'old' });
    const reqNewFilter = harness.getResult().loadPages('run-1', { search: 'new' });

    const newAck = makeListPagesAck('run-1', 1, 1);
    newAck.data.pages[0].url = 'https://example.com/new-filter';
    newFilterDeferred.resolve(newAck);
    await reqNewFilter;
    harness.render();

    assert.strictEqual(harness.getResult().pages[0].url, 'https://example.com/new-filter');

    const oldAck = makeListPagesAck('run-1', 1, 1);
    oldAck.data.pages[0].url = 'https://example.com/old-filter';
    oldFilterDeferred.resolve(oldAck);
    await reqOldFilter;
    harness.render();

    assert.strictEqual(harness.getResult().pages[0].url, 'https://example.com/new-filter');
  });

  test('31. loadPages() overlapping requests: older request completion does not clear newer loading state', async () => {
    const req1Deferred = createDeferred<ListPagesAck>();
    const req2Deferred = createDeferred<ListPagesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => {
            callCount++;
            return callCount === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const req1 = harness.getResult().loadPages('run-1', { limit: 10 });
    const req2 = harness.getResult().loadPages('run-1', { limit: 20 });
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);

    // Request 1 resolves while Request 2 is still pending
    req1Deferred.resolve(makeListPagesAck('run-1', 1, 1));
    await req1;
    harness.render();

    // Verify loading state was NOT prematurely cleared
    assert.strictEqual(harness.getResult().isLoadingPages, true);

    // Request 2 resolves
    req2Deferred.resolve(makeListPagesAck('run-1', 2, 2));
    await req2;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pages.length, 2);
  });

  test('32. clearPages() resets pagesData, pagesError, and isLoadingPages', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => makeListPagesAck('run-1', 2, 2),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().loadPages('run-1');
    harness.render();

    assert.strictEqual(harness.getResult().pages.length, 2);

    harness.getResult().clearPages();
    harness.render();

    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().pages.length, 0);
    assert.strictEqual(harness.getResult().pagesCount, 0);
    assert.strictEqual(harness.getResult().pagesError, null);
    assert.strictEqual(harness.getResult().isLoadingPages, false);
  });

  test('33. loadIssues() successfully populates issuesData, issues, and issuesCount with loading transitions', async () => {
    const issuesDeferred = createDeferred<ListIssuesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: () => issuesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issues.length, 0);
    assert.strictEqual(harness.getResult().issuesCount, 0);

    const loadPromise = harness.getResult().loadIssues('run-issues-1');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingIssues, true);
    assert.strictEqual(harness.getResult().issuesError, null);

    issuesDeferred.resolve(makeListIssuesAck('run-issues-1', 2, 2));
    const ack = await loadPromise;
    harness.render();

    assert.strictEqual(ack.data.audit_run_id, 'run-issues-1');
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issues.length, 2);
    assert.strictEqual(harness.getResult().issuesCount, 2);
    assert.strictEqual(harness.getResult().issues[0].code, 'missing_title');
    assert.strictEqual(harness.getResult().issues[1].severity, 'warning');
  });

  test('34. loadIssues() correctly forwards options (limit, offset, category, severity, pageId)', async () => {
    let capturedAuditId = '';
    let capturedOptions: ListIssuesOptions | undefined;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async (auditRunId, options) => {
            capturedAuditId = auditRunId;
            capturedOptions = options;
            return makeListIssuesAck(auditRunId, 1, 1);
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const opts: ListIssuesOptions = {
      limit: 25,
      offset: 5,
      category: 'images',
      severity: 'critical',
      pageId: 42,
    };

    await harness.getResult().loadIssues('run-iss-opts', opts);

    assert.strictEqual(capturedAuditId, 'run-iss-opts');
    assert.deepStrictEqual(capturedOptions, opts);
  });

  test('35. loadIssues() handles API rejection and updates issuesError', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async () => {
            throw new Error('ISSUES_QUERY_FAILED: Failed to fetch issues');
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      harness.getResult().loadIssues('run-fail-iss'),
      /ISSUES_QUERY_FAILED/
    );
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issuesError, 'ISSUES_QUERY_FAILED: Failed to fetch issues');
    assert.strictEqual(harness.getResult().issuesData, null);
  });

  test('36. loadIssues() discards older audit response arriving after newer audit response', async () => {
    const oldDeferred = createDeferred<ListIssuesAck>();
    const newDeferred = createDeferred<ListIssuesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async () => {
            callCount++;
            return callCount === 1 ? oldDeferred.promise : newDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const reqOld = harness.getResult().loadIssues('run-old-iss');
    const reqNew = harness.getResult().loadIssues('run-new-iss');

    newDeferred.resolve(makeListIssuesAck('run-new-iss', 1, 1));
    await reqNew;
    harness.render();

    assert.strictEqual(harness.getResult().issuesData?.audit_run_id, 'run-new-iss');
    assert.strictEqual(harness.getResult().issues.length, 1);

    oldDeferred.resolve(makeListIssuesAck('run-old-iss', 3, 3));
    await reqOld;
    harness.render();

    assert.strictEqual(harness.getResult().issuesData?.audit_run_id, 'run-new-iss');
    assert.strictEqual(harness.getResult().issues.length, 1);
  });

  test('37. loadIssues() discards older filter response arriving after newer filter response', async () => {
    const oldFilterDeferred = createDeferred<ListIssuesAck>();
    const newFilterDeferred = createDeferred<ListIssuesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async () => {
            callCount++;
            return callCount === 1 ? oldFilterDeferred.promise : newFilterDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const reqOld = harness.getResult().loadIssues('run-1', { category: 'content' });
    const reqNew = harness.getResult().loadIssues('run-1', { category: 'images' });

    const newAck = makeListIssuesAck('run-1', 1, 1);
    newAck.data.issues[0].category = 'images';
    newFilterDeferred.resolve(newAck);
    await reqNew;
    harness.render();

    assert.strictEqual(harness.getResult().issues[0].category, 'images');

    const oldAck = makeListIssuesAck('run-1', 1, 1);
    oldAck.data.issues[0].category = 'content';
    oldFilterDeferred.resolve(oldAck);
    await reqOld;
    harness.render();

    assert.strictEqual(harness.getResult().issues[0].category, 'images');
  });

  test('38. loadIssues() overlapping requests: older request completion does not clear newer loading state', async () => {
    const req1Deferred = createDeferred<ListIssuesAck>();
    const req2Deferred = createDeferred<ListIssuesAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async () => {
            callCount++;
            return callCount === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const req1 = harness.getResult().loadIssues('run-1', { limit: 10 });
    const req2 = harness.getResult().loadIssues('run-1', { limit: 20 });
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    req1Deferred.resolve(makeListIssuesAck('run-1', 1, 1));
    await req1;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    req2Deferred.resolve(makeListIssuesAck('run-1', 2, 2));
    await req2;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issues.length, 2);
  });

  test('39. clearIssues() resets issuesData, issuesError, and isLoadingIssues', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: async () => makeListIssuesAck('run-1', 2, 2),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().loadIssues('run-1');
    harness.render();

    assert.strictEqual(harness.getResult().issues.length, 2);

    harness.getResult().clearIssues();
    harness.render();

    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().issues.length, 0);
    assert.strictEqual(harness.getResult().issuesCount, 0);
    assert.strictEqual(harness.getResult().issuesError, null);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
  });

  test('40. loadPageDetails() successfully populates selectedPageDetails and pageDetails alias', async () => {
    const pageDetailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: () => pageDetailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetails, null);

    const loadPromise = harness.getResult().loadPageDetails('run-1', 1);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);
    assert.strictEqual(harness.getResult().pageDetailsError, null);

    pageDetailsDeferred.resolve(makeGetPageDetailsAck('run-1', 1));
    const ack = await loadPromise;
    harness.render();

    assert.strictEqual(ack.data.page_id, 1);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 1);
    assert.strictEqual(harness.getResult().pageDetails?.page_id, 1);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page.url, 'https://example.com/page-1');
    assert.strictEqual(harness.getResult().selectedPageDetails?.seo_metadata?.title, 'Page Title 1');
    assert.strictEqual(harness.getResult().selectedPageDetails?.links_count.inlinks, 4);
    assert.strictEqual(harness.getResult().selectedPageDetails?.links_count.outlinks, 6);
  });

  test('41. loadPageDetails() handles API rejection and updates pageDetailsError', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: async () => {
            throw new Error('PAGE_NOT_FOUND: Page ID 999 does not exist');
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await assert.rejects(
      harness.getResult().loadPageDetails('run-1', 999),
      /PAGE_NOT_FOUND/
    );
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().pageDetailsError, 'PAGE_NOT_FOUND: Page ID 999 does not exist');
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetails, null);
  });

  test('42. loadPageDetails() discards older page response arriving after newer selected page', async () => {
    const page1Deferred = createDeferred<GetPageDetailsAck>();
    const page2Deferred = createDeferred<GetPageDetailsAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: async () => {
            callCount++;
            return callCount === 1 ? page1Deferred.promise : page2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const req1 = harness.getResult().loadPageDetails('run-1', 1);
    const req2 = harness.getResult().loadPageDetails('run-1', 2);

    page2Deferred.resolve(makeGetPageDetailsAck('run-1', 2));
    await req2;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 2);

    page1Deferred.resolve(makeGetPageDetailsAck('run-1', 1));
    await req1;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 2);
  });

  test('43. loadPageDetails() discards older audit response arriving after newer audit response', async () => {
    const oldAuditDeferred = createDeferred<GetPageDetailsAck>();
    const newAuditDeferred = createDeferred<GetPageDetailsAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: async () => {
            callCount++;
            return callCount === 1 ? oldAuditDeferred.promise : newAuditDeferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const reqOld = harness.getResult().loadPageDetails('run-old', 1);
    const reqNew = harness.getResult().loadPageDetails('run-new', 1);

    newAuditDeferred.resolve(makeGetPageDetailsAck('run-new', 1));
    await reqNew;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails?.audit_run_id, 'run-new');

    oldAuditDeferred.resolve(makeGetPageDetailsAck('run-old', 1));
    await reqOld;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails?.audit_run_id, 'run-new');
  });

  test('44. loadPageDetails() overlapping requests: older request completion does not clear newer loading state', async () => {
    const req1Deferred = createDeferred<GetPageDetailsAck>();
    const req2Deferred = createDeferred<GetPageDetailsAck>();

    let callCount = 0;
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: async () => {
            callCount++;
            return callCount === 1 ? req1Deferred.promise : req2Deferred.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const req1 = harness.getResult().loadPageDetails('run-1', 1);
    const req2 = harness.getResult().loadPageDetails('run-1', 2);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    req1Deferred.resolve(makeGetPageDetailsAck('run-1', 1));
    await req1;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    req2Deferred.resolve(makeGetPageDetailsAck('run-1', 2));
    await req2;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 2);
  });

  test('45. clearPageDetails() and clearSiteAuditData() reset site audit state', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: async () => makeListPagesAck('run-1', 2, 2),
          listIssues: async () => makeListIssuesAck('run-1', 2, 2),
          getPageDetails: async () => makeGetPageDetailsAck('run-1', 1),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().loadPages('run-1');
    await harness.getResult().loadIssues('run-1');
    await harness.getResult().loadPageDetails('run-1', 1);
    harness.render();

    assert.strictEqual(harness.getResult().pages.length, 2);
    assert.strictEqual(harness.getResult().issues.length, 2);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 1);

    // Test clearPageDetails alone
    harness.getResult().clearPageDetails();
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetails, null);
    assert.strictEqual(harness.getResult().pages.length, 2);
    assert.strictEqual(harness.getResult().issues.length, 2);

    // Test clearSiteAuditData
    harness.getResult().clearSiteAuditData();
    harness.render();

    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().pages.length, 0);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().issues.length, 0);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetails, null);
  });

  test('46. Site audit queries called after unmount do not execute state mutations', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const pageDetailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => pageDetailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Unmount hook instance completely
    harness.runCleanup();
    harness.clearMutations();

    // Call all three queries on unmounted instance
    const p1 = harness.getResult().loadPages('run-unmount');
    const p2 = harness.getResult().loadIssues('run-unmount');
    const p3 = harness.getResult().loadPageDetails('run-unmount', 1);

    // Synchronous state mutations should be 0
    assert.strictEqual(harness.getMutations().length, 0);

    // Resolve in-flight promises
    pagesDeferred.resolve(makeListPagesAck('run-unmount', 1, 1));
    issuesDeferred.resolve(makeListIssuesAck('run-unmount', 1, 1));
    pageDetailsDeferred.resolve(makeGetPageDetailsAck('run-unmount', 1));

    await Promise.all([p1, p2, p3]);

    // Asynchronous mutations should also be 0
    assert.strictEqual(harness.getMutations().length, 0);
  });

  test('47. Site audit queries resolving across StrictMode generations do not update stale generation', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    // Mount in generation 1
    harness.render();
    harness.runEffects();

    const p1 = harness.getResult().loadPages('run-gen1');
    const p2 = harness.getResult().loadIssues('run-gen1');
    const p3 = harness.getResult().loadPageDetails('run-gen1', 1);

    // Simulate StrictMode replay: cleanup gen 1 -> setup gen 2
    harness.runCleanup();
    harness.render();
    harness.runEffects();

    harness.clearMutations();

    // Resolve deferreds created during gen 1
    pagesDeferred.resolve(makeListPagesAck('run-gen1', 2, 2));
    issuesDeferred.resolve(makeListIssuesAck('run-gen1', 2, 2));
    detailsDeferred.resolve(makeGetPageDetailsAck('run-gen1', 1));

    await Promise.all([p1, p2, p3]);

    // Verify mutations in active gen 2 were 0
    assert.strictEqual(harness.getMutations().length, 0);
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
  });

  test('48. Aliases listPages, listIssues, getPageDetails match loadPages, loadIssues, loadPageDetails', () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const res = harness.getResult();
    assert.strictEqual(res.listPages, res.loadPages);
    assert.strictEqual(res.listIssues, res.loadIssues);
    assert.strictEqual(res.getPageDetails, res.loadPageDetails);
  });

  test('49. Cross-domain audit switching: switching audit via loadPages invalidates pending issues and resets state', async () => {
    const pagesADeferred = createDeferred<ListPagesAck>();
    const issuesADeferred = createDeferred<ListIssuesAck>();
    const pagesBDeferred = createDeferred<ListPagesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: (auditId: string) =>
            auditId === 'audit-a' ? pagesADeferred.promise : pagesBDeferred.promise,
          listIssues: () => issuesADeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 1. User starts loading pages and issues for Audit A
    const pPagesA = harness.getResult().loadPages('audit-a');
    const pIssuesA = harness.getResult().loadIssues('audit-a');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    // 2. User switches to Audit B by calling loadPages('audit-b') before Audit A completes
    const pPagesB = harness.getResult().loadPages('audit-b');
    harness.render();

    // Audit A issues should be invalidated and loading cleared immediately
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().issuesError, null);
    assert.strictEqual(harness.getResult().isLoadingPages, true);

    // 3. Late resolution of Audit A's issues arrives
    issuesADeferred.resolve(makeListIssuesAck('audit-a', 3, 3));
    await pIssuesA;
    harness.render();

    // Verify Audit A's issues were NOT committed into state
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().issues.length, 0);

    // 4. Resolve Audit B's pages
    pagesBDeferred.resolve(makeListPagesAck('audit-b', 3, 12));
    await pPagesB;
    harness.render();

    // Verify Audit B's pages are committed
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'audit-b');
    assert.strictEqual(harness.getResult().pagesCount, 12);
    // Issues remain null (not polluted by Audit A)
    assert.strictEqual(harness.getResult().issuesData, null);

    // Drain old pages A promise as well
    pagesADeferred.resolve(makeListPagesAck('audit-a', 3, 3));
    await pPagesA;
    harness.render();
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'audit-b');
  });

  test('50. Cross-domain audit switching: switching audit via loadPages invalidates pending page details', async () => {
    const detailsADeferred = createDeferred<GetPageDetailsAck>();
    const pagesBDeferred = createDeferred<ListPagesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: () => detailsADeferred.promise,
          listPages: () => pagesBDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 1. Start loading page details for Audit A
    const pDetailsA = harness.getResult().loadPageDetails('audit-a', 42);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    // 2. Switch to Audit B via loadPages
    const pPagesB = harness.getResult().loadPages('audit-b');
    harness.render();

    // Page details should be invalidated immediately
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);

    // 3. Late resolution of page details for Audit A
    detailsADeferred.resolve(makeGetPageDetailsAck('audit-a', 42));
    await pDetailsA;
    harness.render();

    // Verify Audit A's page details were discarded
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetails, null);

    // Resolve pages B
    pagesBDeferred.resolve(makeListPagesAck('audit-b', 1, 1));
    await pPagesB;
    harness.render();
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'audit-b');
  });

  test('51. In-flight query resolving or rejecting after clearPages() is discarded', async () => {
    let pagesDeferred = createDeferred<ListPagesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Case A: Late resolution after clearPages
    const p1 = harness.getResult().loadPages('audit-clear-1');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPages, true);

    harness.getResult().clearPages();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pagesData, null);

    pagesDeferred.resolve(makeListPagesAck('audit-clear-1', 2, 10));
    await p1;
    harness.render();

    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().isLoadingPages, false);

    // Case B: Late rejection after clearPages
    pagesDeferred = createDeferred<ListPagesAck>();
    const p2 = harness.getResult().loadPages('audit-clear-2');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPages, true);

    harness.getResult().clearPages();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPages, false);

    pagesDeferred.reject(new Error('Network error on cleared query'));
    await assert.rejects(p2, /Network error on cleared query/);
    harness.render();

    // Error should NOT be set in state because clearPages invalidated the request
    assert.strictEqual(harness.getResult().pagesError, null);
    assert.strictEqual(harness.getResult().isLoadingPages, false);
  });

  test('52. In-flight query resolving or rejecting after clearIssues() is discarded', async () => {
    let issuesDeferred = createDeferred<ListIssuesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listIssues: () => issuesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Case A: Late resolution after clearIssues
    const p1 = harness.getResult().loadIssues('audit-clear-issues');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    harness.getResult().clearIssues();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().issuesData, null);

    issuesDeferred.resolve(makeListIssuesAck('audit-clear-issues', 2, 8));
    await p1;
    harness.render();

    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);

    // Case B: Late rejection after clearIssues
    issuesDeferred = createDeferred<ListIssuesAck>();
    const p2 = harness.getResult().loadIssues('audit-clear-issues-2');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    harness.getResult().clearIssues();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingIssues, false);

    issuesDeferred.reject(new Error('Network error on cleared issues'));
    await assert.rejects(p2, /Network error on cleared issues/);
    harness.render();

    assert.strictEqual(harness.getResult().issuesError, null);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
  });

  test('53. In-flight query resolving or rejecting after clearPageDetails() is discarded', async () => {
    let detailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getPageDetails: () => detailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Case A: Late resolution after clearPageDetails
    const p1 = harness.getResult().loadPageDetails('audit-clear-details', 7);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    harness.getResult().clearPageDetails();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);

    detailsDeferred.resolve(makeGetPageDetailsAck('audit-clear-details', 7));
    await p1;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);

    // Case B: Late rejection after clearPageDetails
    detailsDeferred = createDeferred<GetPageDetailsAck>();
    const p2 = harness.getResult().loadPageDetails('audit-clear-details', 8);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    harness.getResult().clearPageDetails();
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);

    detailsDeferred.reject(new Error('Page details query failed'));
    await assert.rejects(p2, /Page details query failed/);
    harness.render();

    assert.strictEqual(harness.getResult().pageDetailsError, null);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
  });

  test('54. In-flight queries across all domains resolving/rejecting after clearSiteAuditData() are discarded', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const p1 = harness.getResult().loadPages('audit-bulk');
    const p2 = harness.getResult().loadIssues('audit-bulk');
    const p3 = harness.getResult().loadPageDetails('audit-bulk', 1);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    // Atomically clear all site audit data
    harness.getResult().clearSiteAuditData();
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);

    // In-flight resolutions & rejections arrive late
    pagesDeferred.resolve(makeListPagesAck('audit-bulk', 2, 2));
    issuesDeferred.reject(new Error('Late issues failure'));
    detailsDeferred.resolve(makeGetPageDetailsAck('audit-bulk', 1));

    await p1;
    await assert.rejects(p2, /Late issues failure/);
    await p3;
    harness.render();

    // Verify all site audit state remains completely clean
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().pagesError, null);
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().issuesError, null);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().pageDetailsError, null);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
  });

  test('55. Same-audit calls: loadPages(A) and loadIssues(A) do not invalidate each other', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Call loadPages and loadIssues for the SAME audit
    const pPages = harness.getResult().loadPages('audit-shared');
    const pIssues = harness.getResult().loadIssues('audit-shared');
    harness.render();

    // Both should be loading simultaneously
    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    // Resolve both
    pagesDeferred.resolve(makeListPagesAck('audit-shared', 3, 15));
    issuesDeferred.resolve(makeListIssuesAck('audit-shared', 3, 5));

    await Promise.all([pPages, pIssues]);
    harness.render();

    // Both should be populated and co-exist
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'audit-shared');
    assert.strictEqual(harness.getResult().pagesCount, 15);
    assert.strictEqual(harness.getResult().issuesData?.audit_run_id, 'audit-shared');
    assert.strictEqual(harness.getResult().issuesCount, 5);

    // Now call loadPageDetails for the same audit
    const pDetails = harness.getResult().loadPageDetails('audit-shared', 99);
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);
    // Pages and issues should NOT be invalidated or reset
    assert.strictEqual(harness.getResult().pagesCount, 15);
    assert.strictEqual(harness.getResult().issuesCount, 5);

    detailsDeferred.resolve(makeGetPageDetailsAck('audit-shared', 99));
    await pDetails;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 99);
    assert.strictEqual(harness.getResult().pagesCount, 15);
    assert.strictEqual(harness.getResult().issuesCount, 5);
  });

  test('56. Same-audit pagination/filter changes continue using per-domain request ordering without cross-domain invalidation', async () => {
    let pagesCalls = 0;
    const pageDeferreds: Array<Deferred<ListPagesAck>> = [];

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => {
            pagesCalls++;
            const d = createDeferred<ListPagesAck>();
            pageDeferreds.push(d);
            return d.promise;
          },
          listIssues: async () => makeListIssuesAck('audit-domain-order', 3, 10),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 1. Initially load issues for audit
    await harness.getResult().loadIssues('audit-domain-order');
    harness.render();
    assert.strictEqual(harness.getResult().issuesCount, 10);

    // 2. Trigger first pages request (page 1)
    const pPage1 = harness.getResult().loadPages('audit-domain-order', { limit: 10, offset: 0 });
    harness.render();
    assert.strictEqual(pagesCalls, 1);
    assert.strictEqual(harness.getResult().isLoadingPages, true);
    // Issues remain intact
    assert.strictEqual(harness.getResult().issuesCount, 10);

    // 3. User quickly changes pagination to page 2 before page 1 completes
    const pPage2 = harness.getResult().loadPages('audit-domain-order', { limit: 10, offset: 10 });
    harness.render();
    assert.strictEqual(pagesCalls, 2);
    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().issuesCount, 10);

    // 4. Page 2 completes BEFORE Page 1 (out-of-order resolution)
    pageDeferreds[1].resolve(makeListPagesAck('audit-domain-order', 2, 25, 10, 10));
    await pPage2;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().pagesData?.offset, 10);

    // 5. Older Page 1 completes late
    pageDeferreds[0].resolve(makeListPagesAck('audit-domain-order', 2, 25, 10, 0));
    await pPage1;
    harness.render();

    // Newer page 2 state should NOT be overwritten by older page 1
    assert.strictEqual(harness.getResult().pagesData?.offset, 10);
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    // Issues remain completely intact
    assert.strictEqual(harness.getResult().issuesCount, 10);
  });

  test('57. loadLinks() successfully populates linksData, links, and linksCount with loading transitions', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().links.length, 0);
    assert.strictEqual(harness.getResult().linksCount, 0);
    assert.strictEqual(harness.getResult().linksData, null);

    const loadPromise = harness.getResult().loadLinks('run-links-1');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, true);
    assert.strictEqual(harness.getResult().linksError, null);

    linksDeferred.resolve(makeListLinksAck('run-links-1', 2, 2));
    const ack = await loadPromise;
    harness.render();

    assert.strictEqual(ack.data.audit_run_id, 'run-links-1');
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().links.length, 2);
    assert.strictEqual(harness.getResult().linksCount, 2);
    assert.strictEqual(harness.getResult().linksData?.audit_run_id, 'run-links-1');
    assert.strictEqual(harness.getResult().links[0].url, 'https://example.com/page-2');
    assert.strictEqual(harness.getResult().links[1].is_internal, false);
  });

  test('58. Correct use of ack.data.items as canonical data even if links alias differs', async () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: async (auditRunId) => ({
            type: 'ack',
            request_id: 'req-canonical',
            action: 'list_links',
            status: 'ok',
            audit_run_id: auditRunId,
            data: {
              audit_run_id: auditRunId,
              items: [
                {
                  id: 99,
                  audit_run_id: auditRunId,
                  source_page_id: 1,
                  source_url: 'https://example.com/source',
                  target_page_id: 2,
                  url: 'https://example.com/target',
                  target_url: 'https://example.com/target',
                  raw_href: '/target',
                  anchor_text: 'Target Page',
                  rel: null,
                  target_attr: null,
                  is_internal: true,
                  is_nofollow: false,
                  is_sponsored: false,
                  is_ugc: false,
                  target_status_code: 200,
                  target_final_url: 'https://example.com/target',
                },
              ],
              links: [], // secondary alias empty
              total: 1,
              limit: 50,
              offset: 0,
            },
          }),
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    await harness.getResult().loadLinks('run-canonical');
    harness.render();

    // Verify canonical items is accessed
    assert.strictEqual(harness.getResult().links.length, 1);
    assert.strictEqual(harness.getResult().links[0].id, 99);
    assert.strictEqual(harness.getResult().linksCount, 1);
  });

  test('59. loadLinks() correctly forwards options (limit, offset, sourcePageId, targetPageId, booleans, search)', async () => {
    let capturedAuditId = '';
    let capturedOptions: ListLinksOptions | undefined;

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: async (auditRunId, options) => {
            capturedAuditId = auditRunId;
            capturedOptions = options;
            return makeListLinksAck(auditRunId, 1, 1);
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const opts: ListLinksOptions = {
      limit: 25,
      offset: 50,
      sourcePageId: 3,
      targetPageId: 8,
      isInternal: true,
      isNofollow: false,
      isSponsored: false,
      isUgc: true,
      search: 'anchor test',
    };

    await harness.getResult().loadLinks('run-links-opts', opts);

    assert.strictEqual(capturedAuditId, 'run-links-opts');
    assert.deepStrictEqual(capturedOptions, opts);
  });

  test('60. loadLinks() handles API rejection and updates linksError', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const loadPromise = harness.getResult().loadLinks('run-err');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    linksDeferred.reject(new Error('DATABASE_LOCKED: SQLite busy'));

    await assert.rejects(loadPromise, /DATABASE_LOCKED/);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().linksError, 'DATABASE_LOCKED: SQLite busy');
    assert.strictEqual(harness.getResult().linksData, null);
  });

  test('61. Loading Links for a new audit invalidates pending Pages, Issues, and Page Details requests', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Start requests for Audit A in pages, issues, and page details
    const pPages = harness.getResult().loadPages('audit-A');
    const pIssues = harness.getResult().loadIssues('audit-A');
    const pDetails = harness.getResult().loadPageDetails('audit-A', 1);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    // Now user switches audit to Audit B via loadLinks
    const pLinks = harness.getResult().loadLinks('audit-B');
    harness.render();

    // Verify Audit A pending domains were synchronously invalidated
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Resolve Audit A requests late
    pagesDeferred.resolve(makeListPagesAck('audit-A', 2, 2));
    issuesDeferred.resolve(makeListIssuesAck('audit-A', 2, 2));
    detailsDeferred.resolve(makeGetPageDetailsAck('audit-A', 1));

    await Promise.all([pPages, pIssues, pDetails]);
    harness.render();

    // Audit A data must NOT populate
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);

    // Resolve Audit B Links
    linksDeferred.resolve(makeListLinksAck('audit-B', 2, 2));
    await pLinks;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().linksData?.audit_run_id, 'audit-B');
    assert.strictEqual(harness.getResult().linksCount, 2);
  });

  test('62. Loading Pages for a new audit invalidates pending Links', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();
    const pagesDeferred = createDeferred<ListPagesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          listPages: () => pagesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Start links for Audit A
    const pLinks = harness.getResult().loadLinks('audit-A');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Switch to Audit B via loadPages
    const pPages = harness.getResult().loadPages('audit-B');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().isLoadingPages, true);

    // Resolve Links for Audit A late
    linksDeferred.resolve(makeListLinksAck('audit-A', 2, 2));
    await pLinks;
    harness.render();

    // Verify Links state remains null
    assert.strictEqual(harness.getResult().linksData, null);
    assert.strictEqual(harness.getResult().linksCount, 0);

    // Resolve Pages for Audit B
    pagesDeferred.resolve(makeListPagesAck('audit-B', 2, 2));
    await pPages;
    harness.render();

    assert.strictEqual(harness.getResult().pagesData?.audit_run_id, 'audit-B');
  });

  test('63. Loading Issues for a new audit invalidates pending Links', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Start links for Audit A
    const pLinks = harness.getResult().loadLinks('audit-A');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Switch to Audit B via loadIssues
    const pIssues = harness.getResult().loadIssues('audit-B');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);

    // Resolve Links for Audit A late
    linksDeferred.resolve(makeListLinksAck('audit-A', 2, 2));
    await pLinks;
    harness.render();

    assert.strictEqual(harness.getResult().linksData, null);
    assert.strictEqual(harness.getResult().linksCount, 0);

    // Resolve Issues for Audit B
    issuesDeferred.resolve(makeListIssuesAck('audit-B', 2, 2));
    await pIssues;
    harness.render();

    assert.strictEqual(harness.getResult().issuesData?.audit_run_id, 'audit-B');
  });

  test('64. Loading Page Details for a new audit invalidates pending Links', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Start links for Audit A
    const pLinks = harness.getResult().loadLinks('audit-A');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Switch to Audit B via loadPageDetails
    const pDetails = harness.getResult().loadPageDetails('audit-B', 5);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    // Resolve Links for Audit A late
    linksDeferred.resolve(makeListLinksAck('audit-A', 2, 2));
    await pLinks;
    harness.render();

    assert.strictEqual(harness.getResult().linksData, null);
    assert.strictEqual(harness.getResult().linksCount, 0);

    // Resolve Page Details for Audit B
    detailsDeferred.resolve(makeGetPageDetailsAck('audit-B', 5));
    await pDetails;
    harness.render();

    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 5);
  });

  test('65. Older Links request cannot overwrite newer Links request', async () => {
    const linkDeferreds: Array<Deferred<ListLinksAck>> = [];

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => {
            const d = createDeferred<ListLinksAck>();
            linkDeferreds.push(d);
            return d.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Trigger request 1 (page 1: offset 0)
    const p1 = harness.getResult().loadLinks('run-order', { limit: 10, offset: 0 });
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Quickly trigger request 2 (page 2: offset 10)
    const p2 = harness.getResult().loadLinks('run-order', { limit: 10, offset: 10 });
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Request 2 completes first
    linkDeferreds[1].resolve(makeListLinksAck('run-order', 2, 20, 10, 10));
    await p2;
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().linksData?.offset, 10);

    // Request 1 completes late
    linkDeferreds[0].resolve(makeListLinksAck('run-order', 2, 20, 10, 0));
    await p1;
    harness.render();

    // State must remain at offset 10 (from request 2)
    assert.strictEqual(harness.getResult().linksData?.offset, 10);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
  });

  test('66. Old-audit Links success cannot update current state', async () => {
    const linkDeferreds: Array<Deferred<ListLinksAck>> = [];

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => {
            const d = createDeferred<ListLinksAck>();
            linkDeferreds.push(d);
            return d.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 1. Start loading for audit-A
    const pA = harness.getResult().loadLinks('audit-A');
    harness.render();

    // 2. Switch to audit-B
    const pB = harness.getResult().loadLinks('audit-B');
    harness.render();

    // 3. Resolve audit-A late
    linkDeferreds[0].resolve(makeListLinksAck('audit-A', 3, 30));
    await pA;
    harness.render();

    // audit-A data should NOT be present
    assert.notStrictEqual(harness.getResult().linksData?.audit_run_id, 'audit-A');

    // 4. Resolve audit-B
    linkDeferreds[1].resolve(makeListLinksAck('audit-B', 2, 10));
    await pB;
    harness.render();

    assert.strictEqual(harness.getResult().linksData?.audit_run_id, 'audit-B');
    assert.strictEqual(harness.getResult().linksCount, 10);
  });

  test('67. Old-audit Links rejection cannot update current error state', async () => {
    const linkDeferreds: Array<Deferred<ListLinksAck>> = [];

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => {
            const d = createDeferred<ListLinksAck>();
            linkDeferreds.push(d);
            return d.promise;
          },
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // 1. Start loading for audit-A
    const pA = harness.getResult().loadLinks('audit-A');
    harness.render();

    // 2. Switch to audit-B
    const pB = harness.getResult().loadLinks('audit-B');
    harness.render();

    // 3. Reject audit-A late
    linkDeferreds[0].reject(new Error('Audit A links failed'));
    await assert.rejects(pA, /Audit A links failed/);
    harness.render();

    // Current error state must NOT be set to Audit A error
    assert.strictEqual(harness.getResult().linksError, null);
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // 4. Resolve audit-B
    linkDeferreds[1].resolve(makeListLinksAck('audit-B', 1, 1));
    await pB;
    harness.render();

    assert.strictEqual(harness.getResult().linksError, null);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
  });

  test('68. clearLinks() prevents pending success from restoring data', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const p = harness.getResult().loadLinks('audit-clear-links');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // User clears links
    harness.getResult().clearLinks();
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().linksData, null);

    // Late resolution arrives
    linksDeferred.resolve(makeListLinksAck('audit-clear-links', 2, 2));
    await p;
    harness.render();

    // Data must NOT be restored
    assert.strictEqual(harness.getResult().linksData, null);
    assert.strictEqual(harness.getResult().linksCount, 0);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
  });

  test('69. clearLinks() prevents pending rejection from restoring errors', async () => {
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const p = harness.getResult().loadLinks('audit-clear-links');
    harness.render();
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // User clears links
    harness.getResult().clearLinks();
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingLinks, false);

    // Late rejection arrives
    linksDeferred.reject(new Error('Late links query error'));
    await assert.rejects(p, /Late links query error/);
    harness.render();

    // Error must NOT be restored
    assert.strictEqual(harness.getResult().linksError, null);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
  });

  test('70. clearSiteAuditData() invalidates pending Links requests along with other domains', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    const p1 = harness.getResult().loadPages('audit-all-clear');
    const p2 = harness.getResult().loadIssues('audit-all-clear');
    const p3 = harness.getResult().loadPageDetails('audit-all-clear', 1);
    const p4 = harness.getResult().loadLinks('audit-all-clear');
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);
    assert.strictEqual(harness.getResult().isLoadingLinks, true);

    // Atomically clear all site audit data
    harness.getResult().clearSiteAuditData();
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().linksData, null);

    // In-flight resolutions & rejections arrive late
    pagesDeferred.resolve(makeListPagesAck('audit-all-clear', 2, 2));
    issuesDeferred.resolve(makeListIssuesAck('audit-all-clear', 2, 2));
    detailsDeferred.resolve(makeGetPageDetailsAck('audit-all-clear', 1));
    linksDeferred.resolve(makeListLinksAck('audit-all-clear', 2, 2));

    await Promise.all([p1, p2, p3, p4]);
    harness.render();

    // All four domains remain null
    assert.strictEqual(harness.getResult().pagesData, null);
    assert.strictEqual(harness.getResult().issuesData, null);
    assert.strictEqual(harness.getResult().selectedPageDetails, null);
    assert.strictEqual(harness.getResult().linksData, null);
    assert.strictEqual(harness.getResult().linksError, null);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
  });

  test('71. Same-audit calls: all 4 domains coexist without invalidating one another', async () => {
    const pagesDeferred = createDeferred<ListPagesAck>();
    const issuesDeferred = createDeferred<ListIssuesAck>();
    const detailsDeferred = createDeferred<GetPageDetailsAck>();
    const linksDeferred = createDeferred<ListLinksAck>();

    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          listPages: () => pagesDeferred.promise,
          listIssues: () => issuesDeferred.promise,
          getPageDetails: () => detailsDeferred.promise,
          listLinks: () => linksDeferred.promise,
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    harness.runEffects();

    // Load all four for the SAME audit
    const pPages = harness.getResult().loadPages('audit-quad');
    const pIssues = harness.getResult().loadIssues('audit-quad');
    const pLinks = harness.getResult().loadLinks('audit-quad');
    const pDetails = harness.getResult().loadPageDetails('audit-quad', 12);
    harness.render();

    assert.strictEqual(harness.getResult().isLoadingPages, true);
    assert.strictEqual(harness.getResult().isLoadingIssues, true);
    assert.strictEqual(harness.getResult().isLoadingLinks, true);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, true);

    pagesDeferred.resolve(makeListPagesAck('audit-quad', 2, 10));
    issuesDeferred.resolve(makeListIssuesAck('audit-quad', 2, 4));
    linksDeferred.resolve(makeListLinksAck('audit-quad', 2, 8));
    detailsDeferred.resolve(makeGetPageDetailsAck('audit-quad', 12));

    await Promise.all([pPages, pIssues, pLinks, pDetails]);
    harness.render();

    // All four must coexist
    assert.strictEqual(harness.getResult().isLoadingPages, false);
    assert.strictEqual(harness.getResult().isLoadingIssues, false);
    assert.strictEqual(harness.getResult().isLoadingLinks, false);
    assert.strictEqual(harness.getResult().isLoadingPageDetails, false);

    assert.strictEqual(harness.getResult().pagesCount, 10);
    assert.strictEqual(harness.getResult().issuesCount, 4);
    assert.strictEqual(harness.getResult().linksCount, 8);
    assert.strictEqual(harness.getResult().selectedPageDetails?.page_id, 12);
  });

  test('72. Alias listLinks matches loadLinks', () => {
    const harness = createHookHarness(() =>
      useEngine({
        autoInit: false,
        _testOverrides: {
          getSystemStatus: async () => makeSystemStatusEvent(),
          subscribeToEngineEvents: () => () => {},
        },
      })
    );

    harness.render();
    assert.strictEqual(harness.getResult().listLinks, harness.getResult().loadLinks);
  });

  describe('73-82. Audit History Pagination & Total Counts', () => {
    test('73. loadAuditRuns() first page retrieves initial slice and exposes total count', async () => {
      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: 'req-first-page',
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: [
            {
              id: 'run-1',
              project_id: 'p1',
              seed_url: 'https://example.com/1',
              status: 'completed' as const,
              started_at: '2026-11-22T01:00:00Z',
              completed_at: '2026-11-22T01:01:00Z',
              stats: { pages_crawled: 10 },
              pages_crawled: 10,
              discovered_count: 20,
              errors_count: 0,
            },
            {
              id: 'run-2',
              project_id: 'p1',
              seed_url: 'https://example.com/2',
              status: 'completed' as const,
              started_at: '2026-11-22T02:00:00Z',
              completed_at: '2026-11-22T02:01:00Z',
              stats: { pages_crawled: 15 },
              pages_crawled: 15,
              discovered_count: 30,
              errors_count: 0,
            },
          ],
          count: 2,
          total: 25,
          limit: limit ?? 10,
          offset: offset ?? 0,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      assert.strictEqual(harness.getResult().totalAuditRuns, 0);

      await harness.getResult().loadAuditRuns(undefined, 10, 0);
      harness.render();

      assert.strictEqual(harness.getResult().auditRuns.length, 2);
      assert.strictEqual(harness.getResult().auditRunsCount, 2);
      assert.strictEqual(harness.getResult().totalAuditRuns, 25);
      assert.strictEqual(harness.getResult().auditRunsTotal, 25);
      assert.strictEqual(harness.getResult().auditRunsData?.offset, 0);
      assert.strictEqual(harness.getResult().auditRunsData?.limit, 10);
    });

    test('74. loadAuditRuns() middle page passes correct offset and updates slice without losing total count', async () => {
      let capturedLimit: number | undefined;
      let capturedOffset: number | undefined;

      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => {
        capturedLimit = limit;
        capturedOffset = offset;
        return {
          type: 'ack' as const,
          request_id: 'req-mid-page',
          action: 'list_audit_runs' as const,
          status: 'ok' as const,
          data: {
            audit_runs: [
              {
                id: 'run-11',
                project_id: 'p1',
                seed_url: 'https://example.com/11',
                status: 'completed' as const,
                started_at: '2026-11-22T03:00:00Z',
                completed_at: '2026-11-22T03:01:00Z',
                stats: { pages_crawled: 5 },
                pages_crawled: 5,
                discovered_count: 10,
                errors_count: 0,
              },
            ],
            count: 1,
            total: 25,
            limit: limit ?? 10,
            offset: offset ?? 10,
          },
        };
      };

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      await harness.getResult().loadAuditRuns(undefined, 10, 10);
      harness.render();

      assert.strictEqual(capturedLimit, 10);
      assert.strictEqual(capturedOffset, 10);
      assert.strictEqual(harness.getResult().auditRuns.length, 1);
      assert.strictEqual(harness.getResult().auditRuns[0].id, 'run-11');
      assert.strictEqual(harness.getResult().totalAuditRuns, 25);
    });

    test('75. loadAuditRuns() last page returns partial or terminal records', async () => {
      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: 'req-last-page',
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: [
            {
              id: 'run-25',
              project_id: 'p1',
              seed_url: 'https://example.com/25',
              status: 'completed' as const,
              started_at: '2026-11-22T04:00:00Z',
              completed_at: '2026-11-22T04:01:00Z',
              stats: { pages_crawled: 8 },
              pages_crawled: 8,
              discovered_count: 12,
              errors_count: 0,
            },
          ],
          count: 1,
          total: 25,
          limit: limit ?? 10,
          offset: offset ?? 20,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      await harness.getResult().loadAuditRuns(undefined, 10, 20);
      harness.render();

      assert.strictEqual(harness.getResult().auditRuns.length, 1);
      assert.strictEqual(harness.getResult().auditRuns[0].id, 'run-25');
      assert.strictEqual(harness.getResult().auditRunsCount, 1);
      assert.strictEqual(harness.getResult().totalAuditRuns, 25);
    });

    test('76. loadAuditRuns() empty history handles 0 items and 0 total cleanly', async () => {
      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: 'req-empty-page',
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: [],
          count: 0,
          total: 0,
          limit: limit ?? 10,
          offset: offset ?? 0,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      await harness.getResult().loadAuditRuns(undefined, 10, 0);
      harness.render();

      assert.strictEqual(harness.getResult().auditRuns.length, 0);
      assert.strictEqual(harness.getResult().auditRunsCount, 0);
      assert.strictEqual(harness.getResult().totalAuditRuns, 0);
      assert.strictEqual(harness.getResult().auditRunsTotal, 0);
      assert.strictEqual(harness.getResult().auditRunsError, null);
    });

    test('77. loadAuditRuns() changing project filters by project ID and reflects scoped total count', async () => {
      let queriedProjectId: string | undefined;

      const mockListAuditRuns = async (pid?: string) => {
        queriedProjectId = pid;
        const total = pid === 'proj-abc' ? 3 : 17;
        return {
          type: 'ack' as const,
          request_id: 'req-proj-filter',
          action: 'list_audit_runs' as const,
          status: 'ok' as const,
          data: {
            audit_runs: [
              {
                id: `run-${pid ?? 'all'}-1`,
                project_id: pid ?? 'p-all',
                seed_url: 'https://site.com',
                status: 'completed' as const,
                started_at: '2026-11-22T05:00:00Z',
                completed_at: '2026-11-22T05:01:00Z',
                stats: { pages_crawled: 1 },
                pages_crawled: 1,
                discovered_count: 1,
                errors_count: 0,
              },
            ],
            count: 1,
            total,
            limit: 10,
            offset: 0,
          },
        };
      };

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      // 1. All projects query
      await harness.getResult().loadAuditRuns(undefined, 10, 0);
      harness.render();
      assert.strictEqual(queriedProjectId, undefined);
      assert.strictEqual(harness.getResult().totalAuditRuns, 17);

      // 2. Filtered project query
      await harness.getResult().loadAuditRuns('proj-abc', 10, 0);
      harness.render();
      assert.strictEqual(queriedProjectId, 'proj-abc');
      assert.strictEqual(harness.getResult().totalAuditRuns, 3);
      assert.strictEqual(harness.getResult().auditRuns[0].project_id, 'proj-abc');
    });

    test('78. loadAuditRuns() changing page size forwards new limit', async () => {
      let requestedLimit: number | undefined;

      const mockListAuditRuns = async (_pid?: string, limit?: number) => {
        requestedLimit = limit;
        return {
          type: 'ack' as const,
          request_id: 'req-size',
          action: 'list_audit_runs' as const,
          status: 'ok' as const,
          data: {
            audit_runs: [],
            count: 0,
            total: 45,
            limit: limit ?? 25,
            offset: 0,
          },
        };
      };

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      await harness.getResult().loadAuditRuns(undefined, 25, 0);
      assert.strictEqual(requestedLimit, 25);

      await harness.getResult().loadAuditRuns(undefined, 50, 0);
      assert.strictEqual(requestedLimit, 50);
    });

    test('79. loadAuditRuns() sequential page navigation ensures distinct entries without duplication', async () => {
      const page1Runs = [
        { id: 'run-p1-1', seed_url: 'https://site.com/1' },
        { id: 'run-p1-2', seed_url: 'https://site.com/2' },
      ];
      const page2Runs = [
        { id: 'run-p2-3', seed_url: 'https://site.com/3' },
        { id: 'run-p2-4', seed_url: 'https://site.com/4' },
      ];

      const mockListAuditRuns = async (_pid?: string, _limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: `req-page-${offset}`,
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: (offset === 0 ? page1Runs : page2Runs).map((r) => ({
            id: r.id,
            project_id: 'p1',
            seed_url: r.seed_url,
            status: 'completed' as const,
            started_at: '2026-11-22T06:00:00Z',
            completed_at: '2026-11-22T06:01:00Z',
            stats: { pages_crawled: 1 },
            pages_crawled: 1,
            discovered_count: 1,
            errors_count: 0,
          })),
          count: 2,
          total: 4,
          limit: 2,
          offset: offset ?? 0,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      // Load Page 1
      await harness.getResult().loadAuditRuns(undefined, 2, 0);
      harness.render();
      const p1Ids = harness.getResult().auditRuns.map((r) => r.id);
      assert.deepStrictEqual(p1Ids, ['run-p1-1', 'run-p1-2']);

      // Load Page 2 (Next →)
      await harness.getResult().loadAuditRuns(undefined, 2, 2);
      harness.render();
      const p2Ids = harness.getResult().auditRuns.map((r) => r.id);
      assert.deepStrictEqual(p2Ids, ['run-p2-3', 'run-p2-4']);

      // No overlapping IDs between pages
      const allIds = [...p1Ids, ...p2Ids];
      assert.strictEqual(new Set(allIds).size, 4);
    });

    test('80. loadAuditRuns() race resolution: older page request resolving late is discarded', async () => {
      const req1Deferred = createDeferred<ListAuditRunsAck>();
      const req2Deferred = createDeferred<ListAuditRunsAck>();
      let callCount = 0;

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: async () => {
              callCount++;
              if (callCount === 1) {
                return req1Deferred.promise;
              }
              return req2Deferred.promise;
            },
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );

      harness.render();
      // Page 1 dispatched first, Page 2 dispatched second
      const p1 = harness.getResult().loadAuditRuns(undefined, 10, 0);
      const p2 = harness.getResult().loadAuditRuns(undefined, 10, 10);

      // Page 2 finishes first
      req2Deferred.resolve({
        type: 'ack',
        request_id: 'req-page-2',
        action: 'list_audit_runs',
        status: 'ok',
        data: {
          audit_runs: [
            {
              id: 'run-newer-page-2',
              project_id: 'p1',
              seed_url: 'https://site.com/p2',
              status: 'completed',
              started_at: '2026-11-22T07:00:00Z',
              completed_at: '2026-11-22T07:01:00Z',
              stats: { pages_crawled: 1 },
              pages_crawled: 1,
              discovered_count: 1,
              errors_count: 0,
            },
          ],
          count: 1,
          total: 20,
          limit: 10,
          offset: 10,
        },
      });
      await p2;
      harness.render();

      assert.strictEqual(harness.getResult().auditRuns[0].id, 'run-newer-page-2');

      // Page 1 finishes later
      req1Deferred.resolve({
        type: 'ack',
        request_id: 'req-page-1-stale',
        action: 'list_audit_runs',
        status: 'ok',
        data: {
          audit_runs: [
            {
              id: 'run-older-page-1',
              project_id: 'p1',
              seed_url: 'https://site.com/p1',
              status: 'completed',
              started_at: '2026-11-22T06:00:00Z',
              completed_at: '2026-11-22T06:01:00Z',
              stats: { pages_crawled: 1 },
              pages_crawled: 1,
              discovered_count: 1,
              errors_count: 0,
            },
          ],
          count: 1,
          total: 20,
          limit: 10,
          offset: 0,
        },
      });
      await p1;
      harness.render();

      // Older page 1 is discarded; state retains newer page 2
      assert.strictEqual(harness.getResult().auditRuns[0].id, 'run-newer-page-2');
    });

    test('81. loadAuditRuns() unlimited mode (limit=0) retrieves all matching runs and exposes total', async () => {
      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: 'req-unlimited-all',
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: Array.from({ length: 15 }, (_, i) => ({
            id: `run-${i + 1}`,
            project_id: 'p1',
            seed_url: `https://site.com/${i + 1}`,
            status: 'completed' as const,
            started_at: `2026-11-22T0${Math.floor(i / 6)}:00:00Z`,
            completed_at: null,
            stats: { pages_crawled: 5 },
            pages_crawled: 5,
            discovered_count: 10,
            errors_count: 0,
          })),
          count: 15,
          total: 15,
          limit,
          offset,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );
      harness.render();

      await harness.getResult().loadAuditRuns(undefined, 0, 0);
      harness.render();

      const res = harness.getResult();
      assert.strictEqual(res.auditRuns.length, 15);
      assert.strictEqual(res.totalAuditRuns, 15);
      assert.strictEqual(res.auditRunsTotal, 15);
      assert.strictEqual(res.auditRunsData?.limit, 0);
    });

    test('82. Site Audit workspace allows selecting an audit older than the latest 100 when loaded with limit=0', async () => {
      // 125 historical audits: run-1 (latest) through run-125 (oldest)
      const mockAuditRuns = Array.from({ length: 125 }, (_, i) => ({
        id: `run-${i + 1}`,
        project_id: 'p-legacy',
        seed_url: `https://historical-site.com/run-${i + 1}`,
        status: 'completed' as const,
        started_at: new Date(Date.now() - i * 86400000).toISOString(),
        completed_at: null,
        stats: { pages_crawled: 12 },
        pages_crawled: 12,
        discovered_count: 24,
        errors_count: 0,
      }));

      const mockListAuditRuns = async (_pid?: string, limit?: number, offset?: number) => ({
        type: 'ack' as const,
        request_id: 'req-site-audit-all',
        action: 'list_audit_runs' as const,
        status: 'ok' as const,
        data: {
          audit_runs: mockAuditRuns,
          count: mockAuditRuns.length,
          total: mockAuditRuns.length,
          limit,
          offset,
        },
      });

      const harness = createHookHarness(() =>
        useEngine({
          autoInit: false,
          _testOverrides: {
            listAuditRuns: mockListAuditRuns,
            getSystemStatus: async () => makeSystemStatusEvent(),
            subscribeToEngineEvents: () => () => {},
          },
        })
      );
      harness.render();

      // App loads Site Audit with limit=0, offset=0
      await harness.getResult().loadAuditRuns(undefined, 0, 0);
      harness.render();

      const res = harness.getResult();
      // Verifies all 125 runs are present
      assert.strictEqual(res.auditRuns.length, 125);
      // Verifies run #115 (older than the latest 100) is present and accessible
      const olderAudit = res.auditRuns.find((r) => r.id === 'run-115');
      assert.ok(olderAudit, 'Audit run #115 (older than latest 100) must be present in auditRuns');
      assert.strictEqual(olderAudit.seed_url, 'https://historical-site.com/run-115');

      // Verifies the oldest run #125 is also present
      const oldestAudit = res.auditRuns[124];
      assert.strictEqual(oldestAudit.id, 'run-125');
    });
  });
});
