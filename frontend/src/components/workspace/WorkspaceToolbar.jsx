import {
  Box,
  Download,
  Eye,
  FilePlus2,
  FolderOpen,
  Grid3X3,
  Play,
  RotateCcw,
  Save,
  Undo2,
  Redo2,
} from 'lucide-react'

function ToolButton({ icon: Icon, label, onClick, pressed, variant = '' }) {
  return (
    <button
      aria-label={label}
      aria-pressed={pressed}
      className={`ws-tool-button${variant ? ` ws-tool-button--${variant}` : ''}${pressed ? ' is-pressed' : ''}`}
      onClick={onClick}
      title={label}
      type="button"
    >
      <Icon aria-hidden="true" size={17} strokeWidth={1.8} />
      {variant === 'labelled' && <span>{label}</span>}
    </button>
  )
}

export default function WorkspaceToolbar({
  gridEnabled,
  modelFormat,
  onCommand,
  onFormatChange,
}) {
  return (
    <div aria-label="Workspace toolbar" className="ws-toolbar" role="toolbar">
      <div className="ws-toolbar-group">
        <ToolButton icon={FilePlus2} label="New Project" onClick={() => onCommand('new')} />
        <ToolButton icon={FolderOpen} label="Open Project" onClick={() => onCommand('open')} />
        <ToolButton icon={Save} label="Save Project" onClick={() => onCommand('save')} />
      </div>
      <span aria-hidden="true" className="ws-toolbar-divider" />
      <div className="ws-toolbar-group">
        <ToolButton icon={Undo2} label="Undo" onClick={() => onCommand('undo')} />
        <ToolButton icon={Redo2} label="Redo" onClick={() => onCommand('redo')} />
      </div>
      <span aria-hidden="true" className="ws-toolbar-divider" />
      <div className="ws-toolbar-group">
        <ToolButton
          icon={Eye}
          label="Preview"
          onClick={() => onCommand('preview')}
          variant="labelled"
        />
        <ToolButton
          icon={Play}
          label="Render (F6)"
          onClick={() => onCommand('render')}
          variant="accent"
        />
        <ToolButton icon={Download} label="Export" onClick={() => onCommand('export')} />
      </div>
      <span aria-hidden="true" className="ws-toolbar-divider" />
      <div className="ws-toolbar-group">
        <ToolButton
          icon={Grid3X3}
          label="Toggle viewport grid"
          onClick={() => onCommand('grid')}
          pressed={gridEnabled}
        />
        <ToolButton
          icon={RotateCcw}
          label="Reset viewport cameras"
          onClick={() => onCommand('reset-view')}
        />
        <ToolButton
          icon={Box}
          label="Generate redesign"
          onClick={() => onCommand('redesign')}
        />
      </div>
      <label className="ws-format-select">
        <span>Format</span>
        <select
          aria-label="Model format"
          onChange={(event) => onFormatChange(event.target.value)}
          value={modelFormat}
        >
          <option value="OpenSCAD">SCAD</option>
          <option value="STL">STL</option>
          <option value="OBJ">OBJ</option>
        </select>
      </label>
    </div>
  )
}
