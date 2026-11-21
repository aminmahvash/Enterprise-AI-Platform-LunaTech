import { useEffect, useRef, useState } from 'react'
import AppSidebar from './AppSidebar.jsx'
import ChatPanel from './ChatPanel.jsx'
import FilterPanel from './FilterPanel.jsx'
import ModelPanel from './ModelPanel.jsx'
import FilesPanel from './FilesPanel.jsx'
import KbPanel from './KbPanel.jsx'
import SourceDetail from './SourceDetail.jsx'
import { useFiles } from '../hooks/useFiles.js'
import { useChat } from '../hooks/useChat.js'
import { selectionKey } from '../utils/selection.js'
import { FILE_STATUS } from '../types'

const DETAIL_TABS = [
  { id: 'filters', label: 'فیلترها' },
  { id: 'sources', label: 'منابع' },
  { id: 'files', label: 'فایل‌ها' },
  { id: 'kb', label: 'پایگاه دانش' },
  { id: 'model', label: 'مدل' },
]

export default function ChatPage({ sidebarCollapsed, onToggleSidebar }) {
  const {
    files, selected, selectedIds, toggleSelected, selectAll, clearSelection,
    upload, uploads, dismissUpload, remove, loading, loadError,
  } = useFiles()
  const {
    messages, ask, stop, busy, clear, newChat, switchChat, deleteChat,
    sessions, activeSessionId,
  } = useChat()
  const [providerMode, setProviderMode] = useState('auto')
  const [model, setModel] = useState('auto')
  const [dateFilter, setDateFilter] = useState(() => localStorage.getItem('incidentDateFilter') || 'all')
  const [detailOpen, setDetailOpen] = useState(false)
  const [detailTab, setDetailTab] = useState('filters')
  const [selectedSource, setSelectedSource] = useState(null)
  // A selected source belongs to exactly one turn context (turn count +
  // conversation + active filter). Any change invalidates the previous
  // selection: a new turn (new count covers customer/domain changes and
  // empty lists too), a conversation switch/clear, or a filter change must
  // never leave a stale source presented as the new result. Token-level
  // message updates do not change the count, so reading a source detail
  // mid-stream is not yanked away.
  const selectionKeyRef = useRef(null)
  useEffect(() => {
    const key = selectionKey({ messageCount: messages.length, sessionId: activeSessionId, dateFilter })
    if (selectionKeyRef.current !== null && selectionKeyRef.current !== key) {
      setSelectedSource(null)
    }
    selectionKeyRef.current = key
  }, [messages.length, activeSessionId, dateFilter])

  const changeDateFilter = (value) => {
    setDateFilter(value)
    localStorage.setItem('incidentDateFilter', value)
  }

  const openDetail = (tab) => {
    setDetailTab(tab)
    setDetailOpen(true)
  }

  const openSource = (source, index) => {
    setSelectedSource({ source, index })
    setDetailTab('sources')
    setDetailOpen(true)
  }

  const readyCount = files.filter((f) => f.status === FILE_STATUS.READY).length

  return (
    <div className="crm-layout">
      <AppSidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={onToggleSidebar}
        sessions={sessions}
        activeSessionId={activeSessionId}
        onNewChat={newChat}
        onSwitchChat={switchChat}
        onDeleteChat={deleteChat}
        detailTab={detailTab}
        onOpenDetail={openDetail}
      />

      <section className="chat-column">
        <ChatPanel
          selected={selected}
          allFileCount={readyCount}
          busy={busy}
          onAsk={ask}
          onStop={stop}
          messages={messages}
          onClear={clear}
          providerMode={providerMode}
          model={model}
          dateFilter={dateFilter}
          onOpenDetail={openDetail}
          detailOpen={detailOpen}
          onSelectSource={openSource}
        />
      </section>

      {detailOpen && (
        <div className="drawer-backdrop" onClick={() => setDetailOpen(false)} aria-hidden="true" />
      )}
      <aside className={`detail-drawer ${detailOpen ? 'open' : ''}`} aria-label="پنل جزئیات">
        <div className="detail-tabs" role="tablist">
          {DETAIL_TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={detailTab === t.id}
              className={`detail-tab ${detailTab === t.id ? 'active' : ''}`}
              onClick={() => setDetailTab(t.id)}
            >
              {t.label}
            </button>
          ))}
          <button type="button" className="link-btn detail-close" onClick={() => setDetailOpen(false)}>بستن ✕</button>
        </div>
        <div className="detail-body">
          {detailTab === 'filters' && (
            <FilterPanel
              dateFilter={dateFilter}
              onChange={changeDateFilter}
              fileCount={selected.filter((f) => f.kind === 'text').length}
            />
          )}
          {detailTab === 'model' && (
            <ModelPanel
              providerMode={providerMode}
              onProviderModeChange={setProviderMode}
              model={model}
              onModelChange={setModel}
            />
          )}
          {detailTab === 'files' && (
            <FilesPanel
              files={files}
              selectedIds={selectedIds}
              onToggle={toggleSelected}
              onSelectAll={selectAll}
              onClear={clearSelection}
              onUpload={upload}
              uploads={uploads}
              onDismissUpload={dismissUpload}
              onDelete={remove}
              loading={loading}
              loadError={loadError}
            />
          )}
          {detailTab === 'kb' && <KbPanel />}
          {detailTab === 'sources' && (
            selectedSource ? (
              <SourceDetail
                source={selectedSource.source}
                index={selectedSource.index}
                onClose={() => setSelectedSource(null)}
              />
            ) : (
              <SourceDetail source={null} index={null} onClose={null} />
            )
          )}
        </div>
      </aside>
    </div>
  )
}
