import { Axis3D, Expand, Grid3X3, RotateCcw } from 'lucide-react'

export default function ViewerControls({
  axesEnabled = true,
  gridEnabled,
  onAxesToggle,
  onFullscreen,
  onGridToggle,
  onReset,
  onViewChange,
  view,
}) {
  return (
    <div aria-label="3D viewport controls" className="ws-viewer-controls">
      <button
        aria-label="Toggle grid"
        aria-pressed={gridEnabled}
        className={`ws-viewer-control${gridEnabled ? ' is-active' : ''}`}
        onClick={onGridToggle}
        title="Toggle grid"
        type="button"
      >
        <Grid3X3 size={14} />
      </button>
      {onAxesToggle && (
        <button
          aria-label="Toggle axes"
          aria-pressed={axesEnabled}
          className={`ws-viewer-control${axesEnabled ? ' is-active' : ''}`}
          onClick={onAxesToggle}
          title="Toggle axes"
          type="button"
        >
          <Axis3D size={14} />
        </button>
      )}
      <button
        aria-label="Reset camera"
        className="ws-viewer-control"
        onClick={onReset}
        title="Reset camera"
        type="button"
      >
        <RotateCcw size={14} />
      </button>
      <label className="ws-view-select">
        <span className="ws-visually-hidden">Camera view</span>
        <select
          aria-label="Camera view"
          onChange={(event) => onViewChange(event.target.value)}
          value={view}
        >
          <option value="isometric">ISO</option>
          <option value="front">FRONT</option>
          <option value="top">TOP</option>
        </select>
      </label>
      <button
        aria-label="Toggle viewport fullscreen"
        className="ws-viewer-control"
        onClick={onFullscreen}
        title="Toggle viewport fullscreen"
        type="button"
      >
        <Expand size={14} />
      </button>
    </div>
  )
}
