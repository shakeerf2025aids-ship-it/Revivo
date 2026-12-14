import { ArrowRight, ChevronRight } from 'lucide-react'
import MountingBracket from './MountingBracket'
import OptimisationCard from './OptimisationCard'

function EnergyPlatform() {
  return (
    <div aria-hidden="true" className="energy-platform">
      <span className="platform-ring platform-ring--outer" />
      <span className="platform-ring platform-ring--middle" />
      <span className="platform-ring platform-ring--inner" />
      <span className="platform-light platform-light--one" />
      <span className="platform-light platform-light--two" />
      <span className="platform-light platform-light--three" />
    </div>
  )
}

function BracketItem({ redesigned }) {
  const label = redesigned ? 'AI Redesigned Design' : 'Original Design'

  return (
    <div className={`bracket-item${redesigned ? ' bracket-item--redesigned' : ''}`}>
      <MountingBracket redesigned={redesigned} />
      <span className="bracket-label">{label}</span>
    </div>
  )
}

export default function HeroVisual() {
  return (
    <div
      aria-label="Illustrative comparison of an original and redesigned mounting bracket"
      className="hero-visual"
      role="group"
    >
      <div aria-hidden="true" className="workshop-backdrop">
        <span className="workshop-light workshop-light--one" />
        <span className="workshop-light workshop-light--two" />
        <span className="workshop-outline workshop-outline--one" />
        <span className="workshop-outline workshop-outline--two" />
        <span className="workshop-screen">
          <span />
          <span />
          <span />
        </span>
      </div>
      <div aria-hidden="true" className="visual-grid" />
      <div className="visual-kicker">ILLUSTRATIVE VISUALS · NOT CAD OUTPUT</div>
      <OptimisationCard />
      <EnergyPlatform />
      <BracketItem />
      <div aria-hidden="true" className="transformation-arrow">
        <ArrowRight size={35} strokeWidth={2.6} />
        <ChevronRight className="transformation-chevron" size={30} strokeWidth={2.6} />
      </div>
      <BracketItem redesigned />
    </div>
  )
}
