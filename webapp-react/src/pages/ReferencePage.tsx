import { useEffect, useState } from 'react'
import { Loader2, Upload } from 'lucide-react'
import { api } from '../services/api'
import { useWorkflowStore } from '../store/workflowStore'
import type { DataFile, IngestionResult, Namespace, ReferenceSummary } from '../types/api.types'
import { PageHeader, Pill } from '../components/StatusBadge'

const suggestedNamespace = (file: DataFile, namespaces: Namespace[]): Namespace => {
  const folder = file.relative_path.split('/')[0]
  const byFolder: Record<string, Namespace> = {
    guidelines: 'guidelines',
    regulatory_events: 'events',
    source_documents: 'source_documents',
  }
  const byPrefix: [string, Namespace][] = [
    ['product_master', 'products'],
    ['registration_master', 'registrations'],
    ['ctd_taxonomy', 'taxonomy'],
  ]
  const suggestion = byFolder[folder] ?? byPrefix.find(([prefix]) => file.relative_path.startsWith(prefix))?.[1]
  return suggestion && namespaces.includes(suggestion) ? suggestion : namespaces[0]
}

export function ReferencePage() {
  const uiConfig = useWorkflowStore((s) => s.uiConfig)
  const loadUiConfig = useWorkflowStore((s) => s.loadUiConfig)
  const [files, setFiles] = useState<DataFile[]>([])
  const [choices, setChoices] = useState<Record<string, { include: boolean; namespace: Namespace }>>({})
  const [summary, setSummary] = useState<ReferenceSummary | null>(null)
  const [results, setResults] = useState<IngestionResult[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const namespaces = uiConfig?.namespaces ?? []

  const loadSummary = async () => setSummary(await api.reference())

  useEffect(() => {
    if (uiConfig === null) loadUiConfig()
  }, [uiConfig, loadUiConfig])

  useEffect(() => {
    if (namespaces.length === 0) return
    Promise.all([api.dataFiles(), api.reference()])
      .then(([dataFiles, reference]) => {
        setFiles(dataFiles)
        setSummary(reference)
        setChoices(Object.fromEntries(dataFiles.map((file) => [file.path, { include: true, namespace: suggestedNamespace(file, namespaces) }])))
      })
      .catch((reason) => setError((reason as Error).message))
  }, [namespaces.join(',')])

  const ingest = async () => {
    setLoading(true)
    setError(null)
    setResults([])
    try {
      const selected = files
        .filter((file) => choices[file.path]?.include)
        .sort((left, right) => namespaces.indexOf(choices[left.path].namespace) - namespaces.indexOf(choices[right.path].namespace))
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
      setError((reason as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const setAll = (include: boolean) =>
    setChoices(Object.fromEntries(Object.entries(choices).map(([path, choice]) => [path, { ...choice, include }])))

  const selectedCount = Object.values(choices).filter((choice) => choice.include).length
  const failedCount = results.filter((result) => result.status === 'FAILED').length

  return (
    <div className="space-y-5">
      <PageHeader
        title="Reference data"
        subtitle="Load the product catalogue, registrations, CTD taxonomy, guidelines, source documents and regulatory events through the ingestion API."
      />
      <div className="card">
        <div className="card-title">Loaded reference data</div>
        {summary ? (
          Object.keys(summary.record_counts).length === 0 ? (
            <p className="text-sm text-slate-500">Nothing is loaded yet. Ingest files below.</p>
          ) : (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
              {Object.entries(summary.record_counts).map(([namespace, count]) => (
                <div key={namespace} className="rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{namespace.replace(/_/g, ' ')}</div>
                  <div className="text-lg font-semibold text-slate-900">{count}</div>
                </div>
              ))}
            </div>
          )
        ) : (
          <Loader2 className="animate-spin text-slate-400" size={18} />
        )}
      </div>

      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

      {results.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="flex items-center justify-between px-5 pt-4">
            <div className="card-title mb-3">Ingestion results</div>
            <span className="mb-3 text-xs text-slate-500">
              {results.length - failedCount} completed · {failedCount} failed
            </span>
          </div>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head pl-5">File</th>
                <th className="table-head">Namespace</th>
                <th className="table-head text-right">Records</th>
                <th className="table-head pr-5">Status</th>
              </tr>
            </thead>
            <tbody>
              {results.map((result) => (
                <tr key={result.request_id ?? result.file_path}>
                  <td className="table-cell pl-5 font-mono text-xs">{result.file_name ?? result.file_path}</td>
                  <td className="table-cell">{result.namespace_name}</td>
                  <td className="table-cell text-right">{result.chunk_count}</td>
                  <td className="table-cell pr-5">
                    <Pill text={result.status} tone={result.status === 'COMPLETED' ? 'green' : 'red'} />
                    {result.error_detail && <p className="mt-1 max-w-xl text-xs text-red-600">{result.error_detail}</p>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card overflow-hidden p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4">
          <div>
            <div className="card-title mb-1">Ingest files from the data directory</div>
            <p className="mb-3 text-xs text-slate-500">
              Every file goes through POST /ingestion/ingest. Files are sent in dependency order (products before registrations).
            </p>
          </div>
          <div className="mb-3 flex items-center gap-2">
            <button className="btn-ghost" disabled={loading} onClick={() => setAll(true)}>
              Select all
            </button>
            <button className="btn-ghost" disabled={loading} onClick={() => setAll(false)}>
              Select none
            </button>
            <button className="btn-primary" disabled={loading || selectedCount === 0} onClick={ingest}>
              {loading ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />}
              Ingest {selectedCount} file{selectedCount === 1 ? '' : 's'}
            </button>
          </div>
        </div>
        {loading && (
          <div className="mx-5 mb-3 flex items-center gap-2 rounded-lg bg-brand-50 px-3 py-2 text-sm text-brand-800">
            <Loader2 size={15} className="animate-spin" />
            Ingesting {selectedCount} files: validating records and computing search embeddings. A full load takes about a minute.
          </div>
        )}
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className="table-head w-10 pl-5"></th>
              <th className="table-head">File</th>
              <th className="table-head">Type</th>
              <th className="table-head pr-5">Namespace</th>
            </tr>
          </thead>
          <tbody>
            {files
              .filter((file) => choices[file.path])
              .map((file) => (
                <tr key={file.path} className={choices[file.path].include ? '' : 'opacity-60'}>
                  <td className="table-cell pl-5">
                    <input
                      type="checkbox"
                      aria-label={`Include ${file.relative_path}`}
                      className="h-4 w-4 rounded border-slate-300 accent-brand-600"
                      checked={choices[file.path].include}
                      disabled={loading}
                      onChange={(event) => setChoices({ ...choices, [file.path]: { ...choices[file.path], include: event.target.checked } })}
                    />
                  </td>
                  <td className="table-cell font-mono text-xs">{file.relative_path}</td>
                  <td className="table-cell">
                    <Pill text={file.file_type} />
                  </td>
                  <td className="table-cell pr-5">
                    <select
                      aria-label={`Namespace for ${file.relative_path}`}
                      className="input py-1"
                      value={choices[file.path].namespace}
                      disabled={loading}
                      onChange={(event) =>
                        setChoices({ ...choices, [file.path]: { ...choices[file.path], namespace: event.target.value as Namespace } })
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

      {summary && summary.events.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="card-title px-5 pt-4">Loaded regulatory events</div>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head pl-5">Event</th>
                <th className="table-head">Title</th>
                <th className="table-head">Authority</th>
                <th className="table-head pr-5">Status</th>
              </tr>
            </thead>
            <tbody>
              {summary.events.map((event) => (
                <tr key={event.event_id}>
                  <td className="table-cell pl-5 font-mono text-xs">{event.event_id}</td>
                  <td className="table-cell">{event.title}</td>
                  <td className="table-cell">{event.source}</td>
                  <td className="table-cell pr-5">
                    <Pill text={event.status ?? 'unknown'} tone={event.status === 'final' ? 'green' : 'amber'} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
