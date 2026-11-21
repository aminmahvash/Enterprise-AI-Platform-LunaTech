from pathlib import Path

def change(path, old, new):
    p = Path(path)
    text = p.read_text(encoding='utf-8')
    assert old in text, path
    p.write_text(text.replace(old, new, 1), encoding='utf-8', newline='\n')

change('frontend/src/components/ChatPanel.jsx', '''                      {m.retrievedCount > 0 && (''', '''                      {m.usage && (
                        <div className="usage">
                          In: {m.usage.input_tokens ?? '-'} | Out: {m.usage.output_tokens ?? '-'} | Total: {m.usage.total_tokens ?? '-'}
                          {m.usage.reasoning_tokens != null ? ' | Reasoning: ' + m.usage.reasoning_tokens : ''}
                          {m.cost ? ' | ' + m.cost : ''}
                        </div>
                      )}
                    </div>
                  </details>
                </div>
              )}
              {m.retrievedCount > 0 && (''')
change('frontend/src/components/AppSidebar.jsx', 'hidden={!expanded}>{children}', 'hidden={!expanded}>{expanded && children}')
change('frontend/src/main.jsx', "import './styles/global.css'", "import './styles/global.css'\nimport './styles/demo.css'")
change('frontend/src/components/LocalOwnerGate.jsx', '''{state.owner_session && <aside className="warn-note" role="note">
      پایلوت''', '''{state.owner_session && <details className="owner-session-notice">
      <summary>نشست مالک · نحوهٔ پردازش پیام عمومی</summary>
      <p>پایلوت''')
change('frontend/src/components/LocalOwnerGate.jsx', '''تضمین پاک‌سازی خودکار نیست.
      <button type="button" onClick={logout}>خروج از نشست محلی</button>
    </aside>''', '''تضمین پاک‌سازی خودکار نیست.</p>
      <button type="button" onClick={logout}>خروج از نشست محلی</button>
    </details>''')

