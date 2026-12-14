export default function StatusBadge({ tone = 'pending', children }) {
  return (
    <span className={`ws-status-badge ws-status-badge--${tone}`}>
      <span aria-hidden="true" className="ws-status-dot" />
      {children}
    </span>
  )
}
