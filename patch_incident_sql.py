import re

with open("backend/app/services/incident_sql.py", "r", encoding="utf-8") as f:
    c = f.read()

method = """
    def get_ticket_annotations(self, ticket_number: str) -> tuple[list[str], dict]:
        table, qualified, columns = self._mapping()
        if "incident_id" not in columns:
            return [], {}
        # Fetch the incident id
        sql1 = f"SELECT {self._qi(columns['incident_id'])} AS [id] FROM {qualified} WHERE {self._qi(columns.get('ticket', 'TicketNumber'))} = ?"
        rows1, meta1 = self._execute(sql1, [ticket_number], table, max_rows=1)
        if not rows1:
            return [], meta1
        incident_id = rows1[0]["id"]
        
        # Now fetch from AnnotationBase
        sql2 = "SELECT NoteText FROM AnnotationBase WHERE ObjectId = ? AND NoteText IS NOT NULL"
        try:
            rows2, meta2 = self._execute(sql2, [incident_id], "AnnotationBase", max_rows=10)
            return [str(r.get("notetext") or r.get("NoteText") or "").strip() for r in rows2 if str(r.get("notetext") or r.get("NoteText") or "").strip()], meta2
        except Exception:
            return [], {}
"""

c = c.replace('    def get_incident_by_ticket(self, ticket: str) -> tuple[dict[str, Any] | None, dict]:', method + '\n    def get_incident_by_ticket(self, ticket: str) -> tuple[dict[str, Any] | None, dict]:')

with open("backend/app/services/incident_sql.py", "w", encoding="utf-8") as f:
    f.write(c)

