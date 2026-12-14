import { Activity, Check, Layers3, Leaf, Settings2 } from 'lucide-react'

const sampleResults = [
  { icon: Leaf, value: '−24.6%', label: 'Weight' },
  { icon: Layers3, value: '−24.5%', label: 'Volume' },
  { icon: Activity, value: '−4.0%', label: 'Max stress' },
  { icon: Settings2, value: '−18.3%', label: 'Cost' },
]

export default function OptimisationCard() {
  return (
    <aside aria-label="Illustrative optimisation result" className="optimisation-card">
      <div className="optimisation-card-heading">
        <h2>Optimisation Result</h2>
        <span>Illustrative sample · not validated</span>
      </div>
      <div className="optimisation-results">
        {sampleResults.map(({ icon: Icon, value, label }) => (
          <div className="optimisation-result" key={label}>
            <Check aria-hidden="true" className="result-check" size={15} />
            <Icon aria-hidden="true" className="result-icon" size={18} />
            <strong>{value}</strong>
            <span>{label}</span>
          </div>
        ))}
      </div>
    </aside>
  )
}
