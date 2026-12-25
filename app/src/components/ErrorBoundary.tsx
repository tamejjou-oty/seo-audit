import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  message: string
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error?.message || String(error) }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('SEO TOP AUDIT UI ErrorBoundary caught:', error, info)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            minHeight: '100vh',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 32,
            background: '#0d1117',
            color: '#e6edf3',
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          <div
            style={{
              maxWidth: 560,
              background: '#161b22',
              border: '1px solid #30363d',
              borderRadius: 12,
              padding: 24,
            }}
          >
            <h2 style={{ margin: '0 0 8px 0' }}>Something went wrong in the interface</h2>
            <p style={{ margin: '0 0 16px 0', color: '#9ba8b8', fontSize: 14 }}>
              Your audit data in SQLite is safe. Reload the interface to continue working.
            </p>
            <pre
              style={{
                background: '#0d1117',
                padding: 12,
                borderRadius: 8,
                fontSize: 12,
                overflowX: 'auto',
                color: '#ff7b72',
              }}
            >
              {this.state.message}
            </pre>
            <button
              onClick={() => this.setState({ hasError: false, message: '' })}
              style={{
                marginTop: 12,
                padding: '8px 16px',
                borderRadius: 6,
                border: 'none',
                background: '#2563eb',
                color: '#fff',
                cursor: 'pointer',
                fontWeight: 600,
              }}
            >
              Recover View
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
