import { useState } from 'react'
import { ArrowRight, Github, Menu, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import Button from './Button'

const futureSections = ['Platform', 'Agents', 'Use Cases', 'About']

function BrandMark() {
  return (
    <svg
      aria-hidden="true"
      className="brand-mark"
      fill="none"
      viewBox="0 0 44 44"
    >
      <path
        d="M22 2.8 39.2 12.7v18.6L22 41.2 4.8 31.3V12.7L22 2.8Z"
        stroke="currentColor"
        strokeWidth="2.4"
      />
      <path
        d="m22 8.1 11.6 6.7L22 21.5l-11.6-6.7L22 8.1Z"
        fill="currentColor"
        fillOpacity=".18"
        stroke="currentColor"
        strokeWidth="2"
      />
      <path
        d="M10.4 14.8v13.8L22 35.3V21.5m11.6-6.7v13.8L22 35.3"
        stroke="currentColor"
        strokeWidth="2"
      />
    </svg>
  )
}

export default function Navbar({ onComingSoon }) {
  const [menuOpen, setMenuOpen] = useState(false)

  function showComingSoon(section) {
    setMenuOpen(false)
    onComingSoon(`${section} is coming soon.`)
  }

  return (
    <header className="site-header">
      <div className="navbar">
        <Link
          aria-label="RIVIVO home"
          className="brand"
          onClick={() => setMenuOpen(false)}
          to="/#home"
        >
          <BrandMark />
          <span className="brand-copy">
            <span className="brand-name">
              RIV<span>IVO</span>
            </span>
            <span className="brand-tagline">
              Agentic AI Engineering Design Platform
            </span>
          </span>
        </Link>

        <button
          aria-controls="primary-navigation"
          aria-expanded={menuOpen}
          aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
          className="mobile-menu-toggle"
          onClick={() => setMenuOpen((open) => !open)}
          type="button"
        >
          {menuOpen ? <X size={22} /> : <Menu size={22} />}
        </button>

        <nav
          aria-label="Primary navigation"
          className={`nav-content${menuOpen ? ' nav-content--open' : ''}`}
          id="primary-navigation"
        >
          <div className="nav-links">
            <Link
              aria-current="page"
              className="nav-link nav-link--active"
              onClick={() => setMenuOpen(false)}
              to="/#home"
            >
              Home
            </Link>
            {futureSections.map((section) => (
              <button
                className="nav-link"
                key={section}
                onClick={() => showComingSoon(section)}
                type="button"
              >
                {section}
              </button>
            ))}
          </div>

          <div className="nav-actions">
            <a
              aria-label="Visit GitHub"
              className="github-link"
              href="https://github.com"
              rel="noreferrer"
              target="_blank"
            >
              <Github aria-hidden="true" size={17} />
              <span>GitHub</span>
            </a>
            <Button
              className="nav-launch"
              onClick={() => setMenuOpen(false)}
              to="/workspace"
            >
              Launch Platform
              <ArrowRight aria-hidden="true" size={16} />
            </Button>
          </div>
        </nav>
      </div>
    </header>
  )
}
