import { useEffect, useState } from 'react'
import { CheckCircle2, Loader2, Upload, XCircle } from 'lucide-react'
import { api } from '../services/api'
import type { DataFile, IngestionResult, Namespace, ReferenceSummary } from '../types/api.types'
import { PageHeader, Pill } from '../components/StatusBadge'

const namespaces: Namespace[] = ['products', 'registrations', 'taxonomy', 'guidelines', 'source_documents', 'events']

const suggestedNamespace = (file: DataFile): Namespace => {
  const folder = file.relative_path.split('/')[0]
  if (folder === 'guidelines') return 'guidelines'
  if (folder === 'regulatory_events') return 'events'
  if (folder === 'source_documents') return 'source_documents'
  if (file.relative_path.startsWith('product_master')) return 'products'
  if (file.relative_path.startsWith('registration_master')) return 'registrations'
  return 'taxonomy'
}

export function ReferencePage() {
  const [files, setFiles] = useState<DataFile[]>([])
  const [choices, setChoices] = useState<Record<string, { include: boolean; namespace: Namespace }>>({})
  const [summary, setSummary] = useState<ReferenceSummary | null>(null)
  const [results, setResults] = useState<IngestionResult[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadSummary = async () => setSummary(await api.reference())

  useEffect(() => {
    Promise.all([api.dataFiles(), api.reference()])
      .then(([dataFiles, reference]) => {
        setFiles(dataFiles)
        setSummary(reference)
        setChoices(
          Object.fromEntries(
            dataFiles
              .filter((file) => file.relative_path !== 'README.md')
              .map((file) => [file.path, { include: true, namespace: suggestedNamespace(file) }])
          )
        )
      })
      .catch((reason) => setError(String(reason)))
  }, [])

  const ingest = async () => {
    setLoading(true)
    setError(null)
    try {
      const selected = files
        .filter((file) => choices[file.path]?.include)
        .sort(
          (left, right) =>
            namespaces.indexOf(choices[left.path].namespace) - namespaces.indexOf(choices[right.path].namespace)
        )
      setResults(
        await api.ingest(
          selected.map((file) => ({
            request_id: `${choices[file.path].namespace}:${file.relative_path}`,
            pre_signed_url: file.path,
            file_type: file.file_type,
            namespace_name: choices[file.path].namespace,
          }))
        )
      )
      await loadSummary()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setLoading(false)
    }
  }

  const selectedCount = Object.values(choices).filter((choice) => choice.include).length

  return (
    <div className="space-y-4">
      <PageHeader
        title="Reference data"
        subtitle="Load the product catalogue, registrations, CTD taxonomy, guidelines, source documents and regulatory events through the ingestion API."
      />
      <div className="card">
        <div className="card-title">Reference data status</div>
        {summary ? (
          <div className="space-y-2 text-sm">
            {summary.missing_kinds.length === 0 ? (
              <p className="flex items-center gap-2 text-emerald-700">
                <CheckCircle2 size={16} /> All required reference data is loaded; workflows can start.
              </p>
            ) : (
              <p className="flex items-center gap-2 text-amber-700">
                <XCircle size={16} /> Missing: {summary.missing_kinds.join(', ')}. Ingest them before starting a workflow.
              </p>
            )}
            <p className="text-slate-600">{summary.events.length} regulatory events loaded.</p>
          </div>
        ) : (
          <Loader2 className="animate-spin text-slate-400" size={18} />
        )}
      </div>

      {results.length > 0 && (
        <div className="card">
          <div className="card-title">Ingestion results</div>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head">File</th>
                <th className="table-head">Namespace</th>
                <th className="table-head">Records</th>
                <th className="table-head">Status</th>
              </tr>
            </thead>
            <tbody>
              {results.map((result) => (
                <tr key={result.request_id ?? result.file_path}>
                  <td className="table-cell font-mono text-xs">{result.file_name}</td>
                  <td className="table-cell">{result.namespace_name}</td>
                  <td className="table-cell">{result.chunk_count}</td>
                  <td className="table-cell">
                    <Pill text={result.status} tone={result.status === 'COMPLETED' ? 'green' : 'red'} />
                    {result.error_detail && <p className="mt-1 text-xs text-red-600">{result.error_detail}</p>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card">
        <div className="mb-3 flex items-center justify-between">
          <div className="card-title mb-0">Ingest files from the data directory</div>
          <button className="btn-primary" disabled={loading || selectedCount === 0} onClick={ingest}>
            {loading ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />}
            Ingest {selectedCount} file{selectedCount === 1 ? '' : 's'}
          </button>
        </div>
        <p className="mb-3 text-xs text-slate-500">
          Every file goes through POST /ingestion/ingest, the only data-loading endpoint. Files are sent in dependency
          order (products before registrations).
        </p>
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className="table-head w-10"></th>
              <th className="table-head">File</th>
              <th className="table-head">Type</th>
              <th className="table-head">Namespace</th>
            </tr>
          </thead>
          <tbody>
            {files
              .filter((file) => choices[file.path])
              .map((file) => (
                <tr key={file.path}>
                  <td className="table-cell">
                    <input
                      type="checkbox"
                      checked={choices[file.path].include}
                      onChange={(event) =>
                        setChoices({ ...choices, [file.path]: { ...choices[file.path], include: event.target.checked } })
                      }
                    />
                  </td>
                  <td className="table-cell font-mono text-xs">{file.relative_path}</td>
                  <td className="table-cell">{file.file_type}</td>
                  <td className="table-cell">
                    <select
                      className="input py-1"
                      value={choices[file.path].namespace}
                      onChange={(event) =>
                        setChoices({
                          ...choices,
                          [file.path]: { ...choices[file.path], namespace: event.target.value as Namespace },
                        })
                      }
                    >
                      {namespaces.map((namespace) => (
                        <option key={namespace} value={namespace}>
                          {namespace}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

      {summary && summary.events.length > 0 && (
        <div className="card">
          <div className="card-title">Loaded regulatory events</div>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head">Event</th>
                <th className="table-head">Title</th>
                <th className="table-head">Authority</th>
                <th className="table-head">Status</th>
              </tr>
            </thead>
            <tbody>
              {summary.events.map((event) => (
                <tr key={event.event_id}>
                  <td className="table-cell font-mono text-xs">{event.event_id}</td>
                  <td className="table-cell">{event.title}</td>
                  <td className="table-cell">{event.source}</td>
                  <td className="table-cell">{event.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
