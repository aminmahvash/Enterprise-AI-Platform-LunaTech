"""Text-to-SQL agent with a bounded error-repair loop for free-form CRM questions.

Public entry point: :func:`app.sql_agent.agent.SqlAgent.answer`. See
``app/sql_agent/agent.py`` for the full pipeline description and
``README.md`` (root of the project) for the router integration and the
DBA read-only login recommendation.
"""

from app.sql_agent.agent import SqlAgent, SqlAgentResult

__all__ = ["SqlAgent", "SqlAgentResult"]
