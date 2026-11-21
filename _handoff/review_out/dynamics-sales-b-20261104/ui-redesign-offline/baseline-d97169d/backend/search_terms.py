with open(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\app\services\incident_sql.py', 'r', encoding='utf-8') as f:
    content = f.read()

terms = ['那些那些', '那些那些', '那些那些', '那些那些', '那些那些', '那些那些', '那些那些', '那些那些', '那些那些', '那些那些']

with open('search_results.txt', 'w', encoding='utf-8') as out:
    for term in terms:
        idx = content.find(term)
        if idx >= 0:
            out.write(f'Found "{term}" at {idx}: {repr(content[max(0,idx-30):idx+30])}\n')
        else:
            out.write(f'Not found: "{term}"\n')