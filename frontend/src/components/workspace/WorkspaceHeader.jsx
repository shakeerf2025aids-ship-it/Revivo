import { useEffect, useState } from 'react'
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CircleHelp,
  FilePlus2,
  FolderOpen,
  Grid2X2,
  LoaderCircle,
  Maximize2,
  Minus,
  Redo2,
  Save,
  Undo2,
  X,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { getBackendHealth } from '../../services/api'
import StatusBadge from '../common/StatusBadge'

const menus = [
  {
    label: 'File',
    items: [
      { label: 'New Project', command: 'new', icon: FilePlus2 },
      { label: 'Open Project…', command: 'open', icon: FolderOpen },
      { label: 'Save Project', command: 'save', icon: Save },
      { label: 'Export STL', command: 'export', icon: Grid2X2 },
    ],
  },
  {
    label: 'Edit',
    items: [
      { label: 'Undo', command: 'undo', icon: Undo2 },
      { label: 'Redo', command: 'redo', icon: Redo2 },
    ],
  },
  {
    label: 'Design',
    items: [
      { label: 'Preview (F5)', command: 'preview' },
      { label: 'Render (F6)', command: 'render' },
      { label: 'Generate Redesign', command: 'redesign' },
    ],
  },
  {
    label: 'View',
    items: [
      { label: 'Toggle Grid', command: 'grid' },
      { label: 'Reset Viewports', command: 'reset-view' },
    ],
  },
  {
    label: 'Window',
    items: [{ label: 'Toggle AI Assistant', command: 'toggle-assistant' }],
  },
  {
    label: 'Help',
    items: [
      { label: 'About RIVIVO Workspace', command: 'about', icon: CircleHelp },
    ],
  },
]

function BrandMark() {
  return (
    <svg aria-hidden="true" className="ws-brand-mark" fill="none" viewBox="0 0 42 42">
      <path
        d="M21 2.5 38 12.3v17.4L21 39.5 4 29.7V12.3L21 2.5Z"
        stroke="currentColor"
        strokeWidth="2"
      />
      <path
        d="m21 8 11 6.3-11 6.4-11-6.4L21 8Z"
        fill="currentColor"
        fillOpacity=".15"
        stroke="currentColor"
        strokeWidth="1.8"
      />
      <path
        d="M10 14.3v12.8L21 33.5V20.7m11-6.4v12.8L21 33.5"
        stroke="currentColor"
        strokeWidth="1.8"
      />
    </svg>
  )
}

export default function WorkspaceHeader({
  isSaved,
  onCommand,
  projectName,
}) {
  const [activeMenu, setActiveMenu] = useState('')
  const [backendStatus, setBackendStatus] = useState('checking')

  useEffect(() => {
    let active = true

    async function checkHealth() {
      try {
        const data = await getBackendHealth()
        if (!active) return
        setBackendStatus(data?.status === 'ok' ? 'connected' : 'disconnected')
      } catch {
        if (!active) return
        setBackendStatus('disconnected')
      }
    }

    void checkHealth()
    const interval = window.setInterval(() => {
      void checkHealth()
    }, 30000)

    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  function runCommand(command) {
    setActiveMenu('')
    onCommand(command)
  }

  return (
    <>
      <header className="ws-titlebar">
        <Link aria-label="Back to RIVIVO home" className="ws-brand" to="/">
          <BrandMark />
          <span className="ws-brand-copy">
            <strong>
              RIV<span>IVO</span>
            </strong>
            <span>OpenSCAD Design Workspace</span>
          </span>
        </Link>

        <div className="ws-project-title" title={projectName}>
          <span className="ws-project-indicator" />
          {projectName}
        </div>

        <div className="ws-titlebar-actions">
          <StatusBadge tone={isSaved ? 'saved' : 'unsaved'}>
            {isSaved ? 'Project Saved' : 'Unsaved Changes'}
          </StatusBadge>
          <button
            aria-label="Minimize workspace"
            className="ws-window-control"
            onClick={() => onCommand('minimize')}
            title="Minimize"
            type="button"
          >
            <Minus size={15} />
          </button>
          <button
            aria-label="Toggle fullscreen"
            className="ws-window-control"
            onClick={() => onCommand('fullscreen')}
            title="Toggle fullscreen"
            type="button"
          >
            <Maximize2 size={14} />
          </button>
          <Link
            aria-label="Close workspace and return home"
            className="ws-window-control"
            title="Return to RIVIVO home"
            to="/"
          >
            <X size={16} />
          </Link>
        </div>
      </header>

      <nav aria-label="Workspace menu" className="ws-menubar">
        {menus.map((menu) => (
          <div className="ws-menu" key={menu.label}>
            <button
              aria-expanded={activeMenu === menu.label}
              aria-haspopup="menu"
              className={`ws-menu-trigger${activeMenu === menu.label ? ' is-active' : ''}`}
              onClick={() =>
                setActiveMenu((current) =>
                  current === menu.label ? '' : menu.label,
                )
              }
              type="button"
            >
              {menu.label}
            </button>
            {activeMenu === menu.label && (
              <div className="ws-menu-popover" role="menu">
                {menu.items.map(({ command, icon: Icon, label }) => (
                  <button
                    className="ws-menu-item"
                    key={command}
                    onClick={() => runCommand(command)}
                    role="menuitem"
                    type="button"
                  >
                    {Icon && <Icon aria-hidden="true" size={15} />}
                    <span>{label}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        <span className="ws-menubar-project">{projectName}</span>
        <Link aria-label="Return to landing page" className="ws-back-link" to="/">
          <ArrowLeft aria-hidden="true" size={14} />
          RIVIVO Home
        </Link>
        <span
          aria-live="polite"
          className={`ws-menubar-hint is-${backendStatus}`}
          title="Live backend /health check"
        >
          {backendStatus === 'checking' && (
            <>
              <LoaderCircle aria-hidden="true" className="ws-spin" size={12} />
              Checking Connection
            </>
          )}
          {backendStatus === 'connected' && (
            <>
              <Check aria-hidden="true" size={12} />
              Backend Connected
            </>
          )}
          {backendStatus === 'disconnected' && (
            <>
              <AlertCircle aria-hidden="true" size={12} />
              Backend Disconnected
            </>
          )}
        </span>
      </nav>
    </>
  )
}
