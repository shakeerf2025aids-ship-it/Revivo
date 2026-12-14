import { ArrowRight } from 'lucide-react'
import ModelViewer from '../model-viewer/ModelViewer'
import BenchmarkPanel from './BenchmarkPanel'

export default function ModelComparison({
  axesEnabled,
  gridEnabled,
  onAxesToggle,
  onGenerateReport,
  onGridToggle,
  onNotice,
  reconstruction,
  resetKey,
}) {
  return (
    <div className="ws-center-column">
      <div aria-label="Original and redesigned model viewports" className="ws-viewports">
        <ModelViewer
          axesEnabled={axesEnabled}
          gridEnabled={gridEnabled}
          label="Original Design"
          onAxesToggle={onAxesToggle}
          onGridToggle={onGridToggle}
          onNotice={onNotice}
          reconstruction={reconstruction}
          resetKey={resetKey}
        />
        <div aria-hidden="true" className="ws-transform-indicator">
          <ArrowRight size={20} />
        </div>
        <ModelViewer
          axesEnabled={axesEnabled}
          gridEnabled={gridEnabled}
          label="AI Redesigned Design"
          onAxesToggle={onAxesToggle}
          onGridToggle={onGridToggle}
          onNotice={onNotice}
          redesigned
          reconstruction={reconstruction}
          resetKey={resetKey}
        />
      </div>
      <BenchmarkPanel onGenerateReport={onGenerateReport} />
    </div>
  )
}
