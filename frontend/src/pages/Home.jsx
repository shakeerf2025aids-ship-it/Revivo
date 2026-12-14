import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import Navbar from '../components/common/Navbar'
import Hero from '../components/landing/Hero'

function DemoPlaceholder({ onClose }) {
  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key === 'Escape') onClose()
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section
        aria-labelledby="demo-title"
        aria-modal="true"
        className="demo-dialog"
        role="dialog"
      >
        <button
          aria-label="Close demo preview"
          className="dialog-close"
          onClick={onClose}
          type="button"
        >
          <X size={20} />
        </button>
        <span className="dialog-eyebrow">RIVIVO · PRODUCT PREVIEW</span>
        <h2 id="demo-title">Demo coming soon</h2>
        <p>
          The 2-minute product demo is not available yet. This milestone is a
          visual landing page; engineering analysis and CAD generation are not
          implemented.
        </p>
        <button
          className="button button--secondary dialog-dismiss"
          onClick={onClose}
          type="button"
        >
          Close preview
        </button>
      </section>
    </div>
  )
}

export default function Home() {
  const [notice, setNotice] = useState('')
  const [demoOpen, setDemoOpen] = useState(false)

  useEffect(() => {
    if (!notice) return undefined

    const timeout = window.setTimeout(() => setNotice(''), 3200)
    return () => window.clearTimeout(timeout)
  }, [notice])

  return (
    <div className="site-shell">
      <Navbar onComingSoon={setNotice} />
      <Hero onWatchDemo={() => setDemoOpen(true)} />
      {notice && (
        <div aria-live="polite" className="coming-soon-toast" role="status">
          {notice}
        </div>
      )}
      {demoOpen && <DemoPlaceholder onClose={() => setDemoOpen(false)} />}
    </div>
  )
}