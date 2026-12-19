import { useState } from 'react'
import { Loader2, Send, UserCheck } from 'lucide-react'
import type { PendingReview } from '../types/api.types'

export function ReviewForm({
  review,
  busy,
  onSubmit,
}: {
  review: PendingReview
  busy: boolean
  onSubmit: (reply: { reviewer: string; response: string }) => void
}) {
  const [reviewer, setReviewer] = useState('reg.lead')
  const [response, setResponse] = useState('')

  return (
    <div className="card border-amber-300 bg-amber-50">
      <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-amber-900">
        <UserCheck size={16} />
        Human review needed · {review.kind === 'product_resolution' ? 'which product?' : 'approve the impact assessment?'}
      </div>
      <p className="text-sm text-slate-800">{review.summary}</p>
      <p className="mt-2 text-sm font-medium text-slate-900">{review.question}</p>
      {review.clarification && (
        <p className="mt-2 rounded bg-white px-2 py-1 text-sm text-amber-800">{review.clarification}</p>
      )}
      {review.candidates.length > 0 && (
        <table className="mt-3 w-full border-collapse bg-white">
          <thead>
            <tr>
              <th className="table-head">Product</th>
              <th className="table-head">Brand</th>
              <th className="table-head">Ingredient</th>
              <th className="table-head">Strength</th>
              <th className="table-head">Form</th>
            </tr>
          </thead>
          <tbody>
            {review.candidates.map((candidate) => (
              <tr key={candidate.product_id}>
                <td className="table-cell font-mono text-xs">{candidate.product_id}</td>
                <td className="table-cell">{candidate.brand_name}</td>
                <td className="table-cell">{candidate.active_ingredient}</td>
                <td className="table-cell">{candidate.strength}</td>
                <td className="table-cell">{candidate.dosage_form}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="mt-3 grid grid-cols-4 gap-2">
        <input className="input col-span-1" value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="Reviewer" />
        <input
          className="input col-span-3"
          value={response}
          onChange={(event) => setResponse(event.target.value)}
          placeholder={
            review.kind === 'product_resolution'
              ? 'e.g. "It is the 20 mg tablet" or "Reject this event"'
              : 'e.g. "Approved, draft the briefing" or "I reject this assessment"'
          }
        />
      </div>
      <button
        className="btn-primary mt-3"
        disabled={busy || !reviewer.trim() || !response.trim()}
        onClick={() => onSubmit({ reviewer: reviewer.trim(), response: response.trim() })}
      >
        {busy ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
        Send reply and resume
      </button>
    </div>
  )
}
