with open("backend/app/services/incident_sql.py", "r", encoding="utf-8") as f:
    c = f.read()

method = """
    def get_ticket_annotations(self, ticket_no: str) -> tuple[list[str], dict]:
        \"\"\"Fetches notes/resolutions for a ticket from AnnotationBase.\"\"\"
        if not ticket_no:
            return [], {}
        
        rid = self._get_incident_id(ticket_no)
        if not rid:
            return [], {}
            
        sql = '''
            SELECT NoteText, CreatedOn
            FROM AnnotationBase
            WHERE ObjectId = ? AND NoteText IS NOT NULL
            ORDER BY CreatedOn DESC
        '''
        rows = self._execute(sql, (rid,))
        if not rows:
            return [], {}
            
        notes = []
        for r in rows:
            note = str(r.get('NoteText') or '').strip()
            if note:
                notes.append(note)
                
        return notes, {"annotation_count": len(notes)}
"""

c = c + method

with open("backend/app/services/incident_sql.py", "w", encoding="utf-8") as f:
    f.write(c)
