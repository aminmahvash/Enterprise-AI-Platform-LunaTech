with open('backend/app/services/chat_service.py', 'r', encoding='utf-8') as f:
    text = f.read()

target = """            if customer:
                rows, meta = service.list_by_customer(customer, 10, customer_id=cust_id, customer_type=cust_type, start_date=rs, end_date=re_)
            else:
                rows, meta = service.latest_incidents(10, start_date=rs, end_date=re_)
            from app.services.incident_sql import format_latest_answer

            answer = format_latest_answer(rows)
            if rs and re_:
                answer += f"\\nبازه مؤثر: {str(rs)[:10]} تا {str(re_)[:10]}"
            answer += "\\nمنبع: SQL Server / incident\""""

repl = """            from app.services.incident_sql import format_latest_answer, format_customer_answer

            if customer:
                rows, meta = service.list_by_customer(customer, 10, customer_id=cust_id, customer_type=cust_type, start_date=rs, end_date=re_)
                answer = format_customer_answer(customer, rows)
            else:
                rows, meta = service.latest_incidents(10, start_date=rs, end_date=re_)
                answer = format_latest_answer(rows)
            if rs and re_:
                answer += f"\\nبازه مؤثر: {str(rs)[:10]} تا {str(re_)[:10]}"
            if "منبع: SQL Server" not in answer:
                answer += "\\nمنبع: SQL Server / incident\""""

if target in text:
    text = text.replace(target, repl, 1)
    with open('backend/app/services/chat_service.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("REPLACED")
elif target.replace('\n', '\r\n') in text:
    text = text.replace(target.replace('\n', '\r\n'), repl.replace('\n', '\r\n'), 1)
    with open('backend/app/services/chat_service.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("REPLACED CRLF")
else:
    print("TARGET NOT FOUND")
