import { useEffect, useRef, useState } from 'react'
import AppSidebar from './AppSidebar.jsx'
import Icon from './Icon.jsx'
import ChatPanel from './ChatPanel.jsx'
import DashboardPanel from './DashboardPanel.jsx'
import FilterPanel from './FilterPanel.jsx'
import ModelPanel from './ModelPanel.jsx'
import OwnerModelPanel from './OwnerModelPanel.jsx'
import FilesPanel from './FilesPanel.jsx'
import SourceDetail from './SourceDetail.jsx'
import CatalogAdminPanel from './CatalogAdminPanel.jsx'
import SchemaBuilderPanel from './SchemaBuilderPanel.jsx'
import { useFiles } from '../hooks/useFiles.js'
import { useChat } from '../hooks/useChat.js'
import { selectionKey } from '../utils/selection.js'
import { FILE_STATUS } from '../types'
import { listModels, localPilotInfo, readUiInfo } from '../services/api'
import { readModelSelection, saveModelSelection, modelSelectionWarning } from '../utils/modelSelection.js'

const DETAIL_TABS = [
  { id: 'filters', label: 'فیلترها' },
  { id: 'sources', label: 'منابع' },
  { id: 'files', label: 'فایل‌ها' },
  { id: 'env', label: 'اطلاعات محیط' },
  { id: 'catalog', label: 'کاتالوگ ادمین' },
  { id: 'schema', label: 'مدیریت اسکیما' },
]

