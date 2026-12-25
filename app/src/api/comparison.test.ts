import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { compareAuditRuns, exportComparison, unwrapAckData } from './engine.ts';

describe('Crawl Comparison API validation', () => {
  test('compareAuditRuns rejects empty run IDs', async () => {
    await assert.rejects(() => compareAuditRuns('', 'run-2'), /MISSING_FIELD/);
    await assert.rejects(() => compareAuditRuns('run-1', '   '), /MISSING_FIELD/);
  });

  test('compareAuditRuns rejects comparing a run with itself', async () => {
    await assert.rejects(() => compareAuditRuns('run-1', 'run-1'), /SAME_AUDIT_RUN/);
  });

  test('exportComparison rejects invalid format and identical runs', async () => {
    await assert.rejects(
      () => exportComparison('run-1', 'run-1', 'json'),
      /SAME_AUDIT_RUN/
    );
    await assert.rejects(
      () => exportComparison('run-1', 'run-2', 'xml' as 'json'),
      /INVALID_PARAMETER/
    );
    await assert.rejects(
      () => exportComparison('', 'run-2', 'pdf'),
      /MISSING_FIELD/
    );
  });

  test('unwrapAckData unwraps NDJSON ack envelopes and passes raw payloads through', () => {
    const wrapped = {
      type: 'ack',
      request_id: 'r1',
      action: 'discover_keywords',
      status: 'ok',
      data: { total_keywords: 40, items: [{ term: 'seo' }] },
    };
    const unwrapped = unwrapAckData<{ total_keywords: number; items: Array<{ term: string }> }>(wrapped);
    assert.equal(unwrapped.total_keywords, 40);
    assert.equal(unwrapped.items[0].term, 'seo');

    const raw = { total_keywords: 2, items: [] };
    assert.deepEqual(unwrapAckData(raw), raw);
  });
});
