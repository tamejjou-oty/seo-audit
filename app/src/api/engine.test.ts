/**
 * Unit Tests for Typed React Engine API Client.
 *
 * Verifies:
 * 1. Tauri command names and invocation payload serialization for read queries:
 *    - listProjects -> 'list_projects'
 *    - listAuditRuns -> 'list_audit_runs' (with projectId camelCase mapping)
 *    - getAuditDetails -> 'get_audit_details' (with auditRunId camelCase mapping)
 * 2. Error propagation across all wrapped commands.
 * 3. Type guard accuracy for read query acknowledgment events.
 */

import test, { describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import type { EngineEvent } from './engine.ts';

interface InvokeCall {
  cmd: string;
  args?: Record<string, unknown>;
}

let lastInvokeCall: InvokeCall | null = null;
let mockInvokeHandler: ((cmd: string, args?: Record<string, unknown>) => Promise<unknown>) | null = null;

// Mock Tauri internals before importing engine module
(globalThis as unknown as { window: unknown }).window = {
  __TAURI_INTERNALS__: {
    invoke: (cmd: string, args?: Record<string, unknown>) => {
      lastInvokeCall = { cmd, args };
      if (mockInvokeHandler) {
        return mockInvokeHandler(cmd, args);
      }
      return Promise.resolve({
        type: 'ack',
        request_id: 'req-test-1',
        action: cmd,
        status: 'ok',
        data: {},
      });
    },
  },
};

const {
  listProjects,
  listAuditRuns,
  getAuditDetails,
  listPages,
  listIssues,
  getPageDetails,
  listLinks,
  generateReport,
  openReportFile,
  exportData,
  openExportFile,
  deleteProject,
  deleteAuditRun,
  isListProjectsAck,
  isListAuditRunsAck,
  isGetAuditDetailsAck,
  isListPagesAck,
  isListIssuesAck,
  isGetPageDetailsAck,
  isListLinksAck,
  isGenerateReportAck,
  isExportDataAck,
  isDeleteProjectAck,
  isDeleteAuditRunAck,
  isReportGeneratedEvent,
  isSystemStatusEvent,
  isStartAuditAck,
  isCancelAuditAck,
} = await import('./engine.ts');

describe('Engine API Client — Read Query Commands', () => {
  beforeEach(() => {
    lastInvokeCall = null;
    mockInvokeHandler = null;
  });

  describe('listProjects', () => {
    test('invokes "list_projects" with empty arguments when omitted', async () => {
      const res = await listProjects();
      assert.strictEqual(lastInvokeCall?.cmd, 'list_projects');
      assert.deepStrictEqual(lastInvokeCall?.args, {});
      assert.strictEqual(res.action, 'list_projects');
    });

    test('invokes "list_projects" with limit and offset when provided', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-1',
        action: 'list_projects',
        status: 'ok',
        data: {
          projects: [
            {
              id: 'proj-1',
              name: 'SEO Audit',
              domain: 'example.com',
              created_at: '2026-11-21T00:00:00Z',
              updated_at: '2026-11-21T00:00:00Z',
              settings: {},
              audit_count: 2,
            },
          ],
          count: 1,
        },
      });

      const res = await listProjects(10, 20);
      assert.strictEqual(lastInvokeCall?.cmd, 'list_projects');
      assert.deepStrictEqual(lastInvokeCall?.args, { limit: 10, offset: 20 });
      assert.strictEqual(res.data.count, 1);
      assert.strictEqual(res.data.projects[0].domain, 'example.com');
      assert.strictEqual(res.data.projects[0].audit_count, 2);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('Database error');
      };

      await assert.rejects(
        async () => listProjects(),
        /Database error/
      );
    });
  });

  describe('listAuditRuns', () => {
    test('invokes "list_audit_runs" with empty arguments when omitted', async () => {
      const res = await listAuditRuns();
      assert.strictEqual(lastInvokeCall?.cmd, 'list_audit_runs');
      assert.deepStrictEqual(lastInvokeCall?.args, {});
      assert.strictEqual(res.action, 'list_audit_runs');
    });

    test('invokes "list_audit_runs" with camelCase projectId and pagination', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-2',
        action: 'list_audit_runs',
        status: 'ok',
        data: {
          audit_runs: [
            {
              id: 'audit-1',
              project_id: 'proj-1',
              seed_url: 'https://example.com',
              status: 'completed',
              started_at: '2026-11-21T00:00:00Z',
              completed_at: '2026-11-21T00:05:00Z',
              stats: { pages_crawled: 50 },
              pages_crawled: 50,
              discovered_count: 75,
              errors_count: 0,
            },
          ],
          count: 1,
        },
      });

      const res = await listAuditRuns('proj-1', 25, 0);
      assert.strictEqual(lastInvokeCall?.cmd, 'list_audit_runs');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        projectId: 'proj-1',
        limit: 25,
        offset: 0,
      });
      assert.strictEqual(res.data.count, 1);
      assert.strictEqual(res.data.audit_runs[0].id, 'audit-1');
      assert.strictEqual(res.data.audit_runs[0].status, 'completed');
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('Connection failed');
      };

      await assert.rejects(
        async () => listAuditRuns('proj-1'),
        /Connection failed/
      );
    });
  });

  describe('getAuditDetails', () => {
    test('invokes "get_audit_details" with camelCase auditRunId argument', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-3',
        action: 'get_audit_details',
        status: 'ok',
        audit_run_id: 'audit-run-abc',
        data: {
          audit_run: {
            id: 'audit-run-abc',
            project_id: 'proj-1',
            seed_url: 'https://example.com',
            status: 'completed',
            started_at: '2026-11-21T00:00:00Z',
            completed_at: '2026-11-21T00:05:00Z',
            config: {},
            stats: {},
            errors: [],
            discovered_urls_count: 42,
            discovered_urls_complete: true,
          },
          project: {
            id: 'proj-1',
            name: 'SEO Audit',
            domain: 'example.com',
            created_at: '2026-11-21T00:00:00Z',
            updated_at: '2026-11-21T00:00:00Z',
            settings: {},
          },
          pages_count: 40,
          links_count: {
            total: 120,
            internal: 100,
            external: 20,
          },
          issues_count: {
            total: 5,
            by_severity: {
              critical: 1,
              warning: 3,
              info: 1,
            },
            by_category: {
              seo: 4,
              security: 1,
            },
          },
        },
      });

      const res = await getAuditDetails('audit-run-abc');
      assert.strictEqual(lastInvokeCall?.cmd, 'get_audit_details');
      assert.deepStrictEqual(lastInvokeCall?.args, { auditRunId: 'audit-run-abc' });
      assert.strictEqual(res.audit_run_id, 'audit-run-abc');
      assert.strictEqual(res.data.audit_run.discovered_urls_complete, true);
      assert.strictEqual(res.data.pages_count, 40);
      assert.strictEqual(res.data.issues_count.by_severity.critical, 1);
      assert.strictEqual(res.data.links_count.internal, 100);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('AUDIT_NOT_FOUND: Audit run not found');
      };

      await assert.rejects(
        async () => getAuditDetails('non-existent'),
        /AUDIT_NOT_FOUND/
      );
    });
  });

  describe('listPages', () => {
    test('invokes "list_pages" with trimmed auditRunId and empty options when omitted', async () => {
      const res = await listPages('  audit-run-pages  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'list_pages');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-pages',
      });
      assert.strictEqual(res.action, 'list_pages');
    });

    test('invokes "list_pages" with full options', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-pages-1',
        action: 'list_pages',
        status: 'ok',
        audit_run_id: 'audit-run-pages',
        data: {
          audit_run_id: 'audit-run-pages',
          pages: [
            {
              id: 1,
              audit_run_id: 'audit-run-pages',
              url: 'https://example.com/blog',
              final_url: 'https://example.com/blog',
              status_code: 404,
              depth: 1,
              content_type: 'text/html',
              response_time_ms: 125.5,
              content_length: 4096,
              success: true,
              is_html: true,
              is_redirect: false,
              redirect_count: 0,
              error: null,
              error_type: null,
              crawled_at: '2026-11-21T00:00:00Z',
            },
          ],
          total: 1,
          limit: 20,
          offset: 10,
        },
      });

      const res = await listPages('audit-run-pages', {
        limit: 20,
        offset: 10,
        statusCode: 404,
        search: 'blog',
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_pages');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-pages',
        limit: 20,
        offset: 10,
        statusCode: 404,
        search: 'blog',
      });
      assert.strictEqual(res.data.total, 1);
      assert.strictEqual(res.data.pages[0].url, 'https://example.com/blog');
      assert.strictEqual(res.data.pages[0].status_code, 404);
    });

    test('trims and ignores search when empty or whitespace-only', async () => {
      await listPages('audit-run-pages', { search: '   ' });
      assert.strictEqual(lastInvokeCall?.cmd, 'list_pages');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-pages',
      });
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => listPages(''),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listPages('   '),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('AUDIT_NOT_FOUND: Audit run not found');
      };

      await assert.rejects(
        async () => listPages('non-existent'),
        /AUDIT_NOT_FOUND/
      );
    });
  });

  describe('listIssues', () => {
    test('invokes "list_issues" with trimmed auditRunId and empty options when omitted', async () => {
      const res = await listIssues('  audit-run-issues  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'list_issues');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-issues',
      });
      assert.strictEqual(res.action, 'list_issues');
    });

    test('invokes "list_issues" with full options', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-issues-1',
        action: 'list_issues',
        status: 'ok',
        audit_run_id: 'audit-run-issues',
        data: {
          audit_run_id: 'audit-run-issues',
          issues: [
            {
              id: 10,
              audit_run_id: 'audit-run-issues',
              page_id: 42,
              code: 'missing_title',
              category: 'content',
              severity: 'critical',
              message: 'Page is missing a title tag',
              details: { tag: 'title' },
              created_at: '2026-11-21T00:00:00Z',
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        },
      });

      const res = await listIssues('audit-run-issues', {
        limit: 50,
        offset: 0,
        category: 'content',
        severity: 'critical',
        pageId: 42,
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_issues');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-issues',
        limit: 50,
        offset: 0,
        category: 'content',
        severity: 'critical',
        pageId: 42,
      });
      assert.strictEqual(res.data.total, 1);
      assert.strictEqual(res.data.issues[0].code, 'missing_title');
      assert.strictEqual(res.data.issues[0].page_id, 42);
    });

    test('invokes "list_issues" with images category filter', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-issues-img',
        action: 'list_issues',
        status: 'ok',
        audit_run_id: 'audit-run-issues',
        data: {
          audit_run_id: 'audit-run-issues',
          issues: [
            {
              id: 11,
              audit_run_id: 'audit-run-issues',
              page_id: 43,
              code: 'missing_alt',
              category: 'images',
              severity: 'warning',
              message: 'Image is missing alt attribute',
              details: {},
              created_at: '2026-11-21T00:00:00Z',
            },
          ],
          total: 1,
          limit: 25,
          offset: 0,
        },
      });

      const res = await listIssues('audit-run-issues', {
        category: 'images',
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_issues');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-issues',
        category: 'images',
      });
      assert.strictEqual(res.data.issues[0].category, 'images');
    });

    test('trims and ignores category and severity when empty or whitespace-only', async () => {
      await listIssues('audit-run-issues', { category: '   ', severity: '  ' });
      assert.strictEqual(lastInvokeCall?.cmd, 'list_issues');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-issues',
      });
    });

    test('treats "all" category and severity as unfiltered', async () => {
      await listIssues('audit-run-issues', { category: 'all', severity: 'ALL' });
      assert.strictEqual(lastInvokeCall?.cmd, 'list_issues');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-issues',
      });
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => listIssues(''),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listIssues('   '),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('QUERY_FAILED: Database error');
      };

      await assert.rejects(
        async () => listIssues('audit-run-fail'),
        /QUERY_FAILED/
      );
    });
  });

  describe('getPageDetails', () => {
    test('invokes "get_page_details" with trimmed auditRunId and positive pageId', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-pd-1',
        action: 'get_page_details',
        status: 'ok',
        audit_run_id: 'audit-run-details',
        data: {
          audit_run_id: 'audit-run-details',
          page_id: 5,
          page: {
            id: 5,
            audit_run_id: 'audit-run-details',
            url: 'https://example.com/about',
            final_url: 'https://example.com/about',
            status_code: 200,
            depth: 1,
            content_type: 'text/html; charset=utf-8',
            response_time_ms: 85.2,
            content_length: 12000,
            success: true,
            is_html: true,
            is_redirect: false,
            redirect_count: 0,
            error: null,
            error_type: null,
            headers: { 'content-type': 'text/html' },
            redirect_history: [],
            discovered_links: ['https://example.com/contact'],
            crawled_at: '2026-11-21T00:00:00Z',
          },
          seo_metadata: {
            page_id: 5,
            audit_run_id: 'audit-run-details',
            title: 'About Us',
            titles: ['About Us'],
            meta_description: 'About our company',
            meta_descriptions: ['About our company'],
            canonical_url: 'https://example.com/about',
            canonical_urls: ['https://example.com/about'],
            headings: [{ level: 1, text: 'About Us' }],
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
            open_graph: { 'og:title': 'About Us' },
            twitter_card: {},
            lang: 'en',
            charset: 'utf-8',
            viewport: 'width=device-width',
            base_href: null,
            text_content: 'About our company history...',
            word_count: 4,
            text_sample: 'About our company history...',
          },
          issues: [],
          inlinks_count: 3,
          outlinks_count: 7,
          links_count: {
            inlinks: 3,
            outlinks: 7,
          },
        },
      });

      const res = await getPageDetails('  audit-run-details  ', 5);
      assert.strictEqual(lastInvokeCall?.cmd, 'get_page_details');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-details',
        pageId: 5,
      });
      assert.strictEqual(res.audit_run_id, 'audit-run-details');
      assert.strictEqual(res.data.page_id, 5);
      assert.strictEqual(res.data.page.url, 'https://example.com/about');
      assert.strictEqual(res.data.seo_metadata?.title, 'About Us');
      assert.strictEqual(res.data.links_count.inlinks, 3);
      assert.strictEqual(res.data.links_count.outlinks, 7);
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => getPageDetails('', 1),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => getPageDetails('   ', 1),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when pageId is invalid (<= 0, NaN, non-integer, non-number)', async () => {
      await assert.rejects(
        async () => getPageDetails('audit-run-details', 0),
        /INVALID_PARAMETER: pageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => getPageDetails('audit-run-details', -1),
        /INVALID_PARAMETER: pageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => getPageDetails('audit-run-details', NaN),
        /INVALID_PARAMETER: pageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => getPageDetails('audit-run-details', 1.5),
        /INVALID_PARAMETER: pageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => getPageDetails('audit-run-details', '1' as unknown as number),
        /INVALID_PARAMETER: pageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('PAGE_NOT_FOUND: Page 999 not found');
      };

      await assert.rejects(
        async () => getPageDetails('audit-run-details', 999),
        /PAGE_NOT_FOUND/
      );
    });
  });

  describe('listLinks', () => {
    test('invokes "list_links" with trimmed auditRunId and empty options when omitted', async () => {
      const res = await listLinks('  audit-run-links  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-links',
      });
      assert.strictEqual(res.action, 'list_links');
    });

    test('invokes "list_links" with full pagination and filter options', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-links-full',
        action: 'list_links',
        status: 'ok',
        audit_run_id: 'run-llk-full',
        data: {
          audit_run_id: 'run-llk-full',
          items: [],
          links: [],
          total: 0,
          limit: 25,
          offset: 10,
        },
      });

      const res = await listLinks('run-llk-full', {
        limit: 25,
        offset: 10,
        sourcePageId: 3,
        targetPageId: 8,
        isInternal: true,
        isNofollow: false,
        isSponsored: true,
        isUgc: false,
        search: 'anchor keyword',
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'run-llk-full',
        limit: 25,
        offset: 10,
        sourcePageId: 3,
        targetPageId: 8,
        isInternal: true,
        isNofollow: false,
        isSponsored: true,
        isUgc: false,
        search: 'anchor keyword',
      });
      assert.strictEqual(res.data.limit, 25);
      assert.strictEqual(res.data.offset, 10);
    });

    test('preserves explicit boolean false values across all boolean filters', async () => {
      await listLinks('run-llk-bool', {
        isInternal: false,
        isNofollow: false,
        isSponsored: false,
        isUgc: false,
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'run-llk-bool',
        isInternal: false,
        isNofollow: false,
        isSponsored: false,
        isUgc: false,
      });
      assert.strictEqual(lastInvokeCall?.args?.isInternal, false);
      assert.strictEqual(lastInvokeCall?.args?.isNofollow, false);
      assert.strictEqual(lastInvokeCall?.args?.isSponsored, false);
      assert.strictEqual(lastInvokeCall?.args?.isUgc, false);
    });

    test('omits undefined optional parameters completely from invoke args', async () => {
      await listLinks('run-llk-omitted', {
        limit: 50,
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'run-llk-omitted',
        limit: 50,
      });
      assert.strictEqual('offset' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('sourcePageId' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('targetPageId' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('isInternal' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('isNofollow' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('isSponsored' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('isUgc' in (lastInvokeCall?.args ?? {}), false);
      assert.strictEqual('search' in (lastInvokeCall?.args ?? {}), false);
    });

    test('trims search text when provided', async () => {
      await listLinks('run-llk-search', { search: '  about us  ' });
      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.strictEqual(lastInvokeCall?.args?.search, 'about us');
    });

    test('omits search when empty or whitespace-only', async () => {
      await listLinks('run-llk-search', { search: '   ' });
      assert.strictEqual(lastInvokeCall?.cmd, 'list_links');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'run-llk-search',
      });
      assert.strictEqual('search' in (lastInvokeCall?.args ?? {}), false);
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => listLinks(''),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('   '),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when page IDs are invalid (<= 0, NaN, non-integer, non-number)', async () => {
      // Invalid sourcePageId
      await assert.rejects(
        async () => listLinks('run-1', { sourcePageId: 0 }),
        /INVALID_PARAMETER: sourcePageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { sourcePageId: -5 }),
        /INVALID_PARAMETER: sourcePageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { sourcePageId: NaN }),
        /INVALID_PARAMETER: sourcePageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { sourcePageId: 1.5 }),
        /INVALID_PARAMETER: sourcePageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { sourcePageId: '10' as unknown as number }),
        /INVALID_PARAMETER: sourcePageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      // Invalid targetPageId
      await assert.rejects(
        async () => listLinks('run-1', { targetPageId: 0 }),
        /INVALID_PARAMETER: targetPageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { targetPageId: -1 }),
        /INVALID_PARAMETER: targetPageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { targetPageId: NaN }),
        /INVALID_PARAMETER: targetPageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { targetPageId: 2.7 }),
        /INVALID_PARAMETER: targetPageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { targetPageId: 'invalid' as unknown as number }),
        /INVALID_PARAMETER: targetPageId must be a positive integer/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when pagination parameters are invalid', async () => {
      // Invalid limit
      await assert.rejects(
        async () => listLinks('run-1', { limit: 0 }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { limit: -1 }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { limit: 201 }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { limit: NaN }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { limit: 10.5 }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { limit: '20' as unknown as number }),
        /INVALID_PARAMETER: limit must be an integer between 1 and 200/
      );
      assert.strictEqual(lastInvokeCall, null);

      // Invalid offset
      await assert.rejects(
        async () => listLinks('run-1', { offset: -1 }),
        /INVALID_PARAMETER: offset must be a non-negative integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { offset: -100 }),
        /INVALID_PARAMETER: offset must be a non-negative integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { offset: NaN }),
        /INVALID_PARAMETER: offset must be a non-negative integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { offset: 3.14 }),
        /INVALID_PARAMETER: offset must be a non-negative integer/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { offset: '0' as unknown as number }),
        /INVALID_PARAMETER: offset must be a non-negative integer/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when boolean filters are non-boolean', async () => {
      await assert.rejects(
        async () => listLinks('run-1', { isInternal: 'true' as unknown as boolean }),
        /INVALID_PARAMETER: isInternal must be a boolean/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { isNofollow: 1 as unknown as boolean }),
        /INVALID_PARAMETER: isNofollow must be a boolean/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { isSponsored: 'false' as unknown as boolean }),
        /INVALID_PARAMETER: isSponsored must be a boolean/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => listLinks('run-1', { isUgc: 0 as unknown as boolean }),
        /INVALID_PARAMETER: isUgc must be a boolean/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('returns response data with items and handles nullable destination fields', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-llk-res',
        action: 'list_links',
        status: 'ok',
        audit_run_id: 'run-llk-data',
        data: {
          audit_run_id: 'run-llk-data',
          items: [
            {
              id: 1,
              audit_run_id: 'run-llk-data',
              source_page_id: 10,
              source_url: 'https://example.com/',
              target_page_id: 20,
              url: 'https://example.com/about',
              target_url: 'https://example.com/about',
              raw_href: '/about',
              anchor_text: 'About Us',
              rel: 'nofollow',
              target_attr: '_blank',
              is_internal: true,
              is_nofollow: true,
              is_sponsored: false,
              is_ugc: false,
              target_status_code: 200,
              target_final_url: 'https://example.com/about',
            },
            {
              id: 2,
              audit_run_id: 'run-llk-data',
              source_page_id: 10,
              source_url: 'https://example.com/',
              target_page_id: null,
              url: 'https://external.com/partner',
              target_url: 'https://external.com/partner',
              raw_href: 'https://external.com/partner',
              anchor_text: 'Our Partner',
              rel: null,
              target_attr: null,
              is_internal: false,
              is_nofollow: false,
              is_sponsored: false,
              is_ugc: false,
              target_status_code: null,
              target_final_url: null,
            },
          ],
          links: [],
          total: 2,
          limit: 50,
          offset: 0,
        },
      });

      const res = await listLinks('run-llk-data');
      assert.strictEqual(res.status, 'ok');
      assert.strictEqual(res.action, 'list_links');
      assert.strictEqual(res.data.total, 2);
      assert.strictEqual(res.data.items.length, 2);

      // Canonical items array: resolved internal link
      const internalLink = res.data.items[0];
      assert.strictEqual(internalLink.id, 1);
      assert.strictEqual(internalLink.source_page_id, 10);
      assert.strictEqual(internalLink.target_page_id, 20);
      assert.strictEqual(internalLink.target_status_code, 200);
      assert.strictEqual(internalLink.target_final_url, 'https://example.com/about');
      assert.strictEqual(internalLink.is_internal, true);
      assert.strictEqual(internalLink.is_nofollow, true);

      // Canonical items array: external/unresolved link with nulls
      const externalLink = res.data.items[1];
      assert.strictEqual(externalLink.id, 2);
      assert.strictEqual(externalLink.target_page_id, null);
      assert.strictEqual(externalLink.rel, null);
      assert.strictEqual(externalLink.target_attr, null);
      assert.strictEqual(externalLink.target_status_code, null);
      assert.strictEqual(externalLink.target_final_url, null);
      assert.strictEqual(externalLink.is_internal, false);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('AUDIT_NOT_FOUND: Audit run not found');
      };

      await assert.rejects(
        async () => listLinks('non-existent-run'),
        /AUDIT_NOT_FOUND/
      );
    });
  });

  describe('generateReport', () => {
    test('invokes "generate_report" with client report type and output path', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-rep-1',
        action: 'generate_report',
        status: 'generating',
        audit_run_id: 'audit-run-123',
      });

      const res = await generateReport('audit-run-123', 'client', '/tmp/client.pdf');
      assert.strictEqual(lastInvokeCall?.cmd, 'generate_report');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-123',
        reportType: 'client',
        outputPath: '/tmp/client.pdf',
      });
      assert.strictEqual(res.action, 'generate_report');
      assert.strictEqual(res.status, 'generating');
      assert.strictEqual(res.audit_run_id, 'audit-run-123');
    });

    test('invokes "generate_report" with developer report type and omits output path when undefined', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-rep-2',
        action: 'generate_report',
        status: 'generating',
        audit_run_id: 'audit-run-456',
      });

      const res = await generateReport('audit-run-456', 'developer');
      assert.strictEqual(lastInvokeCall?.cmd, 'generate_report');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-456',
        reportType: 'developer',
      });
      assert.strictEqual(res.status, 'generating');
    });

    test('invokes "generate_report" with only auditRunId when optional parameters are omitted', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-rep-3',
        action: 'generate_report',
        status: 'generating',
        audit_run_id: 'audit-run-789',
      });

      const res = await generateReport('  audit-run-789  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'generate_report');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-789',
      });
      assert.strictEqual(res.audit_run_id, 'audit-run-789');
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => generateReport(''),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => generateReport('   '),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('REPORT_FAILED: Engine report worker failed');
      };

      await assert.rejects(
        async () => generateReport('audit-run-fail', 'client'),
        /REPORT_FAILED/
      );
    });
  });

  describe('openReportFile', () => {
    test('invokes "open_report_file" with exact path', async () => {
      mockInvokeHandler = async () => undefined;

      await openReportFile('/data/reports/report_1.pdf');
      assert.strictEqual(lastInvokeCall?.cmd, 'open_report_file');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        path: '/data/reports/report_1.pdf',
      });
    });

    test('trims path and rejects without invoking Tauri when empty or whitespace', async () => {
      await assert.rejects(
        async () => openReportFile(''),
        /INVALID_PATH: Report path cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => openReportFile('   '),
        /INVALID_PATH: Report path cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates native errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('FILE_NOT_FOUND: Report file does not exist');
      };

      await assert.rejects(
        async () => openReportFile('/nonexistent.pdf'),
        /FILE_NOT_FOUND/
      );
    });
  });

  describe('exportData', () => {
    test('invokes "export_data" with required parameters and default fileFormat "csv"', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-exp-1',
        action: 'export_data',
        status: 'ok',
        audit_run_id: 'audit-run-exp-1',
        data: {
          file_path: 'C:\\exports\\pages.csv',
          filename: 'pages.csv',
          dataset_type: 'pages',
          file_format: 'csv',
          row_count: 42,
          file_size_bytes: 4096,
          generated_at: '2026-11-23T12:00:00Z',
        },
      });

      const res = await exportData({
        auditRunId: '  audit-run-exp-1  ',
        datasetType: 'pages',
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'export_data');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-exp-1',
        datasetType: 'pages',
        fileFormat: 'csv',
      });
      assert.strictEqual(res.action, 'export_data');
      assert.strictEqual(res.status, 'ok');
      assert.strictEqual(res.data.row_count, 42);
      assert.strictEqual(res.data.file_format, 'csv');
    });

    test('invokes "export_data" with explicit "tsv" format, custom outputPath, and filters', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-exp-2',
        action: 'export_data',
        status: 'ok',
        audit_run_id: 'audit-run-exp-2',
        data: {
          file_path: 'D:\\custom\\links.tsv',
          filename: 'links.tsv',
          dataset_type: 'links',
          file_format: 'tsv',
          row_count: 15,
          file_size_bytes: 1024,
          generated_at: '2026-11-23T12:00:00Z',
        },
      });

      const filters = { isInternal: true, isNofollow: false, search: 'blog' };
      const res = await exportData({
        auditRunId: 'audit-run-exp-2',
        datasetType: 'links',
        fileFormat: 'tsv',
        outputPath: '  D:\\custom\\links.tsv  ',
        filters,
      });

      assert.strictEqual(lastInvokeCall?.cmd, 'export_data');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'audit-run-exp-2',
        datasetType: 'links',
        fileFormat: 'tsv',
        outputPath: 'D:\\custom\\links.tsv',
        filters: { isInternal: true, isNofollow: false, search: 'blog' },
      });
      assert.strictEqual(res.data.dataset_type, 'links');
      assert.strictEqual(res.data.file_format, 'tsv');
      assert.strictEqual(res.data.file_path, 'D:\\custom\\links.tsv');
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => exportData({ auditRunId: '', datasetType: 'pages' }),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => exportData({ auditRunId: '   ', datasetType: 'pages' }),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when datasetType is invalid', async () => {
      await assert.rejects(
        async () => exportData({ auditRunId: 'run-1', datasetType: 'invalid' as unknown as 'pages' }),
        /INVALID_PARAMETER: datasetType must be 'pages', 'links', 'issues', or 'workbook'/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('rejects without invoking Tauri when fileFormat is invalid', async () => {
      await assert.rejects(
        async () => exportData({ auditRunId: 'run-1', datasetType: 'pages', fileFormat: 'xml' as unknown as 'csv' }),
        /INVALID_PARAMETER: fileFormat must be 'csv', 'tsv', 'json', 'xlsx', or 'html'/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates native errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('EXPORT_FAILED: Disk full or write permission denied');
      };

      await assert.rejects(
        async () => exportData({ auditRunId: 'run-fail', datasetType: 'issues' }),
        /EXPORT_FAILED/
      );
    });
  });

  describe('openExportFile', () => {
    test('invokes "open_report_file" with target file path', async () => {
      mockInvokeHandler = async () => undefined;

      await openExportFile('C:\\exports\\issues.csv');
      assert.strictEqual(lastInvokeCall?.cmd, 'open_report_file');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        path: 'C:\\exports\\issues.csv',
      });
    });

    test('trims path and rejects without invoking Tauri when empty or whitespace', async () => {
      await assert.rejects(
        async () => openExportFile(''),
        /INVALID_PATH: Report path cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => openExportFile('   '),
        /INVALID_PATH: Report path cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });
  });

  describe('deleteProject', () => {
    test('invokes "delete_project" with trimmed projectId', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-del-proj-1',
        action: 'delete_project',
        status: 'ok',
        data: { deleted: true, project_id: 'proj-123' },
      });

      const res = await deleteProject('  proj-123  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'delete_project');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        projectId: 'proj-123',
      });
      assert.strictEqual(res.action, 'delete_project');
      assert.strictEqual(res.status, 'ok');
      assert.strictEqual(res.data.deleted, true);
      assert.strictEqual(res.data.project_id, 'proj-123');
    });

    test('rejects without invoking Tauri when projectId is empty or whitespace', async () => {
      await assert.rejects(
        async () => deleteProject(''),
        /MISSING_FIELD: projectId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => deleteProject('   '),
        /MISSING_FIELD: projectId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('AUDIT_RUNNING: Cannot delete project while audit running');
      };

      await assert.rejects(
        async () => deleteProject('proj-busy'),
        /AUDIT_RUNNING/
      );
    });
  });

  describe('deleteAuditRun', () => {
    test('invokes "delete_audit_run" with trimmed auditRunId', async () => {
      mockInvokeHandler = async () => ({
        type: 'ack',
        request_id: 'req-del-run-1',
        action: 'delete_audit_run',
        status: 'ok',
        data: { deleted: true, audit_run_id: 'run-456' },
      });

      const res = await deleteAuditRun('  run-456  ');
      assert.strictEqual(lastInvokeCall?.cmd, 'delete_audit_run');
      assert.deepStrictEqual(lastInvokeCall?.args, {
        auditRunId: 'run-456',
      });
      assert.strictEqual(res.action, 'delete_audit_run');
      assert.strictEqual(res.status, 'ok');
      assert.strictEqual(res.data.deleted, true);
      assert.strictEqual(res.data.audit_run_id, 'run-456');
    });

    test('rejects without invoking Tauri when auditRunId is empty or whitespace', async () => {
      await assert.rejects(
        async () => deleteAuditRun(''),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);

      await assert.rejects(
        async () => deleteAuditRun('   '),
        /MISSING_FIELD: auditRunId cannot be empty/
      );
      assert.strictEqual(lastInvokeCall, null);
    });

    test('propagates errors when invoke rejects', async () => {
      mockInvokeHandler = async () => {
        throw new Error('AUDIT_NOT_FOUND: Audit run not found');
      };

      await assert.rejects(
        async () => deleteAuditRun('run-missing'),
        /AUDIT_NOT_FOUND/
      );
    });
  });

  describe('Type Guards', () => {
    test('isListProjectsAck identifies list_projects ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-1',
        action: 'list_projects',
        status: 'ok',
        data: { projects: [], count: 0 },
      };
      assert.strictEqual(isListProjectsAck(event), true);
      assert.strictEqual(isListAuditRunsAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
    });

    test('isListAuditRunsAck identifies list_audit_runs ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-2',
        action: 'list_audit_runs',
        status: 'ok',
        data: { audit_runs: [], count: 0 },
      };
      assert.strictEqual(isListAuditRunsAck(event), true);
      assert.strictEqual(isListProjectsAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
    });

    test('isGetAuditDetailsAck identifies get_audit_details ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-3',
        action: 'get_audit_details',
        status: 'ok',
        audit_run_id: 'audit-1',
        data: {
          audit_run: {
            id: 'audit-1',
            project_id: 'proj-1',
            seed_url: 'https://example.com',
            status: 'completed',
            started_at: '2026-11-21T00:00:00Z',
            completed_at: null,
            config: {},
            stats: {},
            errors: [],
            discovered_urls_count: 0,
          },
          project: null,
          pages_count: 0,
          links_count: { total: 0, internal: 0, external: 0 },
          issues_count: {
            total: 0,
            by_severity: { critical: 0, warning: 0, info: 0 },
            by_category: {},
          },
        },
      };
      assert.strictEqual(isGetAuditDetailsAck(event), true);
      assert.strictEqual(isListProjectsAck(event), false);
      assert.strictEqual(isListAuditRunsAck(event), false);
    });

    test('isListPagesAck identifies list_pages ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-pages-guard',
        action: 'list_pages',
        status: 'ok',
        audit_run_id: 'audit-1',
        data: {
          audit_run_id: 'audit-1',
          pages: [],
          total: 0,
          limit: 50,
          offset: 0,
        },
      };
      assert.strictEqual(isListPagesAck(event), true);
      assert.strictEqual(isListIssuesAck(event), false);
      assert.strictEqual(isGetPageDetailsAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
      assert.strictEqual(isListProjectsAck(event), false);
    });

    test('isListIssuesAck identifies list_issues ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-issues-guard',
        action: 'list_issues',
        status: 'ok',
        audit_run_id: 'audit-1',
        data: {
          audit_run_id: 'audit-1',
          issues: [],
          total: 0,
          limit: 50,
          offset: 0,
        },
      };
      assert.strictEqual(isListIssuesAck(event), true);
      assert.strictEqual(isListPagesAck(event), false);
      assert.strictEqual(isGetPageDetailsAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
      assert.strictEqual(isListAuditRunsAck(event), false);
    });

    test('isGetPageDetailsAck identifies get_page_details ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-details-guard',
        action: 'get_page_details',
        status: 'ok',
        audit_run_id: 'audit-1',
        data: {
          audit_run_id: 'audit-1',
          page_id: 1,
          page: {
            id: 1,
            audit_run_id: 'audit-1',
            url: 'https://example.com',
            final_url: 'https://example.com',
            status_code: 200,
            depth: 0,
            content_type: 'text/html',
            response_time_ms: 50,
            content_length: 1000,
            success: true,
            is_html: true,
            is_redirect: false,
            redirect_count: 0,
            error: null,
            error_type: null,
            headers: {},
            redirect_history: [],
            discovered_links: [],
            crawled_at: '2026-11-21T00:00:00Z',
          },
          seo_metadata: null,
          issues: [],
          inlinks_count: 0,
          outlinks_count: 0,
          links_count: { inlinks: 0, outlinks: 0 },
        },
      };
      assert.strictEqual(isGetPageDetailsAck(event), true);
      assert.strictEqual(isListPagesAck(event), false);
      assert.strictEqual(isListIssuesAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
    });

    test('isListLinksAck identifies list_links ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-links-guard',
        action: 'list_links',
        status: 'ok',
        audit_run_id: 'audit-1',
        data: {
          audit_run_id: 'audit-1',
          items: [],
          links: [],
          total: 0,
          limit: 50,
          offset: 0,
        },
      };
      assert.strictEqual(isListLinksAck(event), true);
      assert.strictEqual(isListPagesAck(event), false);
      assert.strictEqual(isListIssuesAck(event), false);
      assert.strictEqual(isGetPageDetailsAck(event), false);
      assert.strictEqual(isGetAuditDetailsAck(event), false);
      assert.strictEqual(isListProjectsAck(event), false);
    });

    test('pre-existing type guards continue to function properly', () => {
      const statusEvent: EngineEvent = {
        type: 'ack',
        request_id: 'req-4',
        action: 'get_system_status',
        status: 'ok',
        data: { initialized: true, db_path: null, protocol_version: '1.0.0', active_audit: null },
      };
      assert.strictEqual(isSystemStatusEvent(statusEvent), true);
      assert.strictEqual(isStartAuditAck(statusEvent), false);
      assert.strictEqual(isCancelAuditAck(statusEvent), false);
    });

    test('isGenerateReportAck identifies generate_report ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-rep-ack',
        action: 'generate_report',
        status: 'generating',
        audit_run_id: 'run-1',
      };
      assert.strictEqual(isGenerateReportAck(event), true);
      assert.strictEqual(isStartAuditAck(event), false);
      assert.strictEqual(isListProjectsAck(event), false);
    });

    test('isExportDataAck identifies export_data ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-exp-ack',
        action: 'export_data',
        status: 'ok',
        audit_run_id: 'run-1',
        data: {
          file_path: 'C:\\exports\\pages.csv',
          filename: 'pages.csv',
          dataset_type: 'pages',
          file_format: 'csv',
          row_count: 10,
          file_size_bytes: 512,
          generated_at: '2026-11-23T12:00:00Z',
        },
      };
      assert.strictEqual(isExportDataAck(event), true);
      assert.strictEqual(isGenerateReportAck(event), false);
      assert.strictEqual(isStartAuditAck(event), false);
      assert.strictEqual(isListPagesAck(event), false);

      assert.strictEqual(
        isExportDataAck({ ...event, action: 'generate_report' as unknown as 'export_data' }),
        false
      );
      assert.strictEqual(
        isExportDataAck({ ...event, status: 'error' as unknown as 'ok' }),
        false
      );
    });

    test('isReportGeneratedEvent validates valid events and rejects malformed values', () => {
      const validClient: EngineEvent = {
        type: 'report_generated',
        request_id: 'req-ev-1',
        audit_run_id: 'run-1',
        report_type: 'client',
        output_path: 'C:\\reports\\client.pdf',
        page_count: 5,
        domain: 'example.com',
      };
      const validDev: EngineEvent = {
        type: 'report_generated',
        request_id: 'req-ev-2',
        audit_run_id: 'run-2',
        report_type: 'developer',
        output_path: '/tmp/dev.pdf',
        page_count: 12,
        domain: 'dev.com',
      };

      assert.strictEqual(isReportGeneratedEvent(validClient), true);
      assert.strictEqual(isReportGeneratedEvent(validDev), true);

      // Rejects non-objects and null
      assert.strictEqual(isReportGeneratedEvent(null), false);
      assert.strictEqual(isReportGeneratedEvent(undefined), false);
      assert.strictEqual(isReportGeneratedEvent('string'), false);
      assert.strictEqual(isReportGeneratedEvent(123), false);

      // Rejects unsupported report_type
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, report_type: 'summary' }),
        false
      );

      // Rejects non-numeric or NaN page_count
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, page_count: '5' }),
        false
      );
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, page_count: NaN }),
        false
      );

      // Rejects empty/missing fields
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, request_id: '' }),
        false
      );
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, audit_run_id: '' }),
        false
      );
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, output_path: '' }),
        false
      );
      assert.strictEqual(
        isReportGeneratedEvent({ ...validClient, domain: 123 }),
        false
      );

      // Rejects other event types
      assert.strictEqual(
        isReportGeneratedEvent({ type: 'ack', request_id: '1', action: 'generate_report' }),
        false
      );
      assert.strictEqual(
        isReportGeneratedEvent({ type: 'finished', request_id: '1', audit_run_id: 'run-1' }),
        false
      );
    });

    test('isDeleteProjectAck identifies delete_project ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-del-1',
        action: 'delete_project',
        status: 'ok',
        data: { deleted: true, project_id: 'proj-1' },
      };
      assert.strictEqual(isDeleteProjectAck(event), true);
      assert.strictEqual(isDeleteProjectAck({ ...event, action: 'delete_audit_run' as unknown as 'delete_project' }), false);
      assert.strictEqual(isDeleteProjectAck({ ...event, status: 'error' as unknown as 'ok' }), false);
    });

    test('isDeleteAuditRunAck identifies delete_audit_run ack correctly', () => {
      const event: EngineEvent = {
        type: 'ack',
        request_id: 'req-del-2',
        action: 'delete_audit_run',
        status: 'ok',
        data: { deleted: true, audit_run_id: 'run-1' },
      };
      assert.strictEqual(isDeleteAuditRunAck(event), true);
      assert.strictEqual(isDeleteAuditRunAck({ ...event, action: 'delete_project' as unknown as 'delete_audit_run' }), false);
      assert.strictEqual(isDeleteAuditRunAck({ ...event, status: 'error' as unknown as 'ok' }), false);
    });
  });
});
