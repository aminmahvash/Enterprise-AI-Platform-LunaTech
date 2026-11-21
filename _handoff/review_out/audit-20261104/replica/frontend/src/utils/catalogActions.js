// Explicit human confirmation reviews the visible structured choices, then
// publishes against a fresh server generation. It never grants SQL access.
export async function reviewAndPublishIncident(request, draft, changes) {
  if (!draft || draft.entity !== 'incident') throw new Error('این موجودیت در این نسخه فقط پیش‌نویس می‌شود.')
  await request('review', { draft_id: draft.id, revision: draft.revision, changes })
  const current = await request('state')
  const reviewed = current.drafts?.[draft.id]
  if (!reviewed?.reviewed || reviewed.entity !== 'incident') throw new Error('بازبینی تأیید نشد؛ نسخه فعال تغییر نکرد.')
  return request('publish', { generation: current.generation, draft_id: draft.id })
}
