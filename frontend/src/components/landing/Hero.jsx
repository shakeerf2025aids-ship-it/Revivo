import { Play } from 'lucide-react'
import Button from '../common/Button'
import HeroVisual from './HeroVisual'
import PerformanceMetrics from './PerformanceMetrics'
import TechLabels from './TechLabels'

export default function Hero({ onWatchDemo }) {
  return (
    <main className="hero-layout" id="home">
      <section aria-labelledby="hero-title" className="hero-copy">
        <TechLabels />
        <h1 className="hero-title" id="hero-title">
          FROM EXISTING DESIGNS
          <span>TO BETTER ENGINEERING.</span>
        </h1>
        <p className="hero-description">
          Analyse, reverse engineer, redesign and benchmark engineering products
          with a multi-agent AI system.
        </p>
        <div className="hero-actions">
          <Button className="hero-primary" to="/workspace">
            <Play aria-hidden="true" fill="currentColor" size={16} />
            Try RIVIVO
          </Button>
          <Button
            className="hero-demo"
            onClick={onWatchDemo}
            variant="secondary"
          >
            <Play aria-hidden="true" size={17} />
            Watch Demo (2 min)
          </Button>
        </div>
        <PerformanceMetrics />
      </section>
      <HeroVisual />
    </main>
  )
}