export default function ChatPage({ sidebarCollapsed, onToggleSidebar }) {
  const [pilotInfo, setPilotInfo] = useState(null)
  const [activeWorkspace, setActiveWorkspace] = useState("chat")
  const [sampleGroups, setSampleGroups] = useState([])
  const [openSection, setOpenSection] = useState(null)
  const [uiInfo, setUiInfo] = useState(null)
  const submitSample = useRef(null)

  useEffect(() => {
    const refresh = () => readUiInfo().then(setUiInfo).catch(() => setUiInfo(null))
    window.addEventListener('schema-version-changed', refresh)
    return () => window.removeEventListener('schema-version-changed', refresh)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetch('/config/sample_questions.json', { cache: 'no-cache', signal: controller.signal })
      .then(response => response.ok ? response.json() : [])
      .then(groups => setSampleGroups(Array.isArray(groups) ? groups.filter(group =>
        typeof group?.label === 'string' && Array.isArray(group.questions)
        && group.questions.every(question => typeof question === 'string' && question.trim())) : []))
      .catch(() => {})
    return () => controller.abort()
  }, [])
  const {
    files, selected, selectedIds, toggleSelected, selectAll, clearSelection,
    upload, uploads, dismissUpload, remove, loading, loadError, authError: filesAuthError,
  } = useFiles()
  const {
    messages, ask, stop, busy, canStop, clear, newChat, switchChat, deleteChat,
    serverSessions, activeSessionId, authError: chatAuthError,
  } = useChat()
  useEffect(() => {
    if (busy || !pilotInfo?.owner_session) return
    let alive = true
    readUiInfo().then(info => { if (alive) setUiInfo(info) }).catch(() => { if (alive) setUiInfo(null) })
    return () => { alive = false }
  }, [busy, pilotInfo])

  const initialSelection = useRef(readModelSelection(localStorage))
  const selectionRevision = useRef(0)
  const [providerMode, setProviderMode] = useState(initialSelection.current.provider)
  const [model, setModel] = useState(initialSelection.current.model)
  const [availableModels, setAvailableModels] = useState([])
  const [modelsStatus, setModelsStatus] = useState('loading')
  const [dateFilter, setDateFilter] = useState(() => localStorage.getItem('incidentDateFilter') || 'all')
  const modelWarning = modelSelectionWarning(providerMode, model, availableModels, modelsStatus)
  const changeModel = (nextModel) => {
    if (nextModel !== model) void stop()
    selectionRevision.current += 1
    setModel(nextModel)
    saveModelSelection(localStorage, providerMode, nextModel)
  }
  const changeProvider = (nextProvider) => {
    if (nextProvider !== providerMode) void stop()
    selectionRevision.current += 1
    setProviderMode(nextProvider)
    saveModelSelection(localStorage, nextProvider, model)
  }
  const refreshModels = async () => {
    const data = await listModels()
    setAvailableModels(data.models || [])
    setModelsStatus('ready')
  }
  const activateConnection = (nextProvider, nextModel, profileId) => {
    if ((nextProvider || 'local') !== providerMode || nextModel !== model) void stop()
    selectionRevision.current += 1
    const p = nextProvider || 'local'
    setProviderMode(p); setModel(nextModel)
    saveModelSelection(localStorage, p, nextModel)
  }
  useEffect(() => {
    let alive = true
    listModels().then((data) => {
      if (!alive) return
      setAvailableModels(data.models || [])
      setModelsStatus('ready')
    }).catch(() => { if (alive) setModelsStatus('error') })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    let alive = true
    localPilotInfo().then((info) => {
      if (!alive || !(info?.mock_mode || info?.local_test)) return
      setPilotInfo(info)
      if (!info.owner_session) setDateFilter('all')
      if (info.owner_session) {
        if (info.model_choices) {
          setAvailableModels(info.model_choices)
          setModelsStatus('ready')
        }
        const saved = readModelSelection(localStorage)
        const choices = info.model_choices || []
        const isValidChoice = choices.some(
          (c) => c.provider === saved.provider && (c.model === saved.model || c.id === saved.model)
        )
        if (!isValidChoice) {
          const defaultProv = info.provider || 'local'
          const defaultMod = info.model || 'qwen2.5:14B'
          setProviderMode(defaultProv)
          setModel(defaultMod)
          saveModelSelection(localStorage, defaultProv, defaultMod)
        } else {
          setProviderMode(saved.provider)
          setModel(saved.model)
        }
        return
      }
      if (info.local_test && selectionRevision.current === 0 && !localStorage.getItem('selectedModel') && info.model) {
        setProviderMode('local')
        setModel(info.model)
        saveModelSelection(localStorage, 'local', info.model)
      }
    }).catch(() => {})
    return () => { alive = false }
  }, [])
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
    if (tab === 'model') {
      if (sidebarCollapsed) onToggleSidebar()
      setOpenSection('model')
      return
    }
    setDetailTab(tab)
    setDetailOpen(true)
  }

  const openSource = (source, index) => {
    setSelectedSource({ source, index })
    setDetailTab('sources')
    setDetailOpen(true)
  }

  const readyCount = files.filter((f) => f.status === FILE_STATUS.READY).length
  const authError = chatAuthError || filesAuthError
  const dashboardTab = pilotInfo?.owner_session === true && pilotInfo?.dashboard_tab === true
  const showDashboard = dashboardTab && activeWorkspace === "dashboard"
  const schemaBuilder = pilotInfo?.owner_session === true && pilotInfo?.schema_builder === true

  return (
    <div className="crm-layout">
      <AppSidebar
        catalogAdmin={pilotInfo?.catalog_admin === true}
        schemaBuilder={schemaBuilder}
        collapsed={sidebarCollapsed}
        onToggleCollapse={onToggleSidebar}
        sessions={serverSessions}
        openSection={openSection}
        onSectionChange={setOpenSection}
        groups={sampleGroups}
        messages={messages}
        info={uiInfo}
        busy={busy}
        onSample={question => submitSample.current?.(question)}
        modelLabel={model}
        modelPanel={pilotInfo?.owner_session
          ? <OwnerModelPanel choices={pilotInfo.model_choices} provider={providerMode} model={model}
              notice={pilotInfo.model_notice} onChange={activateConnection} />
          : <ModelPanel providerMode={providerMode} onProviderModeChange={changeProvider}
              model={model} onModelChange={changeModel} models={availableModels} modelsStatus={modelsStatus}
              onConnectionSaved={refreshModels} onActivateConnection={activateConnection} />}
        activeSessionId={activeSessionId}
        onNewChat={newChat}
        onSwitchChat={switchChat}
        onDeleteChat={deleteChat}
        onOpenDetail={openDetail}
      />

      <section className={dashboardTab ? "chat-column dashboard-workspace" : "chat-column"}>
        {dashboardTab && <div className="dashboard-tabs" role="tablist" aria-label="محیط کاری">
          <button type="button" role="tab" aria-selected={!showDashboard} onClick={() => setActiveWorkspace("chat")}>گفتگو</button>
          <button type="button" role="tab" aria-selected={showDashboard} onClick={() => setActiveWorkspace("dashboard")}>داشبورد</button>
        </div>}
        {showDashboard && <DashboardPanel resultCharts={pilotInfo?.result_chart === true} />}
        {!showDashboard && modelWarning && (
          <div className="auth-notice warn-note" role="alert">
            <strong>توجه در انتخاب مدل:</strong>
            <p>{modelWarning}</p>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => openDetail('model')}>
              تغییر مدل
            </button>
          </div>
        )}
        {!showDashboard && authError && (
          <div className="auth-notice" role="alert">
            <strong>{authError.status === 401 ? 'ورود انجام نشده یا نشست قابل تأیید نیست.' : 'مجوز دسترسی تأیید نشده است.'}</strong>
            {authError.status === 401 ? (
              <>
                <p>روش ورود نهایی این استقرار هنوز انتخاب و متصل نشده است؛ فعلاً مسیر ورود فعالی برای این پنل وجود ندارد. فعال‌سازی ورود باید توسط مدیر سامانه انجام شود.</p>
                <p>شناسهٔ گفتگو، حساب SQL و اجرای مرورگر روی سرور جایگزین احراز هویت نیستند.</p>
              </>
            ) : (
              <p>این عملیات با مجوز یا سیاست فعلی قابل انجام نیست؛ ورود مجدد به‌تنهایی مجوز ایجاد نمی‌کند. جزئیات خطای سرور را به مدیر سامانه ارائه کنید.</p>
            )}
            <details><summary>جزئیات فنی</summary><small>HTTP {authError.status} · {authError.message}</small></details>
          </div>
        )}
        <ChatPanel
          hidden={showDashboard}
          resultCharts={pilotInfo?.result_chart === true}
          ownerPilot={!!pilotInfo?.owner_session}
          schemaBuilder={schemaBuilder}
          starterQuestions={sampleGroups.flatMap(group => group.questions)}
          submitSample={submitSample}
          canStop={canStop}
          connection={authError ? 'unavailable' : modelsStatus}
          build={pilotInfo?.build_id}
          selected={selected}
          allFileCount={readyCount}
          busy={busy}
          onAsk={ask}
          onStop={stop}
          messages={messages}
          onClear={clear}
          providerMode={providerMode}
          model={model}
          modelWarning={modelWarning}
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
          {DETAIL_TABS.filter(t => (t.id !== 'catalog' || pilotInfo?.catalog_admin === true)
            && (t.id !== 'schema' || schemaBuilder)).map((t) => (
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
          <button type="button" className="link-btn detail-close" aria-label="بستن جزئیات" onClick={() => setDetailOpen(false)}><Icon name="close" size={18} /></button>
        </div>
        <div className="detail-body">
          {detailTab === 'catalog' && pilotInfo?.catalog_admin === true && <CatalogAdminPanel />}
          {detailTab === 'schema' && schemaBuilder && <SchemaBuilderPanel provider={providerMode} model={model}
            chatBusy={busy} onSample={question => {
              setDetailOpen(false)
              submitSample.current?.(question)
            }} />}
          {detailTab === 'filters' && (
            <FilterPanel
              ownerPilot={!!pilotInfo?.owner_session}
              dateFilter={dateFilter}
              onChange={changeDateFilter}
              fileCount={selected.filter((f) => f.kind === 'text').length}
            />
          )}
          {detailTab === 'env' && (
            <div className="detail-section">
              <h3 className="detail-title">اطلاعات محیط</h3>
              <div className="env-info-box">
                <div className="env-row">
                  <span className="env-key">نوع محیط:</span>
                  <span className="env-val">{pilotInfo?.mock_mode ? 'محیط آزمایشی محلی (Mock)' : 'تست محلی با هویت سمت سرور'}</span>
                </div>
                <div className="env-row">
                  <span className="env-key">هویت تست:</span>
                  <span className="env-val ltr">{pilotInfo?.owner_session ? 'مالک محلی؛ نشست احرازشدهٔ سرور' : (pilotInfo?.identity || 'local_sql_test_operator')}</span>
                </div>
                <div className="env-row">
                  <span className="env-key">وضعیت اتصال داده:</span>
                  <span className="env-val">
                    {pilotInfo?.data_access_ready
                      ? 'اتصال اجرایی فقط‌خواندنی؛ دسترسی مصوب به رکوردهای منابع و ستون‌های catalog. این حالت مجوزهای کاربری Dynamics را شبیه‌سازی نمی‌کند.'
                      : 'خواندن SQL واقعی مسدود است.'}
                  </span>
                </div>
                <div className="env-row">
                  <span className="env-key">توضیحات اتصال و امنیت:</span>
                  <span className="env-val">
                    {pilotInfo?.sql_account_readonly ? 'حساب SQL فقط‌خواندنی است؛ امکان تغییر یا درج داده وجود ندارد.' : 'پردازش محلی داخل شبکه.'}
                  </span>
                </div>
                {pilotInfo?.authorization_mode === 'continuous' && (
                  <div className="env-row"><span className="env-key">دسترسی مالک:</span><span className="env-val">مستمر و قابل‌لغو؛ بدون سهمیهٔ تجمعی پایلوت</span></div>
                )}
                {pilotInfo?.build_id && (
                  <div className="env-row"><span className="env-key">نسخهٔ اجرا:</span><span className="env-val ltr">{pilotInfo.build_id}</span></div>
                )}
                {pilotInfo?.expires_at && (
                  <div className="env-row">
                    <span className="env-key">اعتبار نشست:</span>
                    <span className="env-val">{new Date(pilotInfo.expires_at).toLocaleString('fa-IR', { timeZone: 'Asia/Tehran' })}</span>
                  </div>
                )}
                {pilotInfo?.sql_authorized_until && (
                  <div className="env-row">
                    <span className="env-key">پایان مجوز SQL (مستقل از نشست):</span>
                    <span className="env-val">{new Date(pilotInfo.sql_authorized_until).toLocaleString('fa-IR', { timeZone: 'Asia/Tehran' })}</span>
                  </div>
                )}
                {pilotInfo?.scope && (
                  <div className="env-row">
                    <span className="env-key">محدوده:</span>
                    <span className="env-val">{pilotInfo.scope}</span>
                  </div>
                )}
              </div>
              {pilotInfo?.mock_mode && (
                <div className="mock-examples-section">
                  <p className="detail-note">نمونه‌های آزمایشی مسیر استریم:</p>
                  <div className="mock-examples">
                    {(pilotInfo.examples || []).map((sample) => (
                      <button type="button" key={sample} disabled={busy} onClick={() => ask(sample, { providerMode: 'local', model: 'sql-pilot-mock', dateFilter: 'all', stream: true })}>{sample}</button>
                    ))}
                  </div>
                </div>
              )}
            </div>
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
