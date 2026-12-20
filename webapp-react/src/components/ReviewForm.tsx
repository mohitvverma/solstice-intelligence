import type React from 'react'
import { useState } from 'react'
import { AlertTriangle, ClipboardCheck, Loader2, MessageCircleQuestion, Scale, Send, UserCheck } from 'lucide-react'
import { useWorkflowStore } from '../store/workflowStore'
import type { PendingReview, ReviewReply, WorkflowState } from '../types/api.types'
import { Pill } from './StatusBadge'

const reviewerStorageKey = 'solstice.reviewer'

function Section({ title, icon, children }: { title: string; icon?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h3 className="label mb-2 flex items-center gap-1.5">
        {icon}
        {title}
      </h3>
      {children}
    </section>
  )
}

function ImpactChips({ state }: { state: WorkflowState }) {
  const impact = state.impact_assessment
  if (!impact) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Pill text={`${impact.impact_level} impact`} tone={impact.impact_level === 'high' ? 'red' : impact.impact_level === 'medium' ? 'amber' : 'slate'} />
      <Pill text={impact.impact_type} tone="indigo" />
      <Pill text={`confidence ${impact.confidence.toFixed(2)}`} />
      {impact.affected_registration_ids.map((registration) => (
        <Pill key={registration} text={registration} tone="green" />
      ))}
    </div>
  )
}

