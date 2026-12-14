import { Sparkles } from 'lucide-react'

const labels = ['AI', 'CAD', 'Reverse Engineering', 'Optimisation']

export default function TechLabels() {
  return (
    <div aria-label="Platform focus areas" className="tech-labels">
      <Sparkles aria-hidden="true" className="tech-labels-icon" size={15} />
      {labels.map((label, index) => (
        <span className="tech-label" key={label}>
          {index > 0 && <span aria-hidden="true" className="tech-separator">×</span>}
          {label}
        </span>
      ))}
    </div>
  )
}
