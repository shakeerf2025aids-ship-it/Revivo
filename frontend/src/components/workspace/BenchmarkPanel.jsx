import { BarChart3, FileText } from 'lucide-react'

const parameters = [
  { name: 'Weight', status: 'Not calculated' },
  { name: 'Volume', status: 'Not calculated' },
  { name: 'Maximum Stress', status: 'Pending FEM validation' },
  { name: 'Maximum Displacement', status: 'Pending FEM validation' },
  { name: 'Factor of Safety', status: 'Requires material properties' },
]

export default function BenchmarkPanel({ onGenerateReport }) {
  return (
    <section aria-label="Engineering benchmarking" className="ws-panel ws-benchmark-panel">
      <div className="ws-panel-heading ws-benchmark-heading">
        <div className="ws-panel-title">
          <BarChart3 aria-hidden="true" size={18} />
          <div>
            <h2>Benchmarking — Original vs Redesigned</h2>
            <span>Engineering results are unavailable until validated</span>
          </div>
        </div>
        <button
          className="ws-report-button"
          onClick={onGenerateReport}
          type="button"
        >
          <FileText aria-hidden="true" size={15} />
          Generate Engineering Report
        </button>
      </div>

      <div className="ws-benchmark-table-wrap">
        <table className="ws-benchmark-table">
          <thead>
            <tr>
              <th scope="col">Parameter</th>
              <th scope="col">Original Design</th>
              <th scope="col">Redesigned Design</th>
              <th scope="col">Difference</th>
            </tr>
          </thead>
          <tbody>
            {parameters.map(({ name, status }) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td>{status}</td>
                <td>{status}</td>
                <td>{status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
