import { useState } from 'react'
import UploadBox from './UploadBox.jsx'
import FileList from './FileList.jsx'
import ChatPanel from './ChatPanel.jsx'
import KnowledgeBasePanel from './KnowledgeBasePanel.jsx'
import StatusPanel from './StatusPanel.jsx'
import { useFiles } from '../hooks/useFiles.js'
import { useChat } from '../hooks/useChat.js'
import { FILE_STATUS } from '../types'

export default function ChatPage() {
  const { files, selected, selectedIds, toggleSelected, selectAll, clearSelection, upload, remove, loading } = useFiles()
  const { messages, ask, stop, busy, clear, newChat, switchChat, sessions, activeSessionId } = useChat()
  const [providerMode, setProviderMode] = useState('auto')
  const [model, setModel] = useState('auto')
  const [dateFilter, setDateFilter] = useState(() => localStorage.getItem('incidentDateFilter') || 'all')
  const changeDateFilter = (value) => {
    setDateFilter(value)
    localStorage.setItem('incidentDateFilter', value)
  }
  const [statusRefresh, setStatusRefresh] = useState(0)
  // A build completion re-freshes the status panel.
  const refreshStatusForBuild = () => setStatusRefresh((n) => n + 1)

  return (
    <div className="page chat-page">
      <div className="chat-tabs-bar">
        <div className="chat-tabs">
          {sessions.map((session) => (
            <button
              key={session.id}
              className={`chat-tab ${session.id === activeSessionId ? 'active' : ''}`}
              onClick={() => switchChat(session.id)}
            >
              {session.title}
            </button>
          ))}
        </div>
        <button className="new-chat-btn" onClick={newChat}>+ چت جدید</button>
      </div>

      <div className="chat-page-body">
        <section className="panel chat-panel-wrap">
          <ChatPanel
            selected={selected}
            allFileCount={files.filter((f) => f.status === FILE_STATUS.READY).length}
            busy={busy}
            onAsk={ask}
            onStop={stop}
            messages={messages}
            onClear={clear}
            providerMode={providerMode}
            onProviderModeChange={setProviderMode}
            model={model}
            onModelChange={setModel}
            dateFilter={dateFilter}
            onDateFilterChange={changeDateFilter}
          />
        </section>

        <aside className="control-column">
          <StatusPanel refreshKey={statusRefresh} />

          <KnowledgeBasePanel onFinished={refreshStatusForBuild} />

          <section className="panel">
            <h2 className="panel-title">آپلود فایل</h2>
            <UploadBox onUpload={upload} busy={loading} />
          </section>

          <section className="panel">
            <h2 className="panel-title">فایل‌های آپلودشده</h2>
            <FileList
              files={files}
              selectedIds={selectedIds}
              onToggle={toggleSelected}
              onSelectAll={selectAll}
              onClear={clearSelection}
              onDelete={remove}
            />
          </section>
        </aside>
      </div>
    </div>
  )
}
