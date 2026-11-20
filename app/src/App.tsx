import { useState } from 'react'
import './App.css'

function App() {
  const [activePage, setActivePage] = useState('Overview')
  const [website, setWebsite] = useState('')
  const [notice, setNotice] = useState('')

  const navigation = [
    { name: 'Overview', icon: '◫' },
    { name: 'Site Audit', icon: '⌕' },
    { name: 'Projects', icon: '▤' },
    { name: 'Reports', icon: '▧' },
  ]

  function startAudit() {
    if (!website.trim()) {
      setNotice('Please enter a website URL first.')
      return
    }

    let url = website.trim()

    if (!/^https?:\/\//i.test(url)) {
      url = `https://${url}`
    }

    try {
      new URL(url)
      setWebsite(url)
      setNotice('Your website is ready. The crawling engine will be connected in the next development stage.')
    } catch {
      setNotice('Please enter a valid website URL.')
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">S</div>
          <div>
            <h2>SEO Audit</h2>
            <span>DESKTOP PLATFORM</span>
          </div>
        </div>

        <div className="workspace-label">WORKSPACE</div>

        <nav className="navigation">
          {navigation.map((item) => (
            <button
              key={item.name}
              className={`nav-item ${activePage === item.name ? 'active' : ''}`}
              onClick={() => {
                setActivePage(item.name)
                setNotice('')
              }}
            >
              <span className="nav-icon">{item.icon}</span>
              {item.name}
              {item.name === 'Site Audit' && (
                <span className="nav-arrow">›</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="system-status">
            <span className="status-dot"></span>
            Local engine
            <span className="status-online">Ready</span>
          </div>
          <div className="user-profile">
            <div className="avatar">A</div>
            <div>
              <strong>Administrator</strong>
              <span>Local workspace</span>
            </div>
            <span className="profile-menu">•••</span>
          </div>
          <div className="version">SEO Audit v0.1.0</div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{activePage}</strong>
          </div>
          <div className="topbar-right">
            <span className="local-badge">
              <span className="status-dot"></span>
              LOCAL MODE
            </span>
            <button className="settings-button" title="Settings">⚙</button>
          </div>
        </header>

        <div className="page-content">
          <section className="welcome-section">
            <div>
              <div className="eyebrow">SEO PERFORMANCE WORKSPACE</div>
              <h1>{activePage === 'Overview' ? 'Website Overview' : activePage}</h1>
              <p>
                Analyze, monitor and improve your website's SEO performance.
              </p>
            </div>
            <div className="date-label">YOUR SEO CONTROL CENTER</div>
          </section>

          {activePage === 'Overview' && (
            <>
              <section className="audit-banner">
                <div className="banner-content">
                  <div className="banner-tag">NEW SITE AUDIT</div>
                  <h2>Discover what's holding<br />your website back.</h2>
                  <p>
                    Start a comprehensive technical SEO audit
                    and uncover issues affecting your website.
                  </p>

                  <div className="url-form">
                    <span className="url-icon">↗</span>
                    <input
                      type="text"
                      placeholder="Enter website URL (e.g. example.com)"
                      value={website}
                      onChange={(e) => setWebsite(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') startAudit()
                      }}
                    />
                    <button onClick={startAudit}>
                      Start Audit <span>→</span>
                    </button>
                  </div>

                  {notice && <div className="notice">{notice}</div>}

                  <div className="banner-footnote">
                    <span>✓</span> Runs locally on your computer
                    <span>✓</span> No subscription required
                  </div>
                </div>

                <div className="banner-visual">
                  <div className="visual-circle circle-one"></div>
                  <div className="visual-circle circle-two"></div>
                  <div className="visual-center">
                    <div className="visual-search">⌕</div>
                    <div className="visual-lines">
                      <span></span><span></span><span></span>
                    </div>
                    <div className="visual-caption">SEO ANALYSIS</div>
                  </div>
                  <div className="floating-card floating-top">
                    <span className="mini-check">✓</span>
                    Technical SEO
                  </div>
                  <div className="floating-card floating-bottom">
                    <span className="mini-chart">↗</span>
                    Website insights
                  </div>
                </div>
              </section>

              <section className="section-heading">
                <div>
                  <h2>Audit Overview</h2>
                  <p>Your workspace activity at a glance</p>
                </div>
                <span className="period-label">ALL TIME</span>
              </section>

              <section className="stats-grid">
                <div className="stat-card">
                  <div className="stat-top">
                    <span>Total Projects</span>
                    <span className="stat-icon purple">▤</span>
                  </div>
                  <div className="stat-value">0</div>
                  <div className="stat-description">Websites in your workspace</div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Completed Audits</span>
                    <span className="stat-icon blue">⌕</span>
                  </div>
                  <div className="stat-value">0</div>
                  <div className="stat-description">Total audits performed</div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Pages Crawled</span>
                    <span className="stat-icon green">▦</span>
                  </div>
                  <div className="stat-value">0</div>
                  <div className="stat-description">Pages analyzed across audits</div>
                </div>

                <div className="stat-card">
                  <div className="stat-top">
                    <span>Issues Detected</span>
                    <span className="stat-icon orange">⚑</span>
                  </div>
                  <div className="stat-value">0</div>
                  <div className="stat-description">SEO issues identified</div>
                </div>
              </section>

              <section className="bottom-grid">
                <div className="panel recent-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>Recent Audits</h2>
                      <p>Your latest website analysis</p>
                    </div>
                    <button
                      className="text-button"
                      onClick={() => setActivePage('Site Audit')}
                    >
                      View all →
                    </button>
                  </div>

                  <div className="empty-state">
                    <div className="empty-icon">⌕</div>
                    <strong>No audits yet</strong>
                    <p>Your website audits will appear here.</p>
                    <button onClick={() => {
                      document.querySelector<HTMLInputElement>('.url-form input')?.focus()
                    }}>
                      Start your first audit
                    </button>
                  </div>
                </div>

                <div className="panel activity-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>System Status</h2>
                      <p>Application environment</p>
                    </div>
                    <span className="status-dot"></span>
                  </div>

                  <div className="system-row">
                    <span>Application</span>
                    <strong><i className="status-dot"></i> Running</strong>
                  </div>
                  <div className="system-row">
                    <span>Operating mode</span>
                    <strong>Local desktop</strong>
                  </div>
                  <div className="system-row">
                    <span>Database</span>
                    <strong className="pending">Not connected</strong>
                  </div>
                  <div className="system-row">
                    <span>Crawler engine</span>
                    <strong className="pending">In development</strong>
                  </div>
                  <div className="system-row">
                    <span>Report generator</span>
                    <strong className="pending">In development</strong>
                  </div>
                </div>
              </section>
            </>
          )}

          {activePage !== 'Overview' && (
            <section className="panel placeholder-panel">
              <div className="empty-icon">▤</div>
              <h2>{activePage}</h2>
              <p>This section will be developed and connected to the SEO engine.</p>
              <button onClick={() => setActivePage('Overview')}>
                Back to Overview
              </button>
            </section>
          )}

          <footer className="page-footer">
            <span>SEO Audit Desktop</span>
            <span>Built for professional SEO analysis</span>
          </footer>
        </div>
      </main>
    </div>
  )
}

export default App
