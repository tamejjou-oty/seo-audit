import { useEffect, useState } from 'react';
import {
  addScheduleV2,
  analyzeSemanticClustersV2,
  auditSpellingV2,
  computeSegmentationV2,
  detectNearDuplicatesV2,
  disconnectGoogleV2,
  exportLookerDatasetV2,
  generateXmlSitemapV2,
  getAiProviderStatusV2,
  getGoogleStatusV2,
  getIntegrationsSettingsV2,
  getSitebulbParityV2,
  listPages,
  listSchedulesV2,
  removeScheduleV2,
  runAiGenerateV2,
  runCustomExtractionV2,
  runPageSpeedV2,
  saveIntegrationsSettingsV2,
  sendNotificationTestV2,
} from '../../api/engine.ts';
import type { AuditRunSummary } from '../../api/engine.ts';
import './ProSuiteWorkspace.css';

type ProTab = 'tools' | 'visuals' | 'extraction' | 'automation' | 'integrations';

interface Props {
  auditRuns: AuditRunSummary[];
}

export function ProSuiteWorkspace({ auditRuns }: Props) {
  const [tab, setTab] = useState<ProTab>('tools');
  const [selectedRunId, setSelectedRunId] = useState<string>('');
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Analysis results
  const [sitemapRes, setSitemapRes] = useState<Record<string, unknown> | null>(null);
  const [lookerRes, setLookerRes] = useState<Record<string, unknown> | null>(null);
  const [nearDups, setNearDups] = useState<Awaited<ReturnType<typeof detectNearDuplicatesV2>> | null>(null);
  const [segments, setSegments] = useState<Awaited<ReturnType<typeof computeSegmentationV2>> | null>(null);
  const [clusters, setClusters] = useState<Awaited<ReturnType<typeof analyzeSemanticClustersV2>> | null>(null);
  const [spelling, setSpelling] = useState<Awaited<ReturnType<typeof auditSpellingV2>> | null>(null);
  const [parityDiag, setParityDiag] = useState<Record<string, unknown> | null>(null);
  const [graphNodes, setGraphNodes] = useState<Array<{ url: string; depth: number; status: number }>>([]);

  // Custom extraction tester
  const [extRuleName, setExtRuleName] = useState('Price / Contact');
  const [extType, setExtType] = useState('regex');
  const [extExpr, setExtExpr] = useState('<title>(.*?)</title>');
  const [extSampleHtml, setExtSampleHtml] = useState('<html><head><title>Example SEO Page</title></head><body><h1>Hello</h1></body></html>');
  const [extResult, setExtResult] = useState<Record<string, unknown> | null>(null);

  // Schedules
  const [schedules, setSchedules] = useState<Array<{
    id: string;
    name: string;
    url: string;
    frequency: string;
    enabled: boolean;
    next_run_at: string;
    last_status: string;
  }>>([]);
  const [schedUrl, setSchedUrl] = useState('https://example.com');
  const [schedFreq, setSchedFreq] = useState('weekly');
  const [schedEmail, setSchedEmail] = useState('');

  // Integrations (Google & AI & Notifications)
  const [googleStatus, setGoogleStatus] = useState<Awaited<ReturnType<typeof getGoogleStatusV2>> | null>(null);
  const [aiStatus, setAiStatus] = useState<Awaited<ReturnType<typeof getAiProviderStatusV2>> | null>(null);
  const [gEmail, setGEmail] = useState('');
  const [gToken, setGToken] = useState('');
  const [gGa4, setGGa4] = useState('');
  const [gGsc, setGGsc] = useState('');
  const [gPsiKey, setGPsiKey] = useState('');
  const [psiUrl, setPsiUrl] = useState('https://example.com');
  const [psiResult, setPsiResult] = useState<Record<string, unknown> | null>(null);

  const [aiProvider, setAiProvider] = useState('ollama');
  const [openaiKey, setOpenaiKey] = useState('');
  const [geminiKey, setGeminiKey] = useState('');
  const [anthropicKey, setAnthropicKey] = useState('');
  const [aiPrompt, setAiPrompt] = useState('Give 3 technical SEO quick wins for an e-commerce homepage.');
  const [aiOutput, setAiOutput] = useState<string | null>(null);

  const [smtpHost, setSmtpHost] = useState('');
  const [smtpFrom, setSmtpFrom] = useState('');
  const [smtpTo, setSmtpTo] = useState('');
  const [webhookUrl, setWebhookUrl] = useState('');

  useEffect(() => {
    if (!selectedRunId && auditRuns.length > 0) {
      const firstId = auditRuns[0].id;
      const timer = window.setTimeout(() => {
        setSelectedRunId(firstId);
      }, 0);
      return () => window.clearTimeout(timer);
    }
  }, [auditRuns, selectedRunId]);

  async function refreshAutomationAndIntegrations() {
    try {
      const [sc, gs, ai, cfg] = await Promise.all([
        listSchedulesV2().catch(() => ({ schedules: [] })),
        getGoogleStatusV2().catch(() => null),
        getAiProviderStatusV2().catch(() => null),
        getIntegrationsSettingsV2().catch(() => null),
      ]);
      setSchedules(sc.schedules ?? []);
      if (gs) setGoogleStatus(gs);
      if (ai) setAiStatus(ai);
      if (cfg) {
        const g = (cfg.google ?? {}) as Record<string, string>;
        setGEmail(g.connected_email ?? '');
        setGGa4(g.ga4_property_id ?? '');
        setGGsc(g.gsc_site_url ?? '');
        const a = (cfg.ai ?? {}) as Record<string, string>;
        if (a.provider) setAiProvider(a.provider);
        const n = (cfg.notifications ?? {}) as Record<string, string>;
        setSmtpHost(n.smtp_host ?? '');
        setSmtpFrom(n.from_email ?? '');
        setSmtpTo(n.to_email ?? '');
        setWebhookUrl(n.webhook_url ?? '');
      }
    } catch {
      // ignore initial offline load errors
    }
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshAutomationAndIntegrations();
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  async function runAction(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function loadGraph() {
    if (!selectedRunId) return;
    await runAction('graph', async () => {
      const res = await listPages(selectedRunId, { limit: 40, offset: 0 });
      const items = (res.data?.pages ?? []).map((p) => ({
        url: p.final_url || p.url,
        depth: p.depth ?? 0,
        status: p.status_code ?? 0,
      }));
      setGraphNodes(items);
      setNotice(`Loaded ${items.length} URL node(s) into the Crawl Hierarchy Graph.`);
    });
  }

  const byDepth = new Map<number, Array<{ url: string; depth: number; status: number }>>();
  graphNodes.forEach((n) => {
    const arr = byDepth.get(n.depth) ?? [];
    arr.push(n);
    byDepth.set(n.depth, arr);
  });
  const depthLevels = Array.from(byDepth.keys()).sort((a, b) => a - b);

  return (
    <div className="pro-suite-wrap">
      <div className="pro-suite-header">
        <div>
          <h2 style={{ margin: 0 }}>Pro Suite v2</h2>
          <div style={{ opacity: 0.78, fontSize: '0.86rem' }}>
            XML Sitemaps · SimHash · Clustering · Segmentation · Spelling · Extraction · CLI/MCP · Optional Google &amp; AI Connections
          </div>
        </div>
        <div className="pro-field" style={{ minWidth: 260 }}>
          <label htmlFor="pro-run-select">Active Audit Run</label>
          <select
            id="pro-run-select"
            value={selectedRunId}
            onChange={(e) => setSelectedRunId(e.target.value)}
          >
            {auditRuns.length === 0 && <option value="">No completed audits yet</option>}
            {auditRuns.map((r) => (
              <option key={r.id} value={r.id}>
                {r.seed_url} ({r.status})
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="pro-suite-tabs">
        {([
          ['tools', 'SEO Tools & Exports'],
          ['visuals', 'Site Visualisations'],
          ['extraction', 'Custom Extraction'],
          ['automation', 'Scheduling, CLI & MCP'],
          ['integrations', 'Google & AI Connections'],
        ] as Array<[ProTab, string]>).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`pro-tab-btn ${tab === id ? 'active' : ''}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {notice && <div className="pro-notice">{notice}</div>}
      {error && <div className="pro-error">{error}</div>}

      {tab === 'tools' && (
        <div className="pro-grid-2">
          <div className="pro-card">
            <h3 style={{ margin: 0 }}>XML Sitemap Generator</h3>
            <p style={{ margin: 0, opacity: 0.8, fontSize: '0.86rem' }}>
              Generates valid sitemaps.org 0.9 XML (canonical, 200 OK, indexable URLs only, auto-split at 50k URLs).
            </p>
            <button
              type="button"
              className="btn-primary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('sitemap', async () => {
                  const res = await generateXmlSitemapV2(selectedRunId, true);
                  setSitemapRes(res);
                  setNotice(`Generated sitemap with ${res.url_count} URL(s): ${res.primary_file}`);
                })
              }
            >
              {busy === 'sitemap' ? 'Generating...' : 'Generate sitemap.xml'}
            </button>
            {sitemapRes && <div className="pro-code-box">{JSON.stringify(sitemapRes, null, 2)}</div>}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Looker Studio / Data Studio Export</h3>
            <p style={{ margin: 0, opacity: 0.8, fontSize: '0.86rem' }}>
              Flattened crawl report ready to upload directly into Google Looker Studio or Power BI.
            </p>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn-primary"
                disabled={!selectedRunId || busy !== null}
                onClick={() =>
                  void runAction('looker_csv', async () => {
                    const res = await exportLookerDatasetV2(selectedRunId, 'csv');
                    setLookerRes(res);
                    setNotice(`Exported Looker CSV (${res.row_count} rows): ${res.file_path}`);
                  })
                }
              >
                Export CSV
              </button>
              <button
                type="button"
                className="btn-secondary"
                disabled={!selectedRunId || busy !== null}
                onClick={() =>
                  void runAction('looker_json', async () => {
                    const res = await exportLookerDatasetV2(selectedRunId, 'json');
                    setLookerRes(res);
                    setNotice(`Exported Looker JSON (${res.row_count} rows): ${res.file_path}`);
                  })
                }
              >
                Export JSON
              </button>
            </div>
            {lookerRes && <div className="pro-code-box">{JSON.stringify(lookerRes, null, 2)}</div>}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Near Duplicate Content (SimHash)</h3>
            <button
              type="button"
              className="btn-secondary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('dups', async () => {
                  const res = await detectNearDuplicatesV2(selectedRunId, 85);
                  setNearDups(res);
                  setNotice(`Analyzed ${res.pages_analyzed} pages — ${res.pair_count} near-duplicate pair(s).`);
                })
              }
            >
              {busy === 'dups' ? 'Scanning...' : 'Scan Near Duplicates'}
            </button>
            {nearDups && (
              <div className="pro-table-wrap">
                <table className="pro-table">
                  <thead><tr><th>URL A</th><th>URL B</th><th>Similarity</th></tr></thead>
                  <tbody>
                    {nearDups.pairs.length === 0 && (
                      <tr><td colSpan={3}>No near-duplicate pairs found above 85%.</td></tr>
                    )}
                    {nearDups.pairs.slice(0, 15).map((p, i) => (
                      <tr key={i}>
                        <td>{p.url_a}</td>
                        <td>{p.url_b}</td>
                        <td>{p.similarity_percent}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>URL Segmentation</h3>
            <button
              type="button"
              className="btn-secondary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('segments', async () => {
                  const res = await computeSegmentationV2(selectedRunId);
                  setSegments(res);
                  setNotice(`Computed ${res.segment_count} segment(s) across ${res.total_pages} pages.`);
                })
              }
            >
              {busy === 'segments' ? 'Computing...' : 'Compute Auto-Segments'}
            </button>
            {segments && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {segments.segments.map((s) => (
                  <div key={s.name}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.84rem' }}>
                      <strong>{s.name} ({s.page_count} pages)</strong>
                      <span>Health {s.health_score}% · {s.critical_issues} critical</span>
                    </div>
                    <div className="pro-seg-bar">
                      <div
                        className="pro-seg-bar-fill"
                        style={{ width: `${s.share_percent}%`, background: s.color }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Semantic Similarity &amp; Clustering</h3>
            <button
              type="button"
              className="btn-secondary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('clusters', async () => {
                  const res = await analyzeSemanticClustersV2(selectedRunId, 0.35);
                  setClusters(res);
                  setNotice(`Built ${res.cluster_count} topic cluster(s) from ${res.pages_analyzed} pages.`);
                })
              }
            >
              {busy === 'clusters' ? 'Clustering...' : 'Run Content Clustering'}
            </button>
            {clusters && (
              <div className="pro-table-wrap">
                <table className="pro-table">
                  <thead><tr><th>Topic Cluster</th><th>Pages</th><th>Key Terms</th></tr></thead>
                  <tbody>
                    {clusters.clusters.slice(0, 12).map((c) => (
                      <tr key={c.cluster_id}>
                        <td>{c.topic_label}</td>
                        <td>{c.size}</td>
                        <td>{c.top_terms.join(', ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Spelling &amp; Grammar Checks</h3>
            <button
              type="button"
              className="btn-secondary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('spelling', async () => {
                  const res = await auditSpellingV2(selectedRunId);
                  setSpelling(res);
                  setNotice(`Checked ${res.pages_checked} pages — ${res.total_issues} issue(s) found (${res.engine}).`);
                })
              }
            >
              {busy === 'spelling' ? 'Checking...' : 'Run Spelling & Grammar Audit'}
            </button>
            {spelling && (
              <div className="pro-table-wrap">
                <table className="pro-table">
                  <thead><tr><th>Page</th><th>Issues</th><th>Sample</th></tr></thead>
                  <tbody>
                    {spelling.findings.length === 0 && (
                      <tr><td colSpan={3}>No spelling/grammar issues detected.</td></tr>
                    )}
                    {spelling.findings.slice(0, 12).map((f, i) => (
                      <tr key={i}>
                        <td>{f.url}</td>
                        <td>{f.issue_count}</td>
                        <td>{f.issues[0]?.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Link Locations, Tech Stack, Security, Cookies &amp; Performance</h3>
            <button
              type="button"
              className="btn-secondary"
              disabled={!selectedRunId || busy !== null}
              onClick={() =>
                void runAction('parity', async () => {
                  const res = await getSitebulbParityV2(selectedRunId);
                  setParityDiag(res.parity);
                  setNotice(res.available ? 'Loaded persisted Sitebulb-parity diagnostics.' : 'No parity artifact recorded for this older run — run a new crawl to populate.');
                })
              }
            >
              {busy === 'parity' ? 'Loading...' : 'Load Parity Diagnostics'}
            </button>
            {parityDiag && <div className="pro-code-box">{JSON.stringify(parityDiag, null, 2)}</div>}
          </div>
        </div>
      )}

      {tab === 'visuals' && (
        <div className="pro-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ margin: 0 }}>Crawl Hierarchy Visualisation</h3>
            <button
              type="button"
              className="btn-primary"
              disabled={!selectedRunId || busy !== null}
              onClick={() => void loadGraph()}
            >
              {busy === 'graph' ? 'Loading...' : 'Load Crawl Graph'}
            </button>
          </div>
          <svg className="pro-tree-svg" viewBox="0 0 900 360">
            {depthLevels.length === 0 && (
              <text x="450" y="180" textAnchor="middle" fill="#94a3b8" fontSize="14">
                Click "Load Crawl Graph" to visualise crawled URLs by click depth.
              </text>
            )}
            {depthLevels.map((depth, colIdx) => {
              const items = (byDepth.get(depth) ?? []).slice(0, 10);
              const x = 100 + colIdx * (700 / Math.max(1, depthLevels.length - 1));
              return (
                <g key={depth}>
                  <text x={x} y={28} textAnchor="middle" fill="#94a3b8" fontSize="12">
                    Depth {depth}
                  </text>
                  {items.map((node, rowIdx) => {
                    const y = 60 + rowIdx * 28;
                    const color =
                      node.status >= 400 ? '#f87171' : node.status >= 300 ? '#fbbf24' : '#34d399';
                    let shortPath = node.url;
                    try {
                      shortPath = new URL(node.url).pathname || '/';
                    } catch {
                      // keep full url
                    }
                    return (
                      <g key={node.url}>
                        <circle cx={x} cy={y} r={6} fill={color} />
                        <text x={x + 12} y={y + 4} fill="#e2e8f0" fontSize="10">
                          {shortPath.slice(0, 26)}
                        </text>
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
        </div>
      )}

      {tab === 'extraction' && (
        <div className="pro-card">
          <h3 style={{ margin: 0 }}>Custom Search &amp; Extraction Tester (Regex / CSS / XPath)</h3>
          <div className="pro-grid-2">
            <div className="pro-field">
              <label>Rule Name</label>
              <input value={extRuleName} onChange={(e) => setExtRuleName(e.target.value)} />
            </div>
            <div className="pro-field">
              <label>Type</label>
              <select value={extType} onChange={(e) => setExtType(e.target.value)}>
                <option value="regex">Regex</option>
                <option value="css">CSS Selector</option>
                <option value="xpath">XPath</option>
                <option value="contains">Contains Text</option>
                <option value="not_contains">Does Not Contain</option>
              </select>
            </div>
          </div>
          <div className="pro-field">
            <label>Expression</label>
            <input value={extExpr} onChange={(e) => setExtExpr(e.target.value)} />
          </div>
          <div className="pro-field">
            <label>Sample HTML</label>
            <textarea rows={4} value={extSampleHtml} onChange={(e) => setExtSampleHtml(e.target.value)} />
          </div>
          <button
            type="button"
            className="btn-primary"
            onClick={() =>
              void runAction('extract', async () => {
                const res = await runCustomExtractionV2(
                  [{ url: 'https://sample.local', html: extSampleHtml }],
                  [{ name: extRuleName, extractor_type: extType, expression: extExpr }]
                );
                setExtResult(res);
                setNotice('Extraction rule executed successfully.');
              })
            }
          >
            Test Extraction Rule
          </button>
          {extResult && <div className="pro-code-box">{JSON.stringify(extResult, null, 2)}</div>}
        </div>
      )}

      {tab === 'automation' && (
        <div className="pro-grid-2">
          <div className="pro-card">
            <h3 style={{ margin: 0 }}>Scheduled Crawls</h3>
            <div className="pro-field">
              <label>Website URL</label>
              <input value={schedUrl} onChange={(e) => setSchedUrl(e.target.value)} />
            </div>
            <div className="pro-grid-2">
              <div className="pro-field">
                <label>Frequency</label>
                <select value={schedFreq} onChange={(e) => setSchedFreq(e.target.value)}>
                  <option value="hourly">Hourly</option>
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                  <option value="monthly">Monthly</option>
                </select>
              </div>
              <div className="pro-field">
                <label>Notify Email (optional)</label>
                <input value={schedEmail} onChange={(e) => setSchedEmail(e.target.value)} />
              </div>
            </div>
            <button
              type="button"
              className="btn-primary"
              onClick={() =>
                void runAction('add_sched', async () => {
                  await addScheduleV2({
                    url: schedUrl,
                    frequency: schedFreq,
                    notify_email: schedEmail || undefined,
                  });
                  const sc = await listSchedulesV2();
                  setSchedules(sc.schedules ?? []);
                  setNotice('Scheduled crawl saved.');
                })
              }
            >
              Add Schedule
            </button>
            <div className="pro-table-wrap">
              <table className="pro-table">
                <thead><tr><th>URL</th><th>Freq</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {schedules.length === 0 && (
                    <tr><td colSpan={4}>No schedules created yet.</td></tr>
                  )}
                  {schedules.map((s) => (
                    <tr key={s.id}>
                      <td>{s.url}</td>
                      <td>{s.frequency}</td>
                      <td>{s.last_status}</td>
                      <td>
                        <button
                          type="button"
                          className="btn-secondary"
                          onClick={() =>
                            void runAction('rm_sched', async () => {
                              await removeScheduleV2(s.id);
                              const sc = await listSchedulesV2();
                              setSchedules(sc.schedules ?? []);
                            })
                          }
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>CLI Automation &amp; MCP Server</h3>
            <p style={{ margin: 0, opacity: 0.8, fontSize: '0.86rem' }}>
              Run headless audits from scripts or connect AI agents (Claude, Cursor, Antigravity) over stdio MCP:
            </p>
            <div className="pro-code-box">
{`# Crawl + XML sitemap + Excel export
python -m engine.cli crawl https://example.com --max-pages 500 --sitemap --export xlsx

# Export Looker Studio CSV
python -m engine.cli looker <audit_run_id> --format csv

# Start MCP Server (JSON-RPC 2.0 over stdio)
python -m engine.cli mcp`}
            </div>
            <h4 style={{ margin: '8px 0 0' }}>Notifications (SMTP / Webhook)</h4>
            <div className="pro-grid-2">
              <div className="pro-field">
                <label>SMTP Host</label>
                <input value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} placeholder="smtp.gmail.com" />
              </div>
              <div className="pro-field">
                <label>Webhook URL</label>
                <input value={webhookUrl} onChange={(e) => setWebhookUrl(e.target.value)} placeholder="https://hooks.slack.com/..." />
              </div>
              <div className="pro-field">
                <label>From Email</label>
                <input value={smtpFrom} onChange={(e) => setSmtpFrom(e.target.value)} />
              </div>
              <div className="pro-field">
                <label>To Email</label>
                <input value={smtpTo} onChange={(e) => setSmtpTo(e.target.value)} />
              </div>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn-primary"
                onClick={() =>
                  void runAction('save_notif', async () => {
                    await saveIntegrationsSettingsV2({
                      notifications: {
                        smtp_host: smtpHost,
                        from_email: smtpFrom,
                        to_email: smtpTo,
                        webhook_url: webhookUrl,
                      },
                    });
                    setNotice('Notification settings saved locally.');
                  })
                }
              >
                Save Notifications
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() =>
                  void runAction('test_wh', async () => {
                    const res = await sendNotificationTestV2('webhook');
                    setNotice(res.ok ? 'Webhook test succeeded!' : `Webhook test failed: ${res.error}`);
                  })
                }
              >
                Test Webhook
              </button>
            </div>
          </div>
        </div>
      )}

      {tab === 'integrations' && (
        <div className="pro-grid-2">
          <div className="pro-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0 }}>Google Account (GA4 / GSC / PageSpeed)</h3>
              <span className={googleStatus?.connected ? 'pro-badge-ok' : 'pro-badge-off'}>
                {googleStatus?.connected ? `Connected: ${googleStatus.connected_email || 'Google'}` : 'Offline Mode (Optional)'}
              </span>
            </div>
            <p style={{ margin: 0, opacity: 0.8, fontSize: '0.84rem' }}>
              Optional: connect your Google account to pull live GA4, Search Console &amp; PageSpeed metrics — or keep using the app 100% locally without connecting.
            </p>
            <div className="pro-field">
              <label>Google / Gmail Address</label>
              <input value={gEmail} onChange={(e) => setGEmail(e.target.value)} placeholder="you@gmail.com" />
            </div>
            <div className="pro-field">
              <label>OAuth Access Token (stored locally only)</label>
              <input type="password" value={gToken} onChange={(e) => setGToken(e.target.value)} placeholder="ya29...." />
            </div>
            <div className="pro-grid-2">
              <div className="pro-field">
                <label>GA4 Property ID</label>
                <input value={gGa4} onChange={(e) => setGGa4(e.target.value)} placeholder="123456789" />
              </div>
              <div className="pro-field">
                <label>GSC Site URL</label>
                <input value={gGsc} onChange={(e) => setGGsc(e.target.value)} placeholder="https://example.com/" />
              </div>
            </div>
            <div className="pro-field">
              <label>PageSpeed Insights API Key (optional)</label>
              <input type="password" value={gPsiKey} onChange={(e) => setGPsiKey(e.target.value)} placeholder="AIza..." />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn-primary"
                onClick={() =>
                  void runAction('save_google', async () => {
                    await saveIntegrationsSettingsV2({
                      google: {
                        connected_email: gEmail,
                        oauth_access_token: gToken || undefined,
                        ga4_property_id: gGa4,
                        gsc_site_url: gGsc,
                        pagespeed_api_key: gPsiKey || undefined,
                      },
                    });
                    setGToken('');
                    setGPsiKey('');
                    setGoogleStatus(await getGoogleStatusV2());
                    setNotice('Google connection settings saved locally.');
                  })
                }
              >
                Save &amp; Connect Google
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() =>
                  void runAction('disc_google', async () => {
                    await disconnectGoogleV2();
                    setGEmail('');
                    setGGa4('');
                    setGGsc('');
                    setGoogleStatus(await getGoogleStatusV2());
                    setNotice('Google account disconnected. App remains fully usable offline.');
                  })
                }
              >
                Disconnect
              </button>
            </div>
            <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
              <input
                style={{ flex: 1, padding: '8px 10px', borderRadius: 8 }}
                value={psiUrl}
                onChange={(e) => setPsiUrl(e.target.value)}
                placeholder="https://example.com"
              />
              <button
                type="button"
                className="btn-secondary"
                onClick={() =>
                  void runAction('psi', async () => {
                    const res = await runPageSpeedV2(psiUrl, 'mobile');
                    setPsiResult(res);
                    setNotice(res.ok ? 'Fetched live PageSpeed Insights data.' : `PSI Error: ${String(res.error)}`);
                  })
                }
              >
                Run PageSpeed
              </button>
            </div>
            {psiResult && <div className="pro-code-box">{JSON.stringify(psiResult, null, 2)}</div>}
          </div>

          <div className="pro-card">
            <h3 style={{ margin: 0 }}>AI Providers (Ollama, OpenAI, Gemini, Anthropic)</h3>
            <div className="pro-field">
              <label>Active Provider</label>
              <select value={aiProvider} onChange={(e) => setAiProvider(e.target.value)}>
                <option value="ollama">Ollama (Local Free)</option>
                <option value="openai">OpenAI</option>
                <option value="gemini">Google Gemini</option>
                <option value="anthropic">Anthropic Claude</option>
              </select>
            </div>
            {aiStatus && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {Object.entries(aiStatus.providers).map(([k, p]) => (
                  <span key={k} className={p.available ? 'pro-badge-ok' : 'pro-badge-off'}>
                    {p.name}: {p.available ? 'Ready' : 'Not set'}
                  </span>
                ))}
              </div>
            )}
            <div className="pro-field">
              <label>OpenAI API Key (optional)</label>
              <input type="password" value={openaiKey} onChange={(e) => setOpenaiKey(e.target.value)} placeholder="sk-..." />
            </div>
            <div className="pro-field">
              <label>Gemini API Key (optional)</label>
              <input type="password" value={geminiKey} onChange={(e) => setGeminiKey(e.target.value)} placeholder="AIza..." />
            </div>
            <div className="pro-field">
              <label>Anthropic API Key (optional)</label>
              <input type="password" value={anthropicKey} onChange={(e) => setAnthropicKey(e.target.value)} placeholder="sk-ant-..." />
            </div>
            <button
              type="button"
              className="btn-primary"
              onClick={() =>
                void runAction('save_ai', async () => {
                  const patch: Record<string, string> = { provider: aiProvider };
                  if (openaiKey) patch.openai_api_key = openaiKey;
                  if (geminiKey) patch.gemini_api_key = geminiKey;
                  if (anthropicKey) patch.anthropic_api_key = anthropicKey;
                  await saveIntegrationsSettingsV2({ ai: patch });
                  setOpenaiKey('');
                  setGeminiKey('');
                  setAnthropicKey('');
                  setAiStatus(await getAiProviderStatusV2());
                  setNotice('AI provider settings saved locally.');
                })
              }
            >
              Save AI Settings
            </button>
            <div className="pro-field">
              <label>Test AI Prompt</label>
              <textarea rows={2} value={aiPrompt} onChange={(e) => setAiPrompt(e.target.value)} />
            </div>
            <button
              type="button"
              className="btn-secondary"
              onClick={() =>
                void runAction('ai_test', async () => {
                  const res = await runAiGenerateV2(aiPrompt, aiProvider);
                  setAiOutput(res.ok ? (res.text ?? '') : `Error: ${res.error}`);
                })
              }
            >
              Run AI Prompt
            </button>
            {aiOutput && <div className="pro-code-box">{aiOutput}</div>}
          </div>
        </div>
      )}
    </div>
  );
}
