"""SQL Server data access layer (read-only).

This package is the ONLY place that talks to the SQL Server backend. The rest
of the app — including the AI/RAG layer — never touches SQL directly. Forcing
all access through :class:`SqlClient` also enforces a strict read-only policy:
only ``SELECT`` statements are allowed and they are wrapped so no INSERT /
UPDATE / DELETE / ALTER / DROP can ever be issued from the application.
"""
