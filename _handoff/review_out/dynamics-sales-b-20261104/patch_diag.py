p = 'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree/backend/app/services/chat_service.py'
with open(p, 'r', encoding='utf-8') as f:
    text = f.read()

target = '        except Exception as exc:\n            from app.sql_agent.trace import event'
replacement = '''        except Exception as exc:
            try:
                import traceback
                with open(r"C:\\Lunatech\\review_out\\dynamics-sales-b-20261104\\semantic_fail.txt", "a", encoding="utf-8") as _df:
                    _df.write(f"RID: {rid} | {type(exc).__name__}: {exc}\\n{traceback.format_exc()}\\n---\\n")
            except Exception:
                pass
            from app.sql_agent.trace import event'''

if target in text:
    text = text.replace(target, replacement, 1)
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print('SUCCESS')
else:
    print('TARGET NOT FOUND')
