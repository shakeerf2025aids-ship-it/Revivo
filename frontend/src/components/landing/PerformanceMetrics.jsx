import { CircleDollarSign, Layers3, Zap } from 'lucide-react'

const metrics = [
  { icon: Zap, value: '40%', label: 'Faster Design Cycle' },
  { icon: Layers3, value: '25%', label: 'Weight Reduction*' },
  { icon: CircleDollarSign, value: '18%', label: 'Lower Manufacturing Cost*' },
]

export default function PerformanceMetrics() {
  return (
    <div className="performance-block">
      <div aria-label="Illustrative sample metrics, not validated results" className="performance-metrics">
        {metrics.map(({ icon: Icon, value, label }) => (
          <div className="performance-metric" key={label}>
            <Icon aria-hidden="true" className="performance-icon" size={30} />
            <div>
              <strong>{value}</strong>
              <span>{label}</span>
            </div>
          </div>
        ))}
      </div>
      <p className="metrics-disclaimer">
        * Illustrative sample values from the reference design; not validated project results.
      </p>
    </div>
  )
}
