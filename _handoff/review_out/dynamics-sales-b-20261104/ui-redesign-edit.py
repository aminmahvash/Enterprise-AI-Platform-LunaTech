from pathlib import Path

def edit(path, pairs):
    file = Path(path)
    text = file.read_text(encoding='utf-8')
    for old, new in pairs:
        if old not in text:
            raise ValueError(f'{path}: missing {old[:100]}')
        text = text.replace(old, new, 1)
    file.write_text(text, encoding='utf-8', newline='\n')

edit('backend/app/sql_agent/owner_session.py', [
    ("    app.include_router(chat.router,prefix='/api')", """    app.include_router(chat.router,prefix='/api')
    __import__('app.api.ui_info', fromlist=['install']).install(app, get_routes)"""),
])
edit('backend/app/api/ui_info.py', [
    ('from collections import defaultdict', 'from collections import defaultdict\nfrom dataclasses import replace'),
    ('from fastapi import APIRouter, Depends, Response', 'from fastapi import APIRouter, Depends, Request, Response'),
    ('from app.core.config import get_settings', 'from app.core.config import get_settings\nfrom app.core.container import get_container'),
    ('request: __import__("fastapi").Request', 'request: Request'),
    ('get(_get_container)', 'get(get_container)'),
    ('        from dataclasses import replace\n', ''),
    ('\n\n\nfrom app.core.container import get_container as _get_container\n', '\n'),
])
edit('frontend/src/services/api.js', [
    ('export class ApiError', '''export async function readUiInfo() {
  const res = await fetch(API_BASE + '/ui_info', { credentials: 'same-origin', cache: 'no-store' })
  return handle(res)
}

export class ApiError'''),
])
edit('frontend/src/hooks/useChat.js', [
    ('    setBusy(true)\n    const targetSessionId', '    setBusy(true)\n    const started = performance.now()\n    const responseMs = () => Math.round(performance.now() - started)\n    const targetSessionId'),
    ('(m) => applyDone(m, event)', '(m) => ({ ...applyDone(m, event), responseMs: responseMs() })'),
    ('        elapsedMs: data.elapsed_ms || 0,', '        elapsedMs: data.elapsed_ms || 0,\n        responseMs: responseMs(),'),
    ('    if (activeStreamRef.current?.requestId === active.requestId) activeStreamRef.current = null\n    sendingRef.current = false\n    setBusy(false)\n', ''),
    ('return { messages, ask, stop, busy, clear, newChat, switchChat, renameChat, deleteChat, sessionId, sessions, activeSessionId, authError }',
     'return { messages, ask, stop, busy, canStop: Boolean(activeStreamRef.current), clear, newChat, switchChat, renameChat, deleteChat, sessionId, sessions, serverSessions: sessions.filter(s => serverSessionsRef.current.has(s.id)), activeSessionId, authError }'),
])
edit('frontend/src/components/ChatPage.jsx', [
    ("import { listModels, localPilotInfo }", "import { listModels, localPilotInfo, readUiInfo }"),
    ("import AppSidebar from './AppSidebar.jsx'", "import AppSidebar from './AppSidebar.jsx'\nimport Icon from './Icon.jsx'"),
    ("  { id: 'model', label: 'مدل' },\n", ""),
    ("  { id: 'kb', label: 'پایگاه دانش' },\n", ""),
    ("import KbPanel from './KbPanel.jsx'\n", ""),
    ("  const [pilotInfo, setPilotInfo] = useState(null)", """  const [pilotInfo, setPilotInfo] = useState(null)
  const [sampleGroups, setSampleGroups] = useState([])
  const [openSection, setOpenSection] = useState(null)
  const [uiInfo, setUiInfo] = useState(null)
  const submitSample = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    fetch('/config/sample_questions.json', { cache: 'no-cache', signal: controller.signal })
      .then(response => response.ok ? response.json() : [])
      .then(groups => setSampleGroups(Array.isArray(groups) ? groups.filter(group =>
        typeof group?.label === 'string' && Array.isArray(group.questions)
        && group.questions.every(question => typeof question === 'string' && question.trim())) : []))
      .catch(() => {})
    return () => controller.abort()
  }, [])"""),
    ("messages, ask, stop, busy, clear, newChat, switchChat, deleteChat,\n    sessions,", "messages, ask, stop, busy, canStop, clear, newChat, switchChat, deleteChat,\n    serverSessions,"),
    ("  const handleNewChat = () => {", """  useEffect(() => {
    if (busy || !pilotInfo?.owner_session) return
    let alive = true
    readUiInfo().then(info => { if (alive) setUiInfo(info) }).catch(() => { if (alive) setUiInfo(null) })
    return () => { alive = false }
  }, [busy, pilotInfo])

  const handleNewChat = () => {"""),
    ("  const openDetail = (tab) => {\n", """  const openDetail = (tab) => {
    if (tab === 'model') {
      if (sidebarCollapsed) onToggleSidebar()
      setOpenSection('model')
      return
    }
"""),
    ("        sessions={sessions}", """        sessions={serverSessions}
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
              onConnectionSaved={refreshModels} onActivateConnection={activateConnection} />}"""),
    ("        detailTab={detailTab}\n", ""),
    ("            <small>HTTP {authError.status} · {authError.message}</small>", """            <details><summary>جزئیات فنی</summary><small>HTTP {authError.status} · {authError.message}</small></details>"""),
    ("starterQuestions={pilotInfo?.owner_session ? pilotInfo.examples : undefined}", """starterQuestions={sampleGroups.flatMap(group => group.questions)}
          submitSample={submitSample}
          canStop={canStop}
          connection={authError ? 'unavailable' : modelsStatus}
          build={pilotInfo?.build_id}"""),
    ("          onModelChange={changeModel}\n", ""),
    ('''          {detailTab === 'model' && pilotInfo?.owner_session && (
            <OwnerModelPanel choices={pilotInfo.model_choices} provider={providerMode} model={model}
              notice={pilotInfo.model_notice} onChange={activateConnection} />
          )}
          {detailTab === 'model' && !pilotInfo?.owner_session && (
            <ModelPanel
              providerMode={providerMode}
              onProviderModeChange={changeProvider}
              model={model}
              onModelChange={changeModel}
              models={availableModels}
              modelsStatus={modelsStatus}
              onConnectionSaved={refreshModels}
              onActivateConnection={activateConnection}
            />
          )}
''', ''),
    ("""          {detailTab === 'kb' && <KbPanel />}\n""", ''),
    ("""onClick={() => setDetailOpen(false)}>بستن ✕</button>""",
     """aria-label="بستن جزئیات" onClick={() => setDetailOpen(false)}><Icon name="close" size={18} /></button>"""),
])
edit('frontend/src/components/OwnerModelPanel.jsx', [
    ('{p.display || ' + chr(96) + '$' + '{p.provider} · $' + '{p.id}' + chr(96) + '}',
     '{p.display || p.model || p.id} · {p.provider === "local" ? "لوکال" : "ابری"}'),
    ('    {notice &&', '''    {choices.some(choice => !choice.available) && <ul className="demo-unavailable-models">
      {choices.filter(choice => !choice.available).map(choice => <li key={choice.provider + ':' + choice.id}>
        <bdi>{choice.display || choice.model || choice.id}</bdi> · {choice.reason || 'سرویس یا مجوز این مدل در دسترس نیست.'}
      </li>)}
    </ul>}
    {notice &&'''),
])

