import { useEffect, useState } from 'react'
import { api } from '../services/api'
import type {
  BriefingClaim,
  GuidelineRetrieval,
  ImpactAssessment,
  ProductResolution,
  QaAttempt,
  Review,
  ScribeDraft,
  TraceEntry,
  Validation,
  WorkflowHistory,
} from '../types/api.types'
import { Pill } from './StatusBadge'

const Empty = ({ text }: { text: string }) => <p className="text-sm text-slate-500">{text}</p>

export function ValidationView({ validation }: { validation: Validation | null }) {
  if (!validation) return <Empty text="The event has not been validated yet." />
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Pill
          text={`deterministic checks: ${validation.status}`}
          tone={validation.status === 'passed' ? 'green' : validation.status === 'review' ? 'amber' : 'red'}
        />
        {validation.advisories !== undefined && (
          <Pill
            text={
              validation.advisories.length > 0
                ? `semantic review: ${validation.advisories.length} advisor${validation.advisories.length === 1 ? 'y' : 'ies'}`
                : 'semantic review: no advisories'
            }
            tone={validation.advisories.length > 0 ? 'amber' : 'green'}
          />
        )}
        {validation.review_required && <Pill text="impact needs human approval" tone="amber" />}
      </div>
      {validation.flags.length === 0 ? (
        <Empty text="No deterministic rule raised a flag." />
      ) : (
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className="table-head">Code</th>
              <th className="table-head">Severity</th>
              <th className="table-head">Field</th>
              <th className="table-head">Message</th>
              <th className="table-head">Source</th>
            </tr>
          </thead>
          <tbody>
            {validation.flags.map((flag, index) => (
              <tr key={`${flag.code}-${index}`}>
                <td className="table-cell font-mono text-xs">{flag.code}</td>
                <td className="table-cell">
                  <Pill
                    text={flag.severity}
                    tone={flag.severity === 'error' ? 'red' : flag.severity === 'warning' ? 'amber' : 'slate'}
                  />
                </td>
                <td className="table-cell">{flag.field}</td>
                <td className="table-cell">{flag.message}</td>
                <td className="table-cell text-xs">{flag.detected_by ?? 'rules'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {(validation.advisories ?? []).length > 0 && (
        <div>
          <div className="mb-1 text-sm font-medium">Semantic advisories (model review; they never change the status)</div>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head">Code</th>
                <th className="table-head">Field</th>
                <th className="table-head">Message</th>
              </tr>
            </thead>
            <tbody>
              {validation.advisories!.map((item, index) => (
                <tr key={`${item.code}-${index}`}>
                  <td className="table-cell font-mono text-xs">{item.code}</td>
                  <td className="table-cell">{item.field}</td>
                  <td className="table-cell">{item.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {validation.event && (
        <details className="text-sm">
          <summary className="cursor-pointer text-slate-600">Validated event record</summary>
          <pre className="mt-2 max-h-80 overflow-auto rounded bg-slate-900 p-3 text-xs text-slate-100">
            {JSON.stringify(validation.event, null, 2)}
          </pre>
        </details>
      )}
    </div>
  )
}

export function ProductView({ resolution }: { resolution: ProductResolution | null }) {
  if (!resolution) return <Empty text="The product has not been resolved yet." />
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Pill text={resolution.status} tone={resolution.status === 'matched' ? 'green' : 'amber'} />
        {resolution.selected_product_id && <Pill text={resolution.selected_product_id} tone="indigo" />}
        {resolution.confidence !== null && <span>confidence {resolution.confidence.toFixed(2)}</span>}
        {resolution.confirmed_by_reviewer && <Pill text="chosen by reviewer" tone="indigo" />}
      </div>
      <p className="text-slate-700">{resolution.rationale}</p>
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Candidate</th>
            <th className="table-head">Disposition</th>
            <th className="table-head">Matched</th>
            <th className="table-head">Conflicting</th>
            <th className="table-head">Not stated</th>
            <th className="table-head">Rationale</th>
          </tr>
        </thead>
        <tbody>
          {resolution.candidates.map((candidate) => (
            <tr key={candidate.product_id}>
              <td className="table-cell">
                <span className="font-mono text-xs">{candidate.product_id}</span> {candidate.brand_name}{' '}
                {candidate.strength}
              </td>
              <td className="table-cell">
                <Pill
                  text={candidate.disposition}
                  tone={candidate.disposition === 'selected' ? 'green' : candidate.disposition === 'viable' ? 'amber' : 'slate'}
                />
              </td>
              <td className="table-cell text-xs">{candidate.matched_attributes.join(', ')}</td>
              <td className="table-cell text-xs">{candidate.mismatched_attributes.join(', ') || <span className="text-slate-400">no conflict</span>}</td>
              <td className="table-cell text-xs">
                {candidate.unstated_attributes === undefined ? (
                  <span className="text-slate-400">not recorded</span>
                ) : (
                  candidate.unstated_attributes.join(', ') || <span className="text-slate-400">all stated</span>
                )}
              </td>
              <td className="table-cell">{candidate.rationale}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {resolution.registrations.length > 0 && (
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className="table-head">Registration</th>
              <th className="table-head">Market</th>
              <th className="table-head">Authority</th>
              <th className="table-head">Status</th>
              <th className="table-head">In scope</th>
              <th className="table-head">Reason</th>
            </tr>
          </thead>
          <tbody>
            {resolution.registrations.map((registration) => (
              <tr key={registration.registration_id}>
                <td className="table-cell font-mono text-xs">{registration.registration_id}</td>
                <td className="table-cell">{registration.market}</td>
                <td className="table-cell">{registration.authority}</td>
                <td className="table-cell">{registration.registration_status}</td>
                <td className="table-cell">
                  <Pill text={registration.in_event_scope ? 'yes' : 'no'} tone={registration.in_event_scope ? 'green' : 'slate'} />
                </td>
                <td className="table-cell">{registration.scope_reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

export function EvidenceView({ retrieval }: { retrieval: GuidelineRetrieval | null }) {
  if (!retrieval) return <Empty text="No evidence has been recorded yet." />
  return (
    <div className="space-y-3 text-sm">
      <div>
        <span className="font-medium">Queries: </span>
        {retrieval.queries.map((query) => (
          <span key={query} className="mr-1 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-xs">
            {query}
          </span>
        ))}
      </div>
      {retrieval.items.map((item) => (
        <details key={item.evidence_id} className="rounded border bg-white p-2">
          <summary className="cursor-pointer">
            <span className="font-mono text-xs font-semibold">{item.evidence_id}</span> · {item.title}{' '}
            <span className="text-xs text-slate-500">
              ({item.source_type}
              {item.retrieval_score !== null ? `, score ${item.retrieval_score}` : ''})
            </span>
            <p className="ml-4 text-slate-600">{item.relevance}</p>
          </summary>
          <pre className="mt-2 whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">{item.excerpt}</pre>
        </details>
      ))}
      <details>
        <summary className="cursor-pointer text-slate-600">Excluded guidelines ({retrieval.excluded.length})</summary>
        <ul className="mt-2 list-disc pl-6">
          {retrieval.excluded.map((item) => (
            <li key={item.evidence_id}>
              <span className="font-mono text-xs">{item.evidence_id}</span>: {item.reason}
            </li>
          ))}
        </ul>
      </details>
    </div>
  )
}

export function ImpactView({ impact, reviews }: { impact: ImpactAssessment | null; reviews: Review[] }) {
  if (!impact) return <Empty text="The impact has not been assessed yet." />
  const approval = [...reviews].reverse().find((review) => review.kind === 'impact_approval' && review.decision !== 'unclear')
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Pill text={`level ${impact.impact_level}`} tone={impact.impact_level === 'high' ? 'red' : impact.impact_level === 'medium' ? 'amber' : 'slate'} />
        <Pill text={`type ${impact.impact_type}`} tone="indigo" />
        <span>confidence {impact.confidence.toFixed(2)}</span>
        {impact.approval_required && !approval && <Pill text="awaiting human approval" tone="amber" />}
        {approval && (
          <Pill
            text={`${approval.decision === 'confirm' ? 'approved' : 'rejected'} by ${approval.reviewer}`}
            tone={approval.decision === 'confirm' ? 'green' : 'red'}
          />
        )}
        {!impact.approval_required && <Pill text="approval not required" tone="slate" />}
      </div>
      <p className="text-slate-700">{impact.rationale}</p>
      <p>
        <span className="font-medium">Products:</span> {impact.affected_product_ids.join(', ') || 'none'} ·{' '}
        <span className="font-medium">Registrations:</span> {impact.affected_registration_ids.join(', ') || 'none'} ·{' '}
        <span className="font-medium">Domains:</span> {impact.domains.join(', ') || 'none'}
      </p>
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">CTD section</th>
            <th className="table-head">Confidence</th>
            <th className="table-head">Evidence</th>
            <th className="table-head">Rationale</th>
          </tr>
        </thead>
        <tbody>
          {impact.ctd_sections.map((mapping) => (
            <tr key={mapping.section}>
              <td className="table-cell font-mono">{mapping.section}</td>
              <td className="table-cell">{mapping.confidence.toFixed(2)}</td>
              <td className="table-cell font-mono text-xs">{mapping.evidence_ids.join(', ')}</td>
              <td className="table-cell">{mapping.rationale}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="grid grid-cols-2 gap-4">
        <div>
          <div className="font-medium">Recommended actions</div>
          <ul className="list-disc pl-5">{impact.recommended_actions.map((action, index) => <li key={index}>{action}</li>)}</ul>
        </div>
        <div>
          <div className="font-medium">Unresolved</div>
          <ul className="list-disc pl-5">{impact.unresolved.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </div>
      </div>
      <p className="text-xs text-slate-500">
        Evidence: {impact.evidence_ids.join(', ')} · Related events (context only): {impact.related_events.join(', ') || 'none'}
      </p>
    </div>
  )
}

function ClaimView({
  claim,
  evidence,
  marker,
}: {
  claim: BriefingClaim
  evidence: Record<string, string>
  marker: string
}) {
  const text = evidence[claim.citation.evidence_id] ?? ''
  const before = text.slice(Math.max(0, claim.citation.start - 90), claim.citation.start)
  const after = text.slice(claim.citation.end, claim.citation.end + 90)
  return (
    <li className="flex gap-3">
      <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">
        {marker}
      </span>
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="text-[14px] leading-relaxed text-slate-900">{claim.text}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          {claim.evidence_ids.map((evidenceId) => (
            <Pill key={evidenceId} text={evidenceId} tone="indigo" />
          ))}
          <span className="font-mono text-[11px] text-slate-400">
            span {claim.citation.evidence_id}[{claim.citation.start}:{claim.citation.end}]
          </span>
        </div>
        <p className="rounded-lg border-l-2 border-amber-400 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
          {before && '…'}
          {before}
          <mark className="rounded bg-amber-200/70 px-0.5 text-slate-900">{text.slice(claim.citation.start, claim.citation.end)}</mark>
          {after}
          {after && '…'}
        </p>
      </div>
    </li>
  )
}

export function BriefingView({
  draft,
  retrieval,
  runMode,
}: {
  draft: ScribeDraft | null
  retrieval: GuidelineRetrieval | null
  runMode: string
}) {
  if (!draft) {
    return <Empty text={runMode === 'validate_only' ? 'Not applicable: this was a validate-only run.' : 'No briefing yet.'} />
  }
  const evidence = Object.fromEntries((retrieval?.items ?? []).map((item) => [item.evidence_id, item.excerpt]))
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Pill text={draft.status === 'drafted' ? 'Drafted · QA passed' : 'Withheld'} tone={draft.status === 'drafted' ? 'green' : 'red'} />
        {draft.qa && <span className="text-xs text-slate-500">{draft.qa.attempts.length} QA attempt(s)</span>}
        <span className="text-xs text-slate-500">· {draft.evidence_ids.length} evidence source(s) cited</span>
      </div>
      {draft.banner && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm font-semibold text-amber-900">{draft.banner}</div>
      )}
      <div className={`rounded-xl border p-4 ${draft.status === 'drafted' ? 'border-brand-100 bg-brand-50/40' : 'border-orange-200 bg-orange-50/60'}`}>
        <div className="label mb-1">Summary</div>
        <p className="text-[15px] leading-relaxed text-slate-900">{draft.summary}</p>
      </div>
      {draft.summary_citation && (
        <ul>
          <ClaimView
            marker="S"
            claim={{ text: 'Citation for the summary', evidence_ids: draft.summary_evidence_ids, citation: draft.summary_citation }}
            evidence={evidence}
          />
        </ul>
      )}
      {draft.statements.length > 0 && (
        <div>
          <div className="label mb-2">Statements</div>
          <ol className="space-y-4">
            {draft.statements.map((claim, index) => (
              <ClaimView key={index} marker={String(index + 1)} claim={claim} evidence={evidence} />
            ))}
          </ol>
        </div>
      )}
      {draft.required_actions.length > 0 && (
        <div>
          <div className="label mb-2">Required actions</div>
          <ol className="space-y-4">
            {draft.required_actions.map((claim, index) => (
              <ClaimView key={index} marker={`A${index + 1}`} claim={claim} evidence={evidence} />
            ))}
          </ol>
        </div>
      )}
      {draft.unresolved_items.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
          <div className="label mb-2">Unresolved · open questions</div>
          <ul className="list-disc space-y-1 pl-5 text-slate-700">
            {draft.unresolved_items.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {draft.qa && (
        <div>
          <div className="label mb-2">Quality review</div>
          <QaAttemptsView attempts={draft.qa.attempts} />
        </div>
      )}
    </div>
  )
}

export function QaAttemptsView({ attempts }: { attempts: QaAttempt[] }) {
  if (attempts.length === 0) return <Empty text="No QA rejections." />
  return (
    <div className="space-y-2">
      {attempts.map((attempt) => (
        <div key={attempt.attempt} className="rounded-lg border border-slate-200 p-3">
          <div className="flex items-center gap-2 text-sm font-medium">
            QA attempt {attempt.attempt}
            <Pill text={attempt.passed ? 'passed' : 'rejected'} tone={attempt.passed ? 'green' : 'red'} />
          </div>
          {attempt.issues.length > 0 && (
            <ul className="mt-2 space-y-2 text-xs text-slate-700">
              {attempt.issues.map((issue, index) => (
                <li key={index} className="rounded-md bg-slate-50 p-2">
                  <div>
                    <span className="font-mono text-red-700">{issue.code}</span> · {issue.message}
                  </div>
                  {issue.claim_text && (
                    <div className="mt-1.5 space-y-0.5 border-l-2 border-slate-300 pl-2 text-slate-600">
                      <div>
                        <span className="font-semibold">Claim judged:</span> {issue.claim_text}
                      </div>
                      <div>
                        <span className="font-semibold">Its quote:</span> “{issue.supporting_quote}”
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  )
}

export function ReviewsView({ reviews, rejections }: { reviews: Review[]; rejections: QaAttempt[] }) {
  return (
    <div className="space-y-4 text-sm">
      <div>
        <div className="mb-2 font-medium">Human reviews</div>
        {reviews.length === 0 ? (
          <Empty text="No human reviews." />
        ) : (
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="table-head">Kind</th>
                <th className="table-head">Decision</th>
                <th className="table-head">Reviewer</th>
                <th className="table-head">Reply</th>
                <th className="table-head">Classification reason</th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((review) => (
                <tr key={review.decided_at}>
                  <td className="table-cell">{review.kind}</td>
                  <td className="table-cell">
                    <Pill
                      text={review.decision + (review.product_id ? ` · ${review.product_id}` : '')}
                      tone={review.decision === 'confirm' ? 'green' : review.decision === 'deny' ? 'red' : 'amber'}
                    />
                  </td>
                  <td className="table-cell">{review.reviewer}</td>
                  <td className="table-cell">{review.response}</td>
                  <td className="table-cell">{review.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div>
        <div className="mb-2 font-medium">QA rejections</div>
        <QaAttemptsView attempts={rejections} />
      </div>
    </div>
  )
}

export function TraceView({
  trace,
  recovered,
}: {
  trace: TraceEntry[]
  recovered: { node: string; error: string; at: string }[]
}) {
  if (trace.length === 0) return <Empty text="No steps yet." />
  return (
    <div className="space-y-3">
    {recovered.length > 0 && (
      <div className="rounded border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
        <div className="mb-1 font-semibold">Failed attempts before recovery</div>
        {recovered.map((item, index) => (
          <p key={index} className="font-mono">
            {new Date(item.at).toLocaleTimeString()} · {item.node}: {item.error}
          </p>
        ))}
      </div>
    )}
    <p className="text-xs text-slate-500">
      Started and checkpointed times come from the checkpoints around each step; latency is measured inside the step.
    </p>
    <div className="overflow-x-auto">
    <table className="w-full min-w-[900px] border-collapse">
      <thead>
        <tr>
          <th className="table-head">#</th>
          <th className="table-head">Step</th>
          <th className="table-head">Status</th>
          <th className="table-head">Detail</th>
          <th className="table-head">References</th>
          <th className="table-head">Started</th>
          <th className="table-head">Checkpointed</th>
          <th className="table-head">Retries</th>
          <th className="table-head">Latency</th>
          <th className="table-head">Tokens in / out / cached</th>
          <th className="table-head">Cost</th>
        </tr>
      </thead>
      <tbody>
        {trace.map((entry, index) => (
          <tr key={index}>
            <td className="table-cell text-xs text-slate-500">{index + 1}</td>
            <td className="table-cell">
              <span className="font-mono text-xs">{entry.node}</span>{' '}
              <Pill text={entry.kind} tone={entry.kind === 'llm' ? 'indigo' : 'slate'} />
            </td>
            <td className="table-cell">
              <Pill text={entry.status} tone={entry.status === 'succeeded' ? 'green' : 'red'} />
            </td>
            <td className="table-cell text-xs">
              {entry.kind === 'llm'
                ? entry.tool_calls.length > 0
                  ? `calls ${entry.tool_calls.join(', ')}`
                  : 'no tool call (stops)'
                : entry.message}
            </td>
            <td className="table-cell font-mono text-[11px]">{entry.kind === 'tool' ? entry.references.join(', ') || '—' : '—'}</td>
            <td className="table-cell whitespace-nowrap text-xs">{entry.started_at ? new Date(entry.started_at).toLocaleTimeString() : '—'}</td>
            <td className="table-cell whitespace-nowrap text-xs">{entry.ended_at ? new Date(entry.ended_at).toLocaleTimeString() : '—'}</td>
            <td className="table-cell text-xs">{entry.retry_count > 0 ? <Pill text={`${entry.retry_count}`} tone="amber" /> : '0'}</td>
            <td className="table-cell text-xs">{entry.latency_ms !== null ? `${entry.latency_ms} ms` : '—'}</td>
            <td className="table-cell text-xs">
              {entry.usage.input_tokens} / {entry.usage.output_tokens} / {entry.usage.cache_read_tokens}
            </td>
            <td className="table-cell text-xs">${entry.usage.cost_usd.toFixed(4)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
    </div>
  )
}

export function HistoryView({ workflowId, refreshKey }: { workflowId: string; refreshKey: string }) {
  const [history, setHistory] = useState<WorkflowHistory | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.history(workflowId).then(setHistory).catch((reason) => setError(String(reason)))
  }, [workflowId, refreshKey])

  if (error) return <p className="text-sm text-red-600">{error}</p>
  if (!history) return <Empty text="Loading checkpoints…" />
  return (
    <div className="space-y-2">
      <p className="text-sm text-slate-600">{history.checkpoint_count} SQLite checkpoints.</p>
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Step</th>
            <th className="table-head">Created</th>
            <th className="table-head">Next</th>
            <th className="table-head">Completed tools</th>
            <th className="table-head">Flags</th>
          </tr>
        </thead>
        <tbody>
          {history.checkpoints.map((checkpoint) => (
            <tr key={checkpoint.checkpoint_id}>
              <td className="table-cell text-xs">{checkpoint.step}</td>
              <td className="table-cell text-xs">{new Date(checkpoint.created_at).toLocaleTimeString()}</td>
              <td className="table-cell font-mono text-xs">{checkpoint.next_nodes.join(', ') || '—'}</td>
              <td className="table-cell text-xs">{checkpoint.completed_steps.join(', ')}</td>
              <td className="table-cell space-x-1">
                {checkpoint.awaiting_human_review && <Pill text="awaiting review" tone="amber" />}
                {checkpoint.failed_steps.length > 0 && <Pill text={`failed: ${checkpoint.failed_steps.join(', ')}`} tone="red" />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
