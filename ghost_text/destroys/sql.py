"""Which SQL throws data away: DROP, TRUNCATE, and DELETE or UPDATE for every row."""

import re

from ghost_text.destroys.shell import LONGEST

SQL_NOISE = re.compile(r"'(?:''|\\.|[^'\\])*'|--[^\n]*|/\*.*?\*/", re.S)
SQL_DROP = re.compile(
    r"^\s*(?:explain\s+)?(?:drop\s+(table|database|schema|keyspace|collection|tablespace)|truncate)\b\s*(?:table\s+)?(?:if\s+exists\s+)?(?:only\s+)?([\w.\"`\[\]]*)",
    re.I,
)
ALWAYS_TRUE = re.compile(r"\bwhere\s+(1\s*=\s*1|true)\s*$", re.I)
SQL_ALL = re.compile(r"^\s*(?:with\b.*?\)\s*)?(?:delete\s+from\s+(?:only\s+)?|update\s+)([\w.\"`\[\]]+)", re.I | re.S)


def sql(text: str) -> list[str] | None:
    """Names of the tables that SQL would empty or drop. An empty name when it has none."""
    found = []
    for statement in SQL_NOISE.sub("''", text[:LONGEST]).split(";"):
        if m := SQL_DROP.match(statement):
            found.append(f"{(m[1] or 'table').lower()} {m[2]}".strip())
        elif re.search(r"\balter\s+table\b.*\bdrop\s+column\b", statement, re.I | re.S):
            found.append("a column")
        elif (m := SQL_ALL.match(statement)) and (
            ALWAYS_TRUE.search(statement) or not re.search(r"\bwhere\b|\blimit\b|\busing\b|\bjoin\b", statement, re.I)
        ):
            if re.match(r"\s*(with\b.*)?delete\b", statement, re.I | re.S) or re.search(r"\bset\b", statement, re.I):
                found.append(f"all rows of {m[1]}")
    return found or None
