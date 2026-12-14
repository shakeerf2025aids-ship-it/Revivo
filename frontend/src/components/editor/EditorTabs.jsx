import { FileCode2, Plus } from 'lucide-react'

export default function EditorTabs({
  activeFile,
  files,
  onNewFile,
  onSelect,
}) {
  return (
    <div aria-label="OpenSCAD files" className="ws-editor-tabs" role="tablist">
      {Object.keys(files).map((fileName) => (
        <button
          aria-selected={fileName === activeFile}
          className={`ws-editor-tab${fileName === activeFile ? ' is-active' : ''}`}
          key={fileName}
          onClick={() => onSelect(fileName)}
          role="tab"
          type="button"
        >
          <FileCode2 aria-hidden="true" size={14} />
          <span>{fileName}</span>
        </button>
      ))}
      <button
        aria-label="Create editor tab"
        className="ws-add-tab"
        onClick={onNewFile}
        title="Create editor tab"
        type="button"
      >
        <Plus size={16} />
      </button>
    </div>
  )
}
