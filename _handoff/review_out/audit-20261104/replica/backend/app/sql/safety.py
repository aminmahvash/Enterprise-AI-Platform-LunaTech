"""Read-only SQL safety validation for LLM-generated analytics queries.

A single source of truth that runs *before* any analytics query is executed.
Everything that could mutate, invoke, or leak through the data source is
rejected. Only a single read-only ``SELECT`` (optionally preceded by a
``WITH``/CTE) is allowed.
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot.tokens import TokenType


class UnsafeSqlError(ValueError):
    """Raised when a generated statement is not a safe read-only SELECT."""


# Everything a write / side-effect / statement-separator could look like.
# ``declare``/``set`` are blocked so no variable/temp-table tricks sneak past.
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|alter|drop|merge|truncate|create|grant|revoke|"
    r"rename|exec|execute|sp_|reconfigure|backup|restore|declare|"
    r"set|cursor|into)\b",
    re.IGNORECASE,
)

# Kept outside _FORBIDDEN so the "exactly one statement" check below can be
# expressed cleanly (semicolons are the multi-statement separator).
_SEMICOLON = re.compile(r";")

_ALLOWED_START = {"SELECT", "WITH"}


def lexical_sql(sql: str) -> str:
    """Reject comments and mask only lexer-confirmed string literal spans.

    Token offsets preserve identifiers and SQL structure, including comment
    markers inside quoted identifiers. This is a lexical guard, not a parser.
    """
    try:
        tokens = sqlglot.tokenize(sql, read="tsql")
    except Exception:
        raise UnsafeSqlError("SQL قابل تفسیر نیست.") from None
    if any(token.comments for token in tokens):
        raise UnsafeSqlError("کامنت در SQL مجاز نیست.")
    if not tokens:
        raise UnsafeSqlError("SQL فاقد دستور است.")
    masked = list(sql)
    for token in tokens:
        if token.token_type in (TokenType.STRING, TokenType.NATIONAL_STRING):
            masked[token.start:token.end + 1] = " " * (token.end - token.start + 1)
    return "".join(masked)


def validate_select(sql: str) -> str:
    """Validate a read-only SELECT and return the *cleaned* statement text.

    Raises :class:`UnsafeSqlError` on any violation. The returned string has
    leading/trailing whitespace trimmed but is otherwise unmodified.
    """
    if not sql or not sql.strip():
        raise UnsafeSqlError("Generated SQL is empty.")

    stripped = lexical_sql(sql)

    # Reject multi-statement input outright.
    statements = [s for s in _SEMICOLON.split(stripped) if s.strip()]
    if len(statements) != 1:
        raise UnsafeSqlError("Only a single SELECT statement is allowed.")

    if _FORBIDDEN.search(stripped):
        raise UnsafeSqlError("Statement contains a forbidden keyword.")

    # First real keyword must be SELECT or WITH (CTE). This blocks any leading
    # sneaky expression before the readable part.
    tokens = stripped.lstrip().split()
    assert tokens, "SQL has no tokens"
    first = tokens[0].upper()
    if first not in _ALLOWED_START:
        raise UnsafeSqlError("Statement must start with SELECT (or WITH ... SELECT).")

    # A CTE alone is meaningless; require an actual SELECT somewhere.
    if "select" not in stripped.lower():
        raise UnsafeSqlError("Statement must contain a SELECT clause.")

    return sql.strip()