function ImpactBasis({ state }: { state: WorkflowState }) {
  const impact = state.impact_assessment
  if (!impact) return null
  const advisories = state.validation?.advisories ?? []
  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1 text-xs font-semibold text-slate-700">Why this level and type</div>
        <p className="text-[13px] leading-relaxed text-slate-700">{impact.rationale}</p>
      </div>
      {impact.ctd_sections.length > 0 && (
        <div className="overflow-hidden rounded-lg border border-slate-200">
          <table className="w-full border-collapse bg-white">
            <thead>
              <tr>
                <th className="table-head">CTD</th>
                <th className="table-head">Why it is affected</th>
                <th className="table-head">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {impact.ctd_sections.map((mapping) => (
                <tr key={mapping.section}>
                  <td className="table-cell whitespace-nowrap font-mono text-xs font-semibold">
                    {mapping.section}
                    <div className="font-sans text-[11px] font-normal text-slate-500">conf. {mapping.confidence.toFixed(2)}</div>
                  </td>
                  <td className="table-cell text-[13px]">{mapping.rationale}</td>
                  <td className="table-cell">
                    <div className="flex flex-wrap gap-1">
                      {mapping.evidence_ids.map((evidenceId) => (
                        <Pill key={evidenceId} text={evidenceId} tone="indigo" />
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {impact.recommended_actions.length > 0 && (
          <div>
            <div className="mb-1 text-xs font-semibold text-slate-700">Recommended actions</div>
            <ul className="list-disc space-y-1 pl-4 text-[13px] leading-snug text-slate-700">
              {impact.recommended_actions.map((action, index) => (
                <li key={index}>{action}</li>
              ))}
            </ul>
          </div>
        )}
        {impact.unresolved.length > 0 && (
          <div>
            <div className="mb-1 text-xs font-semibold text-slate-700">Open items</div>
            <ul className="list-disc space-y-1 pl-4 text-[13px] leading-snug text-slate-700">
              {impact.unresolved.map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {advisories.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-white p-2 text-[13px] text-amber-900">
          <span className="font-semibold">Validation advisories: </span>
          {advisories.map((item) => `${item.code} (${item.field}): ${item.message}`).join(' · ')}
        </div>
      )}
    </div>
  )
}

function ProductBasis({ state, review }: { state: WorkflowState; review: PendingReview }) {
  const resolution = state.product_resolution
  const candidateIds = new Set(review.candidates.map((candidate) => candidate.product_id))
  const judged = (resolution?.candidates ?? []).filter((candidate) => candidateIds.has(candidate.product_id))
  return (
    <div className="space-y-2">
      {resolution && <p className="text-[13px] leading-relaxed text-slate-700">{resolution.rationale}</p>}
      <div className="overflow-hidden rounded-lg border border-slate-200">
        <table className="w-full border-collapse bg-white">
          <thead>
            <tr>
              <th className="table-head">Candidate</th>
              <th className="table-head">Matches</th>
              <th className="table-head">Conflicts</th>
              <th className="table-head">Not stated by the event</th>
            </tr>
          </thead>
          <tbody>
            {review.candidates.flatMap((candidate) => {
              const judgement = judged.find((item) => item.product_id === candidate.product_id)
              return [
                <tr key={candidate.product_id} className="[&>td]:border-b-0">
                  <td className="table-cell">
                    <div className="font-mono text-xs font-semibold">{candidate.product_id}</div>
                    <div className="text-[13px]">
                      {candidate.brand_name} {candidate.strength} {candidate.dosage_form}
                    </div>
                    <div className="text-[11px] text-slate-500">{candidate.active_ingredient}</div>
                  </td>
                  <td className="table-cell text-[13px]">{judgement?.matched_attributes.join(', ') || '—'}</td>
                  <td className="table-cell text-[13px]">
                    {judgement ? judgement.mismatched_attributes.join(', ') || <span className="text-emerald-700">no conflict</span> : '—'}
                  </td>
                  <td className="table-cell text-[13px]">
                    {judgement?.unstated_attributes === undefined ? (
                      <span className="text-slate-400">not recorded</span>
                    ) : judgement.unstated_attributes.length ? (
                      <span className="font-medium text-amber-800">{judgement.unstated_attributes.join(', ')}</span>
                    ) : (
                      <span className="text-slate-400">all stated</span>
                    )}
                  </td>
                </tr>,
                <tr key={`${candidate.product_id}-why`}>
                  <td colSpan={4} className="table-cell pt-0 text-[12px] text-slate-500">
                    {judgement?.rationale ?? 'No judgement recorded for this candidate.'}
                  </td>
                </tr>,
              ]
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function ReviewForm({
  review,
  state,
  busy,
  error,
  onSubmit,
}: {
  review: PendingReview
  state: WorkflowState
  busy: boolean
  error: string | null
  onSubmit: (reply: ReviewReply) => void
}) {
  const uiConfig = useWorkflowStore((s) => s.uiConfig)
  const [reviewer, setReviewer] = useState(() => window.localStorage.getItem(reviewerStorageKey) ?? '')
  const [response, setResponse] = useState('')
  const replyLimit = uiConfig?.reply_max_length
  const reviewerLimit = uiConfig?.reviewer_max_length
  const reviewerInvalid =
    reviewer.trim() !== '' && uiConfig !== null && !new RegExp(uiConfig.reviewer_pattern).test(reviewer.trim())
  const canSend = !busy && reviewer.trim() !== '' && !reviewerInvalid && response.trim() !== ''
  const points = review.points_to_check ?? []

  const submit = () => {
    window.localStorage.setItem(reviewerStorageKey, reviewer.trim())
    onSubmit({ review_id: review.review_id, reviewer: reviewer.trim(), response: response.trim() })
  }

  return (
    <div className="card overflow-hidden border-amber-300 p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-200 bg-amber-50 px-5 py-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
          <UserCheck size={17} />
          Human review needed · {review.kind === 'product_resolution' ? 'which product does this event apply to?' : 'approve the impact assessment?'}
        </div>
        {review.kind === 'impact_approval' ? (
          <ImpactChips state={state} />
        ) : (
          <span className="text-xs text-amber-800">{review.candidates.length} candidate products</span>
        )}
      </div>
      {review.clarification && (
        <div className="flex gap-2.5 border-b border-amber-200 bg-amber-100/60 px-5 py-3">
          <MessageCircleQuestion size={18} className="mt-0.5 shrink-0 text-amber-700" />
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-amber-800">Follow-up · your last reply left this open</div>
            <p className="mt-0.5 text-sm leading-relaxed text-amber-950">{review.clarification}</p>
          </div>
        </div>
      )}
      <div className="grid gap-4 bg-slate-50/70 px-5 py-4 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-2">
          <Section title="What to judge" icon={<Scale size={13} />}>
            <p className="text-[14px] leading-relaxed text-slate-800">{review.summary}</p>
          </Section>
          {points.length > 0 && (
            <Section title="Check before you decide" icon={<ClipboardCheck size={13} />}>
              <ol className="space-y-2.5">
                {points.map((point, index) => (
                  <li key={index} className="flex gap-2.5 text-[13px] leading-snug text-slate-800">
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-amber-100 text-[11px] font-semibold text-amber-800">
                      {index + 1}
                    </span>
                    <span>{point}</span>
                  </li>
                ))}
              </ol>
            </Section>
          )}
        </div>
        <div className="min-w-0 lg:col-span-3">
          <Section title={review.kind === 'impact_approval' ? 'Recorded assessment' : 'Candidate products'}>
            {review.kind === 'impact_approval' ? <ImpactBasis state={state} /> : <ProductBasis state={state} review={review} />}
          </Section>
        </div>
      </div>
      <div className="border-t border-amber-200 bg-white px-5 py-4">
        <div className="label mb-1">Your decision</div>
        <p className="mb-3 text-[15px] font-medium text-slate-900">{review.question}</p>
        <div className="grid grid-cols-4 gap-3">
          <label className="col-span-1 text-xs text-slate-600">
            Reviewer
            <input
              className="input mt-1"
              value={reviewer}
              maxLength={reviewerLimit}
              onChange={(event) => setReviewer(event.target.value)}
              placeholder="Your name or ID"
              aria-invalid={reviewerInvalid}
            />
            {reviewerInvalid && <span className="mt-1 block text-[11px] text-red-600">{uiConfig?.reviewer_rule}</span>}
          </label>
          <label className="col-span-3 text-xs text-slate-600">
            <span className="flex justify-between">
              <span>Reply</span>
              {replyLimit !== undefined && (
                <span className={response.length > replyLimit * 0.9 ? 'text-amber-700' : ''}>
                  {response.length}/{replyLimit}
                </span>
              )}
            </span>
            <textarea
              className="input mt-1 min-h-[42px] resize-y"
              rows={2}
              value={response}
              maxLength={replyLimit}
              onChange={(event) => setResponse(event.target.value)}
              placeholder={
                review.kind === 'product_resolution'
                  ? 'e.g. "It is the 20 mg tablet" or "Reject this event"'
                  : 'e.g. "Approved, draft the briefing" or "I reject this assessment"'
              }
            />
          </label>
        </div>
        {error && (
          <p className="mt-2 flex items-start gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-sm text-red-700">
            <AlertTriangle size={15} className="mt-0.5 shrink-0" /> {error}
          </p>
        )}
        <button className="btn-primary mt-3" disabled={!canSend} onClick={submit}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
          Send reply and resume
        </button>
      </div>
    </div>
  )
}
