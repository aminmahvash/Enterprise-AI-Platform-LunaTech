"""Text-to-SQL agent with a bounded error-repair loop for free-form CRM questions.

Public entry point: :func:`app.sql_agent.agent.SqlAgent.answer`. See
``app/sql_agent/agent.py`` for the full pipeline description and
``README.md`` (root of the project) for the router integration and the
DBA read-only login recommendation.
"""

__all__ = ["SqlAgent", "SqlAgentResult"]


def __getattr__(name):
    # Metadata/catalog readers must not import provider or embedding stacks.
    if name in __all__:
        from app.sql_agent.agent import SqlAgent, SqlAgentResult
        return {"SqlAgent": SqlAgent, "SqlAgentResult": SqlAgentResult}[name]
    raise AttributeError(name)
