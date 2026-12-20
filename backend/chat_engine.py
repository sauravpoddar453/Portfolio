"""Dynamic multilingual NLP / Text-to-SQL query engine with strict read-only guardrails."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import difflib
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

import duckdb
from dotenv import load_dotenv
import httpx

from database.schema import (
    DEFAULT_DB_PATH,
    LEGACY_BRANCH,
    SYSTEM_TABLES,
    VALID_BRANCHES,
    duckdb_connection,
    initialize_database,
    make_physical_table,
    normalize_branch,
    quote_table_ref,
    split_dataset_key,
)

load_dotenv(PROJECT_ROOT_ENV := Path(__file__).resolve().parent.parent / ".env")

FORBIDDEN_SQL_KEYWORDS = frozenset(
    {
        "DROP",
        "DELETE",
        "UPDATE",
        "INSERT",
        "ALTER",
        "TRUNCATE",
        "ATTACH",
        "DETACH",
        "COPY",
        "EXPORT",
        "IMPORT",
        "CREATE",
        "REPLACE",
        "MERGE",
        "CALL",
        "PRAGMA",
        "SET",
        "LOAD",
        "INSTALL",
        "VACUUM",
        "GRANT",
        "REVOKE",
        "EXEC",
        "EXECUTE",
        "USE",
    }
)

FORBIDDEN_TABLE_FUNCTIONS = frozenset(
    {
        "read_csv",
        "read_csv_auto",
        "read_parquet",
        "read_json",
        "read_json_auto",
        "read_xlsx",
        "glob",
        "duckdb_tables",
        "duckdb_columns",
        "duckdb_databases",
        "sqlite_master",
    }
)

HINGLISH_MARKERS = frozenset(
    {
        "aaj",
        "kal",
        "kitne",
        "kitna",
        "kitni",
        "kya",
        "kaise",
        "kaisa",
        "kaisi",
        "hai",
        "hain",
        "ho",
        "hoon",
        "aap",
        "tum",
        "kaun",
        "batao",
        "dikhao",
        "chahiye",
        "chahie",
        "mein",
        "ka",
        "ki",
        "ke",
        "abhi",
        "total",
        "pending",
        "hua",
        "hui",
        "sabse",
        "zyada",
        "kam",
        "nahi",
        "haan",
        "namaste",
        "namaskar",
        "shukriya",
        "dhanyawad",
        "badhiya",
        "theek",
        "achha",
        "bikri",
        "mahine",
        "khana",
        "khaya",
        "kiya",
        "chai",
        "haal",
        "chaal",
        "samachar",
        "chal",
        "raha",
        "rahi",
        "bata",
        "sab",
        "sabhi",
        "saara",
        "saari",
        "sara",
        "sari",
        "chalo",
        "chaliye",
        "shuru",
        "karein",
        "karte",
        "banayein",
        "karne",
        "badhane",
        "tarika",
        "rakhne",
        "hona",
        "karoge",
        "liye",
        "ek",
        "saath",
        "mere",
        "mera",
        "meri",
        "mujhe",
        "mujhko",
        "mujko",
        "pura",
        "poora",
        "poore",
        "samri",
        "samari",
        "shabdon",
        "din",
        "kam",
        "kaam",
        "koi",
        "accha",
        "beech",
        "aur",
        "sunao",
        "ji",
        "bhai",
        "bataiye",
        "batayein",
        "bataye",
        "kripya",
        "agle",
        "agla",
        "aane",
        "wale",
        "hoga",
        "hogi",
        "honge",
        "sakta",
        "sakti",
        "banao",
        "karna",
        "yahi",
        "bolti",
        "bolte",
        "baar",
        "krwaao",
        "karwaao",
        "karwao",
        "karvao",
        "yrr",
        "yaar",
        "ky",
        "kiski",
        "kiska",
        "kiske",
        "kisne",
        "kharcha",
        "kharid",
        "galat",
        "glt",
        "galti",
        "glti",
        "samjhe",
        "samjha",
        "samjho",
        "smjhe",
        "smjha",
        "smjho",
        "samajh",
        "samajhe",
        "jawab",
        "dobara",
        "dubara",
        "phir",
        "fir",
        "poocha",
        "pucha",
        "puchha",
        "kshama",
        "chama",
        "maaf",
        "bolu",
        "bolun",
        "bolo",
        "suno",
        "sakte",
        "skte",
        "paaya",
        "paya",
        "aapne",
        "aapane",
        "apne",
        "aapse",
        "maine",
        "mene",
        "humne",
        "poochha",
        "sawal",
        "sawaal",
        "swaal",
        "pichla",
        "pichhla",
        "btao",
        "bataya",
        "btaya",
        "diya",
        "tha",
        "thi",
        "yah",
        "yeh",
        "kaunsa",
        "kaunse",
        "konsa",
        "konse",
        "jawaab",
        "tumne",
        "ise",
        "isko",
    }
)


class SQLGuardrailError(ValueError):
    """Raised when a generated SQL query violates read-only or RBAC policies."""


@dataclass
class TableSchemaInfo:
    """Dynamic table metadata loaded from dataset_registry plus sample rows."""

    table_name: str
    department: str
    primary_key_col: str | None
    columns: list[dict[str, Any]]
    sample_rows: list[dict[str, Any]] = field(default_factory=list)
    branch: str = LEGACY_BRANCH
    physical_table: str = ""

    def sql_ref(self) -> str:
        """Return safely quoted DuckDB table reference (schema.table for branch tables)."""
        phys = self.physical_table or make_physical_table(self.branch, self.table_name)
        return quote_table_ref(phys)


@dataclass
class ChatQueryResult:
    """Structured response returned by the Text-to-SQL chat engine."""

    user_query: str
    answer: str
    generated_sql: str
    speech_text: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    execution_status: str = "SUCCESS"
    retried: bool = False
    detected_language: str = "english"
    latency_ms: float = 0.0
    error: str | None = None
    memory_id: int | None = None
    learned_from: str | None = None


def _json_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if hasattr(val, "item"):
        return val.item()
    return val


def detect_query_language(text: str) -> str:
    """Identify English vs Hinglish style so responses mirror only English or Hinglish."""
    if re.search(r"[\u0900-\u097F]", text):
        return "hinglish"
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    hinglish_hits = tokens & (HINGLISH_MARKERS - {"total", "pending"})
    if hinglish_hits:
        return "hinglish"
    return "english"


def _strip_sql_comments_and_literals(sql: str) -> tuple[str, list[str]]:
    """Replace comments and string literals, returning clean skeleton and quoted identifiers."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        # Line comment --
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
            continue
        # Block comment /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i += 2
            out.append(" ")
            continue
        # Single-quoted string literal
        if ch == "'":
            i += 1
            while i < n:
                if sql[i] == "'" and i + 1 < n and sql[i + 1] == "'":
                    i += 2
                    continue
                if sql[i] == "'":
                    i += 1
                    break
                i += 1
            out.append(" '' ")
            continue
        out.append(ch)
        i += 1

    skeleton = "".join(out).strip()
    return skeleton, []


def _extract_cte_names(skeleton: str) -> set[str]:
    """Extract CTE alias names declared in WITH clauses."""
    ctes: set[str] = set()
    if not re.match(r"^\s*WITH\b", skeleton, flags=re.IGNORECASE):
        return ctes
    for m in re.finditer(r'(?:\bWITH|,)\s*"?([a-zA-Z_][a-zA-Z0-9_]*)"?\s+AS\s*\(', skeleton, flags=re.IGNORECASE):
        ctes.add(m.group(1).lower())
    return ctes


def _extract_referenced_tables(skeleton: str) -> set[str]:
    """Extract physical table names referenced in FROM / JOIN clauses (including comma-joins)."""
    ctes = _extract_cte_names(skeleton)
    tables: set[str] = set()

    def _add_ref(raw_ref: str) -> None:
        raw_ref = raw_ref.strip()
        if not raw_ref or raw_ref.startswith("("):
            return
        parts = [p.strip().strip('"').lower() for p in raw_ref.split(".")]
        table_ident = parts[-1]
        if len(parts) > 1 and parts[0] != "main":
            tables.add(".".join(parts))
            return
        if table_ident and table_ident not in ctes:
            tables.add(table_ident)

    # Match JOIN <table_ref>
    join_pat = re.compile(
        r'\bJOIN\s+((?:"[^"]+"|[a-zA-Z_][a-zA-Z0-9_]*)(?:\s*\.\s*(?:"[^"]+"|[a-zA-Z_][a-zA-Z0-9_]*))?)',
        flags=re.IGNORECASE,
    )
    for m in join_pat.finditer(skeleton):
        _add_ref(m.group(1))

    # Match FROM <table_ref>[, <table_ref>...]
    from_pat = re.compile(
        r'\bFROM\s+([^\(\);]+?)(?=\b(?:WHERE|GROUP|ORDER|HAVING|LIMIT|UNION|INTERSECT|EXCEPT|JOIN|ON|QUALIFY|WINDOW|VALUES)\b|\)|$)',
        flags=re.IGNORECASE,
    )
    ref_pat = re.compile(
        r'^((?:"[^"]+"|[a-zA-Z_][a-zA-Z0-9_]*)(?:\s*\.\s*(?:"[^"]+"|[a-zA-Z_][a-zA-Z0-9_]*))?)'
    )
    for m in from_pat.finditer(skeleton):
        for item in m.group(1).split(","):
            item_clean = item.strip()
            ref_m = ref_pat.match(item_clean)
            if ref_m:
                _add_ref(ref_m.group(1))

    return tables


def validate_sql_query(
    sql: str,
    allowed_tables: list[str] | set[str] | None = None,
    hidden_columns: dict[str, set[str] | list[str] | tuple[str, ...]] | None = None,
    branch: str | None = None,
) -> str:
    """Validate that SQL is a single read-only SELECT/WITH query over allowed tables and visible columns."""
    if not sql or not sql.strip():
        raise SQLGuardrailError("Empty SQL query is not allowed.")

    cleaned = sql.strip()
    # Strip markdown code block fences if LLM included them
    cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    # Allow at most one trailing semicolon; block any internal semicolons
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()

    skeleton, _ = _strip_sql_comments_and_literals(cleaned)
    if not skeleton:
        raise SQLGuardrailError("SQL query contains no executable statements.")

    if ";" in skeleton:
        raise SQLGuardrailError("Multi-statement SQL queries (';') are strictly blocked.")

    first_match = re.match(r"^\s*\(*\s*([a-zA-Z_]+)\b", skeleton)
    if not first_match or first_match.group(1).upper() not in {"SELECT", "WITH"}:
        raise SQLGuardrailError("Only read-only SELECT or WITH (CTE) queries are permitted.")

    tokens = {tok.upper() for tok in re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", skeleton)}
    blocked_hits = sorted(tokens & FORBIDDEN_SQL_KEYWORDS)
    if blocked_hits:
        raise SQLGuardrailError(
            f"Blocked non-read-only SQL keyword(s): {', '.join(blocked_hits)}."
        )

    lower_tokens = {t.lower() for t in tokens}
    fn_hits = sorted(lower_tokens & FORBIDDEN_TABLE_FUNCTIONS)
    if fn_hits:
        raise SQLGuardrailError(
            f"Blocked system/file function(s): {', '.join(fn_hits)}."
        )

    referenced = _extract_referenced_tables(skeleton)
    system_set = {t.lower() for t in SYSTEM_TABLES} | {"information_schema"}
    for ref in referenced:
        if ref in system_set or ref.startswith("information_schema.") or ref.startswith("pg_"):
            raise SQLGuardrailError(f"Access to system table '{ref}' is forbidden.")
        if branch in VALID_BRANCHES and "." in ref:
            schema_part = ref.split(".", 1)[0]
            if schema_part != branch.lower():
                raise SQLGuardrailError(
                    f"Cross-branch query to '{ref}' is blocked while viewing '{branch}'."
                )

    if allowed_tables is not None:
        allowed_lower = {t.strip().lower() for t in allowed_tables}
        if branch in VALID_BRANCHES:
            for t in list(allowed_lower):
                tbl_part = split_dataset_key(t)[1]
                allowed_lower.add(tbl_part)
                allowed_lower.add(f"{branch.lower()}.{tbl_part}")
        unauthorized = sorted(ref for ref in referenced if ref not in allowed_lower)
        if unauthorized:
            raise SQLGuardrailError(
                f"Access denied to unauthorized table(s): {', '.join(unauthorized)}."
            )

    if hidden_columns:
        hidden_map = {
            str(tbl).strip().lower(): {str(c).strip().lower() for c in cols if str(c).strip()}
            for tbl, cols in hidden_columns.items()
        }
        blocked_cols: set[str] = set()
        for ref in referenced:
            blocked_cols |= hidden_map.get(ref, set())
            _br_p, tbl_p = split_dataset_key(ref)
            if tbl_p:
                blocked_cols |= hidden_map.get(tbl_p, set())
                if branch in VALID_BRANCHES:
                    blocked_cols |= hidden_map.get(f"{branch.lower()}.{tbl_p}", set())
        if blocked_cols:
            if re.search(r"(?:^|,|\bselect(?:\s+distinct)?)\s*(?:[a-zA-Z0-9_\"]+\.)?\*\s*(?:,|\bfrom\b)", skeleton, flags=re.IGNORECASE):
                raise SQLGuardrailError(
                    "SELECT * is blocked when specific columns are restricted by Admin."
                )
            hit_cols = sorted(lower_tokens & blocked_cols)
            if hit_cols:
                raise SQLGuardrailError(
                    f"Access denied to Admin-restricted column(s): {', '.join(hit_cols)}."
                )

    return cleaned


class ChatEngine:
    """Dynamic schema-aware multilingual Text-to-SQL engine over DuckDB."""

    MONTH_NAME_MAP: dict[str, int] = {
        "jan": 1, "january": 1, "janvari": 1, "janwari": 1, "जनवरी": 1,
        "feb": 2, "february": 2, "febuary": 2, "farvari": 2, "farwari": 2, "फरवरी": 2, "फ़रवरी": 2,
        "mar": 3, "march": 3, "maarch": 3, "मार्च": 3,
        "apr": 4, "april": 4, "aprail": 4, "aprel": 4, "अप्रैल": 4, "अप्रेल": 4,
        "may": 5, "maee": 5, "मई": 5,
        "jun": 6, "june": 6, "joon": 6, "जून": 6,
        "jul": 7, "july": 7, "julai": 7, "जुलाई": 7, "जुलै": 7,
        "aug": 8, "august": 8, "agast": 8, "अगस्त": 8,
        "sep": 9, "sept": 9, "september": 9, "sitambar": 9, "सितंबर": 9, "सितम्बर": 9,
        "oct": 10, "october": 10, "octobar": 10, "aktubar": 10, "aktoobar": 10, "अक्टूबर": 10, "अक्तूबर": 10,
        "nov": 11, "november": 11, "navambar": 11, "nawambar": 11, "नवंबर": 11, "नवम्बर": 11,
        "dec": 12, "december": 12, "disambar": 12, "दिसंबर": 12, "दिसम्बर": 12,
    }

    MONTH_MODAL_GUARD_RE = re.compile(
        r"\b(?:may\s+(?:i|we|you|he|she|it|they|be|have|not|also|get|want|know)|(?:you|it|he|she|this|that|there|which|what)\s+may)\b",
        flags=re.IGNORECASE,
    )

    @classmethod
    def parse_month_query(cls, raw_month: str) -> tuple[int | None, int] | None:
        """Parse 'YYYY-MM', 'MM-YYYY', 'May 2026', 'October', 'Apr-26', or Devanagari month strings."""
        text = cls._normalize_devanagari_digits((raw_month or "").strip())
        if not text:
            return None
        ym = re.fullmatch(r"(20\d{2})\s*[-/]\s*(\d{1,2})", text)
        if ym:
            mon = int(ym.group(2))
            return (int(ym.group(1)), mon) if 1 <= mon <= 12 else None
        my = re.fullmatch(r"(\d{1,2})\s*[-/]\s*(20\d{2})", text)
        if my:
            mon = int(my.group(1))
            return (int(my.group(2)), mon) if 1 <= mon <= 12 else None

        month_pat = "|".join(sorted((re.escape(k) for k in cls.MONTH_NAME_MAP), key=len, reverse=True))
        m_my = re.fullmatch(rf"({month_pat})(?:\s*[-/,]?\s*(20\d{{2}}|\d{{2}}))?", text, flags=re.IGNORECASE)
        if m_my:
            mon = cls.MONTH_NAME_MAP[m_my.group(1).lower()]
            yr = int(m_my.group(2)) if m_my.group(2) else None
            if yr is not None and yr < 100:
                yr += 2000
            return (yr, mon)
        m_ym = re.fullmatch(rf"(20\d{{2}})\s*[-/,]?\s*({month_pat})", text, flags=re.IGNORECASE)
        if m_ym:
            return (int(m_ym.group(1)), cls.MONTH_NAME_MAP[m_ym.group(2).lower()])
        return None

    @staticmethod
    def _sql_date_expr(date_col: str, schema: TableSchemaInfo | None = None) -> str:
        """Return a safe DuckDB DATE expression for both native DATE/TIMESTAMP and raw string columns."""
        dtype = ""
        if schema is not None:
            for c in schema.columns:
                if c["column_name"].lower() == date_col.lower():
                    dtype = str(c.get("data_type", "")).upper()
                    break
        if dtype == "VARCHAR" or "CHAR" in dtype or dtype == "TEXT":
            trimmed = f"TRIM(CAST({date_col} AS VARCHAR))"
            return (
                f"COALESCE(TRY_CAST({date_col} AS DATE), "
                f"CAST(TRY_STRPTIME({trimmed}, '%d-%m-%Y') AS DATE), "
                f"CAST(TRY_STRPTIME({trimmed}, '%d/%m/%Y') AS DATE), "
                f"CAST(TRY_STRPTIME({trimmed}, '%d-%b-%Y') AS DATE), "
                f"CAST(TRY_STRPTIME({trimmed}, '%d-%B-%Y') AS DATE), "
                f"CAST(TRY_STRPTIME({trimmed}, '%d-%b-%y') AS DATE))"
            )
        return f"CAST({date_col} AS DATE)"

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        llm_provider: str | None = None,
        custom_llm_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        initialize_database(self.db_path)
        self.llm_provider = (llm_provider or os.getenv("LLM_PROVIDER", "ollama")).strip().lower()
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5")
        self.openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        self.allow_offline_fallback = (
            os.getenv("ALLOW_OFFLINE_FALLBACK", "true").strip().lower() == "true"
        )
        self.custom_llm_fn = custom_llm_fn

    def _connect(self, read_only: bool = False):
        return duckdb_connection(self.db_path, read_only=read_only)

    def get_dynamic_schema(
        self,
        allowed_tables: list[str] | set[str] | None = None,
        sample_limit: int = 2,
        hidden_columns: dict[str, set[str] | list[str] | tuple[str, ...]] | None = None,
        branch: str | None = None,
    ) -> list[TableSchemaInfo]:
        """Load active table schemas from dataset_registry plus sample rows (scoped by branch)."""
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        allowed_lower = (
            {split_dataset_key(t)[1] if "." in str(t) else t.strip().lower() for t in allowed_tables}
            if allowed_tables is not None
            else None
        )
        hidden_map = {
            str(tbl).strip().lower(): {str(c).strip().lower() for c in cols if str(c).strip()}
            for tbl, cols in (hidden_columns or {}).items()
        }
        schemas: list[TableSchemaInfo] = []

        with self._connect(read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json
                    FROM dataset_registry
                    WHERE branch = ?
                    ORDER BY department, table_name;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json
                    FROM dataset_registry
                    ORDER BY branch, department, table_name;
                    """
                ).fetchall()

            for br, table_name, physical_table, department, pk_col, col_json in rows:
                if allowed_lower is not None and table_name.lower() not in allowed_lower:
                    continue

                phys = str(physical_table or make_physical_table(str(br), str(table_name)))
                blocked_cols = (
                    hidden_map.get(f"{str(br).lower()}.{table_name.lower()}", set())
                    | hidden_map.get(table_name.lower(), set())
                )
                raw_columns = json.loads(col_json) if col_json else []
                columns = [
                    c for c in raw_columns
                    if str(c.get("column_name", "")).lower() not in blocked_cols
                ]
                visible_pk = pk_col if (not pk_col or str(pk_col).lower() not in blocked_cols) else None
                sample_rows: list[dict[str, Any]] = []
                try:
                    q_table = quote_table_ref(phys)
                    cur = conn.execute(f"SELECT * FROM {q_table} LIMIT ?;", [sample_limit])
                    col_names = [d[0] for d in cur.description]
                    for r in cur.fetchall():
                        sample_rows.append(
                            {
                                c: _json_safe(v)
                                for c, v in zip(col_names, r)
                                if str(c).lower() not in blocked_cols
                            }
                        )
                except duckdb.Error:
                    sample_rows = []

                schemas.append(
                    TableSchemaInfo(
                        table_name=table_name,
                        department=department,
                        primary_key_col=visible_pk,
                        columns=columns,
                        sample_rows=sample_rows,
                        branch=str(br or LEGACY_BRANCH),
                        physical_table=phys,
                    )
                )
        return schemas

    def format_schema_prompt(self, schemas: list[TableSchemaInfo]) -> str:
        """Render dynamic schema metadata, categorical hints, and sample rows into an LLM-ready prompt block."""
        if not schemas:
            return "No active tables are available for the current user role."

        blocks: list[str] = []
        cat_hints_by_table: dict[str, list[str]] = {}
        try:
            with self._connect(read_only=True) as conn:
                for tbl in schemas:
                    q_tbl = tbl.sql_ref()
                    hints: list[str] = []
                    for col in tbl.columns:
                        cname = col["column_name"]
                        if cname.startswith("_"):
                            continue
                        q_col = f'"{cname.replace(chr(34), chr(34)*2)}"'
                        dtype = str(col.get("data_type", "")).upper()
                        if dtype in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"}:
                            try:
                                bounds = conn.execute(
                                    f"SELECT CAST(MIN({q_col}) AS DATE), CAST(MAX({q_col}) AS DATE) FROM {q_tbl} WHERE {q_col} IS NOT NULL;"
                                ).fetchone()
                                if bounds and bounds[0] and bounds[1]:
                                    hints.append(f"{cname} range: {bounds[0]} to {bounds[1]}")
                                month_rows = conn.execute(
                                    f"SELECT DISTINCT STRFTIME(CAST({q_col} AS DATE), '%Y-%m') AS ym, "
                                    f"STRFTIME(CAST({q_col} AS DATE), '%B %Y') AS mname "
                                    f"FROM {q_tbl} WHERE {q_col} IS NOT NULL ORDER BY 1 LIMIT 24;"
                                ).fetchall()
                                if month_rows:
                                    m_labels = ", ".join(str(r[1]) for r in month_rows if r[1])
                                    hints.append(f"{cname} available months: {m_labels}")
                            except duckdb.Error:
                                pass
                        elif dtype == "VARCHAR" and cname != tbl.primary_key_col:
                            try:
                                cnt_row = conn.execute(
                                    f"SELECT COUNT(DISTINCT {q_col}) FROM {q_tbl} WHERE {q_col} IS NOT NULL AND TRIM({q_col}) != '';"
                                ).fetchone()
                                uniq_cnt = int(cnt_row[0]) if cnt_row else 0
                                if 1 <= uniq_cnt <= 12:
                                    vals = [
                                        str(r[0])
                                        for r in conn.execute(
                                            f"SELECT DISTINCT {q_col} FROM {q_tbl} WHERE {q_col} IS NOT NULL AND TRIM({q_col}) != '' ORDER BY 1 LIMIT 12;"
                                        ).fetchall()
                                    ]
                                    hints.append(f"{cname} values: {json.dumps(vals, ensure_ascii=False)}")
                            except duckdb.Error:
                                pass
                    if hints:
                        cat_hints_by_table[tbl.table_name] = hints
        except Exception:
            cat_hints_by_table = {}

        for tbl in schemas:
            col_lines = [
                f"  - {c['column_name']} ({c['data_type']})"
                + (" [PRIMARY KEY]" if c.get("is_primary_key") else "")
                for c in tbl.columns
            ]
            sample_str = json.dumps(tbl.sample_rows, ensure_ascii=False)
            extra_hints = ""
            if tbl.table_name in cat_hints_by_table:
                extra_hints = "\nValue Hints:\n  - " + "\n  - ".join(cat_hints_by_table[tbl.table_name])
            blocks.append(
                f"Table: {tbl.table_name}\n"
                f"Department: {tbl.department}\n"
                f"Primary Key: {tbl.primary_key_col}\n"
                f"Columns:\n" + "\n".join(col_lines) + extra_hints + "\n"
                f"Sample Rows (2): {sample_str}"
            )
        return "\n\n".join(blocks)

    def _call_llm(self, system_prompt: str, user_prompt: str) -> str:
        """Dispatch LLM completion to custom handler, Ollama, OpenAI, Gemini, or mock fallback."""
        if self.custom_llm_fn is not None:
            return self.custom_llm_fn(system_prompt, user_prompt)

        if self.llm_provider == "mock":
            raise RuntimeError("MOCK_PROVIDER_TRIGGER")

        if self.llm_provider == "openai":
            if not self.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is not configured.")
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.openai_api_key}"},
                json={
                    "model": self.openai_model,
                    "temperature": 0,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=30.0,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()

        if self.llm_provider == "gemini":
            if not self.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured.")
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.gemini_model}:generateContent?key={self.gemini_api_key}"
            )
            resp = httpx.post(
                url,
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0},
                },
                timeout=30.0,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

        # Default: local Ollama (fail fast on connect if Ollama is not running)
        resp = httpx.post(
            f"{self.ollama_base_url}/api/chat",
            json={
                "model": self.ollama_model,
                "stream": False,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=httpx.Timeout(30.0, connect=1.5),
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()

    @classmethod
    def _normalize_question_key(cls, text: str) -> str:
        """Normalize a question for deduplication and memory matching."""
        cleaned = cls._normalize_devanagari_digits(text or "").lower()
        cleaned = re.sub(r"[?!.,;:\"'()\[\]{}]+", " ", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def _question_tokens(cls, text: str) -> set[str]:
        """Extract meaningful unigrams and bigrams for similarity retrieval."""
        norm = cls._normalize_question_key(text)
        stop = {
            "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "for",
            "of", "by", "with", "from", "and", "or", "what", "which", "who", "whose",
            "how", "give", "show", "tell", "list", "me", "mein", "ka", "ki", "ke", "ko",
            "se", "par", "hai", "hain", "ho", "aur", "kya", "ky", "batao", "bataiye",
            "dikhao", "batayein", "please", "pls", "ji",
        }
        words = [w for w in re.findall(r"[a-z0-9\u0900-\u097F_]+", norm) if w not in stop]
        tokens = set(words)
        for idx in range(len(words) - 1):
            tokens.add(f"{words[idx]} {words[idx + 1]}")
        return tokens

    @classmethod
    def _extract_signature_markers(cls, text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Extract explicit numbers, dates, codes, and critical filter flags for safe memory reuse."""
        norm = cls._normalize_devanagari_digits(text or "").lower()
        nums = tuple(sorted(set(re.findall(r"\b\d+(?:[-/.]\d+)*\b", norm))))
        codes = tuple(
            sorted(
                {
                    m.upper()
                    for m in re.findall(r"\b(?:IN|MRN|PC|PO|SO|ITM|IC|UC)[-_./A-Z0-9]*\d[A-Z0-9-_./]*\b", text or "", flags=re.IGNORECASE)
                }
            )
        )
        flags = tuple(
            sorted(
                tok
                for tok in re.findall(r"[a-z0-9_]+", norm)
                if tok in {
                    "today", "aaj", "yesterday", "kal", "week", "month", "year",
                    "jw", "sl", "rcm", "gst", "cgst", "sgst", "igst", "tax",
                    "pending", "closed", "partial", "dispatched", "low", "avg",
                    "average", "min", "minimum", "max", "maximum", "highest",
                    "lowest", "top", "bottom", "compare", "vs",
                }
            )
        )
        month_flags = tuple(
            f"month_{mon:02d}" + (f"_{yr}" if yr else "")
            for yr, mon in cls._extract_month_mentions(text or "")
        )
        return (nums + codes, flags + month_flags)

    def add_glossary_rule(
        self,
        term: str,
        meaning: str,
        target_table: str | None = None,
        target_column: str | None = None,
        replace_phrase: str | None = None,
        created_by: str = "admin",
        branch: str | None = None,
    ) -> dict[str, Any]:
        """Save or update a learned business term, synonym, or company shortcut within a branch."""
        clean_term = re.sub(r"\s+", " ", (term or "").strip().lower())
        clean_meaning = re.sub(r"\s+", " ", (meaning or "").strip())
        if not clean_term or not clean_meaning:
            raise ValueError("Both 'term' and 'meaning' are required.")

        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else LEGACY_BRANCH
        clean_table = target_table.strip() if target_table and target_table.strip() else None
        clean_col = target_column.strip() if target_column and target_column.strip() else None
        clean_rep = replace_phrase.strip() if replace_phrase and replace_phrase.strip() else None

        if not clean_rep:
            # If meaning looks clean and concise (not a long sentence), also use it for query enrichment
            if len(clean_meaning) <= 60 and not clean_meaning.lower().startswith(("select ", "with ")):
                clean_rep = clean_meaning

        with self._connect(read_only=False) as conn:
            existing = conn.execute(
                "SELECT rule_id FROM learned_glossary WHERE branch = ? AND LOWER(term) = ?;",
                [clean_branch, clean_term],
            ).fetchone()
            if existing:
                rule_id = int(existing[0])
                conn.execute(
                    """
                    UPDATE learned_glossary
                    SET meaning = ?, target_table = ?, target_column = ?, replace_phrase = ?, created_by = ?
                    WHERE rule_id = ?;
                    """,
                    [clean_meaning, clean_table, clean_col, clean_rep, created_by, rule_id],
                )
            else:
                row = conn.execute(
                    """
                    INSERT INTO learned_glossary (branch, term, meaning, target_table, target_column, replace_phrase, created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    RETURNING rule_id;
                    """,
                    [clean_branch, clean_term, clean_meaning, clean_table, clean_col, clean_rep, created_by],
                ).fetchone()
                rule_id = int(row[0])

        self._write_audit_log(
            "CHAT_TEACH_RULE",
            created_by,
            f"{clean_term} -> {clean_meaning}",
            None,
            "SUCCESS",
            {"rule_id": rule_id, "branch": clean_branch, "target_table": clean_table, "target_column": clean_col},
            branch=clean_branch,
        )
        return {
            "rule_id": rule_id,
            "branch": clean_branch,
            "term": clean_term,
            "meaning": clean_meaning,
            "target_table": clean_table,
            "target_column": clean_col,
            "replace_phrase": clean_rep,
            "created_by": created_by,
        }

    def list_glossary_rules(self, branch: str | None = None) -> list[dict[str, Any]]:
        """Return active learned business glossary rules (optionally filtered by branch)."""
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        with self._connect(read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT rule_id, branch, term, meaning, target_table, target_column, replace_phrase, created_by, usage_count, created_at
                    FROM learned_glossary
                    WHERE branch = ?
                    ORDER BY usage_count DESC, created_at DESC;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT rule_id, branch, term, meaning, target_table, target_column, replace_phrase, created_by, usage_count, created_at
                    FROM learned_glossary
                    ORDER BY usage_count DESC, created_at DESC;
                    """
                ).fetchall()
        return [
            {
                "rule_id": int(r[0]),
                "branch": str(r[1] or LEGACY_BRANCH),
                "term": r[2],
                "meaning": r[3],
                "target_table": r[4],
                "target_column": r[5],
                "replace_phrase": r[6],
                "created_by": r[7],
                "usage_count": int(r[8] or 0),
                "created_at": _json_safe(r[9]),
            }
            for r in rows
        ]

    def delete_glossary_rule(self, rule_id: int) -> bool:
        """Delete a learned glossary rule by rule_id."""
        with self._connect(read_only=False) as conn:
            row = conn.execute("SELECT rule_id FROM learned_glossary WHERE rule_id = ?;", [rule_id]).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM learned_glossary WHERE rule_id = ?;", [rule_id])
        return True

    def _apply_learned_glossary(
        self,
        user_query: str,
        schemas: list[TableSchemaInfo],
        branch: str | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Match learned business terms in the user query, rewrite safely, and collect prompt hints."""
        rules = self.list_glossary_rules(branch=branch)
        if not rules:
            return user_query, []

        active_tables = {s.table_name.lower() for s in schemas}
        matched: list[dict[str, Any]] = []
        enriched = user_query

        for rule in sorted(rules, key=lambda r: len(r["term"]), reverse=True):
            t_tbl = (rule.get("target_table") or "").strip().lower()
            if t_tbl and t_tbl not in active_tables:
                continue
            term = rule["term"]
            pat = re.compile(rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])", flags=re.IGNORECASE)
            if pat.search(enriched):
                matched.append(rule)
                rep = (rule.get("replace_phrase") or "").strip()
                if rep and rep.lower() != term.lower() and not re.search(rf"(?<![a-z0-9_]){re.escape(rep)}(?![a-z0-9_])", enriched, flags=re.IGNORECASE):
                    enriched = pat.sub(rep, enriched)

        if matched:
            try:
                with self._connect(read_only=False) as conn:
                    for m in matched:
                        conn.execute(
                            "UPDATE learned_glossary SET usage_count = usage_count + 1 WHERE rule_id = ?;",
                            [m["rule_id"]],
                        )
            except Exception:
                pass

        return enriched, matched

    def _handle_teaching_command(
        self,
        user_query: str,
        schemas: list[TableSchemaInfo],
        actor: str,
        lang: str,
        branch: str | None = None,
    ) -> ChatQueryResult | None:
        """Allow users to teach terms/synonyms directly in chat (e.g. 'Yaad rakho: X matlab Y')."""
        q_clean = user_query.strip()
        m = re.match(
            r"^(?:remember|learn|teach|note|yaad\s+rakho|yaad\s+rakhna|seekho|sikho)\s*(?:(:)\s*|\s+)(.+)$",
            q_clean,
            flags=re.IGNORECASE,
        )
        if not m:
            return None

        has_colon = bool(m.group(1))
        body = m.group(2).strip()
        split_m = re.match(
            r"^(.+?)\s+(?:ka\s+matlab|matlab|means|refers\s+to|stands\s+for|is\s+actually|is|=>|->|=)\s+(.+)$",
            body,
            flags=re.IGNORECASE,
        )
        if not split_m:
            if not has_colon:
                return None
            return ChatQueryResult(
                user_query=user_query,
                answer=(
                    "Mujhe sikhane ke liye aise likhein: `Yaad rakho: kachcha maal matlab Raw Metal`"
                    if lang == "hinglish"
                    else "To teach me a term in chat, use: `Remember: kachcha maal means Raw Metal`"
                ),
                generated_sql="",
                execution_status="SUCCESS",
                detected_language=lang,
                learned_from="chat_taught",
            )

        term = split_m.group(1).strip().strip("\"'")
        meaning = re.sub(r"\s+(?:hai|hain|hota hai|hoti hai)[.!]?$", "", split_m.group(2).strip(), flags=re.IGNORECASE).strip("\"'")
        if len(term) < 2 or not meaning:
            return None

        # Auto-link target_table / target_column if meaning mentions an active column or table
        target_table = None
        target_column = None
        meaning_low = meaning.lower()
        for tbl in schemas:
            if tbl.table_name.lower() in meaning_low:
                target_table = tbl.table_name
            for col in tbl.columns:
                cn = col["column_name"].lower()
                if not cn.startswith("_") and (cn == meaning_low or cn.replace("_", " ") == meaning_low):
                    target_table = target_table or tbl.table_name
                    target_column = col["column_name"]
                    break

        saved = self.add_glossary_rule(
            term=term,
            meaning=meaning,
            target_table=target_table,
            target_column=target_column,
            replace_phrase=meaning if len(meaning) <= 60 else None,
            created_by=actor,
            branch=branch,
        )
        msg = (
            f"Theek hai, maine seekh liya! Ab se **{saved['term']}** ka matlab **{saved['meaning']}** samjhunga."
            if lang == "hinglish"
            else f"Got it, I've learned that! From now on **{saved['term']}** means **{saved['meaning']}**."
        )
        return ChatQueryResult(
            user_query=user_query,
            answer=msg,
            generated_sql="",
            speech_text=msg,
            execution_status="SUCCESS",
            detected_language=lang,
            learned_from="chat_taught",
        )

    def _retrieve_relevant_memories(
        self,
        user_query: str,
        allowed_tables: list[str] | set[str] | None,
        limit: int = 4,
        branch: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve RBAC-safe, branch-isolated past learned Q->SQL examples ranked by similarity and feedback."""
        q_norm = self._normalize_question_key(user_query)
        q_toks = self._question_tokens(user_query)
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        allowed_lower = (
            {split_dataset_key(t)[1] if "." in str(t) else t.strip().lower() for t in allowed_tables}
            if allowed_tables is not None
            else None
        )

        with self._connect(read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT memory_id, normalized_question, sample_question, generated_sql,
                           tables_used, source, success_count, positive_feedback, negative_feedback, is_verified
                    FROM learned_qa_memory
                    WHERE branch = ?
                    ORDER BY is_verified DESC, positive_feedback DESC, success_count DESC, last_used_at DESC
                    LIMIT 250;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT memory_id, normalized_question, sample_question, generated_sql,
                           tables_used, source, success_count, positive_feedback, negative_feedback, is_verified
                    FROM learned_qa_memory
                    ORDER BY is_verified DESC, positive_feedback DESC, success_count DESC, last_used_at DESC
                    LIMIT 250;
                    """
                ).fetchall()

        scored: list[dict[str, Any]] = []
        for r in rows:
            try:
                tables_used = json.loads(r[4]) if r[4] else []
            except Exception:
                tables_used = []
            if allowed_lower is not None and any(split_dataset_key(str(t))[1] not in allowed_lower for t in tables_used):
                continue

            neg_fb = int(r[8] or 0)
            pos_fb = int(r[7] or 0)
            is_verified = bool(r[9])
            if neg_fb > pos_fb + (1 if is_verified else 0):
                continue

            mem_norm = str(r[1] or "")
            if mem_norm == q_norm:
                sim = 1.0
            else:
                m_toks = self._question_tokens(str(r[2] or mem_norm))
                if not q_toks or not m_toks:
                    sim = 0.0
                else:
                    inter = len(q_toks & m_toks)
                    union = len(q_toks | m_toks)
                    sim = inter / union if union else 0.0
            if sim < 0.25 and mem_norm != q_norm:
                continue

            rank_score = sim + (0.25 if is_verified else 0.0) + min(pos_fb * 0.08, 0.24) - (neg_fb * 0.15)
            scored.append(
                {
                    "memory_id": int(r[0]),
                    "normalized_question": mem_norm,
                    "sample_question": r[2],
                    "generated_sql": r[3],
                    "tables_used": tables_used,
                    "source": r[5],
                    "success_count": int(r[6] or 1),
                    "positive_feedback": pos_fb,
                    "negative_feedback": neg_fb,
                    "is_verified": is_verified,
                    "similarity": round(sim, 3),
                    "rank_score": rank_score,
                }
            )

        scored.sort(key=lambda item: (item["rank_score"], item["similarity"]), reverse=True)
        return scored[:limit]

    def _find_verified_memory_match(
        self,
        user_query: str,
        memories: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Return a verified SQL memory ONLY when question intent and numbers/codes/flags match safely."""
        if not memories:
            return None
        q_norm = self._normalize_question_key(user_query)
        q_sig = self._extract_signature_markers(user_query)

        for mem in memories:
            if not mem.get("is_verified"):
                continue
            if mem.get("negative_feedback", 0) > mem.get("positive_feedback", 0):
                continue
            if mem.get("normalized_question") == q_norm:
                return mem
            if mem.get("similarity", 0.0) >= 0.90:
                mem_sig = self._extract_signature_markers(mem.get("sample_question", ""))
                if q_sig == mem_sig:
                    return mem
        return None

    def _record_learned_query(
        self,
        user_query: str,
        validated_sql: str,
        rows: list[dict[str, Any]],
        actor: str,
        source: str = "auto_chat",
        is_verified: bool = False,
        branch: str | None = None,
    ) -> int | None:
        """Persist successful validated Q->SQL pairs into branch-scoped learned_qa_memory."""
        if not validated_sql or not rows:
            return None
        q_norm = self._normalize_question_key(user_query)
        if not q_norm:
            return None

        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else LEGACY_BRANCH
        skel, _ = _strip_sql_comments_and_literals(validated_sql)
        tables_used = sorted(_extract_referenced_tables(skel))

        try:
            with self._connect(read_only=False) as conn:
                existing = conn.execute(
                    """
                    SELECT memory_id, generated_sql, is_verified
                    FROM learned_qa_memory
                    WHERE branch = ? AND normalized_question = ?
                    ORDER BY is_verified DESC, last_used_at DESC
                    LIMIT 1;
                    """,
                    [clean_branch, q_norm],
                ).fetchone()
                if existing and str(existing[1]).strip() == validated_sql.strip():
                    mem_id = int(existing[0])
                    conn.execute(
                        """
                        UPDATE learned_qa_memory
                        SET success_count = success_count + 1,
                            is_verified = (is_verified OR ?),
                            last_used_at = CURRENT_TIMESTAMP
                        WHERE memory_id = ?;
                        """,
                        [is_verified, mem_id],
                    )
                    return mem_id

                row = conn.execute(
                    """
                    INSERT INTO learned_qa_memory
                        (branch, normalized_question, sample_question, generated_sql, tables_used, source, is_verified, created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING memory_id;
                    """,
                    [
                        clean_branch,
                        q_norm,
                        user_query.strip(),
                        validated_sql.strip(),
                        json.dumps(tables_used, ensure_ascii=False),
                        source,
                        is_verified,
                        actor,
                    ],
                ).fetchone()
                return int(row[0]) if row else None
        except Exception:
            return None

    def record_feedback(
        self,
        question: str,
        memory_id: int | None = None,
        is_helpful: bool = True,
        correction_note: str | None = None,
        actor: str = "user",
        sql_used: str | None = None,
        branch: str | None = None,
    ) -> dict[str, Any]:
        """Record user thumbs-up/down feedback on a chatbot reply and update learned memory confidence."""
        clean_q = (question or "").strip()
        q_norm = self._normalize_question_key(clean_q)
        target_id = memory_id
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else LEGACY_BRANCH

        with self._connect(read_only=False) as conn:
            if target_id is None and q_norm:
                found = conn.execute(
                    "SELECT memory_id, branch FROM learned_qa_memory WHERE branch = ? AND normalized_question = ? ORDER BY last_used_at DESC LIMIT 1;",
                    [clean_branch, q_norm],
                ).fetchone()
                if found:
                    target_id = int(found[0])

            if target_id is None and is_helpful and sql_used:
                valid_sql = validate_sql_query(sql_used, branch=clean_branch)
                skel, _ = _strip_sql_comments_and_literals(valid_sql)
                tables_used = sorted(_extract_referenced_tables(skel))
                inserted = conn.execute(
                    """
                    INSERT INTO learned_qa_memory
                        (branch, normalized_question, sample_question, generated_sql, tables_used, source, positive_feedback, is_verified, created_by)
                    VALUES (?, ?, ?, ?, ?, 'user_thumbs_up', 1, TRUE, ?)
                    RETURNING memory_id;
                    """,
                    [clean_branch, q_norm or clean_q.lower(), clean_q, valid_sql, json.dumps(tables_used), actor],
                ).fetchone()
                target_id = int(inserted[0]) if inserted else None
            elif target_id is not None:
                br_row = conn.execute(
                    "SELECT branch FROM learned_qa_memory WHERE memory_id = ?;",
                    [target_id],
                ).fetchone()
                if br_row and br_row[0]:
                    clean_branch = str(br_row[0])
                if is_helpful:
                    conn.execute(
                        """
                        UPDATE learned_qa_memory
                        SET positive_feedback = positive_feedback + 1,
                            is_verified = TRUE,
                            source = CASE WHEN source = 'auto_chat' THEN 'user_thumbs_up' ELSE source END,
                            last_used_at = CURRENT_TIMESTAMP
                        WHERE memory_id = ?;
                        """,
                        [target_id],
                    )
                else:
                    conn.execute(
                        """
                        UPDATE learned_qa_memory
                        SET negative_feedback = negative_feedback + 1,
                            is_verified = CASE WHEN source = 'admin_taught' THEN is_verified ELSE FALSE END,
                            last_used_at = CURRENT_TIMESTAMP
                        WHERE memory_id = ?;
                        """,
                        [target_id],
                    )

        self._write_audit_log(
            "CHAT_FEEDBACK_POSITIVE" if is_helpful else "CHAT_FEEDBACK_NEGATIVE",
            actor,
            clean_q,
            sql_used,
            "SUCCESS" if is_helpful else "FLAGGED",
            {"memory_id": target_id, "branch": clean_branch, "is_helpful": is_helpful, "correction_note": (correction_note or "").strip()},
            branch=clean_branch,
        )
        return {
            "status": "saved",
            "branch": clean_branch,
            "memory_id": target_id,
            "is_helpful": is_helpful,
            "verified": bool(is_helpful and target_id is not None),
        }

    def teach_qa_pair(
        self,
        question: str,
        sql_query: str,
        actor: str = "admin",
        allowed_tables: list[str] | set[str] | None = None,
        branch: str | None = None,
    ) -> dict[str, Any]:
        """Validate, dry-run, and permanently save an Admin-taught Question -> SQL rule for a branch."""
        clean_q = (question or "").strip()
        if not clean_q or not (sql_query or "").strip():
            raise ValueError("Both 'question' and 'sql_query' are required.")

        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else LEGACY_BRANCH
        validated_sql, columns, rows = self.execute_validated_sql(
            sql_query,
            allowed_tables=allowed_tables,
            branch=clean_branch,
        )
        q_norm = self._normalize_question_key(clean_q)
        skel, _ = _strip_sql_comments_and_literals(validated_sql)
        tables_used = sorted(_extract_referenced_tables(skel))

        with self._connect(read_only=False) as conn:
            existing = conn.execute(
                "SELECT memory_id FROM learned_qa_memory WHERE branch = ? AND normalized_question = ?;",
                [clean_branch, q_norm],
            ).fetchone()
            if existing:
                mem_id = int(existing[0])
                conn.execute(
                    """
                    UPDATE learned_qa_memory
                    SET sample_question = ?, generated_sql = ?, tables_used = ?,
                        source = 'admin_taught', positive_feedback = positive_feedback + 1,
                        negative_feedback = 0, is_verified = TRUE, created_by = ?,
                        last_used_at = CURRENT_TIMESTAMP
                    WHERE memory_id = ?;
                    """,
                    [clean_q, validated_sql, json.dumps(tables_used, ensure_ascii=False), actor, mem_id],
                )
            else:
                row = conn.execute(
                    """
                    INSERT INTO learned_qa_memory
                        (branch, normalized_question, sample_question, generated_sql, tables_used, source, positive_feedback, is_verified, created_by)
                    VALUES (?, ?, ?, ?, ?, 'admin_taught', 1, TRUE, ?)
                    RETURNING memory_id;
                    """,
                    [clean_branch, q_norm, clean_q, validated_sql, json.dumps(tables_used, ensure_ascii=False), actor],
                ).fetchone()
                mem_id = int(row[0])

        self._write_audit_log(
            "ADMIN_TEACH_QA",
            actor,
            clean_q,
            validated_sql,
            "SUCCESS",
            {"memory_id": mem_id, "branch": clean_branch, "rows_returned": len(rows)},
            branch=clean_branch,
        )
        return {
            "memory_id": mem_id,
            "branch": clean_branch,
            "question": clean_q,
            "generated_sql": validated_sql,
            "tables_used": tables_used,
            "columns": columns,
            "row_count": len(rows),
            "preview_rows": rows[:5],
        }

    def delete_learned_qa(self, memory_id: int) -> bool:
        """Delete a learned Q&A memory entry by memory_id."""
        with self._connect(read_only=False) as conn:
            row = conn.execute("SELECT memory_id FROM learned_qa_memory WHERE memory_id = ?;", [memory_id]).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM learned_qa_memory WHERE memory_id = ?;", [memory_id])
        return True

    def get_learning_summary(self, limit: int = 25, branch: str | None = None) -> dict[str, Any]:
        """Return Admin view of learned Q&A patterns, glossary rules, and queries needing review."""
        safe_limit = max(1, min(limit, 100))
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        where_br = " WHERE branch = ?" if clean_branch is not None else ""
        br_params: list[Any] = [clean_branch] if clean_branch is not None else []
        and_br = " AND branch = ?" if clean_branch is not None else ""

        with self._connect(read_only=True) as conn:
            qa_rows = conn.execute(
                f"""
                SELECT memory_id, sample_question, generated_sql, tables_used, source,
                       success_count, positive_feedback, negative_feedback, is_verified,
                       created_by, last_used_at, branch
                FROM learned_qa_memory
                {where_br}
                ORDER BY is_verified DESC, positive_feedback DESC, success_count DESC, last_used_at DESC
                LIMIT ?;
                """,
                [*br_params, safe_limit],
            ).fetchall()

            stats_row = conn.execute(
                f"""
                SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN is_verified THEN 1 ELSE 0 END), 0),
                       COALESCE(SUM(positive_feedback), 0),
                       COALESCE(SUM(negative_feedback), 0)
                FROM learned_qa_memory
                {where_br};
                """,
                br_params,
            ).fetchone()

            flagged_rows = conn.execute(
                f"""
                SELECT event_type, actor, user_query, generated_sql, execution_status, details, event_timestamp
                FROM audit_logs
                WHERE (
                    (event_type LIKE 'CHAT_QUERY%' AND execution_status IN ('BLOCKED', 'FAILED'))
                    OR event_type = 'CHAT_FEEDBACK_NEGATIVE'
                    OR (event_type = 'CHAT_QUERY' AND details LIKE '%"out_of_scope": true%')
                ){and_br}
                ORDER BY event_timestamp DESC
                LIMIT ?;
                """,
                [*br_params, safe_limit],
            ).fetchall()

        glossary_rules = self.list_glossary_rules(branch=clean_branch)
        learned_queries = [
            {
                "memory_id": int(r[0]),
                "question": r[1],
                "generated_sql": r[2],
                "tables_used": json.loads(r[3]) if r[3] else [],
                "source": r[4],
                "success_count": int(r[5] or 1),
                "positive_feedback": int(r[6] or 0),
                "negative_feedback": int(r[7] or 0),
                "is_verified": bool(r[8]),
                "created_by": r[9],
                "last_used_at": _json_safe(r[10]),
                "branch": str(r[11] or LEGACY_BRANCH),
            }
            for r in qa_rows
        ]

        needs_review: list[dict[str, Any]] = []
        seen_q: set[str] = set()
        for ev_type, actor, uq, g_sql, exec_st, det_raw, ts in flagged_rows:
            q_str = (uq or "").strip()
            if not q_str:
                continue
            q_low = q_str.lower()
            if q_low in seen_q:
                continue
            seen_q.add(q_low)
            det: dict[str, Any] = {}
            if det_raw:
                try:
                    det = json.loads(det_raw)
                except Exception:
                    det = {}
            reason = (
                "Thumbs Down"
                if ev_type == "CHAT_FEEDBACK_NEGATIVE"
                else ("Off-Topic / Unseen" if det.get("out_of_scope") else exec_st)
            )
            needs_review.append(
                {
                    "question": q_str,
                    "actor": actor,
                    "reason": reason,
                    "note": det.get("correction_note") or det.get("error") or "",
                    "last_sql": g_sql or "",
                    "timestamp": _json_safe(ts),
                }
            )

        active_model = (
            self.openai_model
            if self.llm_provider == "openai"
            else (self.gemini_model if self.llm_provider == "gemini" else (self.ollama_model if self.llm_provider == "ollama" else "offline-heuristic"))
        )
        return {
            "llm_provider": self.llm_provider,
            "active_model": active_model,
            "allow_offline_fallback": self.allow_offline_fallback,
            "stats": {
                "total_learned_queries": int(stats_row[0] or 0) if stats_row else 0,
                "verified_queries": int(stats_row[1] or 0) if stats_row else 0,
                "total_positive_feedback": int(stats_row[2] or 0) if stats_row else 0,
                "total_negative_feedback": int(stats_row[3] or 0) if stats_row else 0,
                "total_glossary_rules": len(glossary_rules),
                "needs_review_count": len(needs_review),
            },
            "learned_queries": learned_queries,
            "glossary_rules": glossary_rules,
            "needs_review": needs_review,
        }

    def _find_matching_table_values(
        self,
        user_query: str,
        schemas: list[TableSchemaInfo],
    ) -> dict[str, list[tuple[str, str]]]:
        """Match actual short cell values from active DuckDB tables mentioned in unseen questions."""
        q_lower = (user_query or "").lower()
        words = re.findall(r"[a-z0-9_]+", q_lower)
        if not words:
            return {}

        generic_words = {
            "all", "amount", "and", "any", "are", "average", "avg", "badhiya", "batao", "bataiye",
            "bill", "bills", "bottom", "by", "bye", "category", "code", "count", "credit",
            "customer", "customers", "data", "date", "day", "days", "department", "departments",
            "detail", "details", "dhanyawad", "dikhao", "dispatched", "each", "fine", "for", "from", "give",
            "good", "gst", "haan", "hai", "hain", "hello", "hey", "hi", "highest", "how", "info", "inventory", "invoice",
            "invoices", "item", "items", "ka", "kaun", "ke", "ki", "kitna", "kitne", "kitni",
            "ko", "kya", "ky", "last", "list", "low", "lowest", "many", "max",
            "maximum", "me", "mein", "min", "minimum", "month", "monthly", "months", "mrn", "nahi", "namaste", "name", "no",
            "number", "of", "ok", "okay", "on", "order", "orders", "par", "party", "parties", "per",
            "pending", "po", "price", "product", "products", "purchase", "qty",
            "quantity", "rate", "record", "records", "region", "report", "reports",
            "revenue", "sale", "sales", "se", "show", "shukriya", "so", "status", "stock", "store",
            "summary", "supplier", "suppliers", "table", "tables", "tax", "tell", "thank", "thanks", "the", "theek", "this",
            "to", "today", "top", "total", "trend", "type", "unit", "value", "vendor",
            "vendors", "vs", "warehouse", "week", "weekly", "what", "which", "who", "whose",
            "wise", "with", "year", "yearly", "yes", "yesterday", "closed", "partial", "open",
            "charge", "charges", "chuka", "chuki", "delivery", "dispatch", "due",
            "grn", "nikal", "overdue", "payment",
            "mujhe", "mujhko", "mujko", "mera", "meri", "apna", "aap", "aapne", "tum", "hum",
            "pura", "poora", "poore", "chahiye", "chahie", "predict", "prediction", "forecast",
            "estimate", "estimated", "projected", "rows", "row", "entries", "entry",
            "columns", "column", "fields", "field", "latest", "recent", "oldest", "first",
            "unique", "distinct", "about", "please", "find", "search", "wale", "wali", "wala",
            "bata", "bataye", "batayein", "krwaao", "karwao", "karo", "karna", "sab", "sabhi",
            "saare", "saari", "sara", "sari", "alag", "topic", "excel", "uploaded", "outside",
            "tomorrow", "next", "future", "agle", "agla", "aane", "hoga", "hogi", "over",
            "alright", "overall", "overview", "complete", "full", "mehenga", "sasta", "cheapest",
            "costliest", "yaar", "yrr",
        } | set(self.MONTH_NAME_MAP.keys())
        schema_tokens: set[str] = set()
        for s in schemas:
            schema_tokens.update(re.findall(r"[a-z0-9]+", s.table_name.lower()))
            schema_tokens.update(re.findall(r"[a-z0-9]+", s.department.lower()))
            for c in s.columns:
                schema_tokens.update(re.findall(r"[a-z0-9]+", c["column_name"].lower()))

        meaningful_words = [
            w for w in words
            if len(w) >= 3 and w not in generic_words and w not in schema_tokens and not w.isdigit()
        ]
        if not meaningful_words and not any(w in {"west", "east", "north", "south"} for w in words):
            return {}

        search_terms = list(dict.fromkeys(meaningful_words))[:8]
        if not search_terms:
            search_terms = [w for w in ("west", "east", "north", "south") if w in words]

        matches: dict[str, list[tuple[str, str]]] = {}
        try:
            with self._connect(read_only=True) as conn:
                for tbl in schemas:
                    q_tbl = tbl.sql_ref()
                    tbl_hits: list[tuple[str, str]] = []
                    for col in tbl.columns:
                        cname = col["column_name"]
                        if cname.startswith("_") or str(col.get("data_type", "")).upper() != "VARCHAR":
                            continue
                        if any(skip in cname.lower() for skip in ("remark", "note", "desc", "address")):
                            continue
                        q_col = f'"{cname.replace(chr(34), chr(34)*2)}"'
                        like_sql = " OR ".join(f"LOWER(CAST({q_col} AS VARCHAR)) LIKE ?" for _ in search_terms)
                        like_params = [f"%{t}%" for t in search_terms]
                        try:
                            distinct_vals = conn.execute(
                                f"SELECT DISTINCT {q_col} FROM {q_tbl} "
                                f"WHERE {q_col} IS NOT NULL AND LENGTH(TRIM({q_col})) BETWEEN 2 AND 100 "
                                f"AND ({like_sql}) LIMIT 40;",
                                like_params,
                            ).fetchall()
                        except duckdb.Error:
                            continue
                        exact_hits: list[tuple[str, str]] = []
                        prefix_hits: list[tuple[str, str]] = []
                        matched_tokens_for_prefix: set[str] = set()
                        for (raw_val,) in distinct_vals:
                            val_str = str(raw_val).strip()
                            val_low = val_str.lower()
                            if val_low in generic_words or val_low in schema_tokens:
                                continue
                            if re.search(rf"(?<![a-z0-9]){re.escape(val_low)}(?![a-z0-9])", q_lower):
                                exact_hits.append((cname, val_str))
                                continue
                            val_parts = [p for p in re.findall(r"[a-z0-9]+", val_low) if len(p) >= 4 and p not in generic_words and p not in schema_tokens]
                            if (
                                (len(val_parts) == 1 and val_parts[0] in meaningful_words)
                                or (len(val_parts) >= 2 and all(p in meaningful_words for p in val_parts))
                            ):
                                prefix_hits.append((cname, val_str))
                            elif val_parts and val_parts[0] in meaningful_words and len(val_parts[0]) >= 4:
                                matched_tokens_for_prefix.add(val_parts[0])
                        if exact_hits:
                            tbl_hits.extend(exact_hits)
                        elif prefix_hits:
                            tbl_hits.extend(prefix_hits)
                        elif len(matched_tokens_for_prefix) == 1:
                            tok = next(iter(matched_tokens_for_prefix))
                            tbl_hits.append((cname, f"LIKE:{tok}"))
                    if tbl_hits:
                        tbl_hits.sort(key=lambda pair: len(pair[1]), reverse=True)
                        matches[tbl.table_name] = list(dict.fromkeys(tbl_hits))[:4]
        except Exception:
            return {}
        return matches

    @staticmethod
    def _extract_dynamic_column_mentions(q_lower: str, col_names: list[str]) -> list[str]:
        """Match any active schema column referenced by exact, spaced, compact, or stem-synonym name in the query."""
        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))
        stem_synonyms = {
            "rejection": "reject",
            "rejections": "reject",
            "rejected": "reject",
            "stock": "stock",
            "parts": "part",
            "machines": "machine",
            "shifts": "shift",
            "pieces": "qty",
        }
        expanded_tokens = set(tokens)
        for tok in tokens:
            if tok in stem_synonyms:
                expanded_tokens.add(stem_synonyms[tok])
        matched: list[str] = []
        for col in col_names:
            cl = col.lower()
            spaced = cl.replace("_", " ")
            compact = cl.replace("_", "")
            col_parts = {p for p in cl.split("_") if len(p) >= 3}
            if (
                cl in tokens
                or (len(spaced) >= 4 and re.search(rf"(?<![a-z0-9]){re.escape(spaced)}(?![a-z0-9])", q_lower))
                or (len(compact) >= 4 and compact in tokens)
                or bool(col_parts & expanded_tokens)
                or any(len(t) >= 4 and t in cl for t in expanded_tokens if t in {"reject", "stock", "reorder", "part", "machine", "shift", "pending", "delivery"})
            ):
                if col not in matched:
                    matched.append(col)
        return matched

    def _build_generic_unseen_sql(
        self,
        user_query: str,
        q_lower: str,
        target: TableSchemaInfo,
        col_names: list[str],
        numeric_cols: set[str],
        amt_col: str | None,
        qty_col: str | None,
        where_sql: str,
        explicit_n: int | None,
        sort_dir: str,
        is_single_extreme: bool,
        ordinal_offset: int,
        schemas: list[TableSchemaInfo],
    ) -> str | None:
        """Synthesize SQL dynamically for unseen groupings, arbitrary numeric metrics, and cross-table joins."""
        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))
        q_tbl = f'"{target.table_name.replace(chr(34), chr(34)*2)}"'
        mentioned_cols = self._extract_dynamic_column_mentions(q_lower, col_names)
        mentioned_num_cols = [c for c in mentioned_cols if c in numeric_cols]
        mentioned_cat_cols = [c for c in mentioned_cols if c not in numeric_cols]

        # 1. Cross-table join in offline mode when query references 2 tables sharing a key
        if len(schemas) >= 2 and any(k in q_lower for k in ("join", "across", "both", "dono", "saath", "with incoming", "vs ", "compare")):
            best_other: tuple[int, TableSchemaInfo, str] | None = None
            target_cols_lower = {c.lower() for c in col_names}
            for other in schemas:
                if other.table_name == target.table_name:
                    continue
                other_cols = [c["column_name"] for c in other.columns if not c["column_name"].startswith("_")]
                other_cols_lower = {c.lower() for c in other_cols}
                shared_keys = [k for k in ("item_code", "itemcode", "partycode", "po_number", "so_number", "unitcode") if k in target_cols_lower and k in other_cols_lower]
                if not shared_keys:
                    continue
                other_hits = sum(1 for c in other_cols_lower if c.replace("_", " ") in q_lower or c in tokens)
                if other.table_name.lower() in q_lower or other.department.lower() in q_lower:
                    other_hits += 3
                if other_hits > 0 and (best_other is None or other_hits > best_other[0]):
                    best_other = (other_hits, other, shared_keys[0])
            if best_other:
                _, other_tbl, join_key = best_other
                q_other = f'"{other_tbl.table_name.replace(chr(34), chr(34)*2)}"'
                other_cols = [c["column_name"] for c in other_tbl.columns if not c["column_name"].startswith("_")]
                t_label = next((c for c in ("item_name", "itemname", "partyname", "customer_name", "vendor_name") if c in col_names), None)
                t_num = next((c for c in numeric_cols if c in col_names), None)
                o_num = next((c for c in other_cols if any(h in c.lower() for h in ("pending", "ordered", "dispatched", "amount", "value", "qty", "stock")) and c != join_key), None)
                t_sel = f", a.{t_label}" if t_label else ""
                t_num_sel = f", ROUND(SUM(COALESCE(a.{t_num}, 0)), 2) AS {t_num}" if t_num else ""
                o_num_sel = f", ROUND(SUM(COALESCE(b.{o_num}, 0)), 2) AS {other_tbl.table_name}_{o_num}" if o_num else ""
                grp_by = f"a.{join_key}" + (f", a.{t_label}" if t_label else "")
                lim = explicit_n or 25
                return (
                    f"SELECT a.{join_key}{t_sel}{t_num_sel}{o_num_sel} "
                    f"FROM {q_tbl} a LEFT JOIN {q_other} b ON a.{join_key} = b.{join_key} "
                    f"GROUP BY {grp_by} LIMIT {lim};"
                )

        # Pick active numeric metric: explicitly asked numeric column first, then table primary amount/qty
        metric_col = mentioned_num_cols[0] if mentioned_num_cols else (amt_col or qty_col or (sorted(numeric_cols)[0] if numeric_cols else None))
        if any(k in q_lower for k in ("avg", "average", "औसत")):
            agg_fn = "AVG"
        elif any(k in q_lower for k in ("min", "minimum", "lowest", "smallest", "sabse kam", "न्यूनतम")) and not mentioned_cat_cols:
            agg_fn = "MIN"
        elif any(k in q_lower for k in ("max", "maximum", "highest", "largest", "biggest", "sabse zyada", "अधिकतम")) and not mentioned_cat_cols:
            agg_fn = "MAX"
        else:
            agg_fn = "SUM"

        # 2. Dynamic Group-By or Distinct Breakdown over ANY categorical column
        is_group_q = any(k in q_lower for k in ("wise", "group by", "per ", "each ", "by ", "breakdown", "distribution"))
        grp_col = mentioned_cat_cols[0] if mentioned_cat_cols else None
        if not grp_col and is_group_q:
            for c in col_names:
                if c not in numeric_cols and c != target.primary_key_col:
                    if any(p in q_lower for p in (f"{c} wise", f"{c.replace('_', ' ')} wise", f"by {c}", f"by {c.replace('_', ' ')}", f"per {c}", f"per {c.replace('_', ' ')}")):
                        grp_col = c
                        break

        if grp_col and (tokens & {"how", "many", "unique", "distinct", "count", "kitne", "kitni"} or "कितने" in user_query) and not is_group_q and not ("top" in q_lower):
            return f"SELECT COUNT(DISTINCT {grp_col}) AS unique_{grp_col} FROM {q_tbl}{where_sql};"

        wants_cat_list = bool(
            grp_col
            and (
                is_group_q
                or explicit_n is not None
                or is_single_extreme
                or ordinal_offset > 0
                or any(k in q_lower for k in ("top ", "bottom ", "all ", "sabhi ", "show ", "list ", "dikhao", "kaun", "which ", "summary"))
            )
            and not (tokens & {"detail", "details", "record", "records", "entry", "entries", "rows"})
        )
        if grp_col and wants_cat_list:
            metric_sel = f", ROUND({agg_fn}(COALESCE({metric_col}, 0)), 2) AS {agg_fn.lower()}_{metric_col}" if metric_col else ""
            order_expr = f"{agg_fn.lower()}_{metric_col}" if metric_col else "records"
            lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 20)
            off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
            return (
                f"SELECT COALESCE(CAST({grp_col} AS VARCHAR), 'Unspecified') AS {grp_col}, "
                f"COUNT(*) AS records{metric_sel} "
                f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {order_expr} {sort_dir} LIMIT {lim}{off_sql};"
            )

        # 3. Dynamic ranking or aggregation on ANY explicitly mentioned numeric column (e.g. "average unit_cost", "top 5 by pending_qty")
        if mentioned_num_cols:
            num_c = mentioned_num_cols[0]
            if explicit_n or is_single_extreme or ordinal_offset > 0 or any(k in q_lower for k in ("top ", "bottom ", "which ", "kaunsa ", "kaunsi ")):
                lbl_col = next(
                    (c for c in col_names if c not in numeric_cols and any(h in c.lower() for h in ("name", "party", "customer", "vendor", "item", "code", "number"))),
                    target.primary_key_col or col_names[0],
                )
                pk_sel = f"{target.primary_key_col}, " if (target.primary_key_col and target.primary_key_col != lbl_col and target.primary_key_col in col_names) else ""
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 10)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                return (
                    f"SELECT {pk_sel}{lbl_col}, COALESCE({num_c}, 0) AS {num_c} "
                    f"FROM {q_tbl}{where_sql} ORDER BY {num_c} {sort_dir} LIMIT {lim}{off_sql};"
                )
            having_clause = " HAVING COUNT(*) > 0" if where_sql else ""
            return (
                f"SELECT COUNT(*) AS records, "
                f"ROUND({agg_fn}(COALESCE({num_c}, 0)), 2) AS {agg_fn.lower()}_{num_c} "
                f"FROM {q_tbl}{where_sql}{having_clause};"
            )

        # 4. Filtered list/details when dynamic cell values matched without amount/count override
        if where_sql:
            sel_cols = mentioned_cols[:6] if mentioned_cols else [c for c in col_names[:6]]
            if not sel_cols:
                sel_cols = col_names[:6]
            lim = explicit_n or 25
            return f"SELECT {', '.join(sel_cols)} FROM {q_tbl}{where_sql} LIMIT {lim};"

        return None

    @staticmethod
    def _normalize_devanagari_digits(text: str) -> str:
        """Convert Hindi Devanagari numerals (०-९) into ASCII digits."""
        return text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))

    @classmethod
    def _extract_date_expressions_with_spans(cls, text: str, date_col: str, q_tbl: str, date_sql_expr: str | None = None) -> list[tuple[int, int, str]]:
        """Extract explicit day-level dates (numeric, word-numbers, Hindi/Hinglish, and ranges) with text spans."""
        norm_text = cls._normalize_devanagari_digits(text)
        month_map = cls.MONTH_NAME_MAP
        day_word_map = {
            "one": 1, "first": 1, "ek": 1, "pehli": 1, "पहली": 1, "एक": 1,
            "two": 2, "second": 2, "doosri": 2, "dusri": 2, "दूसरी": 2, "दो": 2,
            "three": 3, "third": 3, "teen": 3, "तीन": 3,
            "four": 4, "fourth": 4, "char": 4, "chaar": 4, "चार": 4,
            "five": 5, "fifth": 5, "paanch": 5, "panch": 5, "पांच": 5, "पाँच": 5,
            "six": 6, "sixth": 6, "chhah": 6, "chhe": 6, "छह": 6,
            "seven": 7, "seventh": 7, "saat": 7, "sat": 7, "सात": 7,
            "eight": 8, "eighth": 8, "aath": 8, "ath": 8, "आठ": 8,
            "nine": 9, "ninth": 9, "nau": 9, "no": 9, "नौ": 9,
            "ten": 10, "tenth": 10, "das": 10, "दस": 10,
            "eleven": 11, "eleventh": 11, "gyarah": 11, "ग्यारह": 11,
            "twelve": 12, "twelfth": 12, "barah": 12, "बारह": 12,
            "thirteen": 13, "thirteenth": 13, "terah": 13, "तेरह": 13,
            "fourteen": 14, "fourteenth": 14, "chaudah": 14, "चौदह": 14,
            "fifteen": 15, "fifteenth": 15, "pandrah": 15, "पंद्रह": 15,
            "sixteen": 16, "sixteenth": 16, "solah": 16, "सोलह": 16,
            "seventeen": 17, "seventeenth": 17, "satrah": 17, "सत्रह": 17,
            "eighteen": 18, "eighteenth": 18, "atharah": 18, "अठारह": 18,
            "nineteen": 19, "nineteenth": 19, "unnis": 19, "उन्नीस": 19,
            "twenty": 20, "twentieth": 20, "bees": 20, "बीस": 20,
            "twenty one": 21, "twenty-one": 21, "twenty first": 21, "ikkis": 21, "इक्कीस": 21,
            "twenty two": 22, "twenty-two": 22, "twenty second": 22, "bais": 22, "बाईस": 22,
            "twenty three": 23, "twenty-three": 23, "twenty third": 23, "teis": 23, "तेईस": 23,
            "twenty four": 24, "twenty-four": 24, "twenty fourth": 24, "chaubis": 24, "चौबीस": 24,
            "twenty five": 25, "twenty-five": 25, "twenty fifth": 25, "pachis": 25, "pachchis": 25, "पच्चीस": 25,
            "twenty six": 26, "twenty-six": 26, "twenty sixth": 26, "chhabbis": 26, "छब्बीस": 26,
            "twenty seven": 27, "twenty-seven": 27, "twenty seventh": 27, "sattais": 27, "सत्ताईस": 27,
            "twenty eight": 28, "twenty-eight": 28, "twenty eighth": 28, "atthais": 28, "अट्ठाईस": 28, "अठाइस": 28,
            "twenty nine": 29, "twenty-nine": 29, "twenty ninth": 29, "untis": 29, "उनतीस": 29,
            "thirty": 30, "thirtieth": 30, "tees": 30, "तीस": 30,
            "thirty one": 31, "thirty-one": 31, "thirty first": 31, "ikattis": 31, "इकतीस": 31,
        }
        found: list[tuple[int, int, str]] = []
        used_spans: list[tuple[int, int]] = []
        dt_sql = date_sql_expr or f"CAST({date_col} AS DATE)"

        def _overlaps(s: int, e: int) -> bool:
            return any(not (e <= us or s >= ue) for us, ue in used_spans)

        def _date_expr(year: int | None, month: int, day: int) -> str | None:
            if not (1 <= month <= 12 and 1 <= day <= 31):
                return None
            if year is not None:
                if year < 100:
                    year += 2000
                return f"DATE '{year:04d}-{month:02d}-{day:02d}'"
            return f"MAKE_DATE(CAST(COALESCE((SELECT MAX(YEAR({dt_sql})) FROM {q_tbl}), 2026) AS INTEGER), {month}, {day})"

        month_pat = "|".join(sorted((re.escape(k) for k in month_map.keys()), key=len, reverse=True))
        day_word_pat = "|".join(sorted((re.escape(k) for k in day_word_map.keys()), key=len, reverse=True))

        # 0. Compact same-month ranges: "1-10 Oct", "1 to 10 Oct", "1 se 10 October 2026"
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:-|to|se|tak|से)\s*(\d{{1,2}})(?:st|nd|rd|th)?[\s/-]+({month_pat})(?:\s*,?\s*(20\d{{2}})|[-/](20\d{{2}}|\d{{2}}))?(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            yr_str = m.group(4) or m.group(5)
            yr = int(yr_str) if yr_str else None
            mon = month_map[m.group(3).lower()]
            e1 = _date_expr(yr, mon, int(m.group(1)))
            e2 = _date_expr(yr, mon, int(m.group(2)))
            if e1 and e2:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), m.end(), e1))
                found.append((m.start() + 1, m.end(), e2))

        # 1. YYYY-MM-DD / YYYY/MM/DD / YYYY MM DD (handles spoken "2026 10 9")
        for m in re.finditer(r"\b(20\d{2})[-/.\s]+(\d{1,2})[-/.\s]+(\d{1,2})\b", norm_text):
            if _overlaps(m.start(), m.end()):
                continue
            expr = _date_expr(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if expr:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), m.end(), expr))

        # 2. DD-MM-YYYY / DD/MM/YYYY / DD-MM-YY or space-separated DD MM YYYY
        for m in re.finditer(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b|\b(\d{1,2})\s+(\d{1,2})\s+(20\d{2})\b", norm_text):
            if _overlaps(m.start(), m.end()):
                continue
            d_val = int(m.group(1) or m.group(4))
            m_val = int(m.group(2) or m.group(5))
            y_val = int(m.group(3) or m.group(6))
            expr = _date_expr(y_val, m_val, d_val)
            if expr:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), m.end(), expr))

        # 2b. Merged spoken dates like "2026 109" -> 2026-10-09 or "2026 1015" -> 2026-10-15
        for m in re.finditer(r"\b(20\d{2})[-/.\s]*(\d{3,4})\b", norm_text):
            if _overlaps(m.start(), m.end()):
                continue
            yr = int(m.group(1))
            md = m.group(2)
            mm, dd = None, None
            if len(md) == 4:
                mm, dd = int(md[:2]), int(md[2:])
            elif len(md) == 3:
                if md[:2] in {"10", "11", "12"} and 1 <= int(md[2:]) <= 9:
                    mm, dd = int(md[:2]), int(md[2:])
                elif 1 <= int(md[0]) <= 9 and 1 <= int(md[1:]) <= 31:
                    mm, dd = int(md[0]), int(md[1:])
            if mm is not None and dd is not None:
                expr = _date_expr(yr, mm, dd)
                if expr:
                    used_spans.append((m.start(), m.end()))
                    found.append((m.start(), m.end(), expr))

        # 3. 15 Oct 2026 / 09-Oct-2026 / 09/Oct/26 / 15th Oct / 15 October / 15 अक्टूबर 2026
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])(\d{{1,2}})(?:st|nd|rd|th)?[\s/-]+({month_pat})(?:\s*,?\s*(20\d{{2}})|[-/](20\d{{2}}|\d{{2}}))?(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            yr_str = m.group(3) or m.group(4)
            expr = _date_expr(
                int(yr_str) if yr_str else None,
                month_map[m.group(2).lower()],
                int(m.group(1)),
            )
            if expr:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), m.end(), expr))

        # 3b. Spoken word dates: "nau October", "fifteen October", "पंद्रह अक्टूबर"
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])({day_word_pat})\s+(?:of\s+)?({month_pat})(?:\s*,?\s*(20\d{{2}}))?(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            d_key = re.sub(r"\s+", " ", m.group(1).lower().strip())
            d_num = day_word_map.get(d_key)
            mon = month_map.get(m.group(2).lower())
            if d_num and mon:
                expr = _date_expr(int(m.group(3)) if m.group(3) else None, mon, d_num)
                if expr:
                    used_spans.append((m.start(), m.end()))
                    found.append((m.start(), m.end(), expr))

        # 4. Oct 15, 2026 / Oct 15 / Oct-15-2026 / October fifteen (keep Apr-26 & Oct 25 free for month-year parsing)
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])({month_pat})(?:\s+(\d{{1,2}})(st|nd|rd|th)?(?:\s*,?\s*(20\d{{2}}))?|[-/](\d{{1,2}})[-/](20\d{{2}}|\d{{2}}))(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            if m.group(2) is not None:
                day_num = int(m.group(2))
                ord_sfx = m.group(3)
                yr_explicit = m.group(4)
                prefix_ctx = norm_text[max(0, m.start() - 16):m.start()]
                has_day_cue = bool(
                    ord_sfx
                    or yr_explicit
                    or re.search(r"(?:\b(?:on|date|dt|tarik|tarikh|dated)|तारीख)\s+$", prefix_ctx, flags=re.IGNORECASE)
                )
                if 20 <= day_num <= 29 and not has_day_cue:
                    continue
            day_str = m.group(2) or m.group(5)
            yr_str = m.group(4) or m.group(6)
            expr = _date_expr(
                int(yr_str) if yr_str else None,
                month_map[m.group(1).lower()],
                int(day_str),
            )
            if expr:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), m.end(), expr))

        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])({month_pat})\s+({day_word_pat})(?:\s*,?\s*(20\d{{2}}))?(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            d_key = re.sub(r"\s+", " ", m.group(2).lower().strip())
            d_num = day_word_map.get(d_key)
            mon = month_map.get(m.group(1).lower())
            if d_num and mon:
                expr = _date_expr(int(m.group(3)) if m.group(3) else None, mon, d_num)
                if expr:
                    used_spans.append((m.start(), m.end()))
                    found.append((m.start(), m.end(), expr))

        found.sort(key=lambda x: x[0])
        return found

    @classmethod
    def _extract_date_expressions(cls, text: str, date_col: str, q_tbl: str) -> list[str]:
        """Extract explicit dates (numeric, word-numbers, Hindi/Hinglish, and ranges) as DuckDB DATE SQL."""
        return [expr for _, _, expr in cls._extract_date_expressions_with_spans(text, date_col, q_tbl)]

    @classmethod
    def _extract_month_mentions(cls, text: str, skip_spans: list[tuple[int, int]] | None = None) -> list[tuple[int | None, int]]:
        """Extract ordered (year_or_None, month_1_12) mentions from month names, YYYY-MM, MM-YYYY, or MMM-YY."""
        norm_text = cls._normalize_devanagari_digits(text or "")
        if not norm_text.strip():
            return []
        used_spans: list[tuple[int, int]] = list(skip_spans or [])
        found: list[tuple[int, int | None, int]] = []
        month_pat = "|".join(sorted((re.escape(k) for k in cls.MONTH_NAME_MAP), key=len, reverse=True))

        def _overlaps(s: int, e: int) -> bool:
            return any(not (e <= us or s >= ue) for us, ue in used_spans)

        # A. YYYY-MM or YYYY/MM (not full YYYY-MM-DD)
        for m in re.finditer(r"(?<![\d-])(20\d{2})[-/](\d{1,2})(?![\d/-])", norm_text):
            if _overlaps(m.start(), m.end()):
                continue
            yr, mon = int(m.group(1)), int(m.group(2))
            if 1 <= mon <= 12:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), yr, mon))

        # B. MM-YYYY or MM/YYYY
        for m in re.finditer(r"(?<![\d/-])(\d{1,2})[-/](20\d{2})(?![\d-])", norm_text):
            if _overlaps(m.start(), m.end()):
                continue
            mon, yr = int(m.group(1)), int(m.group(2))
            if 1 <= mon <= 12:
                used_spans.append((m.start(), m.end()))
                found.append((m.start(), yr, mon))

        # C. Month YYYY / Month-YYYY / Month-YY / Month 25 ("April 2026", "Apr-26", "Oct 25", "अप्रैल 2026")
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])({month_pat})(?:\s*,?\s*(20\d{{2}})|(?:\s+|[-/])(2\d)|[-/](\d{{2}}))(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            yr_raw = m.group(2) or m.group(3) or m.group(4)
            yr = int(yr_raw)
            if yr < 100:
                yr += 2000
            mon = cls.MONTH_NAME_MAP[m.group(1).lower()]
            used_spans.append((m.start(), m.end()))
            found.append((m.start(), yr, mon))

        # D. YYYY Month (e.g. "2026 October", "2026-Oct")
        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])(20\d{{2}})[\s/-]+({month_pat})(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            yr = int(m.group(1))
            mon = cls.MONTH_NAME_MAP[m.group(2).lower()]
            used_spans.append((m.start(), m.end()))
            found.append((m.start(), yr, mon))

        # E. Standalone month names (e.g. "April", "May", "Oct", "अप्रैल") with English modal guard for "may"
        has_explicit_may_ctx = bool(
            re.search(
                r"\b(?:in|of|for|from|to|between|till|until|on)\s+may\b"
                r"|\bmay\s+(?:month|mahine|mahina|ka|ki|ke|me|mein|sales?|purchases?|invoices?|bills?|data|records?|details?|list|entries|totals?|summary|20\d{2})\b",
                norm_text,
                flags=re.IGNORECASE,
            )
        )
        is_modal_may = bool(cls.MONTH_MODAL_GUARD_RE.search(norm_text)) and not has_explicit_may_ctx

        for m in re.finditer(
            rf"(?<![\w\u0900-\u097F])({month_pat})(?![\w\u0900-\u097F])",
            norm_text,
            flags=re.IGNORECASE,
        ):
            if _overlaps(m.start(), m.end()):
                continue
            tok_low = m.group(1).lower()
            if tok_low == "may" and is_modal_may:
                continue
            used_spans.append((m.start(), m.end()))
            found.append((m.start(), None, cls.MONTH_NAME_MAP[tok_low]))

        found.sort(key=lambda item: item[0])
        result: list[tuple[int | None, int]] = []
        for _, yr, mon in found:
            if (yr, mon) not in result:
                result.append((yr, mon))
        return result

    def _extract_date_filter_sql(
        self,
        user_query: str,
        date_col: str | None,
        q_tbl: str,
        schema: TableSchemaInfo | None = None,
    ) -> tuple[str | None, str | None]:
        """Return (SQL WHERE clause, human label) for any explicit/month/relative date in the prompt."""
        if not date_col:
            return None, None
        dt_sql = self._sql_date_expr(date_col, schema)
        q_lower = re.sub(
            r"\b(month|date|day|line|item|trans|party|vendor|supplier|unit)-wise\b",
            r"\1 wise",
            user_query.lower(),
        )
        is_compare = any(k in q_lower for k in ("vs", "versus", "compar", "comprision", "mukable", "difference", "diff")) or any(
            h in user_query for h in ("मुकाबले", "तुलना", "अंतर")
        )

        span_exprs = self._extract_date_expressions_with_spans(user_query, date_col, q_tbl, date_sql_expr=dt_sql)
        exprs = [expr for _, _, expr in span_exprs]
        if len(exprs) >= 2 and (
            any(k in q_lower for k in ("between", "from", "to", "se", "tak", "and", "beech", "till", "until"))
            or "से" in user_query
            or "तक" in user_query
            or "बीच" in user_query
            or bool(re.search(r"\b\d{1,2}\s*-\s*\d{1,2}\b", user_query))
        ):
            return f"{dt_sql} BETWEEN LEAST({exprs[0]}, {exprs[1]}) AND GREATEST({exprs[0]}, {exprs[1]})", "date_range"
        if len(exprs) >= 1:
            return f"{dt_sql} = {exprs[0]}", "specific_date"

        # Month-name / YYYY-MM / MM-YYYY references (single, range like "April to June", or multi-month compare)
        wants_all_years = bool(
            re.search(
                r"\b(?:all\s+years?|every\s+year|each\s+year|across\s+years?|multi[\s-]*year|"
                r"saare\s+saal|har\s+saal|sabhi\s+saal|year\s*wise|yearly)\b",
                q_lower,
            )
            or any(h in user_query for h in ("हर साल", "सारे साल", "सभी साल", "साल के हिसाब"))
        )
        day_spans = [(s, e) for s, e, _ in span_exprs]
        months = self._extract_month_mentions(user_query, skip_spans=day_spans)
        if months:
            if len(months) >= 2:
                has_range_cue = (
                    any(k in q_lower for k in ("between", "from", "to", "se", "tak", "till", "until", "through", "beech"))
                    or any(h in user_query for h in ("से", "तक", "बीच"))
                    or bool(re.search(r"(?:[a-z\u0900-\u097F0-9])\s*-\s*(?:[a-z\u0900-\u097F0-9])", q_lower))
                ) and not is_compare
                if has_range_cue:
                    (y1, m1), (y2, m2) = months[0], months[-1]
                    if y1 is not None and y2 is not None:
                        return (
                            f"((YEAR({dt_sql}) * 100 + MONTH({dt_sql})) BETWEEN {y1 * 100 + m1} AND {y2 * 100 + m2})",
                            "month_range",
                        )
                    yr_only = y1 or y2
                    if yr_only is not None:
                        if m1 <= m2:
                            return f"(YEAR({dt_sql}) = {yr_only} AND MONTH({dt_sql}) BETWEEN {m1} AND {m2})", "month_range"
                        return (
                            f"((YEAR({dt_sql}) * 100 + MONTH({dt_sql})) BETWEEN {yr_only * 100 + m1} AND {(yr_only + 1) * 100 + m2})",
                            "month_range",
                        )
                    if m1 <= m2:
                        if not wants_all_years:
                            return (
                                f"(YEAR({dt_sql}) = (SELECT MAX(YEAR({dt_sql})) FROM {q_tbl} WHERE MONTH({dt_sql}) BETWEEN {m1} AND {m2}) "
                                f"AND MONTH({dt_sql}) BETWEEN {m1} AND {m2})",
                                "month_range",
                            )
                        return f"MONTH({dt_sql}) BETWEEN {m1} AND {m2}", "month_range"
                    if not wants_all_years:
                        return (
                            f"((YEAR({dt_sql}) * 100 + MONTH({dt_sql})) BETWEEN "
                            f"COALESCE((SELECT MAX(YEAR({dt_sql})) FROM {q_tbl} WHERE MONTH({dt_sql}) = {m1}), YEAR(CURRENT_DATE)) * 100 + {m1} "
                            f"AND (COALESCE((SELECT MAX(YEAR({dt_sql})) FROM {q_tbl} WHERE MONTH({dt_sql}) = {m1}), YEAR(CURRENT_DATE)) + 1) * 100 + {m2})",
                            "month_range",
                        )
                    return f"(MONTH({dt_sql}) >= {m1} OR MONTH({dt_sql}) <= {m2})", "month_range"

                if all(yr is not None for yr, _ in months):
                    ym_list = ", ".join(str(yr * 100 + mon) for yr, mon in months if yr is not None)
                    return f"(YEAR({dt_sql}) * 100 + MONTH({dt_sql})) IN ({ym_list})", "month_compare"
                mon_list = ", ".join(str(mon) for _, mon in months)
                if not wants_all_years:
                    return (
                        f"(YEAR({dt_sql}) = (SELECT MAX(YEAR({dt_sql})) FROM {q_tbl} WHERE MONTH({dt_sql}) IN ({mon_list})) "
                        f"AND MONTH({dt_sql}) IN ({mon_list}))",
                        "month_compare",
                    )
                return f"MONTH({dt_sql}) IN ({mon_list})", "month_compare"

            yr, mon = months[0]
            if yr is not None:
                return f"(YEAR({dt_sql}) = {yr} AND MONTH({dt_sql}) = {mon})", "month"
            if not wants_all_years:
                return (
                    f"(YEAR({dt_sql}) = (SELECT MAX(YEAR({dt_sql})) FROM {q_tbl} WHERE MONTH({dt_sql}) = {mon}) "
                    f"AND MONTH({dt_sql}) = {mon})",
                    "month",
                )
            return f"MONTH({dt_sql}) = {mon}", "month"

        tokens = set(re.findall(r"[a-z0-9\u0900-\u097F]+", q_lower))
        if not is_compare:
            word_day_nums = {
                "one": 1, "ek": 1,
                "two": 2, "do": 2,
                "three": 3, "teen": 3,
                "four": 4, "chaar": 4, "char": 4,
                "five": 5, "paanch": 5, "panch": 5,
                "six": 6, "chhe": 6, "che": 6,
                "seven": 7, "saat": 7,
                "eight": 8, "aath": 8,
                "nine": 9, "nau": 9,
                "ten": 10, "das": 10,
                "fifteen": 15, "pandrah": 15,
                "thirty": 30, "tees": 30,
            }
            m_rel_days = re.search(
                r"\b(?:last|past|recent|previous|pichle|pichhle|pichli|pichhli|aakhri|akhri|beete)\s+"
                r"(\d{1,3}|" + "|".join(word_day_nums) + r")\s+"
                r"(?:days?|din(?:on|o)?|दिन(?:ों)?)\b",
                q_lower,
            )
            if m_rel_days:
                raw_n = m_rel_days.group(1)
                n_days = int(raw_n) if raw_n.isdigit() else word_day_nums.get(raw_n, 0)
                if 1 <= n_days <= 365:
                    if n_days == 1:
                        return (
                            f"{dt_sql} = (SELECT MAX({dt_sql}) FROM {q_tbl})",
                            "today",
                        )
                    return (
                        f"{dt_sql} BETWEEN (SELECT MAX({dt_sql}) - INTERVAL {n_days - 1} DAY FROM {q_tbl}) "
                        f"AND (SELECT MAX({dt_sql}) FROM {q_tbl})",
                        "last_n_days",
                    )
            m_plain_days = re.search(
                r"(?<!top\s)(?<!best\s)(?<!peak\s)(?<!last\s)(?<!past\s)(?<!over\s)(?<!more\s)"
                r"(?<!less\s)(?<!than\s)(?<!credit\s)\b(\d{1,3}|" + "|".join(word_day_nums) + r")\s+"
                r"(?:days|din(?:on|o)?|दिन(?:ों)?)\b"
                r"(?!\s+(?:ago|old|later|after|pehle|baad|credit|due|gap|limit|warranty|period|term)\b)",
                q_lower,
            )
            if m_plain_days and not any(k in q_lower for k in ("highest", "lowest", "bottom", "credit", "crdays", ">", "<")):
                raw_n = m_plain_days.group(1)
                n_days = int(raw_n) if raw_n.isdigit() else word_day_nums.get(raw_n, 0)
                if 2 <= n_days <= 365:
                    return (
                        f"{dt_sql} BETWEEN (SELECT MAX({dt_sql}) - INTERVAL {n_days - 1} DAY FROM {q_tbl}) "
                        f"AND (SELECT MAX({dt_sql}) FROM {q_tbl})",
                        "last_n_days",
                    )
            if "yesterday" in tokens or "kal" in tokens or "कल" in user_query:
                return (
                    f"{dt_sql} = (SELECT MAX({dt_sql}) - INTERVAL 1 DAY FROM {q_tbl})",
                    "yesterday",
                )
            if "today" in tokens or "aaj" in tokens or "आज" in user_query:
                return (
                    f"{dt_sql} = (SELECT MAX({dt_sql}) FROM {q_tbl})",
                    "today",
                )
            if (
                re.search(r"\b(?:last|previous|prev|pichle|pichhle)\s+(?:week|hafta|hafte)\b", q_lower)
                or "पिछले हफ्ते" in user_query
                or "पिछले सप्ताह" in user_query
            ):
                return (
                    f"DATE_TRUNC('week', {dt_sql}) = ("
                    f"SELECT DISTINCT DATE_TRUNC('week', {dt_sql}) FROM {q_tbl} "
                    f"WHERE {dt_sql} IS NOT NULL ORDER BY 1 DESC LIMIT 1 OFFSET 1)",
                    "last_n_days",
                )
            if "this week" in q_lower or "इस हफ्ते" in user_query or "इस सप्ताह" in user_query:
                return (
                    f"DATE_TRUNC('week', {dt_sql}) = (SELECT DATE_TRUNC('week', MAX({dt_sql})) FROM {q_tbl})",
                    "this_week",
                )
            if (
                re.search(r"\b(?:last|previous|prev|pichle|pichhle|pichli|pichhli|beete)\s+(?:month|mahine|mahina|mah|maah)\b", q_lower)
                or "पिछले महीने" in user_query
                or "पिछले माह" in user_query
            ):
                return (
                    f"DATE_TRUNC('month', {dt_sql}) = ("
                    f"SELECT DISTINCT DATE_TRUNC('month', {dt_sql}) FROM {q_tbl} "
                    f"WHERE {dt_sql} IS NOT NULL ORDER BY 1 DESC LIMIT 1 OFFSET 1)",
                    "last_month",
                )
            if self._is_current_month_phrase(q_lower, user_query):
                return (
                    f"DATE_TRUNC('month', {dt_sql}) = (SELECT DATE_TRUNC('month', MAX({dt_sql})) FROM {q_tbl})",
                    "this_month",
                )
        return None, None

    @staticmethod
    def _extract_ordinal_offset(q_lower: str, user_query: str = "") -> int:
        """Return 0-based SQL OFFSET for ordinal rank asks ('second highest' -> 1, '3rd highest' -> 2)."""
        ordinal_pairs = (
            (1, ("second highest", "2nd highest", "second top", "2nd top", "second largest", "second biggest", "second lowest", "2nd lowest", "dusra sabse", "dusri sabse", "दूसरा सबसे", "दूसरी सबसे")),
            (2, ("third highest", "3rd highest", "third top", "3rd top", "third largest", "third lowest", "3rd lowest", "teesra sabse", "teesri sabse", "तीसरा सबसे", "तीसरी सबसे")),
            (3, ("fourth highest", "4th highest", "fourth top", "4th top", "chautha sabse", "चौथा सबसे")),
            (4, ("fifth highest", "5th highest", "fifth top", "5th top", "panchva sabse", "पांचवा सबसे")),
        )
        for off, phrases in ordinal_pairs:
            if any(p in q_lower or (user_query and p in user_query) for p in phrases):
                return off
        return 0

    @staticmethod
    def _extract_limit_and_order(q_lower: str) -> tuple[int | None, str, bool]:
        """Extract exact requested N limit, ASC/DESC direction, and whether query asks for a single peak/lowest."""
        q_for_limit = re.sub(
            r"\b(?:last|past|recent|previous|pichle|pichhle|aakhri|next|first)\s+\d{1,3}\s+(?:days?|din(?:on|o)?|weeks?|months?|years?)\b",
            " ",
            q_lower,
        )
        m_num = re.search(
            r"\b(?:top|bottom|first|last|latest|recent|oldest|sample)\s+(\d{1,3})\b"
            r"|\b(\d{1,3})\s+(?:highest|lowest|top|latest|recent|oldest|sample)\b",
            q_for_limit,
        )
        explicit_n = int(m_num.group(1) or m_num.group(2)) if m_num else None
        if explicit_n is not None:
            explicit_n = max(1, min(explicit_n, 100))

        lowest_words = (
            "lowest", "minimum", "smallest", "least", "worst", "bottom",
            "sabse kam", "sabse chota", "kam se kam",
            "सबसे कम", "सबसे छोटा", "सबसे छोटी", "न्यूनतम",
        )
        highest_words = (
            "highest", "highst", "maximum", "largest", "biggest",
            "sabse zyada", "sabse jyada", "sabse bada", "kis din", "which day",
            "सबसे ज्यादा", "सबसे ज़्यादा", "सबसे बड़ा", "सबसे बड़ी", "अधिकतम", "किस दिन",
        )
        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))
        is_asc_req = bool(tokens & {"ascending", "asc"}) or any(
            p in q_lower for p in ("increasing order", "chhote se bada", "badhte kram", "small to large", "oldest first")
        )
        is_desc_req = bool(tokens & {"descending", "desc"}) or any(
            p in q_lower for p in ("decreasing order", "bade se chhota", "ghatte kram", "large to small", "latest first", "newest first")
        )
        is_low = any(w in q_lower for w in lowest_words) or bool(tokens & {"min", "lowest", "bottom"})
        is_high = any(w in q_lower for w in highest_words) or bool(tokens & {"max", "highest", "highst", "top"})
        if is_asc_req and not is_desc_req:
            sort_dir = "ASC"
        elif is_desc_req and not is_asc_req:
            sort_dir = "DESC"
        else:
            sort_dir = "ASC" if (is_low and not is_high) else "DESC"
        is_plural_list = any(k in q_lower for k in ("wise", "list", "breakdown", "all ", "per ", "each ", "top ")) or bool(
            tokens & {"parties", "invoices", "items", "days"}
        )
        is_single_extreme = (is_high or is_low) and explicit_n is None and not is_plural_list
        return explicit_n, sort_dir, is_single_extreme

    @staticmethod
    def _normalize_spoken_code_text(text: str) -> str:
        """Convert spoken digit words/punctuation around code prefixes (PC/IN/UC/ITM) into compact tokens."""
        digit_words = {
            "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
            "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
            "ten": "10", "dash": "-", "hyphen": "-", "dot": ".", "point": ".", "slash": "/",
        }
        # Only rewrite spans starting with PC / IN / UC / ITM followed by spoken code parts
        def _repl_span(match: re.Match[str]) -> str:
            parts = match.group(0).split()
            out = [parts[0].upper()]
            for tok in parts[1:]:
                low = tok.lower()
                if low in digit_words:
                    out.append(digit_words[low])
                else:
                    out.append(tok.upper())
            return "".join(out)

        spoken_tok = (
            r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|dash|hyphen|dot|point|slash|\d+"
            r"|(?!(?:ki|ka|ke|ko|se|me|mein|par|or|vs|and|aur|to|for|of|on|in|is|the|top|all|gst|tax|sale|total|bill|bills)\b)[a-z]{2,4}\d*)"
        )
        return re.sub(
            rf"\b(?:PC|IN|UC|ITM)\s+(?:{spoken_tok})(?:\s+{spoken_tok}){{0,7}}\b",
            _repl_span,
            text,
            flags=re.IGNORECASE,
        )

    @staticmethod
    def _is_current_month_phrase(q_lower: str, user_query: str = "") -> bool:
        """Return True when the prompt asks about the single current/latest month ('this month', 'is month', 'iss mahine')."""
        return bool(
            any(
                p in q_lower
                for p in (
                    "this month",
                    "current month",
                    "latest month",
                    "ongoing month",
                    "present month",
                    "is mahine",
                    "iss mahine",
                    "is mahina",
                    "iss mahina",
                )
            )
            or "इस महीने" in (user_query or "")
            or re.search(
                r"(?<!\bwhat\s)(?<!\bwhich\s)(?<!\bhow\s)(?<!\bwhy\s)\b(?:is|iss|es|ish)\s+(?:month|mahine|mahina)\b",
                q_lower,
            )
        )

    @classmethod
    def _is_available_months_query(cls, q_lower: str, user_query: str = "") -> bool:
        """Return True when the user asks which months' reports/data exist (not ranking highest/lowest month or asking about current month)."""
        if cls._is_current_month_phrase(q_lower, user_query):
            return False
        if any(
            k in q_lower
            for k in ("highest", "lowest", "top ", "bottom ", "best ", "worst ", "sabse", "compare", "vs ", "versus", "predict", "forecast")
        ):
            return False
        if any(h in user_query for h in ("सबसे", "तुलना")):
            return False
        return bool(
            re.search(
                r"\b(?:"
                r"(?:kaun|kon)(?:[\s-]+(?:kaun|kon))?(?:\s+se|\s+sa|\s+si)?\s+(?:month|months|mahine|mahina|mahino)\b"
                r"|(?:kaunse|kaunsa|kis|kin)\s+(?:kis\s+)?(?:month|months|mahine|mahina|mahino)\b"
                r"|(?:which|what)\s+months?(?:\s+(?:data|report|reports|are|do|is))?\b"
                r"|(?:available|uploaded|all|total|how\s+many|kitne)\s+months?\b"
                r"|(?:month|months|mahine)\s+(?:available|uploaded|hai|hain)\b"
                r"|(?:mahine|month)\s+(?:ki|ka|ke)\s+(?:report|reports|data)\s+(?:hai|hain|yahan|aapke|available|uplabdh)\b"
                r")",
                q_lower,
            )
            or any(h in user_query for h in ("कौन-कौन से महीने", "कौन से महीने", "किस किस महीने"))
        )

    @staticmethod
    def _normalize_voice_stt_text(text: str, extra_vocab: set[str] | None = None) -> str:
        """Clean & fuzzy-predict Hinglish/Indian-English voice transcription artifacts without altering normal queries."""
        cleaned = (text or "").strip()
        if not cleaned:
            return cleaned
        # Strip leading wake-up fillers ("hello hello mujhe...") when followed by a real request/query
        cleaned = re.sub(
            r"^(?:hello|hi|hey|ok|okay)(?:[\s,]+(?:hello|hi|hey|ok|okay))*\s+"
            r"(?=(?:mujhe|mujhko|mujko|mera|meri|mai|main|maine|mene|humne|aap|aapne|aapane|"
            r"ye|yeh|kya|kitna|kitni|kitne|kaun|kaunsa|kaunse|kaunsi|konsa|konse|"
            r"pichla|pichhla|last|previous|what|which|who|show|give|tell|get|top|total|month|"
            r"april|may|june|july|august|september|october|november|december|january|february|march|"
            r"summary|samri|samari|summery|sumry|predict|pridict|forecast|forcast|sale|sales|"
            r"purchase|purches|mrn|invoice|gst|party|item|stock)\b)",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        cleaned = re.sub(r"कौन[\s-]+कौन|कौन", "kaun", cleaned)
        cleaned = re.sub(
            r"\b(?:si|see|c|se)\s+man\b(?=\s+(?:ki|ka|ke|me|mein|report|data)\b)",
            "se month",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\b(?:iss|ish|es)\s+(?=(?:month|months|mahine|mahina|manth|manths|week|hafta|hafte|saal)\b)",
            "is ",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\b(?:manth|manths|mont|moth|mnth|monhts)\b", "month", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\byahan\s+per\b", "yahan par", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:samri|samari|sumry|summery|samree)\b|समरी", "summary", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bchahie\b", "chahiye", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:pridict|predik|predect)\b", "predict", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:forcast|forcaste|forecost)\b", "forecast", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:ssale|saale|salee|ssales|saless|salese|sles|sael|slas|salse)\b", "sale", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(
            r"\b(total|today(?:'s)?|yesterday(?:'s)?|month(?:ly)?|daily|annual|yearly|net|gross|highest|lowest|volume|party|customer|ki|ka|me|mein)\s+(?:cell|sell|sail)s?\b",
            r"\1 sale",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\b(?:invois|invoys|invoic|invoce|invocie)\b|\bin\s+voice\b", "invoice", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:purches|parches|parchase|puchase|purchse|prchase|purchas|purcahse)\b", "purchase", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bxl\b", "excel", cleaned, flags=re.IGNORECASE)
        # Web Speech STT homophones for "today" / "today's" (e.g. "what is today's total sale" -> "what is 2 days total sale")
        cleaned = re.sub(
            r"\b(what(?:\s+(?:is|was)|['’]?s))\s+(?:2|two|to)[-\s]+day(?:s|['’]s|s['’])?\b"
            r"(?!\s+(?:ago|later|after|before|back|from|credit|old|worth)\b)",
            r"\1 today's",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\b(day\s+|up\s+)?to\s+day(?:s)?(['’]s)?\b(?!\s+(?:ago|later|old|month|months|week|weeks|year|years)\b)",
            lambda m: m.group(0) if m.group(1) else ("today's" if m.group(2) else "today"),
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\b(?:(last|past|recent|previous|pichle|pichhle|aakhri|for|in|after|next|every)\s+)?(?:2|two)[-\s]+day(['’]s)?\b"
            r"(?!s\b|\s+(?:ago|old|credit|gap|limit|due|delivery|warranty|period|term)\b)",
            lambda m: m.group(0) if m.group(1) else ("today's" if m.group(2) else "today"),
            cleaned,
            flags=re.IGNORECASE,
        )

        fuzzy_vocab = sorted(
            {
                "predict", "prediction", "forecast", "summary", "purchase", "invoice",
                "highest", "lowest", "average", "monthly", "months", "supplier", "customer",
                "quantity", "challan", "amount", "january", "february", "august",
                "september", "october", "november", "december",
            }
            | (extra_vocab or set())
        )
        safe_skip = {
            "weather", "cricket", "football", "delivery", "pending", "production",
            "rejection", "dispatch", "overdue", "uploaded", "outside", "alright",
            "nothing", "something", "anything", "morning", "question", "yesterday",
            "between", "compare", "records", "details", "already", "answer",
            "inventory", "department", "departments",
            "aapane", "poochha", "pichhla", "pichla", "batao", "bataya",
            "ascending", "descending", "increasing", "decreasing", "tumne",
        }

        def _fuzzy_fix(m: re.Match[str]) -> str:
            raw_tok = m.group(0)
            low = raw_tok.lower()
            if len(low) < 6 or low in safe_skip or low in fuzzy_vocab:
                return raw_tok
            hits = difflib.get_close_matches(low, fuzzy_vocab, n=1, cutoff=0.84)
            return hits[0] if hits else raw_tok

        cleaned = re.sub(r"\b[A-Za-z]{6,}\b", _fuzzy_fix, cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def _extract_numeric_filters(
        cls,
        user_query: str,
        q_lower: str,
        col_names: list[str],
        amt_col: str | None,
        qty_col: str | None,
    ) -> list[str]:
        """Parse numeric comparisons like 'CRDAYS > 30', 'amount >= 50000', 'qty more than 10'."""
        clauses: list[str] = []
        norm = cls._normalize_devanagari_digits(q_lower)
        col_aliases: dict[str, str] = {}
        for c in col_names:
            cl = c.lower()
            col_aliases[cl] = c
            spaced = cl.replace("_", " ")
            if spaced != cl:
                col_aliases[spaced] = c
        if "crdays" in col_names:
            col_aliases.update({"crday": "crdays", "credit days": "crdays", "credit day": "crdays", "credit": "crdays"})
        if amt_col:
            col_aliases.update({"amount": amt_col, "sale": amt_col, "sales": amt_col, "value": amt_col})
        if qty_col:
            col_aliases.update({"qty": qty_col, "quantity": qty_col})

        alias_pat = "|".join(sorted((re.escape(k) for k in col_aliases.keys()), key=len, reverse=True))
        if not alias_pat:
            return clauses

        # Symbolic: "crdays > 30", "amount >= 50000"
        for m in re.finditer(rf"\b({alias_pat})\s*(>=|<=|>|<|=)\s*(\d+(?:\.\d+)?)\b", norm):
            col_sql = col_aliases[m.group(1)]
            op = m.group(2)
            num = m.group(3)
            clauses.append(f"COALESCE({col_sql}, 0) {op} {num}")

        # Ranges: "amount between 1000 and 5000", "billrate 100 se 500"
        for m in re.finditer(rf"\b({alias_pat})\s+(?:between|from)?\s*(\d+(?:\.\d+)?)\s*(?:and|to|se|tak|-)\s*(\d+(?:\.\d+)?)\b", norm):
            col_sql = col_aliases[m.group(1)]
            n1, n2 = float(m.group(2)), float(m.group(3))
            lo, hi = (min(n1, n2), max(n1, n2))
            clauses.append(f"COALESCE({col_sql}, 0) BETWEEN {lo:g} AND {hi:g}")

        # Phrase: "crdays more than 30", "amount above 50000", "qty less than 10"
        phrase_ops = (
            (">", r"(?:more than|greater than|above|over|exceeding|se zyada|se jyada|से ज्यादा)"),
            (">=", r"(?:at least|minimum|kam se kam)"),
            ("<", r"(?:less than|below|under|se kam|से कम)"),
            ("<=", r"(?:at most|up to|upto|maximum)"),
        )
        for op, op_pat in phrase_ops:
            for m in re.finditer(rf"\b({alias_pat})\s+{op_pat}\s+(\d+(?:\.\d+)?)\b", norm):
                col_sql = col_aliases[m.group(1)]
                num = m.group(2)
                clauses.append(f"COALESCE({col_sql}, 0) {op} {num}")

        # Hindi order: "30 se zyada crdays"
        for m in re.finditer(rf"\b(\d+(?:\.\d+)?)\s+(?:se zyada|se jyada|से ज्यादा)\s+({alias_pat})\b", norm):
            col_sql = col_aliases[m.group(2)]
            clauses.append(f"COALESCE({col_sql}, 0) > {m.group(1)}")

        return list(dict.fromkeys(clauses))

    @classmethod
    def _extract_entity_filters(
        cls,
        user_query: str,
        q_lower: str,
        col_names: list[str],
        party_col: str | None,
        type_col: str | None,
        item_col: str | None,
        doc_col: str | None = None,
        challan_col: str | None = None,
        item_type_col: str | None = None,
    ) -> list[str]:
        """Extract literal & spoken invoice/MRN/challan/party/PO/unit/type/compare codes and names."""
        clauses: list[str] = []
        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))
        spoken_norm = cls._normalize_spoken_code_text(user_query)
        filter_stopwords = {
            "me", "mein", "ka", "ki", "ke", "ko", "ky", "kya", "hai", "hain", "ho",
            "se", "par", "on", "in", "at", "to", "for", "of", "the", "is", "and", "or",
            "list", "wise", "summary", "details", "detail", "count", "kitne", "kitna",
            "total", "all", "highest", "lowest", "top", "bottom", "date", "item",
            "type", "party", "name", "value", "amount", "rate", "qty", "quantity",
        }

        # 1. Invoice codes (literal e.g. IN-2.10.034402, spoken compact IN210034402, or 'invoice 034551')
        if "invoicecode" in col_names:
            exact_invs = re.findall(r"\b(IN[-/.][A-Za-z0-9./-]+)\b", user_query, flags=re.IGNORECASE)
            if exact_invs:
                safe_vals = ", ".join(f"'{v.upper().replace(chr(39), chr(39)*2)}'" for v in dict.fromkeys(exact_invs))
                clauses.append(f"UPPER(COALESCE(invoicecode, '')) IN ({safe_vals})")
            else:
                compact_invs = re.findall(r"\b(IN[0-9A-Z./-]{2,})\b", spoken_norm, flags=re.IGNORECASE)
                compact_invs = [c for c in compact_invs if any(ch.isdigit() for ch in c) and c.upper() != "IN"]
                if compact_invs:
                    like_parts = []
                    for cv in dict.fromkeys(compact_invs):
                        stripped = re.sub(r"[^A-Z0-9]", "", cv.upper())
                        if stripped:
                            like_parts.append(
                                f"REGEXP_REPLACE(UPPER(COALESCE(invoicecode, '')), '[-./]', '', 'g') LIKE '{stripped}%'"
                            )
                    if like_parts:
                        clauses.append("(" + " OR ".join(like_parts) + ")")
                else:
                    inv_num_m = re.search(
                        r"\b(?:invoicecode|invoice(?:\s+(?:code|no\.?|number))?)\s*(?:is|=|:|#)?\s*(\d{2,10})\b",
                        user_query,
                        flags=re.IGNORECASE,
                    )
                    if inv_num_m:
                        digits = re.sub(r"\D", "", inv_num_m.group(1)).lstrip("0") or "0"
                        clauses.append(
                            f"REGEXP_MATCHES(UPPER(COALESCE(invoicecode, '')), '(^|[./-])0*{digits}$')"
                        )

        # 1b. MRN codes (full e.g. MRN1.040526.101 or short 'mrn code 101' / 'mrn 101')
        mrn_col = next((c for c in ("mrncode", "mrn_no", "mrn_number") if c in col_names), None)
        if mrn_col:
            exact_mrns = re.findall(r"\b(MRN[A-Za-z0-9./-]*[./-][A-Za-z0-9./-]+)\b", user_query, flags=re.IGNORECASE)
            if exact_mrns:
                safe_vals = ", ".join(f"'{v.upper().replace(chr(39), chr(39)*2)}'" for v in dict.fromkeys(exact_mrns))
                clauses.append(f"UPPER(COALESCE({mrn_col}, '')) IN ({safe_vals})")
            else:
                mrn_m = re.search(
                    r"\b(?:mrncode|mrn(?:\s+(?:code|no\.?|number))?)\s*(?:is|=|:|#)?\s*([A-Za-z0-9./-]{1,30})\b",
                    user_query,
                    flags=re.IGNORECASE,
                )
                if mrn_m:
                    raw_tok = mrn_m.group(1).strip().rstrip(".,?!:")
                    if raw_tok and raw_tok.lower() not in filter_stopwords and any(ch.isdigit() for ch in raw_tok):
                        if raw_tok.isdigit():
                            stripped_num = raw_tok.lstrip("0") or "0"
                            clauses.append(
                                f"REGEXP_MATCHES(UPPER(COALESCE({mrn_col}, '')), '(^|[./-])0*{stripped_num}$')"
                            )
                        else:
                            safe_tok = re.sub(r"[^A-Z0-9./_-]", "", raw_tok.upper())
                            if safe_tok:
                                clauses.append(f"UPPER(COALESCE({mrn_col}, '')) LIKE '%{safe_tok}%'")

        # 1c. Challan numbers (e.g. 'challan SC2623000743' or 'challan no JW-O/5139/26-27')
        ch_col = challan_col or next((c for c in ("challanno", "challan_no", "challan_number") if c in col_names), None)
        if ch_col:
            ch_m = re.search(
                r"\b(?:challanno|challan(?:\s+(?:no\.?|number|code))?)\s*(?:is|=|:|#)?\s*([A-Za-z0-9./_-]{2,35})\b",
                user_query,
                flags=re.IGNORECASE,
            )
            if ch_m:
                raw_ch = ch_m.group(1).strip().rstrip(".,?!:")
                if raw_ch and raw_ch.lower() not in filter_stopwords and any(ch.isdigit() for ch in raw_ch):
                    safe_ch = re.sub(r"[^A-Z0-9./_-]", "", raw_ch.upper())
                    if safe_ch:
                        clauses.append(f"UPPER(COALESCE({ch_col}, '')) LIKE '%{safe_ch}%'")

        # 2. Party codes (supports multiple party codes for comparisons + spoken 'PC two CSJ')
        if party_col:
            exact_pcs = re.findall(r"\b(PC[-/.][A-Za-z0-9./-]+)\b", user_query, flags=re.IGNORECASE)
            if exact_pcs:
                safe_vals = ", ".join(f"'{v.upper().replace(chr(39), chr(39)*2)}'" for v in dict.fromkeys(exact_pcs))
                clauses.append(f"UPPER(COALESCE({party_col}, '')) IN ({safe_vals})")
            else:
                compact_pcs = re.findall(r"\b(PC[0-9A-Z./-]{2,})\b", spoken_norm, flags=re.IGNORECASE)
                compact_pcs = [c for c in compact_pcs if re.search(r"[0-9]", c)]
                if compact_pcs:
                    like_parts = []
                    for cv in dict.fromkeys(compact_pcs):
                        stripped = re.sub(r"[^A-Z0-9]", "", cv.upper())
                        if stripped:
                            like_parts.append(
                                f"REGEXP_REPLACE(UPPER(COALESCE({party_col}, '')), '[-./]', '', 'g') LIKE '%{stripped}%'"
                            )
                    if like_parts:
                        clauses.append("(" + " OR ".join(like_parts) + ")")
                elif any(k in q_lower for k in ("vs", "compare", "compar", "mukable", "तुलना")):
                    # Named party compare like "Compare Apex Metals and Tata Steel"
                    cmp_m = re.search(
                        r"\b(?:compare\s+)?([A-Za-z0-9_.\- ]{2,35}?)\s+(?:vs|versus|and|aur|और)\s+([A-Za-z0-9_.\- ]{2,35}?)(?:\s+(?:ko|ka|ki|ke|sale|sales|between|from|on|in|for|jahan|where|compare)|$)",
                        user_query,
                        flags=re.IGNORECASE,
                    )
                    if cmp_m:
                        a = cmp_m.group(1).strip()
                        b = cmp_m.group(2).strip()
                        stop = {
                            "week", "month", "year", "today", "yesterday", "jw", "sl", "rcm",
                            "this", "last", "previous", "prev", "current", "day", "days",
                            "sales", "sale", "purchase", "purchases", "revenue",
                            "pichle", "pichhle", "mahine", "mahina", "hafta", "hafte", "saal",
                        } | set(cls.MONTH_NAME_MAP.keys())
                        a_toks = set(re.findall(r"[a-z]+", a.lower()))
                        b_toks = set(re.findall(r"[a-z]+", b.lower()))
                        a_is_period = bool(
                            a.lower() in stop
                            or (a_toks & stop)
                            or re.fullmatch(r"(?:19|20)\d{2}|fy[-_]?\d{1,4}", a.lower())
                            or cls._extract_month_mentions(a)
                            or cls._extract_date_expressions(a, "dt", "t")
                        )
                        b_is_period = bool(
                            b.lower() in stop
                            or (b_toks & stop)
                            or re.fullmatch(r"(?:19|20)\d{2}|fy[-_]?\d{1,4}", b.lower())
                            or cls._extract_month_mentions(b)
                            or cls._extract_date_expressions(b, "dt", "t")
                        )
                        if not a_is_period and not b_is_period and not any(w in a.lower() for w in ("compare", "between")):
                            sa = a.lower().replace("'", "''")
                            sb = b.lower().replace("'", "''")
                            clauses.append(
                                f"(LOWER(COALESCE({party_col}, '')) LIKE '%{sa}%' OR LOWER(COALESCE({party_col}, '')) LIKE '%{sb}%')"
                            )

        # 3. Unit code e.g. UC2 or spoken "UC two" / "unit two" / "unit 2"
        if "unitcode" in col_names:
            uc_m = re.search(r"\b(UC\d+|UNIT[-_\s]?\d+)\b", spoken_norm, flags=re.IGNORECASE)
            if not uc_m:
                uc_w = re.search(r"\b(?:unit|uc)\s+(one|two|three|four|five|1|2|3|4|5)\b", q_lower)
                if uc_w:
                    wmap = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
                    num = wmap.get(uc_w.group(1), uc_w.group(1))
                    clauses.append(f"UPPER(COALESCE(unitcode, '')) IN ('UC{num}', 'UNIT{num}', 'UNIT_{num}', 'UNIT-{num}')")
            if uc_m:
                safe = re.sub(r"[\s_-]+", "", uc_m.group(1).upper()).replace("UNIT", "UC").replace("'", "''")
                clauses.append(f"UPPER(COALESCE(unitcode, '')) = '{safe}'")

        # 4. Individual inv_type / trans_type filter (only when 1 type mentioned, not "jw vs sl")
        if type_col == "inv_type":
            mentioned_types = [t for t in ("jw", "sl", "rcm") if t in tokens]
            if len(mentioned_types) == 1:
                clauses.append(f"UPPER(COALESCE({type_col}, '')) = '{mentioned_types[0].upper()}'")
        elif type_col == "trans_type" and "wise" not in q_lower and "summary" not in q_lower:
            if "job work" in q_lower or "jobwork" in q_lower:
                clauses.append(f"LOWER(COALESCE({type_col}, '')) LIKE '%job work%'")
            elif "return of rgp" in q_lower:
                clauses.append(f"LOWER(COALESCE({type_col}, '')) LIKE '%return of rgp%'")
            elif "sales rejection" in q_lower:
                clauses.append(f"LOWER(COALESCE({type_col}, '')) LIKE '%sales rejection%'")

        # 5. Item code if uppercase alphanumeric token like ITM-001
        if item_col and not clauses:
            itm_m = re.search(r"\b(ITM[-_A-Z0-9]+|IC[-_.A-Z0-9]{4,})\b", spoken_norm, flags=re.IGNORECASE)
            if itm_m:
                safe = itm_m.group(1).upper().replace("'", "''")
                col_for_itm = "itemcode" if "itemcode" in col_names else item_col
                clauses.append(f"UPPER(COALESCE({col_for_itm}, '')) = '{safe}'")

        return clauses

    def _pick_target_table(self, user_query: str, schemas: list[TableSchemaInfo]) -> TableSchemaInfo:
        """Select the best matching table from dataset_registry using column, domain, code, and date signals."""
        if len(schemas) <= 1:
            return schemas[0]

        q_lower = re.sub(
            r"\b(month|date|day|line|item|trans|party|vendor|supplier|unit)-wise\b",
            r"\1 wise",
            user_query.lower(),
        )
        words = re.findall(r"[a-z0-9_\u0900-\u097F]+", q_lower)
        tokens = set(words)
        spoken_norm = self._normalize_spoken_code_text(user_query).lower()
        adjacent_pairs = {f"{words[i]}{words[i + 1]}" for i in range(len(words) - 1)}
        adjacent_under = {f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1)}
        stopwords = {
            "me", "mein", "ka", "ki", "ke", "ko", "ky", "kya", "hai", "hain", "ho",
            "se", "par", "on", "in", "at", "to", "for", "of", "the", "is", "and", "or",
            "a", "an", "what", "which", "who", "whose", "kiski", "kiska", "kiske", "kis",
            "kaun", "kaunsa", "kaunsi", "batao", "bataiye", "dikhao", "do", "de",
            "highest", "lowest", "top", "bottom", "sabse", "zyada", "jyada", "kam",
            "total", "all", "kitna", "kitni", "kitne", "how", "many", "code", "no",
            "number", "name", "date", "type", "wise", "summary", "list", "show",
        }
        generic_metric_cols = {"value", "amount", "rate", "quantity", "qty", "total"}
        meaningful = [w for w in words if w not in stopwords and len(w) >= 2 and not w.isdigit()]

        sales_words = {
            "sale", "sales", "bikri", "invoice", "invoices", "gst", "cgst", "sgst", "igst",
            "jw", "sl", "rcm", "crdays", "credit", "customer", "customers", "revenue",
            "turnover", "unitcode", "ag_po", "सेल", "बिक्री", "जीएसटी", "इनवॉइस", "पार्टी",
        }
        purchase_words = {
            "purchase", "mrn", "mrncode", "mrndate", "challan", "challanno", "grn",
            "vendor", "vendors", "supplier", "suppliers", "billqty", "qtyreceived",
            "billrate", "itemtype", "trans_type", "kharid", "kharch", "kharcha", "po",
            "खरीद", "सप्लायर",
        }
        store_words = {"store", "inventory", "stock", "reorder", "warehouse", "bin", "स्टॉक"}
        prod_words = {"production", "rejection", "reject", "rejected", "machine", "shift", "ok", "pieces", "part", "parts"}

        has_explicit_date = bool(
            self._extract_date_expressions(user_query, "dt", "t")
            or self._extract_month_mentions(user_query)
        )
        value_matches = self._find_matching_table_values(user_query, schemas)
        scores: list[tuple[int, int, TableSchemaInfo]] = []

        for idx, tbl in enumerate(schemas):
            score = 0
            if tbl.table_name in value_matches:
                score += 9 * len(value_matches[tbl.table_name])
            tname = tbl.table_name.lower()
            tdept = tbl.department.lower()
            col_names = [c["column_name"].lower() for c in tbl.columns if not c["column_name"].startswith("_")]

            if tname in q_lower or tdept in q_lower:
                score += 10

            for w in meaningful:
                if w in tname or w in tdept:
                    score += 4

            # Exact & compound column matching (generic 'value'/'amount' weighs less than specific columns/roles)
            for col in col_names:
                col_compact = col.replace("_", "")
                if col in tokens or col in adjacent_pairs or col in adjacent_under or col_compact in tokens or col_compact in adjacent_pairs:
                    score += 2 if col in generic_metric_cols else 6
                    continue
                for w in meaningful:
                    if len(w) >= 3 and (w == col or w == col_compact):
                        score += 2 if col in generic_metric_cols else 5
                    elif len(w) >= 3 and (w in col.split("_") or (len(w) >= 3 and col.startswith(w))):
                        score += 3

            # Strict domain classification (avoid shared columns like cgst_amt/partycode making purchase look like sales)
            is_purchase_tbl = any(k in tname or k in tdept for k in ("purchase", "mrn", "po", "vendor")) or any(
                c in col_names for c in ("mrncode", "challanno", "po_number", "billqty", "qtyreceived", "trans_type")
            )
            is_sales_tbl = (
                any(k in tname or k in tdept for k in ("sale", "sales", "billing", "dispatch"))
                or any(c in col_names for c in ("invoicecode", "inv_type", "crdays"))
            ) and not is_purchase_tbl
            is_store_tbl = any(k in tname or k in tdept for k in ("store", "inventory")) or any(
                "stock" in c or "reorder" in c for c in col_names
            )
            is_prod_tbl = any(k in tname or k in tdept for k in ("production", "quality", "manufacturing")) or any(
                "reject" in c or "ok_qty" in c or "machine" in c for c in col_names
            )

            if is_sales_tbl and (tokens & sales_words):
                score += 8 * len(tokens & sales_words)
            if is_purchase_tbl and (tokens & purchase_words):
                score += 8 * len(tokens & purchase_words)
            if is_store_tbl and (tokens & store_words):
                score += 8 * len(tokens & store_words)
            if is_prod_tbl and (tokens & prod_words):
                score += 8 * len(tokens & prod_words)
            # Prefer sales over purchase on shared ambiguous metrics (GST/general total) when no purchase word appears
            if is_sales_tbl and not (tokens & purchase_words):
                score += 2

            # Explicit entity prefix boosts
            if "invoicecode" in col_names and re.search(r"\bIN[-/.0-9A-Z]{3,}\b", spoken_norm, flags=re.IGNORECASE):
                score += 8
            if "partycode" in col_names and re.search(r"\bPC[-/.0-9A-Z]{3,}\b", spoken_norm, flags=re.IGNORECASE):
                score += 8
            if "unitcode" in col_names and re.search(r"\b(?:UC\d+|UNIT[-_\s]?\d+)\b", spoken_norm, flags=re.IGNORECASE):
                score += 6
            if ("mrncode" in col_names or "mrn_no" in col_names) and ("mrn" in tokens or re.search(r"\bMRN[0-9A-Z./-]+\b", user_query, flags=re.IGNORECASE)):
                score += 8
            if ("challanno" in col_names or "challan_no" in col_names) and "challan" in tokens:
                score += 8

            # Date-range awareness: if query specifies an explicit date, prefer tables that actually contain records on that date
            if has_explicit_date:
                dcol = next(
                    (
                        c["column_name"]
                        for c in tbl.columns
                        if not c["column_name"].startswith("_")
                        and (c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"} or "date" in c["column_name"].lower())
                    ),
                    None,
                )
                if dcol:
                    q_tbl_name = tbl.sql_ref()
                    d_clause, _ = self._extract_date_filter_sql(user_query, dcol, q_tbl_name, schema=tbl)
                    if d_clause:
                        try:
                            with self._connect(read_only=True) as conn:
                                hit = conn.execute(f"SELECT 1 FROM {q_tbl_name} WHERE {d_clause} LIMIT 1;").fetchone()
                            if hit:
                                score += 3
                        except Exception:
                            pass

            scores.append((score, -idx, tbl))

        scores.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return scores[0][2]

    @staticmethod
    def _extract_asked_columns(
        q_lower: str,
        col_names: list[str],
        party_col: str | None,
        item_col: str | None,
        type_col: str | None,
        item_type_col: str | None,
        date_col: str | None,
        challan_col: str | None,
        rate_col: str | None,
    ) -> list[str]:
        """Identify specific non-aggregate columns explicitly requested in the prompt."""
        asked: list[str] = []
        checks: list[tuple[str | None, tuple[str, ...]]] = [
            (item_type_col, ("item type", "itemtype", "item category")),
            (type_col, ("trans type", "trans_type", "transaction type", "inv type", "inv_type", "invoice type")),
            ("itemcode" if "itemcode" in col_names else None, ("item code", "itemcode", "item_code")),
            (item_col, ("item name", "itemname", "item_name", "product name")),
            ("partycode" if "partycode" in col_names else None, ("party code", "partycode", "party_code")),
            (party_col, ("party name", "partyname", "party_name", "vendor name", "customer name", "supplier name")),
            (challan_col, ("challan", "challan no", "challanno", "challan_no")),
            (rate_col, ("bill rate", "billrate", "jw rate", "jwrate", "unit cost", "rate")),
            ("billqty" if "billqty" in col_names else None, ("bill qty", "billqty")),
            ("qtyreceived" if "qtyreceived" in col_names else None, ("qty received", "received qty", "qtyreceived")),
            ("crdays" if "crdays" in col_names else None, ("crdays", "credit days")),
            ("unitcode" if "unitcode" in col_names else None, ("unit code", "unitcode")),
            (date_col, ("mrn date", "mrndate", "invoice date", "invoicedate")),
        ]
        for col, phrases in checks:
            if col and col in col_names and any(p in q_lower for p in phrases):
                if (
                    col == challan_col
                    and re.search(r"\bchallan(?:\s+(?:no\.?|number|code))?\s+[a-z0-9./_-]*\d", q_lower)
                    and not re.search(r"\bchallan(?:\s+(?:no\.?|number|code))?\s+(?:ky|kya|what|which)\b", q_lower)
                ):
                    continue
                if col not in asked:
                    asked.append(col)
        for col in ChatEngine._extract_dynamic_column_mentions(q_lower, col_names):
            if col == challan_col and re.search(r"\bchallan(?:\s+(?:no\.?|number|code))?\s+[a-z0-9./_-]*\d", q_lower):
                continue
            if col not in asked:
                asked.append(col)
        return asked

    @staticmethod
    def _is_prediction_query(q_lower: str, raw_query: str = "") -> bool:
        """Detect forecasting / future-projection requests in English, Hinglish, or Hindi."""
        if any(
            k in q_lower
            for k in (
                "predict", "prediction", "forecast", "projected", "projection",
                "estimate", "estimated", "expected", "future trend",
                "next month", "agle mahine", "agla mahina", "agla month", "aane wale month", "aane wale mahine",
                "next week", "agle hafte", "agla hafta", "aane wale hafte",
                "kal kya", "tomorrow", "next day",
            )
        ):
            return True
        return any(
            h in raw_query
            for h in ("अनुमान", "भविष्य", "अगले महीने", "अगले हफ्ते", "आने वाले", "प्रेडिक्ट")
        )

    @staticmethod
    def _build_prediction_sql(
        q_tbl: str,
        dt_expr: str,
        metric_col: str | None,
        entity_where_parts: list[str],
        q_lower: str,
        raw_query: str,
        is_qty: bool = False,
    ) -> str:
        """Build a pure read-only DuckDB CTE forecast using linear regression slope + trailing run-rate."""
        val_expr = f"SUM(COALESCE({metric_col}, 0))" if metric_col else "COUNT(*)"
        and_ent = f" AND {' AND '.join(entity_where_parts)}" if entity_where_parts else ""

        is_daily = any(k in q_lower for k in ("tomorrow", "next day", "kal kya", "kal ki")) or "कल की" in raw_query
        is_weekly = any(k in q_lower for k in ("next week", "agle hafte", "agla hafta", "aane wale hafte", "7 days")) or "अगले हफ्ते" in raw_query

        if is_daily:
            out_col = "predicted_next_day_qty" if is_qty else "predicted_next_day"
            return (
                f"WITH daily_series AS ("
                f"SELECT {dt_expr} AS dt, CAST({val_expr} AS DOUBLE) AS actual_total, "
                f"ROW_NUMBER() OVER (ORDER BY {dt_expr}) AS idx "
                f"FROM {q_tbl} WHERE {dt_expr} IS NOT NULL{and_ent} GROUP BY 1"
                f"), recent7 AS ("
                f"SELECT AVG(actual_total) AS recent_avg FROM (SELECT actual_total FROM daily_series ORDER BY idx DESC LIMIT 7) r"
                f"), stats AS ("
                f"SELECT COUNT(*) AS n_days, "
                f"COALESCE(REGR_SLOPE(actual_total, idx), 0.0) AS slope, "
                f"COALESCE(REGR_INTERCEPT(actual_total, idx), AVG(actual_total)) AS intercept, "
                f"COALESCE(AVG(actual_total), 0.0) AS avg_daily, "
                f"MAX(dt) AS latest_date, "
                f"(SELECT actual_total FROM daily_series ORDER BY idx DESC LIMIT 1) AS latest_total "
                f"FROM daily_series"
                f") "
                f"SELECT "
                f"ROUND(GREATEST(0.0, CASE WHEN stats.n_days >= 3 "
                f"THEN 0.45 * GREATEST(0.0, stats.intercept + stats.slope * (stats.n_days + 1)) + 0.55 * COALESCE(recent7.recent_avg, stats.avg_daily) "
                f"ELSE COALESCE(stats.avg_daily, 0.0) END), 2) AS {out_col}, "
                f"ROUND(COALESCE(stats.avg_daily, 0.0), 2) AS avg_daily_rate, "
                f"CAST(stats.latest_date AS VARCHAR) AS latest_date, "
                f"ROUND(COALESCE(stats.latest_total, 0.0), 2) AS latest_day_value, "
                f"ROUND(COALESCE(stats.slope, 0.0), 2) AS daily_trend_slope, "
                f"stats.n_days AS active_days_analyzed "
                f"FROM stats CROSS JOIN recent7 WHERE stats.n_days > 0;"
            )

        if is_weekly:
            out_col = "predicted_next_week_qty" if is_qty else "predicted_next_week"
            return (
                f"WITH weekly_series AS ("
                f"SELECT DATE_TRUNC('week', {dt_expr}) AS wk, COUNT(DISTINCT {dt_expr}) AS active_days, "
                f"CAST({val_expr} AS DOUBLE) AS actual_total, "
                f"ROW_NUMBER() OVER (ORDER BY DATE_TRUNC('week', {dt_expr})) AS idx "
                f"FROM {q_tbl} WHERE {dt_expr} IS NOT NULL{and_ent} GROUP BY 1"
                f"), daily_run AS ("
                f"SELECT COALESCE(AVG(day_val), 0.0) AS avg_daily, COUNT(*) AS active_days "
                f"FROM (SELECT {dt_expr} AS dt, CAST({val_expr} AS DOUBLE) AS day_val FROM {q_tbl} WHERE {dt_expr} IS NOT NULL{and_ent} GROUP BY 1) d"
                f"), stats AS ("
                f"SELECT COUNT(*) AS n_weeks, "
                f"COALESCE(REGR_SLOPE(actual_total, idx), 0.0) AS slope, "
                f"COALESCE(REGR_INTERCEPT(actual_total, idx), AVG(actual_total)) AS intercept, "
                f"COALESCE(AVG(actual_total), 0.0) AS avg_weekly "
                f"FROM weekly_series"
                f") "
                f"SELECT "
                f"ROUND(GREATEST(0.0, CASE WHEN stats.n_weeks >= 3 "
                f"THEN 0.50 * GREATEST(0.0, stats.intercept + stats.slope * (stats.n_weeks + 1)) + 0.50 * stats.avg_weekly "
                f"ELSE COALESCE(daily_run.avg_daily, 0.0) * 7.0 END), 2) AS {out_col}, "
                f"ROUND(COALESCE(daily_run.avg_daily, 0.0), 2) AS avg_daily_rate, "
                f"ROUND(COALESCE(stats.slope, 0.0), 2) AS weekly_trend_slope, "
                f"stats.n_weeks AS weeks_analyzed, "
                f"daily_run.active_days AS active_days_analyzed "
                f"FROM stats CROSS JOIN daily_run WHERE daily_run.active_days > 0;"
            )

        out_col = "predicted_next_month_qty" if is_qty else "predicted_next_month"
        return (
            f"WITH monthly_raw AS ("
            f"SELECT STRFTIME({dt_expr}, '%Y-%m') AS ym, "
            f"STRFTIME({dt_expr}, '%B %Y') AS month_name, "
            f"COUNT(DISTINCT {dt_expr}) AS active_days, "
            f"CAST({val_expr} AS DOUBLE) AS actual_total "
            f"FROM {q_tbl} WHERE {dt_expr} IS NOT NULL{and_ent} GROUP BY 1, 2"
            f"), full_flag AS ("
            f"SELECT COUNT(*) AS full_cnt FROM monthly_raw WHERE active_days >= 10"
            f"), monthly_series AS ("
            f"SELECT m.ym, m.month_name, m.active_days, m.actual_total, "
            f"ROW_NUMBER() OVER (ORDER BY m.ym) AS idx "
            f"FROM monthly_raw m CROSS JOIN full_flag f "
            f"WHERE f.full_cnt < 2 OR m.active_days >= 10"
            f"), daily_run AS ("
            f"SELECT COALESCE(AVG(day_val), 0.0) AS avg_daily, COUNT(*) AS active_days "
            f"FROM (SELECT {dt_expr} AS dt, CAST({val_expr} AS DOUBLE) AS day_val FROM {q_tbl} WHERE {dt_expr} IS NOT NULL{and_ent} GROUP BY 1) d"
            f"), stats AS ("
            f"SELECT COUNT(*) AS n_months, "
            f"COALESCE(REGR_SLOPE(actual_total, idx), 0.0) AS slope, "
            f"COALESCE(REGR_INTERCEPT(actual_total, idx), AVG(actual_total)) AS intercept, "
            f"COALESCE(AVG(actual_total), 0.0) AS avg_monthly, "
            f"(SELECT month_name FROM monthly_series ORDER BY idx DESC LIMIT 1) AS latest_month, "
            f"(SELECT actual_total FROM monthly_series ORDER BY idx DESC LIMIT 1) AS latest_total "
            f"FROM monthly_series"
            f") "
            f"SELECT "
            f"ROUND(GREATEST(0.0, CASE WHEN stats.n_months >= 2 "
            f"THEN 0.55 * GREATEST(0.0, stats.intercept + stats.slope * (stats.n_months + 1)) + 0.45 * stats.avg_monthly "
            f"ELSE COALESCE(daily_run.avg_daily, 0.0) * 30.0 END), 2) AS {out_col}, "
            f"ROUND(COALESCE(stats.avg_monthly, 0.0), 2) AS avg_monthly_value, "
            f"ROUND(COALESCE(daily_run.avg_daily, 0.0), 2) AS avg_daily_rate, "
            f"stats.latest_month AS based_on_latest_month, "
            f"ROUND(COALESCE(stats.latest_total, 0.0), 2) AS latest_month_value, "
            f"ROUND(COALESCE(stats.slope, 0.0), 2) AS monthly_trend_slope, "
            f"stats.n_months AS months_analyzed, "
            f"daily_run.active_days AS active_days_analyzed "
            f"FROM stats CROSS JOIN daily_run WHERE daily_run.active_days > 0;"
        )

    def _fallback_sql(self, user_query: str, schemas: list[TableSchemaInfo]) -> str:
        """Offline heuristic SQL generator producing exact answers without dumping unasked full lists."""
        q_lower = re.sub(
            r"\b(month|date|day|line|item|trans|party|vendor|supplier|unit)-wise\b",
            r"\1 wise",
            user_query.lower(),
        )

        # 0. Multi-table / General Management quick checks ("Saare departments summary", "Total records across tables", "Last update")
        if schemas and any(
            k in q_lower
            for k in (
                "saare department", "all department", "departments ka", "uploaded table", "sabhi uploaded",
                "active table", "all active table", "all table", "sabhi table", "saare table",
                "total kitne records", "last data update", "last update", "update kab",
            )
        ):
            parts: list[str] = []
            for s in schemas:
                qt = f'"{s.table_name}"'
                s_cols = [c["column_name"] for c in s.columns]
                s_amt = next((c for c in ("amount", "total_amount", "value", "total_value", "grandtotalrupee", "subtotal") if c in s_cols), None)
                amt_sql = f"ROUND(SUM(COALESCE({s_amt}, 0)), 2)" if s_amt else "0.0"
                ts_sql = "SUBSTR(CAST(MAX(_upload_timestamp) AS VARCHAR), 1, 19)" if "_upload_timestamp" in s_cols else "'N/A'"
                parts.append(
                    f"SELECT '{s.table_name}' AS table_name, '{s.department}' AS department, "
                    f"COUNT(*) AS total_records, {amt_sql} AS total_value, {ts_sql} AS last_updated FROM {qt}"
                )
            return " UNION ALL ".join(parts) + ";"

        target = self._pick_target_table(user_query, schemas)

        q_tbl = f'"{target.table_name}"'
        col_names = [c["column_name"] for c in target.columns if not c["column_name"].startswith("_")]
        numeric_cols = {
            c["column_name"]
            for c in target.columns
            if c["data_type"] in {"BIGINT", "INTEGER", "DOUBLE", "FLOAT", "DECIMAL"}
            and not c["column_name"].startswith("_")
        }
        status_col = next((c for c in col_names if "status" in c), None)

        amt_col = next(
            (
                c
                for c in (
                    "amount", "total_amount", "value", "total_value",
                    "net_amount", "grandtotalrupee", "subtotal", "gross_amount",
                )
                if c in col_names and (not numeric_cols or c in numeric_cols)
            ),
            None,
        )
        date_col = next(
            (
                c["column_name"]
                for c in target.columns
                if not c["column_name"].startswith("_")
                and (c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"} or "date" in c["column_name"].lower())
            ),
            None,
        )
        doc_col = next(
            (
                c
                for c in (
                    "invoicecode", "invoice_no", "bill_no", "mrncode", "mrn_no",
                    "mrn_number", "po_number", "po_no", "so_number", "so_no",
                    "challanno", "challan_no",
                )
                if c in col_names
            ),
            (target.primary_key_col if target.primary_key_col and not target.primary_key_col.startswith("_") else None),
        )
        party_col = next(
            (
                c
                for c in (
                    "partyname", "partycode", "customer_name", "vendor_name",
                    "party_name", "supplier_name", "customer", "vendor", "party",
                )
                if c in col_names
            ),
            None,
        )
        qty_col = next(
            (
                c
                for c in (
                    "quantity", "qtyreceived", "billqty", "ordered_qty",
                    "dispatched_qty", "received_qty", "pending_qty", "qty",
                )
                if c in col_names
            ),
            None,
        )
        if "bill qty" in q_lower or "billqty" in q_lower:
            if "billqty" in col_names:
                qty_col = "billqty"
        type_col = next((c for c in ("inv_type", "trans_type", "order_type", "po_type", "type") if c in col_names), None)
        item_type_col = next((c for c in ("itemtype", "item_type", "category", "material_type") if c in col_names), None)
        item_col = next((c for c in ("itemname", "itemcode", "item_code", "item_name", "product_name", "material") if c in col_names), None)
        challan_col = next((c for c in ("challanno", "challan_no", "challan_number") if c in col_names), None)
        rate_col = next((c for c in ("billrate", "jwrate", "rate", "unit_cost", "unit_price", "price") if c in col_names), None)

        if "low stock" in q_lower or "reorder" in q_lower:
            stock_col = next((c for c in col_names if "stock" in c and "status" not in c), None)
            reorder_col = next((c for c in col_names if "reorder" in c or "min_stock" in c), None)
            if stock_col and reorder_col:
                return (
                    f"SELECT * FROM {q_tbl} "
                    f"WHERE COALESCE({stock_col}, 0) <= COALESCE({reorder_col}, 0) LIMIT 50;"
                )

        if status_col and ("pending" in q_lower or "पेंडिंग" in user_query) and any(
            k in q_lower for k in ("kitne", "count", "how many", "total", "कितने", "कुल")
        ):
            return (
                f"SELECT COUNT(*) AS pending_count FROM {q_tbl} "
                f"WHERE LOWER(COALESCE({status_col}, '')) LIKE '%pending%';"
            )

        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))
        dt_expr = self._sql_date_expr(date_col, target) if date_col else ""
        date_clause, date_kind = (
            self._extract_date_filter_sql(user_query, date_col, q_tbl, schema=target) if date_col else (None, None)
        )
        entity_clauses = self._extract_entity_filters(
            user_query,
            q_lower,
            col_names,
            party_col,
            type_col,
            item_col,
            doc_col=doc_col,
            challan_col=challan_col,
            item_type_col=item_type_col,
        )
        if not entity_clauses:
            dyn_hits = self._find_matching_table_values(user_query, [target]).get(target.table_name, [])
            for d_col, d_val in dyn_hits[:2]:
                if d_val.startswith("LIKE:"):
                    pat_tok = d_val[5:].lower().replace("'", "''")
                    entity_clauses.append(f"LOWER(COALESCE({d_col}, '')) LIKE '%{pat_tok}%'")
                else:
                    safe_dval = d_val.lower().replace("'", "''")
                    entity_clauses.append(f"LOWER(COALESCE({d_col}, '')) = '{safe_dval}'")
        numeric_clauses = self._extract_numeric_filters(user_query, q_lower, col_names, amt_col, qty_col)
        where_parts = [c for c in [date_clause, *entity_clauses, *numeric_clauses] if c]
        where_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ""
        explicit_n, sort_dir, is_single_extreme = self._extract_limit_and_order(q_lower)
        ordinal_offset = self._extract_ordinal_offset(q_lower, user_query)
        asked_cols = self._extract_asked_columns(
            q_lower, col_names, party_col, item_col, type_col, item_type_col, date_col, challan_col, rate_col
        )

        # Preserve simple pending/count query behavior when no amount/entity analytics are needed
        is_sales_tbl = ("sales" in target.department.lower() or "sales" in target.table_name.lower() or "invoicecode" in col_names)
        metric_alias = (
            "total_sale"
            if (is_sales_tbl and amt_col in {"amount", "grandtotalrupee", "subtotal", "total_amount"})
            else ("total_value" if amt_col else "line_items")
        )
        amt_expr = f"ROUND(SUM(COALESCE({amt_col}, 0)), 2)" if amt_col else "COUNT(*)"

        # 0b. Specific entity or date-filtered record attribute/row lookup (e.g. "mrn code 101 me item type ky hai", "May details", "April records")
        asks_agg_or_extreme = bool(
            is_single_extreme
            or ordinal_offset > 0
            or explicit_n is not None
            or numeric_clauses
            or any(k in q_lower for k in ("highest", "lowest", "sum", "total", "average", "avg", "count", "how many", "kitne", "kitna", "kitni", "compare", "vs", "wise", "summary", "trend", "gst", "tax"))
            or any(h in user_query for h in ("कुल", "कितने", "कितना", "कितनी", "औसत", "सबसे", "तुलना"))
        )
        asks_row_details = bool(
            (
                entity_clauses
                and (asked_cols or any(k in q_lower for k in ("detail", "details", "info", "record", "records", "dikhao", "batao", "bataiye", "ky ", "kya ", "what ", "which ")))
            )
            or (
                date_clause
                and not asks_agg_or_extreme
                and not (tokens & {"item", "items", "party", "parties", "customer", "customers", "vendor", "vendors", "sale", "sales", "bikri", "purchase", "amount", "value", "qty", "quantity", "gst", "tax"})
                and (asked_cols or bool(tokens & {"detail", "details", "record", "records", "entry", "entries", "list", "rows"}))
            )
        )
        if asks_row_details and not asks_agg_or_extreme:
            sel_cols: list[str] = []
            if asked_cols:
                for c in [doc_col, *asked_cols]:
                    if c and c in col_names and c not in sel_cols:
                        sel_cols.append(c)
                distinct_kw = "DISTINCT "
            else:
                for c in [doc_col, date_col, challan_col, party_col, item_col, item_type_col, type_col, qty_col, amt_col]:
                    if c and c in col_names and c not in sel_cols:
                        sel_cols.append(c)
                distinct_kw = ""
            if not sel_cols:
                sel_cols = col_names[:6]
            sel_parts = [
                f"{dt_expr} AS {c}" if c == date_col else c
                for c in sel_cols
            ]
            if date_col and date_col in sel_cols and not asked_cols:
                sel_parts.append(f"STRFTIME({dt_expr}, '%d %b %Y') AS formatted_date")
            sel_sql = ", ".join(sel_parts)
            order_col_ref = dt_expr if (date_col and date_col in sel_cols) else (doc_col if doc_col in sel_cols else sel_cols[0])
            order_sql = f" ORDER BY {order_col_ref} DESC" if order_col_ref else ""
            return f"SELECT {distinct_kw}{sel_sql} FROM {q_tbl}{where_sql}{order_sql} LIMIT 50;"

        # 13c. Pure row/record count asks ("how many rows", "kitne records", "kitni entries")
        if (
            (tokens & {"row", "rows", "record", "records", "entry", "entries"})
            and (tokens & {"how", "many", "count", "kitne", "kitni", "total", "कितने"})
            and not (tokens & {"item", "items", "party", "parties", "invoice", "invoices", "mrn", "amount", "sale", "sales", "value"})
        ):
            return f"SELECT COUNT(*) AS total_records FROM {q_tbl}{where_sql};"

        # 13d. Explicit raw/latest/oldest rows if requested (column-safe, hides internal _cols & respects hidden_columns)
        has_agg_or_extreme_kw = bool(
            is_single_extreme
            or ordinal_offset > 0
            or any(k in q_lower for k in ("highest", "lowest", "max", "min", "top ", "bottom ", "sum", "total", "average", "avg", "count", "how many", "kitne", "kitna", "kitni", "compare", "vs", "wise", "summary", "trend", "gst", "tax"))
            or any(h in user_query for h in ("कुल", "कितने", "कितना", "कितनी", "औसत", "सबसे", "तुलना"))
        )
        wants_raw_rows = bool(
            (
                any(k in q_lower for k in ("sample", "raw data", "preview", "show rows", "show table"))
                or (
                    (tokens & {"row", "rows", "record", "records", "entry", "entries"})
                    and (tokens & {"latest", "recent", "last", "oldest", "first", "show", "list", "dikhao", "pehle", "aakhri"})
                )
            )
            and not has_agg_or_extreme_kw
        )
        if wants_raw_rows:
            lim = explicit_n or 10
            sel_vis = ", ".join(col_names[:10]) if col_names else "*"
            has_explicit_sort = bool(
                tokens & {"ascending", "descending", "asc", "desc"}
                or any(k in q_lower for k in ("increasing order", "decreasing order", "badhte kram", "ghatte kram"))
            )
            ord_dir = sort_dir if has_explicit_sort else ("ASC" if any(k in q_lower for k in ("oldest", "first", "pehle", "earliest")) else "DESC")
            pk_tie = (
                f", {target.primary_key_col} {ord_dir}"
                if (has_explicit_sort and target.primary_key_col and target.primary_key_col in col_names and target.primary_key_col != date_col)
                else ""
            )
            if date_col:
                order_sql = f" ORDER BY {dt_expr} {ord_dir}{pk_tie}"
            elif has_explicit_sort and (target.primary_key_col in col_names or amt_col):
                ord_col = amt_col or target.primary_key_col
                order_sql = f" ORDER BY {ord_col} {ord_dir}"
            else:
                order_sql = ""
            return f"SELECT {sel_vis} FROM {q_tbl}{where_sql}{order_sql} LIMIT {lim};"

        # 13e. Available months / period coverage queries (works with or without amount columns)
        if date_col and not date_clause and self._is_available_months_query(q_lower, user_query):
            m_where = where_sql + (" AND " if where_sql else " WHERE ") + f"{dt_expr} IS NOT NULL"
            amt_sel_opt = f", ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}" if amt_col else ""
            return (
                f"SELECT STRFTIME({dt_expr}, '%B %Y') AS month_name, "
                f"STRFTIME({dt_expr}, '%Y-%m') AS month_period, "
                f"COUNT(*) AS line_items, "
                f"STRFTIME(MIN({dt_expr}), '%d %b %Y') || ' to ' || STRFTIME(MAX({dt_expr}), '%d %b %Y') AS date_range"
                f"{amt_sel_opt} "
                f"FROM {q_tbl}{m_where} GROUP BY 1, 2 ORDER BY month_period ASC LIMIT 36;"
            )

        if date_col and not date_clause and any(
            k in q_lower for k in ("kab se kab tak", "date range", "from which date", "which dates are available", "kis date se kis date")
        ):
            m_where = where_sql + (" AND " if where_sql else " WHERE ") + f"{dt_expr} IS NOT NULL"
            amt_sel_opt = f", ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}" if amt_col else ""
            return (
                f"SELECT STRFTIME(MIN({dt_expr}), '%d %b %Y') || ' to ' || STRFTIME(MAX({dt_expr}), '%d %b %Y') AS date_range, "
                f"COUNT(DISTINCT STRFTIME({dt_expr}, '%Y-%m')) AS available_months, "
                f"COUNT(*) AS total_records{amt_sel_opt} "
                f"FROM {q_tbl}{m_where};"
            )

        mentioned_cols_dyn = self._extract_dynamic_column_mentions(q_lower, col_names)
        mentioned_non_amt_nums = [c for c in mentioned_cols_dyn if c in numeric_cols and c != amt_col and c != qty_col]
        wants_explicit_join = len(schemas) >= 2 and any(k in q_lower for k in ("join ", " across ", "with incoming"))
        if wants_explicit_join or (
            mentioned_non_amt_nums
            and not any(k in q_lower for k in ("amount", "sale", "sales", "value", "gst", "tax", "qty", "quantity"))
        ):
            dyn_early = self._build_generic_unseen_sql(
                user_query=user_query,
                q_lower=q_lower,
                target=target,
                col_names=col_names,
                numeric_cols=numeric_cols,
                amt_col=amt_col,
                qty_col=qty_col,
                where_sql=where_sql,
                explicit_n=explicit_n,
                sort_dir=sort_dir,
                is_single_extreme=is_single_extreme,
                ordinal_offset=ordinal_offset,
                schemas=schemas,
            )
            if dyn_early:
                return dyn_early

        if amt_col or qty_col or entity_clauses or item_type_col or type_col or (date_col and self._is_prediction_query(q_lower, user_query)):
            if date_col and self._is_prediction_query(q_lower, user_query):
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")) and not amt_col)
                pred_col = qty_col if wants_qty else (amt_col or qty_col)
                return self._build_prediction_sql(
                    q_tbl=q_tbl,
                    dt_expr=dt_expr,
                    metric_col=pred_col,
                    entity_where_parts=[*entity_clauses, *numeric_clauses],
                    q_lower=q_lower,
                    raw_query=user_query,
                    is_qty=wants_qty,
                )

            has_tax_cols = {"cgst_amt", "sgst_amt", "igst_amt"}.issubset(set(col_names))
            wants_gst = any(k in q_lower for k in ("gst", "tax", "cgst", "sgst", "igst")) or "जीएसटी" in user_query
            gst_select = (
                ", ROUND(SUM(COALESCE(cgst_amt, 0) + COALESCE(sgst_amt, 0) + COALESCE(igst_amt, 0)), 2) AS total_gst"
                if (has_tax_cols and wants_gst)
                else ""
            )

            # 1. Explicit comparison queries (vs / compare / mukable / तुलना / multi-month comparison)
            is_compare_q = (
                any(k in q_lower for k in ("vs", "compar", "comprision", "mukable", "difference", "diff"))
                or any(h in user_query for h in ("मुकाबले", "तुलना", "अंतर"))
                or date_kind == "month_compare"
            )
            if is_compare_q:
                if entity_clauses and (party_col or item_col):
                    grp_col = item_col if (item_col and (tokens & {"item", "items", "product", "products"})) else (party_col or item_col)
                    qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if qty_col else ""
                    return (
                        f"SELECT {grp_col}, COUNT(*) AS line_items, {qty_sel}"
                        f"{amt_expr} AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {metric_alias} DESC;"
                    )
                if date_col and ("week" in q_lower or "हफ्ते" in user_query or "सप्ताह" in user_query):
                    return (
                        f"SELECT DATE_TRUNC('week', {dt_expr}) AS week_start, "
                        f"COUNT(*) AS line_items, {amt_expr} AS {metric_alias} "
                        f"FROM {q_tbl}{where_sql + (' AND ' if where_sql else ' WHERE ') + f'{date_col} IS NOT NULL'} GROUP BY 1 ORDER BY 1 DESC;"
                    )
                if date_col and (
                    "month" in q_lower
                    or "montly" in q_lower
                    or "mahine" in q_lower
                    or "महीने" in user_query
                    or "मासिक" in user_query
                    or date_kind in {"month_compare", "month_range"}
                ):
                    cmp_lim = (
                        " LIMIT 2"
                        if (
                            not date_clause
                            and any(
                                k in q_lower
                                for k in ("this month", "last month", "previous month", "prev month", "is mahine", "iss mahine", "pichle mahine", "pichhle mahine")
                            )
                        )
                        else ""
                    )
                    wants_cmp_qty = bool(qty_col and (not amt_col or any(k in q_lower for k in ("qty", "quantity", "volume", "valume"))))
                    qty_cmp_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity" if wants_cmp_qty else ""
                    if amt_col:
                        qty_pfx = f"{qty_cmp_sel}, " if qty_cmp_sel else ""
                        metric_sel = f"{qty_pfx}{amt_expr} AS {metric_alias}"
                    else:
                        metric_sel = qty_cmp_sel or "COUNT(*) AS txns"
                    return (
                        f"SELECT STRFTIME({dt_expr}, '%B %Y') AS month_name, "
                        f"STRFTIME({dt_expr}, '%Y-%m') AS month, "
                        f"COUNT(*) AS line_items, {metric_sel} "
                        f"FROM {q_tbl}{where_sql + (' AND ' if where_sql else ' WHERE ') + f'{date_col} IS NOT NULL'} GROUP BY 1, 2 ORDER BY month DESC{cmp_lim};"
                    )
                explicit_cmp_years = sorted({int(y) for y in re.findall(r"\b(20\d{2})\b", q_lower)})
                if date_col and ("year" in q_lower or "साल" in user_query or "वार्षिक" in user_query or len(explicit_cmp_years) >= 2):
                    grp = f"YEAR({dt_expr})" if explicit_cmp_years else ("fycode" if "fycode" in col_names else f"YEAR({dt_expr})")
                    yr_where = where_sql
                    if explicit_cmp_years and not where_sql:
                        yr_vals = ", ".join(str(y) for y in explicit_cmp_years)
                        yr_where = f" WHERE YEAR({dt_expr}) IN ({yr_vals})"
                    return (
                        f"SELECT {grp} AS year_period, "
                        f"COUNT(*) AS line_items, {amt_expr} AS {metric_alias} "
                        f"FROM {q_tbl}{yr_where} GROUP BY 1 ORDER BY 1 DESC;"
                    )
                if date_col and amt_col:
                    return (
                        f"WITH ref AS (SELECT MAX({date_col}) AS latest_dt FROM {q_tbl}) "
                        f"SELECT CASE WHEN t.{date_col} = ref.latest_dt THEN 'Today (Latest: ' || CAST(ref.latest_dt AS VARCHAR) || ')' "
                        f"ELSE 'Yesterday (' || CAST(ref.latest_dt - INTERVAL 1 DAY AS VARCHAR) || ')' END AS period, "
                        f"COUNT(*) AS line_items, ROUND(SUM(COALESCE(t.{amt_col}, 0)), 2) AS total_sale "
                        f"FROM {q_tbl} t CROSS JOIN ref "
                        f"WHERE t.{date_col} IN (ref.latest_dt, ref.latest_dt - INTERVAL 1 DAY) "
                        f"GROUP BY 1 ORDER BY 1 ASC;"
                    )

            # 2. GST / Tax breakdown (skip if asking ranked/grouped item/party/invoice so those include GST)
            asks_entity_group = bool(
                (ordinal_offset > 0 or "highest" in q_lower or "top" in q_lower)
                and (tokens & {"item", "items", "party", "parties", "customer", "customers", "invoice", "invoices"} or any(h in user_query for h in ("आइटम", "पार्टी", "इनवॉइस")))
            )
            if wants_gst and not asks_entity_group:
                if has_tax_cols and amt_col:
                    if any(k in q_lower for k in ("cgst", "sgst", "igst", "breakdown", "taxable")):
                        return (
                            f"SELECT ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS taxable_sale, "
                            f"ROUND(SUM(COALESCE(cgst_amt, 0)), 2) AS total_cgst, "
                            f"ROUND(SUM(COALESCE(sgst_amt, 0)), 2) AS total_sgst, "
                            f"ROUND(SUM(COALESCE(igst_amt, 0)), 2) AS total_igst, "
                            f"ROUND(SUM(COALESCE(cgst_amt, 0) + COALESCE(sgst_amt, 0) + COALESCE(igst_amt, 0)), 2) AS total_gst "
                            f"FROM {q_tbl}{where_sql};"
                        )
                    return (
                        f"SELECT ROUND(SUM(COALESCE(cgst_amt, 0) + COALESCE(sgst_amt, 0) + COALESCE(igst_amt, 0)), 2) AS total_gst "
                        f"FROM {q_tbl}{where_sql};"
                    )

            # 3. Credit days summary (skip when crdays is used strictly as a WHERE filter like 'CRDAYS > 30')
            if ("credit" in q_lower or "crdays" in q_lower) and "crdays" in col_names and not numeric_clauses and not (tokens & {"invoice", "invoices", "bill", "bills"}):
                asks_party_cr = bool(
                    party_col
                    and (
                        tokens & {"party", "parties", "customer", "customers", "vendor", "vendors", "supplier", "suppliers", "wise", "top", "bottom"}
                        or is_single_extreme
                        or ordinal_offset > 0
                        or "highest" in q_lower
                        or "lowest" in q_lower
                    )
                )
                if not asks_party_cr:
                    return (
                        f"SELECT ROUND(AVG(COALESCE(crdays, 0)), 1) AS avg_credit_days, "
                        f"MIN(crdays) AS min_credit_days, MAX(crdays) AS max_credit_days, COUNT(*) AS line_items "
                        f"FROM {q_tbl}{where_sql};"
                    )
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 10)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                return (
                    f"SELECT {party_col}, ROUND(AVG(COALESCE(crdays, 0)), 1) AS avg_credit_days, "
                    f"COUNT(*) AS line_items, {amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 4. Document-level queries (invoice / MRN / bill / PO / challan)
            asks_doc_level = bool(
                tokens & {"invoice", "invoices", "bill", "bills", "mrn", "mrns", "challan", "challans"}
                or any(h in user_query for h in ("इनवॉइस", "बिल"))
            )
            if asks_doc_level and doc_col and amt_col:
                if any(k in q_lower for k in ("unique", "average", "avg", "how many", "kitne", "count", "कितने")):
                    cnt_alias = "unique_invoices" if doc_col == "invoicecode" else f"unique_{doc_col}s"
                    avg_alias = "avg_invoice_value" if doc_col == "invoicecode" else "avg_doc_value"
                    wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "received", "volume", "valume")))
                    doc_qty_cte = f", SUM(COALESCE({qty_col}, 0)) AS doc_qty" if wants_qty else ""
                    doc_qty_sel = ", ROUND(SUM(doc_qty), 2) AS total_quantity" if wants_qty else ""
                    return (
                        f"WITH doc AS (SELECT {doc_col}, SUM(COALESCE({amt_col}, 0)) AS doc_amt{doc_qty_cte} FROM {q_tbl}{where_sql} GROUP BY {doc_col}) "
                        f"SELECT COUNT(*) AS {cnt_alias}{doc_qty_sel}, ROUND(SUM(doc_amt), 2) AS {metric_alias}, "
                        f"ROUND(AVG(doc_amt), 2) AS {avg_alias} FROM doc;"
                    )
                if re.search(r"\b(?:IN[-/.][A-Za-z0-9./-]+|MRN[A-Za-z0-9./-]+)\b", user_query, flags=re.IGNORECASE):
                    dt_sel = f"CAST(MIN({date_col}) AS DATE) AS doc_date, " if date_col else ""
                    qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if qty_col else ""
                    return (
                        f"SELECT {doc_col}, {dt_sel}"
                        f"MIN({party_col or 'unitcode'}) AS party, COUNT(*) AS line_items, "
                        f"{qty_sel}ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{where_sql} GROUP BY {doc_col};"
                    )
                wants_all = any(k in q_lower for k in ("all ", "saari", "sabhi", "sari")) or "सभी" in user_query or "सारी" in user_query
                lim = explicit_n or (50 if wants_all and entity_clauses else (1 if (is_single_extreme or ordinal_offset > 0 or "highest" in q_lower or "lowest" in q_lower) else 10))
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                sel_dt = (
                    f"CAST(MIN({date_col}) AS DATE) AS {'invoice_date' if doc_col == 'invoicecode' else 'doc_date'}, "
                    if (date_col and not date_clause)
                    else ""
                )
                sel_party = f"MIN({party_col}) AS party, " if party_col else ""
                return (
                    f"SELECT {doc_col}, {sel_dt}{sel_party}"
                    f"ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{where_sql} GROUP BY {doc_col} ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 5. Peak/Lowest Day or Daily Trend ("Which day highest sale", "Lowest sale day", "Daily trend")
            if date_col and (
                any(k in q_lower for k in ("which day", "kis din", "daily trend", "date wise", "day wise", "sabse zyada din"))
                or "किस दिन" in user_query
                or (("day" in tokens or "din" in tokens or "date" in tokens or "दिन" in user_query) and (sort_dir == "ASC" or is_single_extreme or ordinal_offset > 0 or "highest" in q_lower or "highst" in q_lower or "lowest" in q_lower or "top" in q_lower) and not date_clause)
            ):
                if "trend" in q_lower or "date wise" in q_lower or "day wise" in q_lower:
                    lim = explicit_n or 15
                    return (
                        f"SELECT CAST({date_col} AS DATE) AS sale_date, COUNT(*) AS line_items, "
                        f"{amt_expr} AS {metric_alias} "
                        f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY sale_date DESC LIMIT {lim};"
                    )
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0 or "which day" in q_lower or "kis din" in q_lower or "किस दिन" in user_query) else 5)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                month_scope = where_sql
                if not where_sql and "month" in q_lower:
                    return (
                        f"WITH ref AS (SELECT DATE_TRUNC('month', MAX({date_col})) AS m_start FROM {q_tbl}) "
                        f"SELECT CAST(t.{date_col} AS DATE) AS sale_date, COUNT(*) AS line_items, "
                        f"ROUND(SUM(COALESCE(t.{amt_col}, 0)), 2) AS {metric_alias} "
                        f"FROM {q_tbl} t CROSS JOIN ref "
                        f"WHERE DATE_TRUNC('month', t.{date_col}) = ref.m_start "
                        f"GROUP BY 1 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                    )
                return (
                    f"SELECT CAST({date_col} AS DATE) AS sale_date, COUNT(*) AS line_items, "
                    f"{amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{month_scope} GROUP BY 1 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 6. Purchase Order (AG_PO) summary
            if ("ag_po" in q_lower or "po" in tokens) and "ag_po" in col_names:
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 10)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                return (
                    f"SELECT COALESCE(ag_po, 'No PO') AS ag_po, COUNT(*) AS line_items, "
                    f"{amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 7a. Item Type / Category breakdown & counts ("item type wise", "kitne item type", "highest item type")
            if item_type_col and ("item type" in q_lower or "itemtype" in q_lower or "category" in tokens or "categories" in tokens):
                if tokens & {"how", "many", "unique", "count", "kitne"} and not ("top" in q_lower or "wise" in q_lower):
                    return f"SELECT COUNT(DISTINCT {item_type_col}) AS unique_item_types FROM {q_tbl}{where_sql};"
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 20)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")))
                qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if wants_qty else ""
                return (
                    f"SELECT COALESCE({item_type_col}, 'Unknown') AS {item_type_col}, "
                    f"{qty_sel}{amt_expr} AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 7b. Inv Type / Trans Type breakdown when comparing multiple types or summary
            if type_col and (("type" in q_lower and ("summary" in q_lower or "wise" in q_lower or "trans type" in q_lower or "transtype" in q_lower)) or ("jw" in tokens and "sl" in tokens)):
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")))
                qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if wants_qty else ""
                return (
                    f"SELECT COALESCE({type_col}, 'Unknown') AS {type_col}, "
                    f"{qty_sel}{amt_expr} AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {metric_alias} DESC;"
                )

            # 8. Item Queries
            if item_col and (tokens & {"item", "items", "product", "products"} or "आइटम" in user_query) and "linewise" not in q_lower and "itemmst" not in q_lower:
                if tokens & {"how", "many", "unique", "count", "kitne"} and not ("top" in q_lower or "wise" in q_lower):
                    return f"SELECT COUNT(DISTINCT {item_col}) AS unique_items FROM {q_tbl}{where_sql};"
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")))
                order_col = (
                    "total_quantity"
                    if (wants_qty and not any(k in q_lower for k in ("by value", "by amount", "by sale", "by purchase")))
                    else metric_alias
                )
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 5)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if wants_qty else ""
                return (
                    f"SELECT {item_col}, "
                    f"{qty_sel}{amt_expr} AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {order_col} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 9. Party / Vendor / Customer / "kiski" Queries
            asks_party = bool(
                tokens & {"party", "parties", "customer", "customers", "vendor", "vendors", "supplier", "suppliers", "kiski", "kiska", "whose", "who"}
                or "पार्टी" in user_query
                or "किसकी" in user_query
                or "किसका" in user_query
                or "volume" in q_lower
                or "valume" in q_lower
                or any("partycode" in c for c in entity_clauses)
            )
            if party_col and asks_party:
                if tokens & {"how", "many", "unique", "count", "kitne"} and not ("top" in q_lower or "wise" in q_lower):
                    return f"SELECT COUNT(DISTINCT {party_col}) AS unique_parties FROM {q_tbl}{where_sql};"
                if re.search(r"\bPC[-/.][A-Za-z0-9./-]+\b", user_query, flags=re.IGNORECASE) and not is_compare_q:
                    inv_cnt = f"COUNT(DISTINCT {doc_col}) AS unique_invoices, " if doc_col else ""
                    qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if qty_col else ""
                    return (
                        f"SELECT {party_col}, {inv_cnt}COUNT(*) AS line_items, "
                        f"{qty_sel}{amt_expr} AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{where_sql} GROUP BY 1;"
                    )
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")))
                qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if wants_qty else ""
                order_col = (
                    "total_quantity"
                    if (wants_qty and not any(k in q_lower for k in ("by value", "by amount", "by sale", "by purchase")))
                    else metric_alias
                )
                lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 10)
                off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                return (
                    f"SELECT {party_col}, {qty_sel}"
                    f"{amt_expr} AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY {order_col} {sort_dir} LIMIT {lim}{off_sql};"
                )

            # 10. LineWise / Unit Queries
            if "linewise" in q_lower or "line wise" in q_lower or "itemmst" in q_lower or "unit" in tokens:
                grp_cols = [c for c in ("unitcode", item_col) if c] if ("linewise" in q_lower or "line wise" in q_lower or "itemmst" in q_lower) else ["unitcode"]
                if grp_cols and all(c in col_names for c in grp_cols):
                    sel = ", ".join(grp_cols)
                    lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0) else 15)
                    off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                    return (
                        f"SELECT {sel}, COUNT(*) AS line_items, "
                        f"{amt_expr} AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{where_sql} GROUP BY {sel} ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                    )

            # 11. Weekly / Monthly / Yearly Period Summaries
            if date_col and ("this week" in q_lower or "weekly" in q_lower or "हफ्ते" in user_query or "सप्ताह" in user_query):
                return (
                    f"SELECT DATE_TRUNC('week', {dt_expr}) AS week_start, COUNT(*) AS line_items, "
                    f"{amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY week_start DESC LIMIT 1;"
                )

            wants_single_current_month = bool(
                (date_kind == "this_month" or self._is_current_month_phrase(q_lower, user_query))
                and not any(k in q_lower for k in ("wise", "all", "sabhi", "har", "highest", "lowest", "top", "best", "worst", "which", "kis", "kaun"))
            )
            wants_monthly_breakdown = bool(
                any(
                    k in q_lower
                    for k in (
                        "monthly", "montly", "month wise", "monthwise", "mahine wise", "har mahine",
                        "all month", "sabhi month", "available month", "which month", "kis month",
                        "kis mahine", "kaunse month", "kaun sa month", "top month", "best month",
                        "worst month", "highest month", "lowest month", "month summary",
                    )
                )
                or "मासिक" in user_query
                or (("mahine" in q_lower or "महीने" in user_query or "महीना" in user_query) and not date_clause)
            )
            if date_col and wants_single_current_month:
                return (
                    f"SELECT STRFTIME({dt_expr}, '%B %Y') AS month_name, "
                    f"STRFTIME({dt_expr}, '%Y-%m') AS month_period, COUNT(*) AS line_items, "
                    f"{amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql + (' AND ' if where_sql else ' WHERE ') + f'{dt_expr} IS NOT NULL'} "
                    f"GROUP BY 1, 2 ORDER BY month_period DESC LIMIT 1;"
                )
            if date_col and wants_monthly_breakdown:
                wants_qty = bool(qty_col and any(k in q_lower for k in ("qty", "quantity", "volume", "valume")))
                qty_sel = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, " if wants_qty else ""
                m_where = where_sql + (" AND " if where_sql else " WHERE ") + f"{dt_expr} IS NOT NULL"
                asks_month_rank = bool(
                    is_single_extreme
                    or ordinal_offset > 0
                    or any(k in q_lower for k in ("highest", "lowest", "top", "bottom", "best", "worst", "sabse", "which month", "kis month", "kis mahine"))
                )
                if asks_month_rank:
                    lim = explicit_n or (1 if (is_single_extreme or ordinal_offset > 0 or "which month" in q_lower or "kis month" in q_lower or "kis mahine" in q_lower) else 12)
                    off_sql = f" OFFSET {ordinal_offset}" if ordinal_offset > 0 else ""
                    return (
                        f"SELECT STRFTIME({dt_expr}, '%B %Y') AS month_name, "
                        f"STRFTIME({dt_expr}, '%Y-%m') AS month_period, COUNT(*) AS line_items, {qty_sel}"
                        f"{amt_expr} AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{m_where} GROUP BY 1, 2 ORDER BY {metric_alias} {sort_dir} LIMIT {lim}{off_sql};"
                    )
                return (
                    f"SELECT STRFTIME({dt_expr}, '%B %Y') AS month_name, "
                    f"STRFTIME({dt_expr}, '%Y-%m') AS month_period, COUNT(*) AS line_items, {qty_sel}"
                    f"{amt_expr} AS {metric_alias}{gst_select} "
                    f"FROM {q_tbl}{m_where} GROUP BY 1, 2 ORDER BY month_period DESC LIMIT 24;"
                )

            if date_col and ("yearly" in q_lower or "year" in q_lower or "साल" in user_query):
                grp = "fycode" if "fycode" in col_names else f"YEAR({dt_expr})"
                return (
                    f"SELECT {grp} AS year_period, COUNT(*) AS line_items, "
                    f"{amt_expr} AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1 ORDER BY 1 DESC;"
                )

            # 12. Specific Date + "highest/lowest" -> top document on that date
            if date_clause and (is_single_extreme or "highest" in q_lower or "lowest" in q_lower) and doc_col and amt_col:
                lim = explicit_n or 1
                dt_alias = "invoice_date" if doc_col == "invoicecode" else "doc_date"
                sel_party = f"MIN({party_col}) AS party, " if party_col else ""
                return (
                    f"SELECT {doc_col}, MIN({dt_expr}) AS {dt_alias}, {sel_party}"
                    f"COUNT(*) AS line_items, ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias} "
                    f"FROM {q_tbl}{where_sql} GROUP BY {doc_col} ORDER BY {metric_alias} {sort_dir} LIMIT {lim};"
                )

            # 13. Average daily or line-item metrics
            if date_col and amt_col and ("average" in q_lower or "avg" in tokens or "औसत" in user_query):
                return (
                    f"WITH daily AS (SELECT {dt_expr} AS dt, SUM(COALESCE({amt_col}, 0)) AS day_sale "
                    f"FROM {q_tbl}{where_sql} GROUP BY 1) "
                    f"SELECT COUNT(*) AS active_days, ROUND(AVG(day_sale), 2) AS avg_daily_sale, "
                    f"ROUND(SUM(day_sale), 2) AS {metric_alias} FROM daily;"
                )

            # 13b. Dynamic group-by over any unseen categorical column (before single-row total summary)
            if any(k in q_lower for k in ("wise", "group by", "per ", "each ", "breakdown", "distribution")):
                dyn_grp_sql = self._build_generic_unseen_sql(
                    user_query=user_query,
                    q_lower=q_lower,
                    target=target,
                    col_names=col_names,
                    numeric_cols=numeric_cols,
                    amt_col=amt_col,
                    qty_col=qty_col,
                    where_sql=where_sql,
                    explicit_n=explicit_n,
                    sort_dir=sort_dir,
                    is_single_extreme=is_single_extreme,
                    ordinal_offset=ordinal_offset,
                    schemas=schemas,
                )
                if dyn_grp_sql and "GROUP BY" in dyn_grp_sql.upper():
                    return dyn_grp_sql

            # 14. Single-row summary for specific date / month / yesterday / today / entity filter / total sale / purchase / qty
            if (amt_col or qty_col) and (
                where_sql
                or any(k in q_lower for k in ("sale", "sales", "bikri", "revenue", "turnover", "purchase", "value", "qty", "quantity", "amount", "total", "jw", "sl", "rcm"))
                or any(h in user_query for h in ("बिक्री", "सेल"))
            ):
                date_col_alias = "sale_date" if is_sales_tbl else (date_col or "doc_date")
                date_label = ""
                having_sql = " HAVING COUNT(*) > 0"
                if date_col and date_kind in {"specific_date", "today", "yesterday"}:
                    date_label = f"MAX({dt_expr}) AS {date_col_alias}, "
                elif date_col and date_kind in {"last_n_days", "date_range", "this_week"}:
                    date_label = (
                        f"CASE WHEN MIN({dt_expr}) = MAX({dt_expr}) "
                        f"THEN STRFTIME(MIN({dt_expr}), '%d %b %Y') "
                        f"ELSE STRFTIME(MIN({dt_expr}), '%d %b %Y') || ' to ' || STRFTIME(MAX({dt_expr}), '%d %b %Y') END AS date_range, "
                        f"COUNT(*) AS line_items, "
                    )
                elif date_col and date_kind in {"month", "this_month", "last_month", "month_range", "month_compare"}:
                    date_label = (
                        f"CASE WHEN STRFTIME(MIN({dt_expr}), '%Y-%m') = STRFTIME(MAX({dt_expr}), '%Y-%m') "
                        f"THEN STRFTIME(MIN({dt_expr}), '%B %Y') "
                        f"ELSE STRFTIME(MIN({dt_expr}), '%b %Y') || ' to ' || STRFTIME(MAX({dt_expr}), '%b %Y') END AS month_name, "
                        f"COUNT(*) AS line_items, "
                    )
                wants_qty = bool(qty_col and (not amt_col or any(k in q_lower for k in ("qty", "quantity", "volume", "valume"))))
                qty_sum = f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity" if wants_qty else ""
                if amt_col:
                    qty_prefix = f"{qty_sum}, " if qty_sum else ""
                    return (
                        f"SELECT {date_label}{qty_prefix}"
                        f"ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}{gst_select} "
                        f"FROM {q_tbl}{where_sql}{having_sql};"
                    )
                cnt_prefix = "" if "line_items" in date_label else "COUNT(*) AS line_items, "
                return f"SELECT {date_label}{cnt_prefix}{qty_sum} FROM {q_tbl}{where_sql}{having_sql};"

            # 15. Explicit raw sample rows ONLY if requested
            if any(k in q_lower for k in ("sample", "raw data", "preview", "show rows", "show table")):
                lim = explicit_n or 10
                return f"SELECT * FROM {q_tbl}{where_sql} LIMIT {lim};"

            generic_sql = self._build_generic_unseen_sql(
                user_query=user_query,
                q_lower=q_lower,
                target=target,
                col_names=col_names,
                numeric_cols=numeric_cols,
                amt_col=amt_col,
                qty_col=qty_col,
                where_sql=where_sql,
                explicit_n=explicit_n,
                sort_dir=sort_dir,
                is_single_extreme=is_single_extreme,
                ordinal_offset=ordinal_offset,
                schemas=schemas,
            )
            if generic_sql:
                return generic_sql

            # Safe 1-row executive aggregate fallback (never dump unasked full table lists)
            if amt_col:
                doc_alias = (
                    "unique_invoices"
                    if doc_col == "invoicecode"
                    else ("unique_mrns" if doc_col == "mrncode" else "unique_docs")
                )
                doc_cnt = f"COUNT(DISTINCT {doc_col}) AS {doc_alias}, " if doc_col else ""
                is_exec_summary = any(
                    k in q_lower for k in ("summary", "overview", "overall", "poora", "pura", "complete")
                )
                party_cnt = (
                    f"COUNT(DISTINCT {party_col}) AS unique_parties, "
                    if (is_exec_summary and party_col)
                    else ""
                )
                qty_sum_sel = (
                    f"ROUND(SUM(COALESCE({qty_col}, 0)), 2) AS total_quantity, "
                    if (is_exec_summary and qty_col)
                    else ""
                )
                dt_range_sel = (
                    f", STRFTIME(MIN({dt_expr}), '%d %b %Y') || ' to ' || STRFTIME(MAX({dt_expr}), '%d %b %Y') AS date_range"
                    if (is_exec_summary and date_col)
                    else ""
                )
                return (
                    f"SELECT {doc_cnt}COUNT(*) AS total_records, {party_cnt}{qty_sum_sel}"
                    f"ROUND(SUM(COALESCE({amt_col}, 0)), 2) AS {metric_alias}{dt_range_sel} "
                    f"FROM {q_tbl}{where_sql};"
                )

        generic_sql = self._build_generic_unseen_sql(
            user_query=user_query,
            q_lower=q_lower,
            target=target,
            col_names=col_names,
            numeric_cols=numeric_cols,
            amt_col=amt_col,
            qty_col=qty_col,
            where_sql=where_sql,
            explicit_n=explicit_n,
            sort_dir=sort_dir,
            is_single_extreme=is_single_extreme,
            ordinal_offset=ordinal_offset,
            schemas=schemas,
        )
        if generic_sql:
            return generic_sql

        if any(k in q_lower for k in ("kitne", "count", "how many", "total", "कितने", "कुल")):
            if status_col and ("pending" in q_lower or "पेंडिंग" in user_query):
                return (
                    f"SELECT COUNT(*) AS pending_count FROM {q_tbl} "
                    f"WHERE LOWER(COALESCE({status_col}, '')) LIKE '%pending%';"
                )
            return f"SELECT COUNT(*) AS total_records FROM {q_tbl}{where_sql};"

        return f"SELECT COUNT(*) AS total_records FROM {q_tbl}{where_sql};"

    @staticmethod
    def _format_metric_value(key: str, val: Any) -> str:
        """Format numbers cleanly as Indian-grouped currency, counts, or readable values."""
        if val is None or val == "":
            return "-"
        if isinstance(val, bool):
            return str(val)
        kl = key.lower()
        count_hints = ("count", "cnt", "unique", "items", "invoices", "mrns", "docs", "days", "crdays", "qty", "quantity", "billqty", "qtyreceived", "stock", "reorder", "records", "rows", "year", "yr", "week", "wk", "months", "weeks", "analyzed")
        money_hints = ("sale", "amount", "subtotal", "grand_total", "tax", "gst", "cgst", "sgst", "igst", "value", "avg", "revenue", "price", "cost", "rate", "total", "predict", "forecast", "estimated", "slope")

        def _fmt_in(num: float) -> str:
            rounded = int(round(num))
            is_whole = abs(num - rounded) < 1e-6
            neg = "-" if num < 0 else ""
            s_whole = str(abs(rounded if is_whole else int(num)))
            if len(s_whole) > 3:
                last3 = s_whole[-3:]
                rest = s_whole[:-3]
                groups = []
                while len(rest) > 2:
                    groups.append(rest[-2:])
                    rest = rest[:-2]
                if rest:
                    groups.append(rest)
                s_whole = ",".join(reversed(groups)) + "," + last3
            if is_whole:
                return f"{neg}{s_whole}"
            dec = f"{abs(num):.2f}".split(".")[1]
            return f"{neg}{s_whole}.{dec}"

        if isinstance(val, (int, float)):
            if any(h in kl for h in count_hints) and "amount" not in kl and "sale" not in kl and "value" not in kl and "rate" not in kl:
                return _fmt_in(float(val))
            if any(h in kl for h in money_hints):
                return f"₹{_fmt_in(float(val))}"
            return _fmt_in(float(val))
        return str(val).replace(" 00:00:00", "")

    @staticmethod
    def _extract_asked_attribute_match(
        user_query: str,
        rows: list[dict[str, Any]],
    ) -> tuple[str, list[str]] | None:
        """If the prompt asks for a specific column value (e.g. 'item type ky hai'), return (col, distinct_vals)."""
        if not rows:
            return None
        cols = list(rows[0].keys())
        ql = user_query.lower()
        if any(k in ql for k in ("wise", "summary", "top", "highest", "lowest")):
            return None
        attr_candidates = [
            ("itemtype", ("item type", "itemtype")),
            ("item_type", ("item type", "item_type")),
            ("trans_type", ("trans type", "trans_type", "transaction type")),
            ("inv_type", ("inv type", "inv_type", "invoice type")),
            ("itemname", ("item name", "itemname")),
            ("itemcode", ("item code", "itemcode")),
            ("partyname", ("party name", "partyname", "vendor name", "customer name")),
            ("partycode", ("party code", "partycode")),
            ("challanno", ("challan", "challanno")),
            ("billrate", ("bill rate", "billrate", "rate")),
            ("jwrate", ("jw rate", "jwrate", "rate")),
        ]
        for col, phrases in attr_candidates:
            if col not in cols or not any(p in ql for p in phrases):
                continue
            if col == "challanno" and re.search(
                r"\bchallan(?:\s+(?:no\.?|number|code))?\s+[a-z0-9./_-]*\d", ql
            ) and not re.search(r"\bchallan(?:\s+(?:no\.?|number|code))?\s+(?:ky|kya|what|which)\b", ql):
                continue
            vals = list(
                dict.fromkeys(
                    ChatEngine._format_metric_value(col, r[col])
                    for r in rows
                    if r.get(col) not in (None, "")
                )
            )
            if vals:
                return col, vals
        return None

    @staticmethod
    def _extract_two_row_comparison(
        rows: list[dict[str, Any]],
        user_query: str,
    ) -> dict[str, Any] | None:
        """Extract comparison labels, metric key, delta, and percentage for 2-row period/entity comparisons."""
        if len(rows) != 2:
            return None
        r0, r1 = rows[0], rows[1]
        vk = next(
            (k for k in ("total_sale", "total_value", "total_amount", "total_quantity") if k in r0 and isinstance(r0.get(k), (int, float))),
            None,
        )
        if not vk:
            return None
        ql = (user_query or "").lower()
        has_period_col = any(k in r0 for k in ("period", "month_name", "week_start", "year_period"))
        has_cmp_cue = any(
            k in ql
            for k in ("vs", "versus", "compar", "comprision", "difference", "diff", "mukable", "profit", "loss")
        ) or any(h in (user_query or "") for h in ("मुकाबले", "तुलना", "अंतर"))
        if not (has_period_col or has_cmp_cue):
            return None

        def _row_label(r: dict[str, Any], fallback: str) -> str:
            for k in ("period", "month_name", "week_start", "year_period", "month"):
                if r.get(k) not in (None, ""):
                    return str(r[k]).replace(" 00:00:00", "")
            for k, v in r.items():
                if not k.startswith("_") and not isinstance(v, (int, float)) and v not in (None, ""):
                    return str(v).replace(" 00:00:00", "")
            return fallback

        p0 = _row_label(r0, "Period 1")
        p1 = _row_label(r1, "Period 2")
        v0 = float(r0.get(vk) or 0)
        v1 = float(r1.get(vk) or 0)
        diff = round(v0 - v1, 2)
        pct_val = round((diff / v1) * 100, 1) if v1 > 0 else None
        return {
            "vk": vk,
            "is_qty": vk == "total_quantity",
            "p0": p0,
            "p1": p1,
            "v0": v0,
            "v1": v1,
            "diff": diff,
            "pct": pct_val,
        }

    def _fallback_answer(
        self,
        user_query: str,
        rows: list[dict[str, Any]],
        lang: str,
    ) -> str:
        """Return only the direct, accurate answer without filler prose or unrequested extras."""
        if not rows:
            return "Koi matching record nahi mila." if lang == "hinglish" else "No matching records found."

        ql = user_query.lower()
        if "month_name" in rows[0] and self._is_available_months_query(ql, user_query):
            month_names = [str(r.get("month_name") or "").strip() for r in rows if r.get("month_name")]
            if len(month_names) == 1:
                r0 = rows[0]
                rng = str(r0.get("date_range") or "").strip()
                cnt = r0.get("line_items")
                vk = next((k for k in ("total_sale", "total_value", "total_amount") if k in r0), None)
                meta_parts = []
                if rng:
                    meta_parts.append(f"**{rng}**")
                if cnt is not None:
                    meta_parts.append(f"**{self._format_metric_value('line_items', cnt)}** records")
                if vk and r0.get(vk) is not None:
                    meta_parts.append(f"**{self._format_metric_value(vk, r0[vk])}**")
                extra = f" ({', '.join(meta_parts)})" if meta_parts else ""
                if lang == "hinglish":
                    return f"Abhi sirf **{month_names[0]}** ki report available hai{extra}."
                return f"Currently only **{month_names[0]}** is available{extra}."
            if month_names:
                joined = ", ".join(month_names)
                if lang == "hinglish":
                    return f"Is branch mein **{len(month_names)}** mahino ki reports available hain: **{joined}**"
                return f"Available months (**{len(month_names)}**): **{joined}**"

        attr_match = self._extract_asked_attribute_match(user_query, rows)
        if attr_match:
            _, vals = attr_match
            if len(vals) <= 3:
                return ", ".join(f"**{v}**" for v in vals)
            more = len(vals) - 3
            suffix = f" (+{more} aur)" if lang == "hinglish" else f" (+{more} more)"
            return ", ".join(f"**{v}**" for v in vals[:3]) + suffix

        if len(rows) == 1:
            row = rows[0]

            if "total_gst" in row and "taxable_sale" in row:
                return (
                    f"Taxable: **{self._format_metric_value('taxable_sale', row.get('taxable_sale'))}** | "
                    f"CGST: **{self._format_metric_value('total_cgst', row.get('total_cgst'))}** | "
                    f"SGST: **{self._format_metric_value('total_sgst', row.get('total_sgst'))}** | "
                    f"IGST: **{self._format_metric_value('total_igst', row.get('total_igst'))}** | "
                    f"Total GST: **{self._format_metric_value('total_gst', row.get('total_gst'))}**"
                )
            if "total_gst" in row and len(row) == 1:
                return f"Total GST: **{self._format_metric_value('total_gst', row['total_gst'])}**"

            if "pending_count" in row:
                return f"**{self._format_metric_value('pending_count', row['pending_count'])}** pending"

            pred_key = next(
                (
                    k
                    for k in (
                        "predicted_next_month",
                        "predicted_next_week",
                        "predicted_next_day",
                        "predicted_next_month_qty",
                        "predicted_next_week_qty",
                        "predicted_next_day_qty",
                    )
                    if k in row
                ),
                None,
            )
            if pred_key:
                horizon_lbl = (
                    "Tomorrow / Next Day"
                    if "day" in pred_key
                    else ("Next Week" if "week" in pred_key else "Next Month")
                )
                pred_val = self._format_metric_value(pred_key.replace("next_month_qty", "qty"), row[pred_key])
                rate_val = self._format_metric_value("avg_daily_rate", row.get("avg_daily_rate"))
                days_n = int(row.get("active_days_analyzed") or 0)
                months_n = row.get("months_analyzed")
                slope_raw = float(
                    row.get("monthly_trend_slope")
                    or row.get("weekly_trend_slope")
                    or row.get("daily_trend_slope")
                    or 0.0
                )
                trend_lbl = "Rising" if slope_raw > 1 else ("Easing" if slope_raw < -1 else "Steady")
                basis = (
                    f"{int(months_n)} month(s) / {days_n} active days"
                    if months_n is not None and int(months_n) >= 2
                    else f"{days_n} active days run-rate"
                )
                if lang == "hinglish":
                    return (
                        f"Estimated {horizon_lbl}: **{pred_val}** | "
                        f"Avg Daily Rate: **{rate_val}** | "
                        f"Trend: **{trend_lbl}** *({basis} ke basis par)*"
                    )
                return (
                    f"Estimated {horizon_lbl}: **{pred_val}** | "
                    f"Avg Daily Rate: **{rate_val}** | "
                    f"Trend: **{trend_lbl}** *(based on {basis})*"
                )

            doc_key = next((k for k in ("invoicecode", "mrncode", "po_number", "so_number") if k in row), None)
            val_key = next(
                (k for k in ("total_sale", "total_value", "total_amount", "avg_daily_sale", "avg_invoice_value", "avg_doc_value") if k in row),
                None,
            )
            if doc_key and val_key:
                doc_id = row[doc_key]
                party = row.get("party")
                val_str = self._format_metric_value(val_key, row.get(val_key))
                p_part = f" ({party})" if party else ""
                return f"**{doc_id}**{p_part} — **{val_str}**"

            entity_key = next(
                (
                    k
                    for k in ("partyname", "partycode", "party_name", "customer_name", "vendor_name", "itemname", "itemcode", "item_name", "itemtype", "trans_type", "inv_type", "ag_po", "unitcode")
                    if k in row and row.get(k) not in (None, "")
                ),
                None,
            )
            if entity_key and val_key:
                if row.get("total_quantity") is not None and any(
                    k in ql for k in ("qty", "quantity", "volume", "valume", "received", "ordered", "dispatched")
                ):
                    qty_str = self._format_metric_value("total_quantity", row["total_quantity"])
                    return f"**{row[entity_key]}** — Qty: **{qty_str}** | **{self._format_metric_value(val_key, row[val_key])}**"
                return f"**{row[entity_key]}** — **{self._format_metric_value(val_key, row[val_key])}**"
            if entity_key and row.get("total_quantity") is not None:
                qty_str = self._format_metric_value("total_quantity", row["total_quantity"])
                return f"**{row[entity_key]}** — Qty: **{qty_str}**"

            if val_key:
                period = (
                    row.get("sale_date")
                    or row.get("mrndate")
                    or row.get("doc_date")
                    or row.get("month_name")
                    or row.get("month_period")
                    or row.get("week_start")
                )
                val_str = self._format_metric_value(val_key, row[val_key])
                doc_cnt_keys = ("unique_mrns", "unique_mrncodes", "unique_invoices", "unique_docs", "unique_challannos")
                has_summary_counts = "total_records" in row or any(row.get(dk) is not None for dk in doc_cnt_keys)
                if not period and has_summary_counts:
                    parts: list[str] = []
                    if row.get("total_records") is not None:
                        parts.append(f"Records: **{self._format_metric_value('total_records', row['total_records'])}**")
                    for dk in doc_cnt_keys:
                        if row.get(dk) is not None:
                            lbl = "Unique MRNs" if dk in {"unique_mrns", "unique_mrncodes"} else dk.replace("_", " ").title()
                            parts.append(f"{lbl}: **{self._format_metric_value(dk, row[dk])}**")
                    if row.get("unique_parties") is not None:
                        parts.append(f"Parties: **{self._format_metric_value('unique_parties', row['unique_parties'])}**")
                    if row.get("total_quantity") is not None:
                        parts.append(f"Qty: **{self._format_metric_value('total_quantity', row['total_quantity'])}**")
                    parts.append(f"{val_key.replace('_', ' ').title()}: **{val_str}**")
                    if row.get("date_range"):
                        parts.append(f"Period: **{row['date_range']}**")
                    return " | ".join(parts)
                qty_part = (
                    f"Qty: **{self._format_metric_value('total_quantity', row['total_quantity'])}** | "
                    if row.get("total_quantity") is not None
                    else ""
                )
                if val_str == "-" and not period and not qty_part:
                    return "Koi matching record nahi mila." if lang == "hinglish" else "No matching records found."
                if val_str == "-" and period and not qty_part:
                    return f"**{period}** — " + ("Koi matching record nahi mila." if lang == "hinglish" else "No matching records found.")
                return f"**{period}** — {qty_part}**{val_str}**" if period else f"{qty_part}**{val_str}**"

            cnt_key = next(
                (k for k in ("total_records", "unique_invoices", "unique_docs", "unique_items", "unique_parties", "unique_item_types") if k in row),
                None,
            )
            if cnt_key and len(row) == 1:
                return f"**{self._format_metric_value(cnt_key, row[cnt_key])}**"

            return " | ".join(
                f"**{k.replace('_', ' ').title()}**: {self._format_metric_value(k, v)}"
                for k, v in row.items()
            )

        cmp_info = self._extract_two_row_comparison(rows, user_query)
        if cmp_info:
            vk = cmp_info["vk"]
            v0_str = self._format_metric_value(vk, cmp_info["v0"])
            v1_str = self._format_metric_value(vk, cmp_info["v1"])
            diff = cmp_info["diff"]
            pct_val = cmp_info["pct"]
            abs_str = self._format_metric_value(vk, abs(diff))
            pct_txt = f" ({pct_val:+.1f}%)" if pct_val is not None else ""
            if diff > 0:
                status_lbl = "Increase" if cmp_info["is_qty"] else "Profit / Gain"
                diff_txt = f" | **{status_lbl}**: **+{abs_str}**{pct_txt}"
            elif diff < 0:
                status_lbl = "Drop" if cmp_info["is_qty"] else "Loss / Drop"
                diff_txt = f" | **{status_lbl}**: **-{abs_str}**{pct_txt}"
            else:
                diff_txt = " | **No Change**: **0** (0.0%)"
            return f"**{cmp_info['p0']}**: **{v0_str}** vs **{cmp_info['p1']}**: **{v1_str}**{diff_txt}"

        cols = list(rows[0].keys())
        label_col = next(
            (c for c in cols if not isinstance(rows[0].get(c), (int, float)) and not c.startswith("_")),
            cols[0],
        )
        metric_col = next(
            (
                preferred
                for preferred in ("total_sale", "total_value", "total_amount", "grand_total", "amount", "total_quantity", "total_qty", "invoice_count", "line_items")
                if preferred in cols and isinstance(rows[0].get(preferred), (int, float))
            ),
            next((c for c in cols if isinstance(rows[0].get(c), (int, float))), None),
        )
        leader_name = str(rows[0].get(label_col) or "").strip()
        leader_val = self._format_metric_value(metric_col, rows[0].get(metric_col)) if metric_col else None
        if metric_col and leader_val and leader_name:
            return f"**{leader_name}** — **{leader_val}**"
        return f"**{len(rows)}** records"

    def _build_speech_text(
        self,
        user_query: str,
        rows: list[dict[str, Any]],
        lang: str,
        fallback_text: str = "",
    ) -> str:
        """Produce a minimal spoken string containing only the actual query output."""
        if not rows:
            return "Koi matching record nahi mila." if lang == "hinglish" else "No matching records found."

        ql = user_query.lower()
        if "month_name" in rows[0] and self._is_available_months_query(ql, user_query):
            month_names = [str(r.get("month_name") or "").strip() for r in rows if r.get("month_name")]
            if len(month_names) == 1:
                rng = str(rows[0].get("date_range") or "").strip()
                if lang == "hinglish":
                    return f"Abhi sirf {month_names[0]} ki report available hai" + (f", {rng} tak." if rng else ".")
                return f"Currently only {month_names[0]} is available" + (f", covering {rng}." if rng else ".")
            if month_names:
                if lang == "hinglish":
                    return f"{len(month_names)} mahino ki report available hai: {', '.join(month_names)}"
                return f"{len(month_names)} months available: {', '.join(month_names)}"

        attr_match = self._extract_asked_attribute_match(user_query, rows)
        if attr_match:
            _, vals = attr_match
            if len(vals) <= 3:
                return ", ".join(vals)
            more = len(vals) - 3
            suffix = f" aur {more} aur" if lang == "hinglish" else f" and {more} more"
            return ", ".join(vals[:3]) + suffix

        if len(rows) == 1:
            row = rows[0]
            if "total_gst" in row and "taxable_sale" in row:
                parts = [
                    f"Taxable {self._format_metric_value('taxable_sale', row.get('taxable_sale'))}",
                    f"CGST {self._format_metric_value('total_cgst', row.get('total_cgst'))}",
                    f"SGST {self._format_metric_value('total_sgst', row.get('total_sgst'))}",
                    f"IGST {self._format_metric_value('total_igst', row.get('total_igst'))}",
                    f"Total GST {self._format_metric_value('total_gst', row.get('total_gst'))}",
                ]
                return ", ".join(parts)
            if "total_gst" in row and len(row) == 1:
                return self._format_metric_value("total_gst", row["total_gst"])
            if "pending_count" in row:
                return f"{self._format_metric_value('pending_count', row['pending_count'])} pending"

            pred_key = next(
                (
                    k
                    for k in (
                        "predicted_next_month",
                        "predicted_next_week",
                        "predicted_next_day",
                        "predicted_next_month_qty",
                        "predicted_next_week_qty",
                        "predicted_next_day_qty",
                    )
                    if k in row
                ),
                None,
            )
            if pred_key:
                pred_val = self._format_metric_value(pred_key.replace("next_month_qty", "qty"), row[pred_key])
                rate_val = self._format_metric_value("avg_daily_rate", row.get("avg_daily_rate"))
                if lang == "hinglish":
                    period_hi = "kal" if "day" in pred_key else ("agle hafte" if "week" in pred_key else "agle mahine")
                    return f"{period_hi} ka estimated total {pred_val}, avg daily {rate_val}"
                period_en = "tomorrow" if "day" in pred_key else ("next week" if "week" in pred_key else "next month")
                return f"Estimated {period_en}, {pred_val}, average daily {rate_val}"

            doc_key = next((k for k in ("invoicecode", "mrncode", "po_number", "so_number") if k in row), None)
            val_key = next(
                (k for k in ("total_sale", "total_value", "total_amount", "avg_daily_sale", "avg_invoice_value", "avg_doc_value") if k in row),
                None,
            )
            if doc_key and val_key:
                parts = [str(row[doc_key])]
                if row.get("party"):
                    parts.append(str(row["party"]))
                parts.append(self._format_metric_value(val_key, row[val_key]))
                return ", ".join(parts)

            entity_key = next(
                (
                    k
                    for k in ("partyname", "partycode", "party_name", "customer_name", "vendor_name", "itemname", "itemcode", "item_name", "itemtype", "trans_type", "inv_type", "ag_po", "unitcode")
                    if k in row and row.get(k) not in (None, "")
                ),
                None,
            )
            if entity_key and val_key:
                if row.get("total_quantity") is not None and any(
                    k in ql for k in ("qty", "quantity", "volume", "valume", "received", "ordered", "dispatched")
                ):
                    return f"{row[entity_key]}, quantity {self._format_metric_value('total_quantity', row['total_quantity'])}, {self._format_metric_value(val_key, row[val_key])}"
                return f"{row[entity_key]}, {self._format_metric_value(val_key, row[val_key])}"

            if val_key:
                month_lbl = f"{row['month_name']}, " if row.get("month_name") else (f"{row['date_range']}, " if row.get("date_range") else "")
                if not month_lbl and "total_records" in row:
                    rec_txt = self._format_metric_value("total_records", row["total_records"])
                    val_txt = self._format_metric_value(val_key, row[val_key])
                    rng_txt = f", {row['date_range']}" if row.get("date_range") else ""
                    if row.get("unique_parties") is not None:
                        p_txt = self._format_metric_value("unique_parties", row["unique_parties"])
                        return f"{rec_txt} records, {p_txt} parties, total {val_txt}{rng_txt}"
                    return f"{rec_txt} records, total {val_txt}{rng_txt}"
                if row.get("total_quantity") is not None:
                    return f"{month_lbl}{self._format_metric_value('total_quantity', row['total_quantity'])}, {self._format_metric_value(val_key, row[val_key])}"
                return f"{month_lbl}{self._format_metric_value(val_key, row[val_key])}"

            cnt_key = next(
                (k for k in ("total_records", "unique_invoices", "unique_docs", "unique_items", "unique_parties", "unique_item_types") if k in row),
                None,
            )
            if cnt_key:
                return self._format_metric_value(cnt_key, row[cnt_key])

            non_empty = [(k, v) for k, v in row.items() if v not in (None, "") and not k.startswith("_")]
            return ", ".join(self._format_metric_value(k, v) for k, v in non_empty[:2])

        cmp_info = self._extract_two_row_comparison(rows, user_query)
        if cmp_info:
            vk = cmp_info["vk"]
            v0_str = self._format_metric_value(vk, cmp_info["v0"])
            v1_str = self._format_metric_value(vk, cmp_info["v1"])
            diff = cmp_info["diff"]
            pct_val = cmp_info["pct"]
            abs_str = self._format_metric_value(vk, abs(diff))
            pct_txt = f", {pct_val:+.1f}%" if pct_val is not None else ""
            if diff > 0:
                lbl = "increase" if cmp_info["is_qty"] else "profit gain"
                return f"{cmp_info['p0']} {v0_str} vs {cmp_info['p1']} {v1_str}, {lbl} {abs_str}{pct_txt}"
            if diff < 0:
                lbl = "drop" if cmp_info["is_qty"] else "loss drop"
                return f"{cmp_info['p0']} {v0_str} vs {cmp_info['p1']} {v1_str}, {lbl} {abs_str}{pct_txt}"
            return f"{cmp_info['p0']} {v0_str} vs {cmp_info['p1']} {v1_str}, no change"

        cols = list(rows[0].keys())
        label_col = next(
            (c for c in cols if not isinstance(rows[0].get(c), (int, float)) and not c.startswith("_")),
            cols[0],
        )
        metric_col = next(
            (
                preferred
                for preferred in ("total_sale", "total_value", "total_amount", "grand_total", "amount", "total_quantity", "total_qty", "invoice_count", "line_items")
                if preferred in cols and isinstance(rows[0].get(preferred), (int, float))
            ),
            next((c for c in cols if isinstance(rows[0].get(c), (int, float))), None),
        )
        top_m = re.search(r"\btop\s+(\d{1,2})\b", ql)
        speak_n = min(len(rows), int(top_m.group(1)), 3) if top_m else 1
        items_out: list[str] = []
        for r in rows[:speak_n]:
            lbl = str(r.get(label_col) or "").strip()
            val = self._format_metric_value(metric_col, r.get(metric_col)) if metric_col else ""
            if lbl and val:
                items_out.append(f"{lbl}, {val}")
            elif lbl:
                items_out.append(lbl)
            elif val:
                items_out.append(val)
        if items_out:
            return "; ".join(items_out)

        return re.sub(r"\*\*", "", fallback_text).strip()

    def _generate_sql(
        self,
        user_query: str,
        schema_prompt: str,
        schemas: list[TableSchemaInfo],
        error_feedback: str | None = None,
        previous_sql: str | None = None,
        learned_memories: list[dict[str, Any]] | None = None,
        glossary_matches: list[dict[str, Any]] | None = None,
    ) -> str:
        """Ask the configured LLM (or offline fallback) to produce a DuckDB SELECT query."""
        system_prompt = (
            "You are an expert DuckDB SQL generator for a manufacturing ERP analytics chatbot.\n"
            "Rules:\n"
            "1. Output ONLY raw DuckDB SQL (no markdown fences, no explanations).\n"
            "2. Generate a single read-only SELECT or WITH (CTE) query.\n"
            "3. Use ONLY tables and columns defined in the provided schema.\n"
            "4. Use COALESCE(..., 0) / COALESCE(..., '') for NULL-safe filtering and aggregations.\n"
            "5. Use case-insensitive ILIKE or LOWER(COALESCE(col, '')) for text filters.\n"
            "6. Never generate DROP, DELETE, UPDATE, INSERT, ALTER, TRUNCATE, ATTACH, COPY, or semicolons separating statements.\n"
            "7. For month-name or partial date searches (e.g., 'April', 'May 2026', 'Oct', '2026-04'), filter DATE columns using MONTH(CAST(col AS DATE)) = <1..12> (and YEAR(...) if specified) or STRFTIME(CAST(col AS DATE), '%B %Y').\n"
        )
        prompt_parts = [f"Active Database Schema:\n{schema_prompt}"]
        if glossary_matches:
            rules_txt = "\n".join(
                f"  - '{g['term']}' means '{g['meaning']}'"
                + (f" (table: {g['target_table']})" if g.get("target_table") else "")
                + (f" (column: {g['target_column']})" if g.get("target_column") else "")
                for g in glossary_matches
            )
            prompt_parts.append(f"Learned Company Terminology & Shortcuts:\n{rules_txt}")
        if learned_memories:
            mem_txt = "\n".join(
                f"  - Q: {m['sample_question']}\n    SQL: {m['generated_sql']}"
                for m in learned_memories[:4]
            )
            prompt_parts.append(f"Learned Similar Past Questions (Reference SQL):\n{mem_txt}")
        prompt_parts.append(f"User Question: {user_query}")
        user_prompt = "\n\n".join(prompt_parts)
        if error_feedback and previous_sql:
            user_prompt += (
                f"\n\nPrevious SQL failed:\n{previous_sql}\n"
                f"DuckDB Error: {error_feedback}\n"
                "Fix the SQL query using only valid tables/columns from the schema."
            )

        try:
            return self._call_llm(system_prompt, user_prompt)
        except Exception:
            if self.llm_provider == "mock" or self.allow_offline_fallback:
                return self._fallback_sql(user_query, schemas)
            raise

    def _synthesize_answer(
        self,
        user_query: str,
        sql: str,
        rows: list[dict[str, Any]],
        lang: str,
    ) -> str:
        """Format query results into a concise answer in the exact language/script of the question."""
        preview_rows = rows[:20]
        system_prompt = (
            "You are a manufacturing ERP assistant.\n"
            "Give ONLY the direct, exact answer from the SQL query results with NO extra commentary, disclaimers, or suggestions.\n"
            "CRITICAL: Reply ONLY in English or Romanized Hinglish matching the user's style "
            "(English -> English; Hinglish/Hindi -> Romanized Hinglish; never Devanagari Hindi).\n"
            "If results are empty, reply briefly that no matching records were found."
        )
        user_prompt = (
            f"User Question: {user_query}\n"
            f"Executed SQL: {sql}\n"
            f"Total Rows Returned: {len(rows)}\n"
            f"Result Rows (up to 20): {json.dumps(preview_rows, ensure_ascii=False)}"
        )
        try:
            return self._call_llm(system_prompt, user_prompt)
        except Exception:
            if self.llm_provider == "mock" or self.allow_offline_fallback:
                return self._fallback_answer(user_query, rows, lang)
            raise

    def _write_audit_log(
        self,
        event_type: str,
        actor: str,
        user_query: str,
        generated_sql: str | None,
        execution_status: str,
        details: dict[str, Any],
        branch: str | None = None,
    ) -> None:
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else LEGACY_BRANCH
        with self._connect(read_only=False) as conn:
            conn.execute(
                """
                INSERT INTO audit_logs
                    (branch, event_type, actor, user_query, generated_sql, execution_status, details)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                [
                    clean_branch,
                    event_type,
                    actor,
                    user_query,
                    generated_sql,
                    execution_status,
                    json.dumps(details, ensure_ascii=False),
                ],
            )

    def execute_validated_sql(
        self,
        sql: str,
        allowed_tables: list[str] | set[str] | None = None,
        hidden_columns: dict[str, set[str] | list[str] | tuple[str, ...]] | None = None,
        branch: str | None = None,
    ) -> tuple[str, list[str], list[dict[str, Any]]]:
        """Validate SQL against read-only and RBAC rules, then run against DuckDB within branch schema."""
        clean_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        validated_sql = validate_sql_query(
            sql,
            allowed_tables=allowed_tables,
            hidden_columns=hidden_columns,
            branch=clean_branch,
        )
        with self._connect(read_only=True) as conn:
            exec_branch = clean_branch
            if exec_branch is None:
                skel_ref, _ = _strip_sql_comments_and_literals(validated_sql)
                refs_in_sql = _extract_referenced_tables(skel_ref)
                tbl_parts = sorted({split_dataset_key(r)[1] for r in refs_in_sql if split_dataset_key(r)[1]})
                if tbl_parts:
                    placeholders = ", ".join("?" for _ in tbl_parts)
                    br_rows = conn.execute(
                        f"SELECT DISTINCT branch FROM dataset_registry WHERE LOWER(table_name) IN ({placeholders});",
                        tbl_parts,
                    ).fetchall()
                    found_branches = [str(r[0]) for r in br_rows if r and r[0] in VALID_BRANCHES]
                    if len(found_branches) == 1:
                        exec_branch = found_branches[0]
            use_search_path = exec_branch in VALID_BRANCHES
            if use_search_path:
                conn.execute(f"SET search_path = {quote_table_ref(exec_branch)};")
            try:
                cur = conn.execute(validated_sql)
                columns = [desc[0] for desc in cur.description] if cur.description else []
                raw_rows = cur.fetchall()
            finally:
                if use_search_path:
                    try:
                        conn.execute("RESET search_path;")
                    except Exception:
                        pass
        rows = [{col: _json_safe(val) for col, val in zip(columns, r)} for r in raw_rows]
        if hidden_columns:
            skeleton, _ = _strip_sql_comments_and_literals(validated_sql)
            refs = _extract_referenced_tables(skeleton)
            blocked_cols: set[str] = set()
            for ref in refs:
                _br_p, tbl_p = split_dataset_key(ref)
                for c in hidden_columns.get(ref, ()):
                    blocked_cols.add(str(c).strip().lower())
                if tbl_p:
                    for c in hidden_columns.get(tbl_p, ()):
                        blocked_cols.add(str(c).strip().lower())
                    if clean_branch in VALID_BRANCHES:
                        for c in hidden_columns.get(f"{clean_branch}.{tbl_p}", ()):
                            blocked_cols.add(str(c).strip().lower())
            if blocked_cols:
                columns = [c for c in columns if c.lower() not in blocked_cols]
                rows = [{c: r[c] for c in columns if c in r} for r in rows]
        return validated_sql, columns, rows

    @staticmethod
    def _is_sort_order_phrase(q_lower: str, tokens: set[str]) -> bool:
        """Return True when 'order' refers to sort direction or metric ('order value'), not Purchase Order."""
        has_sort_or_metric_cue = bool(
            tokens & {"ascending", "descending", "asc", "desc", "sorted", "sorting", "alphabetical", "reverse", "kram"}
            or any(
                p in q_lower
                for p in (
                    "ascending order", "descending order", "sort order", "sorting order",
                    "reverse order", "alphabetical order", "chronological order",
                    "increasing order", "decreasing order", "asc order", "desc order",
                    "order mein", "order me", "kis order", "order value", "order amount",
                )
            )
        )
        has_po_cue = bool(
            tokens & {"po", "ag_po"}
            or any(p in q_lower for p in ("purchase order", "sales order", "pending order", "work order", "supply order"))
        )
        return has_sort_or_metric_cue and not has_po_cue

    def _has_data_intent(
        self,
        text: str,
        schemas: list[TableSchemaInfo],
        extra_data_hit: bool = False,
    ) -> bool:
        """Return True ONLY if the prompt asks about topics actually present in the uploaded Excel schemas."""
        if extra_data_hit:
            return True
        text = self._normalize_voice_stt_text(text)
        q_lower = text.lower()
        tokens = set(re.findall(r"[a-z0-9_]+", q_lower))

        all_cols = {
            c["column_name"].lower()
            for tbl in schemas
            for c in tbl.columns
            if not c["column_name"].startswith("_")
        }
        schema_names_blob = " ".join(f"{t.table_name} {t.department}".lower() for t in schemas)

        # General office-life, motivation, and smart-work prompts are conversational, not DuckDB queries
        office_advice_cues = (
            "motivational", "motivat", "thought", "stress", "focus", "productive", "productivity",
            "smart tips", "tips", "communication", "time management", "daily routine", "routine",
            "positive line", "meeting", "thakan", "tired", "fatigue",
        )
        office_advice_hindi = ("थकान", "शुरुआत", "मोटिवेशन", "टिप्स")
        if (
            any(k in q_lower for k in office_advice_cues)
            or any(h in text for h in office_advice_hindi)
        ) and not (
            tokens & {"sale", "sales", "bikri", "gst", "invoice", "bill", "stock", "inventory", "po", "purchase", "dispatch", "rejection", "production"}
        ):
            return False

        # Reject explicit non-Excel / unrelated topics unless present as an actual column/table
        off_topic_terms = (
            "joke", "weather", "mausam", "temperature", "mountain", "cricket", "football",
            "movie", "song", "music", "recipe", "cooking", "prime minister", "president",
            "capital", "country", "politics", "election", "salary", "payroll", "attendance",
            "employee", "employees", "hr ", "leave balance", "bank balance", "profit and loss",
            "balance sheet", "school", "college", "python", "java", "javascript", "coding",
            "poem", "story", "news", "gk", "general knowledge",
        )
        off_topic_hindi = (
            "मज़ाक", "चुटकुला", "मौसम", "तापमान", "पहाड़", "क्रिकेट", "फ़िल्म", "गाना",
            "प्रधानमंत्री", "राष्ट्रपति", "राजधानी", "सैलरी", "वेतन", "कर्मचारी", "हाजिरी",
            "बैंक", "कविता", "कहानी", "समाचार", "खाना",
        )
        for term in off_topic_terms:
            clean_t = term.strip()
            if (clean_t in q_lower) and not any(clean_t in c for c in all_cols) and clean_t not in schema_names_blob:
                return False
        if any(h in text for h in off_topic_hindi) and not any(h in schema_names_blob for h in off_topic_hindi):
            return False

        # Check active dataset capabilities dynamically from uploaded Excel columns
        has_sales = any(any(k in c for k in ("amount", "sale", "subtotal", "grandtotal", "revenue")) for c in all_cols)
        has_value = any(any(k in c for k in ("amount", "sale", "subtotal", "grandtotal", "revenue", "value", "billrate", "rate", "cost", "price")) for c in all_cols)
        has_gst = any(any(k in c for k in ("gst", "cgst", "sgst", "igst", "tax")) for c in all_cols)
        has_invoice = any(any(k in c for k in ("invoice", "inv_", "bill", "mrn", "challan")) for c in all_cols)
        has_party = any(any(k in c for k in ("party", "customer", "vendor", "supplier")) for c in all_cols)
        has_item = any(any(k in c for k in ("item", "product")) for c in all_cols)
        has_stock = any(any(k in c for k in ("stock", "inventory", "reorder")) for c in all_cols)
        has_po = any(any(k in c for k in ("po_", "ag_po", "purchase", "order", "status", "mrn", "challan")) for c in all_cols) or ("purchase" in schema_names_blob)
        has_qty = any(any(k in c for k in ("qty", "quantity")) for c in all_cols)
        has_credit = any(any(k in c for k in ("crdays", "credit")) for c in all_cols)
        has_unit = any("unit" in c for c in all_cols)

        # Reject domain questions whose topic/status column doesn't exist in uploaded Excel BEFORE table/dept shortcuts
        has_production = any(any(k in c for k in ("production", "reject", "rejection", "machine", "shift", "ok_qty")) for c in all_cols)
        has_dispatch = any(any(k in c for k in ("dispatch", "payment", "grn", "due_date", "due", "delivery", "overdue", "status")) for c in all_cols)
        has_status_col = any(any(k in c for k in ("status", "pending")) for c in all_cols)
        has_po_col = any(any(k in c for k in ("po_", "po_number", "po_no", "ag_po", "order")) for c in all_cols)
        po_tokens = tokens if not self._is_sort_order_phrase(q_lower, tokens) else (tokens - {"order", "orders"})
        if (tokens & {"production", "rejection", "reject", "rejected", "machine", "shift", "pieces"}) and not has_production:
            return False
        if (tokens & {"dispatch", "grn", "overdue", "payment", "delivery"} or "delivery date" in q_lower or "due date" in q_lower or "डिस्पैच" in text) and not has_dispatch:
            return False
        if (tokens & {"stock", "inventory", "reorder"} or "low stock" in q_lower or "out of stock" in q_lower or "स्टॉक" in text) and not has_stock:
            return False
        if (tokens & {"pending"} or "पेंडिंग" in text) and not has_status_col:
            return False
        if (po_tokens & {"po", "order", "orders"} or "purchase order" in q_lower or "ऑर्डर" in text or "पीओ" in text) and not has_po_col:
            return False
        if (tokens & {"purchase"} or "खरीद" in text) and not has_po:
            return False
        if (tokens & {"gst", "tax", "cgst", "sgst", "igst"} or "जीएसटी" in text) and not has_gst:
            return False

        # Direct match on active table name, department, or column name (including space-separated like 'mrn code', 'item type')
        for tbl in schemas:
            if tbl.table_name.lower() in q_lower or tbl.department.lower() in q_lower:
                return True
        words_seq = re.findall(r"[a-z0-9_]+", q_lower)
        adj_pairs = {f"{words_seq[i]}{words_seq[i + 1]}" for i in range(len(words_seq) - 1)}
        adj_under = {f"{words_seq[i]}_{words_seq[i + 1]}" for i in range(len(words_seq) - 1)}
        all_cols_compact = {c.replace("_", "") for c in all_cols}
        if any(len(c) >= 4 and (c in tokens or c in adj_under) for c in all_cols) or any(
            len(c) >= 4 and (c in tokens or c in adj_pairs) for c in all_cols_compact
        ):
            return True
        short_stopwords = {"in", "on", "at", "to", "by", "of", "no", "id", "is", "or", "as", "me", "ka", "ki", "ke", "ko"}
        if any(2 <= len(c) <= 3 and c not in short_stopwords and c in tokens for c in all_cols):
            return True

        # Allow cross-table General Management questions whenever datasets exist
        if schemas and any(
            k in q_lower
            for k in (
                "saare department", "all department", "departments ka", "uploaded table", "sabhi uploaded",
                "active table", "all active table", "all table", "sabhi table", "saare table",
                "total kitne records", "last data update", "last update", "update kab",
            )
        ):
            return True

        if has_sales and (tokens & {"sale", "sales", "bikri", "revenue", "turnover", "amount", "subtotal", "grandtotal"} or any(h in text for h in ("बिक्री", "सेल"))):
            return True
        if has_value and (tokens & {"value", "rate", "price", "cost", "kharch", "kharcha"}):
            return True
        if has_gst and (tokens & {"gst", "tax", "cgst", "sgst", "igst"} or "जीएसटी" in text):
            return True
        if has_invoice and (tokens & {"invoice", "invoices", "bill", "bills", "mrn", "mrns", "challan", "jw", "sl", "rcm"} or any(h in text for h in ("इनवॉइस", "बिल"))):
            return True
        if has_party and (tokens & {"party", "parties", "customer", "customers", "vendor", "vendors", "supplier", "suppliers", "volume", "valume"} or "पार्टी" in text):
            return True
        if has_item and (tokens & {"item", "items", "product", "products", "linewise", "itemmst"} or "line wise" in q_lower or "आइटम" in text):
            return True
        if has_stock and (tokens & {"stock", "inventory", "reorder"} or "low stock" in q_lower or "out of stock" in q_lower or "स्टॉक" in text):
            return True
        if has_production and (tokens & {"production", "rejection", "reject", "rejected", "machine", "shift", "pieces", "ok"}):
            return True
        if has_po and (po_tokens & {"po", "ag_po", "purchase", "order", "orders", "pending"} or any(h in text for h in ("ऑर्डर", "पेंडिंग"))):
            return True
        if has_qty and (tokens & {"qty", "quantity"}):
            return True
        if has_credit and (tokens & {"credit", "crdays"}):
            return True
        if has_unit and ("unit" in tokens):
            return True
        if schemas and (
            tokens & {"summary", "overview", "sample", "preview"}
            or any(
                p in q_lower
                for p in (
                    "poora data", "pura data", "full data", "all data", "poora hisab",
                    "pura hisab", "show table", "show rows", "raw data",
                    "cheapest", "costliest", "sabse mehenga", "sabse sasta",
                )
            )
            or (
                (tokens & {"row", "rows", "record", "records", "entry", "entries"})
                and (tokens & {"how", "many", "count", "kitne", "kitni", "total", "latest", "recent", "last", "oldest", "first", "show", "list", "dikhao", "कितने"})
            )
        ):
            return True

        has_date_col = any(
            not c["column_name"].startswith("_")
            and (c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"} or "date" in c["column_name"].lower())
            for tbl in schemas
            for c in tbl.columns
        )
        tokens_uni = set(re.findall(r"[a-z0-9\u0900-\u097F_]+", q_lower))
        if schemas and (
            self._extract_date_expressions(text, "dt", "t")
            or (
                has_date_col
                and (
                    self._extract_month_mentions(text)
                    or self._is_prediction_query(q_lower, text)
                    or self._is_available_months_query(q_lower, text)
                    or bool(
                        tokens_uni
                        & {
                            "month", "months", "mahine", "mahina", "mahino", "monthly", "montly",
                            "week", "weekly", "year", "yearly", "saal", "tarikh", "tareekh",
                            "महीने", "महीना", "मासिक", "माह", "हफ्ते", "सप्ताह", "साल", "तारीख",
                        }
                    )
                    or any(
                        k in q_lower
                        for k in (
                            "month wise", "month-wise", "monthwise", "this month", "this week",
                            "all months", "which month", "kis month", "kaunse month",
                            "kab se kab tak", "date range",
                        )
                    )
                )
            )
        ):
            return True
        if schemas and re.search(r"\b(?:IN|PC|UC|ITM|MRN)[-.A-Z0-9]*\d\S*", text, flags=re.IGNORECASE):
            return True
        if schemas:
            spoken = self._normalize_spoken_code_text(text)
            if any(re.search(r"\d", m) for m in re.findall(r"\b(?:IN|PC|UC|ITM|MRN)[0-9A-Z./-]{2,}\b", spoken, flags=re.IGNORECASE)):
                return True
            if self._find_matching_table_values(text, schemas):
                return True
        return False

    def _get_table_date_bounds(self, schemas: list[TableSchemaInfo]) -> list[tuple[str, date, date]]:
        """Return (table_name, min_date, max_date) across dated tables in schemas."""
        bounds: list[tuple[str, date, date]] = []
        if not schemas:
            return bounds
        try:
            with self._connect(read_only=True) as conn:
                for tbl in schemas:
                    dcol = next(
                        (
                            c["column_name"]
                            for c in tbl.columns
                            if c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"}
                            and not c["column_name"].startswith("_")
                        ),
                        None,
                    )
                    if not dcol:
                        dcol = next(
                            (
                                c["column_name"]
                                for c in tbl.columns
                                if not c["column_name"].startswith("_")
                                and any(k in c["column_name"].lower() for k in ("date", "dt"))
                            ),
                            None,
                        )
                    if not dcol:
                        continue
                    dt_expr = self._sql_date_expr(dcol, tbl)
                    row = conn.execute(
                        f"SELECT MIN({dt_expr}), MAX({dt_expr}) FROM {tbl.sql_ref()} WHERE {dt_expr} IS NOT NULL;"
                    ).fetchone()
                    if row and row[0] and row[1]:
                        min_d = row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])[:10])
                        max_d = row[1] if isinstance(row[1], date) else date.fromisoformat(str(row[1])[:10])
                        bounds.append((tbl.table_name, min_d, max_d))
        except Exception:
            pass
        return bounds

    @staticmethod
    def _format_table_date_bounds(bounds: list[tuple[str, date, date]]) -> str:
        """Format table date coverage ranges concisely for user-facing messages."""
        return "; ".join(
            f"**{tbl}** ({min_d.strftime('%d %b %Y')} to {max_d.strftime('%d %b %Y')})"
            for tbl, min_d, max_d in bounds
        )

    @staticmethod
    def _is_empty_output_complaint(cleaned: str, raw_text: str) -> bool:
        """Detect when the user reports seeing '-', blank, or an empty symbol from the previous reply."""
        norm = re.sub(r"['’]", "", cleaned)
        raw = raw_text.strip()
        if any(
            re.search(pat, norm)
            for pat in (
                r"\b(?:empty|blank)\s+(?:symbol|value|result|answer|reply|output|response|data)\b",
                r"\b(?:only|just|sirf)\s+(?:dash|hyphen|blank|empty|symbol)\b",
                r"\b(?:you|u)\s+(?:give|gave|show|showed|return|returned|sent|send)\s+(?:me\s+)?(?:an?\s+)?(?:empty|blank|dash|hyphen|null|none)\b",
                r"\bwhy\s+(?:empty|blank|dash|hyphen|null|none)\b",
                r"\b(?:khali|khaali)\s+(?:aa\s+raha|dikha|jawab|answer|symbol)\b",
            )
        ):
            return True
        return bool(re.search(r"खाली\s+(?:आ\s+रहा|दिख|जवाब)", raw))

    @staticmethod
    def _is_date_explanation_question(text: str) -> bool:
        """Detect meta-questions asking why an earlier uploaded date was used instead of calendar today."""
        q_lower = (text or "").lower()
        has_why = bool(re.search(r"\b(?:why|kyun|kyu|kyo|kya\s+wajah)\b|क्यों", q_lower))
        has_wrong_or_old = bool(
            re.search(r"\b(?:wrong\s+date|old\s+date|puran[ia]\s+date|instead\s+of\s+today|not\s+uploaded)\b", q_lower)
        )
        if not (has_why or has_wrong_or_old):
            return False
        if any(k in q_lower for k in ("compare", "comparison", "comprision", "vs ", "versus", "highest", "lowest", "top ", "predict", "forecast")):
            return False
        has_date_ctx = bool(
            re.search(
                r"\b(?:today|aaj|date|tarikh|tareekh|january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sep|sept|october|oct|november|nov|december|dec|20\d{2})\b|आज",
                q_lower,
            )
        )
        if not has_date_ctx:
            return False
        has_today_assertion = bool(
            re.search(r"\b(?:today\s+is|today\s+date|aaj\s+(?:ki\s+date|tarikh|tareekh|\d{1,2})|when\s+today)\b", q_lower)
        )
        has_delivery_verb = bool(
            re.search(
                r"\b(?:give|gave|show|showed|showing|return|returned|report|reporter|display\w*|diya|diye|dikhaya|dikha|bata|bataya|aa\s+raha)\b",
                q_lower,
            )
        )
        return bool(has_today_assertion or has_wrong_or_old or (has_why and has_delivery_verb))

    def _explain_date_coverage_reply(self, schemas: list[TableSchemaInfo], lang: str) -> str:
        """Explain clearly why 'today' maps to the latest uploaded date when today's sheet is not uploaded."""
        cal_today = date.today().strftime("%d %b %Y")
        bounds = self._get_table_date_bounds(schemas)
        if bounds:
            range_txt = self._format_table_date_bounds(bounds)
            latest_dt = max(mx for _, _, mx in bounds).strftime("%d %b %Y")
            if lang == "hinglish":
                return (
                    f"Aaj **{cal_today}** hai, lekin uploaded Excel data abhi **{latest_dt}** tak hi maujood hai "
                    f"({range_txt}). **{cal_today}** ka data upload nahi hua hai, isliye 'today/aaj' poochne par "
                    f"system sabse latest uploaded date (**{latest_dt}**) ka report dikhata hai. Naya Excel upload hote hi aaj ka live data dikhega."
                )
            return (
                f"Today is **{cal_today}**, while the uploaded Excel data currently covers up to **{latest_dt}** "
                f"({range_txt}). Data for **{cal_today}** has not been uploaded yet, so asking for 'today' falls back "
                f"to the latest uploaded business date (**{latest_dt}**). Live figures for today will appear automatically once an updated sheet is uploaded."
            )
        if lang == "hinglish":
            return f"Aaj **{cal_today}** hai, lekin current active dataset mein aaj ki tarikh ka data upload nahi hua hai — isliye latest available data dikhaya gaya tha."
        return f"Today is **{cal_today}**, and no records for today have been uploaded in the active dataset yet, so queries fall back to the latest available uploaded date."

    def _empty_result_answer(self, schemas: list[TableSchemaInfo], lang: str) -> str:
        """Return a clear zero-match explanation with uploaded date range context."""
        bounds = self._get_table_date_bounds(schemas)
        base = "Koi matching record nahi mila." if lang == "hinglish" else "No matching records found."
        if bounds:
            range_txt = self._format_table_date_bounds(bounds)
            if lang == "hinglish":
                return f"{base} (Uploaded data {range_txt} tak hai.)"
            return f"{base} (Uploaded data covers {range_txt}.)"
        return base

    @staticmethod
    def _is_misunderstanding_feedback(cleaned: str, raw_text: str) -> bool:
        """Detect when the user says the assistant misunderstood, misheard, or answered wrong."""
        norm = re.sub(r"['’]", "", cleaned)
        raw = raw_text.strip()

        devanagari_patterns = (
            r"(?:आपने?|तुमने?|आप|तुम)?\s*(?:सब\s+)?(?:गलत|ग़लत)\s*(?:समझ[ेाोी]?|समझ\s*लि(?:या|ये)|पकड़[ाे]|सुन[ाे]|जवाब)",
            r"(?:ठीक|सही|अच्छे)\s*से\s*(?:नहीं|नही|ना)\s*(?:समझ[ेाोी]?|सुन[ाे])",
            r"(?:समझ|सुन)\s*(?:नहीं|नही)\s*(?:पाए|पाये|सके|आया)",
            r"(?:मैंने|मेरा)\s*(?:मतलब|सवाल)?\s*(?:ये|यह|वो)?\s*(?:नहीं|नही)\s*(?:पूछा|था|कहा)",
            r"(?:दोबारा|दुबारा|फिर\s*से)\s*(?:बोलूं|बोलूँ|बोलू|पूछूं|पूछूँ)",
        )
        if any(re.search(pat, raw) for pat in devanagari_patterns):
            return True

        hinglish_english_patterns = (
            r"\b(?:galat|glt|galt)\s+(?:samajh\w*|samjh\w*|smjh\w*|smj\w*|suna|sune|pakda|jawab\w*|jwb|answer\w*|matlab)\b",
            r"\b(?:aap|aapne|ap|apne|app|appne|up|tum|tumne)\b.*\b(?:galat|glt|galt|misunderst\w*|mishear\w*|misheard)\b",
            r"\b(?:nhi|nahi|nahin)\s+(?:samjh\w*|samajh\w*|smjh\w*|smj\w*|sun[aeo]?)\b",
            r"\b(?:samjh\w*|samajh\w*|smjh\w*|sun\w*)\s+(?:nhi|nahi|na|nahin)\s+(?:paay\w*|pay\w*|aay\w*|ay\w*|sak\w*|sk\w*)\b",
            r"\b(?:maine|mne|main|mai|humne)\b.*\b(?:ye|yeh|aisa|wo|woh|it)\b.*\b(?:nhi|nahi|nahin)\s+(?:poo?ch[aeh]?|puch\w*|bola|kaha)\b",
            r"\b(?:ye|yeh|aisa|wo|woh)\s+(?:nhi|nahi|nahin)\s+(?:poo?ch[aeh]?|puch\w*|bola|kaha|tha)\b",
            r"\bmera\s+(?:matlab|sawaal|question)\s+(?:ye|yeh|wo|woh)?\s*(?:nhi|nahi|nahin)\s+tha\b",
            r"\b(?:dobara|dubara|phir\s+se|fir\s+se|wapas|again)\s+(?:bolu|bolun|bolta|bolti|poochu|puchu|batau|kahu)\b",
            r"\b(?:misunderstood|mishear\w*|misheard|wrong\s+answer|incorrect\s+answer)\b",
            r"\b(?:you|u)\s+(?:completely\s+|totally\s+|really\s+|just\s+)?(?:got\s+(?:it|that|this|me|my\s+question)\s+wrong|understood\s+(?:it|that|me)?\s*wrong)\b",
            r"\b(?:that\s+is|thats)\s+not\s+what\s+i\s+(?:asked|meant|said)\b",
            r"\bnot\s+what\s+i\s+(?:asked|meant|said)\b",
            r"\bi\s+(?:didnt|did\s+not)\s+(?:ask|mean|say)\s+(?:that|this)\b",
            r"\b(?:outside\s+your\s+uploaded|why\s+(?:do\s+)?(?:you|u)\s+(?:always\s+)?say|say\s+all\s+time)\b",
            r"\b(?:bar\s*bar|baar\s*baar)\s+(?:yahi|ek\s+hi|same)\b",
            r"\b(?:wahi|ek\s+hi)\s+(?:jawab|reply|answer)\b",
        )
        return any(re.search(pat, norm) for pat in hinglish_english_patterns)

    @staticmethod
    def _detect_conversation_recall_intent(cleaned: str, raw_text: str) -> str | None:
        """Detect meta-questions asking what the user previously asked or what the bot just answered."""
        norm = re.sub(r"['’]", "", cleaned)
        raw = raw_text.strip()

        q_noun = r"(?:question|questions|ques|que|sawal|sawaal|swaal|prashn|prashna)"
        a_noun = r"(?:answer|answers|ans|reply|replies|jawab|jawaab|jwb|response)"
        asked_verb = r"(?:poo?ch+\w*|puch+\w*|asked|ask|bola|kaha|likha|type|typed)"
        answered_verb = r"(?:answer\w*|jawab\w*|jawaab\w*|diya|dia|diye|bataya|btaya|dikhaya|replied|reply|said)"
        recall_cue = r"(?:kaun\s*s[aei]?|kauns[aei]|kons[aei]|kis|kya|which|what|pichhl[ae]|pichl[ae]|pehle|pahle|last|previous|prior|earlier|repeat)"

        # Hindi Devanagari patterns
        if re.search(
            r"(?:किस|कौन[\s-]*स[ेाी]|क्या).*?(?:सवाल|प्रश्न).*?(?:जवाब|उत्तर)|(?:सवाल|प्रश्न)\s+का\s+(?:जवाब|उत्तर)\s+(?:दिया|बताया)",
            raw,
        ):
            return "answered_question"
        if re.search(r"(?:मैंने|मेरा|हमने|पिछला).*?(?:सवाल|प्रश्न|पूछा|पूछी|कहा)", raw) and re.search(
            r"(?:क्या|कौन|पिछला|पहले|बता)", raw
        ):
            return "asked_question"
        if re.search(r"(?:आपने|पिछला).*?(?:क्या|कौन).*?(?:जवाब|उत्तर|बताया)", raw):
            return "last_answer"

        # 1. "Which question did you just answer?" / "Aapane abhi kaun se question ka answer diya?"
        answered_q_patterns = (
            rf"\b(?:which|what)\s+{q_noun}\s+(?:did\s+(?:you|u)\s+(?:just\s+)?(?:answer|reply(?:\s+to)?)|was\s+that(?:\s+for)?)\b",
            rf"\b{recall_cue}\b.*\b{q_noun}\s+ka\s+{a_noun}\b",
            rf"\b(?:aap\w*|ap\w*|tum\w*)\b.*\b{q_noun}\b.*\b{answered_verb}\b",
            rf"\b(?:kiska|kis\s+(?:baat|chiz|cheez)\s+ka)\s+{a_noun}\s+(?:diya|dia|bataya|hai)\b",
            rf"\b{a_noun}\s+(?:kis|kaun\s*s[aei]?|kons[aei])\s+{q_noun}\s+ka\b",
        )
        if any(re.search(pat, norm) for pat in answered_q_patterns):
            return "answered_question"

        # 2. "What question did I just ask?" / "Hello maine abhi aapse kaun sa question poochha tha?"
        asked_q_patterns = (
            rf"\b(?:what|which)\s+(?:{q_noun}\s+)?(?:did\s+i|have\s+i)\s+(?:just\s+)?(?:ask|say|type|write)\b",
            rf"\bwhat\s+was\s+my\s+(?:last|previous|prior|earlier)\s+(?:{q_noun}|query|prompt|message)\b",
            rf"\b(?:repeat|show|tell(?:\s+me)?)\s+my\s+(?:last|previous|prior)?\s*(?:{q_noun}|query)\b",
            rf"^(?:last|previous|prior)\s+{q_noun}$",
            rf"\b(?:mera|meri|pichhl[ae]|pichl[ae]|last|previous)\s+{q_noun}(?:\s+(?:kya\s+tha|batao|bataiye|kya\s+hai))?\b",
            rf"\b(?:maine|mene|main|mai|humne)\b.*\b{recall_cue}\b.*\b(?:{q_noun}|{asked_verb})\b",
            rf"\b(?:{q_noun}|{asked_verb})\b.*\b(?:maine|mene|humne)\b.*\b{recall_cue}\b",
            rf"\b(?:abhi|pichhl[ae]|pichl[ae])\s+kya\s+{asked_verb}\b",
        )
        if any(re.search(pat, norm) for pat in asked_q_patterns):
            return "asked_question"

        # 3. "What did you just answer?" / "Aapne abhi kya bataya?"
        last_a_patterns = (
            rf"\b(?:what\s+did\s+(?:you|u)\s+(?:just\s+)?(?:answer|reply|say)|what\s+was\s+your\s+(?:last|previous)\s+{a_noun})\b",
            rf"\b(?:repeat|show|tell(?:\s+me)?)\s+(?:your\s+)?(?:last|previous)\s+{a_noun}\b",
            rf"^(?:last|previous)\s+{a_noun}$",
            rf"\b(?:pichhl[ae]|pichl[ae])\s+{a_noun}\s*(?:kya\s+tha|batao|bataiye)?\b",
            rf"\b(?:aap\w*|ap\w*|tum\w*)\b.*\b(?:abhi|pichhl[ae]|pichl[ae]|last|previous|pehle)\b.*\b(?:kya|kaun\s*s[ae]?|kons[ae]?)\b.*\b{answered_verb}\b",
        )
        if any(re.search(pat, norm) for pat in last_a_patterns):
            return "last_answer"

        # 4. Sort-order inspection ("Kya tumne ise descending order ya ascending order mein diya hai?")
        has_asc = bool(re.search(r"\b(?:ascending|asc|increasing|badhte\s+kram)\b", norm)) or "बढ़ते क्रम" in raw
        has_desc = bool(re.search(r"\b(?:descending|desc|decreasing|ghatte\s+kram)\b", norm)) or "घटते क्रम" in raw
        has_sort_noun = bool(
            re.search(
                r"\b(?:sort(?:ing)?\s+order|kis\s+order|kaun\s*s[aei]?\s+order|kons[aei]?\s+order|which\s+order|what\s+order)\b",
                norm,
            )
        ) or ("किस क्रम" in raw or "कौन सा क्रम" in raw)
        is_sort_command = bool(
            re.search(r"\b(?:sort|arrange|reorder)\s+(?:it|this|them|by)\b", norm)
            or (
                (has_asc ^ has_desc)
                and re.search(r"\b(?:dikhao|dikhaiye|do|karo|kardo|kar\s+do|chahiye|show|give|make|reverse)\b", norm)
                and not re.search(
                    r"\b(?:kya|is\s+this|was\s+this|is\s+it|did\s+(?:you|u)|tumne|aapne|aapane|apne|diya\s+hai|aaya\s+hai)\b",
                    norm,
                )
            )
        )
        if not is_sort_command and (
            (has_asc and has_desc)
            or has_sort_noun
            or (
                (has_asc or has_desc)
                and re.search(
                    r"\b(?:kya|is\s+this|was\s+this|is\s+it|did\s+(?:you|u)|tumne|aapne|aapane|apne|diya\s+hai|aaya\s+hai|sorted\s+in|ye|yeh|ise|isko)\b",
                    norm,
                )
            )
        ):
            return "sort_order_check"

        # 5. Demonstrative month check on displayed table ("yah kaun se month ka record hai")
        has_demo_ref = bool(
            re.search(r"\b(?:ye|yeh|yah|that|these|those|iska|isme)\b", norm)
            or re.search(r"\bthis\b(?!\s+(?:month|months|mahine|mahina|manth)\b)", norm)
        )
        asks_data_metric = bool(
            re.search(
                r"\b(?:total|sum|sale|sales|purchase|amount|value|qty|quantity|gst|tax|cgst|sgst|igst|top|highest|lowest|max|min|average|avg|summary|predict|forecast|bikri|kharch|kitna|kitni|kitne|vendor|supplier|customer|party|item)\b",
                norm,
            )
        )
        if (
            has_demo_ref
            and not asks_data_metric
            and re.search(r"\b(?:kaun|kons|kis|which|what)\b", norm)
            and re.search(r"\b(?:month|months|mahine|mahina|manth)\b", norm)
            and not re.search(r"\b(?:kaun\s*kaun|available|uploaded|kitne|how\s+many|all\s+months|yahan\s+par|aapke\s+pass)\b", norm)
            and not re.search(r"कौन[\s-]*कौन", raw)
        ):
            return "which_month_check"

        return None

    @staticmethod
    def _natural_sort_key(val: Any) -> tuple[int, Any]:
        """Build a type-safe natural sort key for numeric, ISO date, and alphanumeric code values."""
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return (0, float(val))
        s = str(val).strip()
        num_cand = s.replace(",", "")
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", num_cand):
            return (0, float(num_cand))
        parts: list[tuple[int, Any]] = []
        for chunk in re.split(r"(\d+)", s):
            if not chunk:
                continue
            if chunk.isdigit():
                parts.append((0, int(chunk)))
            else:
                parts.append((1, chunk.lower()))
        return (1, tuple(parts))

    def _analyze_rows_sort_order(self, bot_rows: Any) -> dict[str, Any]:
        """Inspect displayed result rows to determine whether they are sorted ASC, DESC, or unordered."""
        valid_rows = [r for r in (bot_rows or []) if isinstance(r, dict)]
        if not valid_rows:
            return {"status": "no_rows"}
        if len(valid_rows) == 1:
            return {"status": "single_row"}

        cols = [c for c in valid_rows[0].keys() if not str(c).startswith("_")]
        candidates: list[tuple[int, str, str, Any, Any]] = []
        constant_dates: list[tuple[str, str]] = []
        min_required = max(2, int(len(valid_rows) * 0.8))

        for col in cols:
            vals = [r.get(col) for r in valid_rows if r.get(col) is not None and str(r.get(col)).strip() != ""]
            if len(vals) < min_required:
                continue
            keys = [self._natural_sort_key(v) for v in vals]
            distinct_cnt = len({k for k in keys})
            col_low = str(col).lower()
            is_date_col = any(h in col_low for h in ("date", "dt", "month", "week", "day"))
            if distinct_cnt <= 1:
                if is_date_col:
                    constant_dates.append((col, str(vals[0])))
                continue

            is_asc = all(a <= b for a, b in zip(keys, keys[1:]))
            is_desc = all(a >= b for a, b in zip(keys, keys[1:]))
            if not (is_asc or is_desc):
                continue

            direction = "DESC" if (is_desc and not is_asc) else "ASC"
            if is_date_col:
                prio = 0
            elif any(h in col_low for h in ("total", "sum", "avg", "amount", "value", "sale", "qty", "rate", "cost", "price", "records", "count", "line_items", "crdays")):
                prio = 1
            elif any(h in col_low for h in ("code", "mrn", "invoice", "challan", "po", "id", "number")):
                prio = 2
            else:
                prio = 3
            candidates.append((prio, col, direction, vals[0], vals[-1]))

        candidates.sort(key=lambda item: item[0])
        if candidates:
            _, col, direction, first_v, last_v = candidates[0]
            return {
                "status": "sorted",
                "column": col,
                "direction": direction,
                "first": first_v,
                "last": last_v,
                "row_count": len(valid_rows),
                "constant_date": constant_dates[0] if constant_dates else None,
            }
        return {
            "status": "unsorted",
            "row_count": len(valid_rows),
            "constant_date": constant_dates[0] if constant_dates else None,
        }

    def _summarize_bot_reply_for_recall(self, bot_text: str, bot_rows: Any) -> str:
        """Create a compact plain-language summary of a prior assistant reply and optional result rows."""
        clean_txt = re.sub(r"\*?\((?:Note|नोट):[\s\S]*?\)\*?", "", bot_text or "", flags=re.IGNORECASE)
        clean_txt = re.sub(r"\*\*", "", clean_txt)
        clean_txt = re.sub(r"\s+", " ", clean_txt).strip()
        if len(clean_txt) > 220:
            clean_txt = clean_txt[:217].rstrip() + "..."

        row_summary = ""
        if isinstance(bot_rows, list) and bot_rows and isinstance(bot_rows[0], dict):
            top_items = [
                f"{str(k).upper()}: {self._format_metric_value(str(k), v)}"
                for k, v in list(bot_rows[0].items())[:4]
                if not str(k).startswith("_") and v is not None and str(v).strip() != ""
            ]
            if top_items:
                row_summary = ", ".join(top_items)
                if len(bot_rows) > 1:
                    row_summary += f" (+{len(bot_rows) - 1} more)"

        if clean_txt and row_summary and len(clean_txt) < 60:
            return f"{clean_txt} ({row_summary})"
        return clean_txt or row_summary

    def _format_history_recall_reply(
        self,
        recall_kind: str,
        current_query: str,
        history: list[dict[str, Any]] | None,
        schemas: list[TableSchemaInfo],
        lang: str,
    ) -> str:
        """Answer questions about the user's previous question or the bot's last reply using chat history."""
        tbl_list = ", ".join(s.table_name for s in schemas) if schemas else "active datasets"
        msgs = list(history or [])
        cur_cmp = (current_query or "").strip().lower()
        if msgs and (msgs[-1].get("sender") == "user" or msgs[-1].get("role") == "user"):
            tail_txt = str(msgs[-1].get("text") or msgs[-1].get("content") or "").strip().lower()
            if tail_txt == cur_cmp:
                msgs = msgs[:-1]

        pairs: list[tuple[str, str, Any]] = []
        pending_q: str | None = None
        for msg in msgs:
            role = msg.get("sender") or msg.get("role") or ""
            txt = str(msg.get("text") or msg.get("content") or "").strip()
            if role == "user":
                if pending_q is not None:
                    pairs.append((pending_q, "", []))
                pending_q = txt
            elif role in {"bot", "assistant"}:
                rows = msg.get("rows") or msg.get("data") or []
                if pending_q is not None:
                    pairs.append((pending_q, txt, rows))
                    pending_q = None
        if pending_q is not None:
            pairs.append((pending_q, "", []))

        non_empty_pairs = [(uq, ba, br) for uq, ba, br in pairs if uq]
        if not non_empty_pairs:
            if recall_kind == "which_month_check":
                return None
            if lang == "hinglish":
                return (
                    f"Abhi is chat mein aapka koi pichhla sawaal record nahi hua hai — yehi aapka pehla message hai! "
                    f"Aap **{tbl_list}** ke baare mein koi bhi report pooch sakte hain."
                )
            return (
                f"There is no earlier question in this conversation yet — this is your first message! "
                f"Feel free to ask anything about **{tbl_list}**."
            )

        last_user_q, last_bot_a, last_bot_r = non_empty_pairs[-1]
        fallback_markers = (
            "shayad main aapki baat",
            "i didn't quite catch",
            "shayad main aapka sawaal",
            "outside your uploaded",
            "outside your approved",
            "uploaded excel data se alag",
        )

        substantive_pair: tuple[str, str, Any] | None = None
        for uq, ba, br in reversed(non_empty_pairs):
            uq_clean = re.sub(r"\s+", " ", re.sub(r"[!?.।,]+", " ", uq.lower())).strip()
            if self._detect_conversation_recall_intent(uq_clean, uq):
                continue
            if self._is_misunderstanding_feedback(uq_clean, uq):
                continue
            ba_low = (ba or "").lower()
            if any(m in ba_low for m in fallback_markers) and not br:
                continue
            substantive_pair = (uq, ba, br)
            break

        if recall_kind == "which_month_check":
            rows_pair = next((p for p in reversed(non_empty_pairs) if isinstance(p[2], list) and p[2]), None)
            if not rows_pair:
                return None
            target_q, _, target_r = rows_pair
            months_seen: list[str] = []
            iso_dates: list[str] = []
            for r in target_r:
                if not isinstance(r, dict):
                    continue
                if r.get("month_name"):
                    mn = str(r["month_name"]).strip()
                    if mn and mn not in months_seen:
                        months_seen.append(mn)
                for col, val in r.items():
                    if val is None or str(val).startswith("_"):
                        continue
                    sval = str(val).strip()
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:\s+00:00:00)?", sval):
                        d_part = sval[:10]
                        iso_dates.append(d_part)
                        try:
                            m_label = datetime.strptime(d_part, "%Y-%m-%d").strftime("%B %Y")
                            if m_label not in months_seen:
                                months_seen.append(m_label)
                        except ValueError:
                            pass
            if not months_seen:
                return None
            dt_span = f" (`{min(iso_dates)}`)" if (iso_dates and min(iso_dates) == max(iso_dates)) else (
                f" (`{min(iso_dates)}` se `{max(iso_dates)}`)" if iso_dates else ""
            )
            joined_m = ", ".join(f"**{m}**" for m in months_seen[:12])
            if lang == "hinglish":
                return f'Pichhle result (**"{target_q}"**) ki visible rows {joined_m} ki hain{dt_span}.'
            en_span = dt_span.replace(" se ", " to ")
            return f'The visible rows from your previous result (**"{target_q}"**) belong to {joined_m}{en_span}.'

        if recall_kind == "sort_order_check":
            rows_pair = next((p for p in reversed(non_empty_pairs) if isinstance(p[2], list) and p[2]), None)
            target_q, target_a, target_r = rows_pair or substantive_pair or (last_user_q, last_bot_a, last_bot_r)
            info = self._analyze_rows_sort_order(target_r)
            st = info.get("status")
            if st == "sorted":
                direction = info["direction"]
                col_name = info["column"]
                first_txt = self._format_metric_value(col_name, info["first"])
                last_txt = self._format_metric_value(col_name, info["last"])
                const_dt = info.get("constant_date")
                if lang == "hinglish":
                    dir_label = "**Ascending order** (badhte kram)" if direction == "ASC" else "**Descending order** (ghatte kram)"
                    opp_cmd = "descending order mein dikhao" if direction == "ASC" else "ascending order mein dikhao"
                    dt_note = f"; sabhi visible rows `{const_dt[1]}` date ki hain" if (const_dt and const_dt[0] != col_name) else ""
                    return (
                        f"Yeh result {dir_label} mein diya gaya hai — **`{col_name}`** ke hisaab se "
                        f"(`{first_txt}` se `{last_txt}` tak{dt_note}).\n\n"
                        f"Agar aap ise ulta dekhna chahein, to poochein: **'{opp_cmd}'**."
                    )
                dir_label = "**Ascending order**" if direction == "ASC" else "**Descending order**"
                opp_cmd = "show in descending order" if direction == "ASC" else "show in ascending order"
                dt_note = f" (all visible rows share date `{const_dt[1]}`)" if (const_dt and const_dt[0] != col_name) else ""
                return (
                    f"This result is sorted in {dir_label} by **`{col_name}`** "
                    f"(from `{first_txt}` to `{last_txt}`){dt_note}.\n\n"
                    f"If you want the opposite direction, just ask: **'{opp_cmd}'**."
                )
            if st == "single_row":
                if lang == "hinglish":
                    return f'Pichhle jawab (**"{target_q}"**) mein sirf **1 summary row** aayi thi, isliye us par ascending ya descending order laagu nahi hota.'
                return f'The previous reply (**"{target_q}"**) returned only **1 summary row**, so ascending/descending order does not apply.'
            if st == "unsorted":
                if lang == "hinglish":
                    return (
                        "Yeh rows kisi ek column ke strict ascending ya descending order mein sorted nahi hain (sheet ke default order mein aayi hain). "
                        "Agar aap chahein to **'descending order mein dikhao'** ya **'ascending order mein dikhao'** pooch sakte hain."
                    )
                return (
                    "These rows are in the sheet's default order rather than strictly sorted by one column. "
                    "Ask **'show in descending order'** or **'show in ascending order'** if you'd like them sorted."
                )
            if lang == "hinglish":
                return "Pichhle jawab mein koi multi-row table nahi tha jiska ascending ya descending order check kiya ja sake."
            return "The previous reply did not contain a multi-row table to check sort order."

        if recall_kind == "answered_question":
            target_q, target_a, target_r = substantive_pair or (last_user_q, last_bot_a, last_bot_r)
            summary = self._summarize_bot_reply_for_recall(target_a, target_r)
            target_is_fallback = any(m in (target_a or "").lower() for m in fallback_markers) and not target_r
            if lang == "hinglish":
                if summary and not target_is_fallback:
                    return f'Maine abhi aapke is sawaal ka jawab diya tha: **"{target_q}"**\n\nUsme result aaya tha: {summary}'
                return f'Aapne abhi yeh sawaal poocha tha: **"{target_q}"**, lekin iska data-backed answer nahi ban paaya tha. Kripya {tbl_list} ke hisaab se sawaal poochein.'
            if summary and not target_is_fallback:
                return f'I just answered your question: **"{target_q}"**\n\nSummary: {summary}'
            return f'Your previous question was: **"{target_q}"**, though I couldn\'t match it to an active dataset report in **{tbl_list}** yet.'

        if recall_kind == "last_answer":
            target_q, target_a, target_r = substantive_pair or (last_user_q, last_bot_a, last_bot_r)
            summary = self._summarize_bot_reply_for_recall(target_a, target_r) or (target_a or "-")
            if lang == "hinglish":
                return f'Maine aapke sawaal **"{target_q}"** par yeh jawab diya tha:\n\n{summary}'
            return f'In response to **"{target_q}"**, my answer was:\n\n{summary}'

        # recall_kind == "asked_question"
        if substantive_pair and substantive_pair[0].strip().lower() != last_user_q.strip().lower():
            erp_q, erp_a, erp_r = substantive_pair
            erp_summary = self._summarize_bot_reply_for_recall(erp_a, erp_r)
            if lang == "hinglish":
                extra = f"\n\nUsse pehle aapka main sawaal **\"{erp_q}\"** tha" + (f" (jiska answer: {erp_summary})." if erp_summary else ".")
                return f'Aapne abhi pichhla message yeh poocha tha: **"{last_user_q}"**{extra}'
            extra = f"\n\nBefore that, your last data question was **\"{erp_q}\"**" + (f" (answered: {erp_summary})." if erp_summary else ".")
            return f'Your immediately previous message was: **"{last_user_q}"**{extra}'

        last_summary = self._summarize_bot_reply_for_recall(last_bot_a, last_bot_r)
        is_last_fallback = any(m in (last_bot_a or "").lower() for m in fallback_markers) and not last_bot_r
        if lang == "hinglish":
            if last_summary and not is_last_fallback:
                return f'Aapne abhi yeh sawaal poocha tha: **"{last_user_q}"**\n\nAur maine iska jawab diya tha: {last_summary}'
            return f'Aapne abhi yeh sawaal poocha tha: **"{last_user_q}"**'
        if last_summary and not is_last_fallback:
            return f'You just asked: **"{last_user_q}"**\n\nAnd my answer was: {last_summary}'
        return f'You just asked: **"{last_user_q}"**'

    def _conversational_reply(
        self,
        text: str,
        schemas: list[TableSchemaInfo],
        lang: str,
        history: list[dict[str, Any]] | None = None,
        current_query: str = "",
    ) -> str | None:
        """Handle greetings, small talk, recall, corrections, and help naturally without querying DuckDB."""
        cleaned = re.sub(r"[!?.।,]+", " ", text.strip().lower()).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)

        if self._is_empty_output_complaint(cleaned, text):
            bounds = self._get_table_date_bounds(schemas)
            range_note = f" Uploaded data covers {self._format_table_date_bounds(bounds)}." if bounds else ""
            if lang == "hinglish":
                hing_range = f" Uploaded data {self._format_table_date_bounds(bounds)} tak maujood hai." if bounds else ""
                return (
                    "Galti ke liye sorry! Jab kisi date ya filter ke liye koi matching row nahi milti toh '-' ya khali result aa sakta hai."
                    f"{hing_range} Kripya uplabdh dates ke andar dobara poochein ya 'overall summary' try karein."
                )
            return (
                "Sorry about showing an empty '-' result! That happens when no rows in the uploaded data match that date or filter."
                f"{range_note} Please try again within the uploaded date range or ask for an overall summary."
            )

        if schemas and self._is_date_explanation_question(text):
            return self._explain_date_coverage_reply(schemas, lang)

        if self._is_misunderstanding_feedback(cleaned, text):
            if lang == "hinglish":
                return (
                    "Galti ke liye sorry, main kshama chahta hoon! "
                    "Shayad main aapki baat theek se samajh nahi paaya. "
                    "Kripya aap apna sawaal phir se bol sakte hain, main dhyan se sun raha hoon."
                )
            return (
                "I'm sorry for the mistake — I may have misunderstood your question. "
                "Could you please say it again? I'm listening."
            )

        recall_kind = self._detect_conversation_recall_intent(cleaned, text)
        if recall_kind is not None:
            recall_reply = self._format_history_recall_reply(
                recall_kind,
                current_query=current_query or text,
                history=history,
                schemas=schemas,
                lang=lang,
            )
            if recall_reply is not None:
                return recall_reply

        if schemas and (
            any(
                p in cleaned
                for p in (
                    "what columns", "which columns", "show columns", "list columns",
                    "available columns", "available fields", "what fields",
                    "columns batao", "columns dikhao", "kaun se column", "kaunse column",
                    "kaun kaun se column", "fields batao", "schema dikhao", "schema batao",
                )
            )
            or cleaned in {"columns", "schema", "fields"}
        ):
            parts = []
            for s in schemas:
                vis_cols = [c["column_name"] for c in s.columns if not c["column_name"].startswith("_")]
                parts.append(f"**{s.table_name}** ({s.department}): {', '.join(vis_cols)}")
            joined = " | ".join(parts)
            if lang == "hinglish":
                return f"Uploaded datasets ke available columns: {joined}"
            return f"Available columns in your active dataset(s): {joined}"

        if self._has_data_intent(text, schemas):
            return None

        tbl_list = ", ".join(s.table_name for s in schemas) if schemas else "none uploaded yet"

        # 1. Combined Greeting + Productivity / Work Start prompts
        if (
            any(p in cleaned for p in ("good morning", "shubh prabhat"))
            or re.search(r"\bgm\b", cleaned)
            or "सुप्रभात" in text
            or "शुभ प्रभात" in text
        ):
            if any(p in cleaned for p in ("productive", "productivity", "focus", "plan", "shuru")):
                if lang == "hindi_devanagari":
                    return (
                        f"सुप्रभात! दिन को प्रोडक्टिव बनाने के 3 आसान कदम: "
                        f"1) सबसे जरूरी 3 काम पहले लिखें, 2) सुबह के पहले 45 मिनट बिना डिस्टर्बेंस काम करें, "
                        f"3) काम के बीच छोटे ब्रेक लें। "
                        f"चाहें तो अभी {tbl_list} से आज की कुल बिक्री या पेंडिंग समरी देखकर शुरुआत कर सकते हैं!"
                    )
                if lang == "hinglish":
                    return (
                        f"Good morning! Aaj ka din productive banane ke 3 quick tips: "
                        f"1) Top 3 priority tasks subah hi lock karein, 2) Pehle 45 min deep-focus block rakhein, "
                        f"3) Heavy numbers aur reports manual dhundhne ke bajaye mujhse seedhe pooch lein. "
                        f"Chaliye, {tbl_list} mein aaj ki total sale se shuruat karein?"
                    )
                return (
                    f"Good morning! Here are 3 quick ways to make today productive: "
                    f"1) Pick your top 3 priorities first, 2) Protect a 45-minute deep-focus block, "
                    f"3) Let me pull quick numbers from {tbl_list} so you save manual Excel time. Ready to check today's summary?"
                )
            if lang == "hindi_devanagari":
                return f"सुप्रभात! मैं आपका ERP AI असिस्टेंट हूँ। आज आप {tbl_list} के बारे में क्या जानना चाहेंगे?"
            if lang == "hinglish":
                return f"Good morning! Main aapka ERP AI assistant hoon. Aaj aapko {tbl_list} mein kya report chahiye?"
            return f"Good morning! I'm your ERP AI assistant. What would you like to check in {tbl_list} today?"

        if (
            any(
                p in cleaned
                for p in (
                    "shuruat", "shuruaat", "shuruwat", "shuru kare", "start kare",
                    "kahan se shuru", "where should i start", "how should i start",
                )
            )
            or "शुरुआत" in text
        ):
            if lang == "hindi_devanagari":
                return (
                    f"नमस्ते! काम की अच्छी शुरुआत के लिए सबसे पहले आज की प्राथमिकताएं तय करें — "
                    f"और ERP डेटा ({tbl_list}) से 'आज की कुल बिक्री', 'शीर्ष पार्टियाँ' या 'कुल रिकॉर्ड्स की समरी' देखकर दिन शुरू करें। बताइए क्या निकालूँ?"
                )
            if lang == "hinglish":
                return (
                    f"Namaste! Kaam ki shuruat sabse pehle aaj ki top 3 priorities set karke karein — "
                    f"aur {tbl_list} se 'Aaj ki total sale', 'Top parties', ya 'Saare departments ka quick summary' check kar lein. Kya dikhaoon?"
                )
            return (
                f"Hello! A great way to start your workday is by reviewing your top 3 priorities and pulling a quick snapshot from {tbl_list} — "
                f"such as today's total sales, top customers, or overall dataset summary. What should we check first?"
            )

        # 2. Combined Greeting + Wellbeing + Capabilities ("Hello! Kaise ho aur aaj kya kya help kar sakte ho?")
        if (
            any(p in cleaned for p in ("kaise ho", "how are you", "how r u", "kya haal", "haal chaal"))
            and any(p in cleaned for p in ("help", "madad", "kya kya", "kya kar sakte", "what can you do"))
        ):
            if lang == "hindi_devanagari":
                return (
                    f"नमस्ते! मैं बिल्कुल बढ़िया हूँ और आपकी मदद के लिए तैयार हूँ। "
                    f"मैं {tbl_list} से आपकी बिक्री, पार्टी-वार रिपोर्ट, GST, और तारीख के हिसाब से इनवॉइस की जानकारी तुरंत निकाल सकता हूँ — साथ ही काम के स्मार्ट टिप्स भी दे सकता हूँ। आज क्या देखना चाहेंगे?"
                )
            if lang == "hinglish":
                return (
                    f"Hello! Main bilkul badhiya hoon, poochhne ke liye shukriya! "
                    f"Aaj main {tbl_list} se sales summary, party-wise report, GST breakdown, aur kisi bhi date ke invoices turant nikal sakta hoon — aur daily office tips mein bhi help karunga. Batayein kahan se shuru karein?"
                )
            return (
                f"Hello! I'm doing great, thanks for asking! "
                f"I can help you query {tbl_list} for sales totals, GST breakdowns, top customers, and date-wise invoices, plus share quick office productivity tips. What would you like to do first?"
            )

        # 3. Motivation & Work Focus
        if any(p in cleaned for p in ("motivational", "motivat", "thought", "quote", "suvichar")) or "मोटिवेशन" in text:
            if lang == "hindi_devanagari":
                return (
                    "आज का विचार: \"बड़े लक्ष्य रोज़ की छोटी और लगातार मेहनत से ही हासिल होते हैं — हर सही कदम मायने रखता है।\" "
                    f"चलिए इसी ऊर्जा के साथ काम पर लगें — {tbl_list} से कोई रिपोर्ट देखनी है?"
                )
            if lang == "hinglish":
                return (
                    "Aaj ka motivational thought: \"Consistency talent ko bhi hara deti hai — aaj ka ek chhota solid step kal bada result banata hai!\" "
                    f"Isi positive energy ke saath bataiye, {tbl_list} mein aaj kaunsi report check karein?"
                )
            return (
                "Today's motivational thought: \"Small consistent progress each day beats occasional bursts of effort.\" "
                f"Ready to carry that momentum into {tbl_list}?"
            )

        if any(p in cleaned for p in ("focus", "productivity", "productive")) and not any(
            p in cleaned for p in ("good morning", "gm")
        ):
            if lang == "hindi_devanagari":
                return (
                    "ऑफिस में फोकस और प्रोडक्टिविटी बढ़ाने के 3 आसान टिप्स:\n"
                    "1) 25-5 नियम: 25 मिनट पूरा ध्यान देकर काम करें, फिर 5 मिनट ब्रेक लें।\n"
                    "2) एक समय में एक ही काम (No multi-tasking) चुनें और मोबाइल नोटिफिकेशन साइलेंट रखें।\n"
                    "3) रोज़ सुबह सबसे कठिन काम पहले पूरा करें।\n"
                    f"अगर रिपोर्ट का काम तेज़ करना हो, तो {tbl_list} के सवाल सीधे मुझसे पूछ लें!"
                )
            if lang == "hinglish":
                return (
                    "Office mein focus aur productivity badhane ke 3 practical tips:\n"
                    "1) 25-5 Pomodoro: 25 minute sirf ek kaam par focus karein, phir 5 min break lein.\n"
                    "2) Morning Priority Rule: Din ke pehle hour mein sabse important kaam finish karein.\n"
                    "3) Notification Batching: Har 5 min mein phone/chat check karne ke bajaye fixed time par reply karein.\n"
                    f"Aur haan, {tbl_list} ke numbers dhundhne ke liye mujhse seedhe pooch kar apna time bachayein!"
                )
            return (
                "3 quick tips to boost office focus and productivity:\n"
                "1) Work in 25-minute distraction-free blocks followed by a 5-minute reset.\n"
                "2) Finish your single most important task before opening routine messages.\n"
                "3) Group emails and quick checks into fixed slots instead of switching constantly.\n"
                f"And let me pull instant reports from {tbl_list} whenever you need numbers!"
            )

        if any(p in cleaned for p in ("stress", "thakan", "tired", "fatigue", "exhausted", "overwhelmed")) or any(
            h in text for h in ("थकान", "तनाव", "थक")
        ):
            if lang == "hindi_devanagari":
                return (
                    "काम के बीच थकान या तनाव महसूस हो तो ये 3 छोटे उपाय तुरंत मदद करेंगे:\n"
                    "1) स्क्रीन से 2 मिनट आँखें हटाकर 4-5 बार गहरी सांस लें और एक गिलास पानी पिएँ।\n"
                    "2) कुर्सी से उठकर थोड़ा स्ट्रेच करें या 2 मिनट टहलें।\n"
                    "3) बड़े काम को छोटे 10-मिनट के हिस्सों में बाँट लें।\n"
                    f"जब थोड़ा तरोताज़ा महसूस करें, तो बताइए {tbl_list} में किस रिपोर्ट से मदद करूँ?"
                )
            if lang == "hinglish":
                return (
                    "Kaam ka stress ya thakan kam karne ka quick reset formula:\n"
                    "1) 2-minute screen break lein, paani piyein, aur 5 deep breaths lein.\n"
                    "2) Seat se uthkar halka stretch ya 2 minute walk karein.\n"
                    "3) Saare kaam ek saath sochne ke bajaye agle sirf 1 chhote task par focus karein.\n"
                    f"Thoda fresh feel karne ke baad bataiye, {tbl_list} ki kaunsi report main aapke liye nikaal doon?"
                )
            return (
                "Quick reset when feeling tired or stressed at work:\n"
                "1) Step away from the screen for 2 minutes, drink a glass of water, and take 5 slow deep breaths.\n"
                "2) Stand up and stretch your shoulders and back.\n"
                "3) Break what feels heavy into just the next single 10-minute step.\n"
                f"Whenever you're ready, I can take report-lookup work off your plate in {tbl_list}!"
            )

        # 4. Daily Office & Smart Work Habits
        if any(p in cleaned for p in ("excel", "daily report", "reports")) and any(
            p in cleaned for p in ("tips", "smart", "fast", "manage")
        ):
            if lang == "hindi_devanagari":
                return (
                    "Excel और डेली रिपोर्ट्स को तेज़ी से संभालने के स्मार्ट टिप्स:\n"
                    "1) डेटा को हमेशा Table (`Ctrl + T`) में रखें और `Ctrl + Shift + L` से तुरंत फ़िल्टर लगाएं।\n"
                    "2) `SUMIFS`, `XLOOKUP` और Pivot Table का उपयोग करें — मैनुअल कॉपी-पेस्ट से बचें।\n"
                    f"3) सबसे आसान तरीका: फाइल यहाँ अपलोड करें और {tbl_list} से सीधे सवाल पूछकर रिपोर्ट व Excel एक्सपोर्ट पाएं!"
                )
            if lang == "hinglish":
                return (
                    "Excel aur daily reports ko fast manage karne ke smart tips:\n"
                    "1) Data ko Ctrl+T se Table banayein aur Ctrl+Shift+L se instant filters use karein.\n"
                    "2) Manual copy-paste ke bajaye SUMIFS, XLOOKUP aur Pivot Tables se summary automate karein.\n"
                    f"3) Fixed column names aur clean YYYY-MM-DD dates rakhein — phir {tbl_list} par yahan seedhe sawaal pooch kar seconds mein summary paa sakte hain!"
                )
            return (
                "Smart tips for faster Excel and daily report management:\n"
                "1) Format ranges as Tables (Ctrl+T) and toggle filters fast with Ctrl+Shift+L.\n"
                "2) Replace manual lookups with XLOOKUP, SUMIFS, and clean Pivot summaries.\n"
                f"3) Keep column headers consistent and upload sheets here so you can query {tbl_list} in plain language!"
            )

        if any(p in cleaned for p in ("communication", "team ke saath")) and (
            "communication" in cleaned or "team" in cleaned
        ):
            if lang == "hindi_devanagari":
                return (
                    "टीम के साथ अच्छा संवाद (Communication) रखने के 3 बेहतरीन टिप्स:\n"
                    "1) बात साफ और संक्षिप्त रखें — क्या करना है, किसे करना है और कब तक, यह स्पष्ट बताएं।\n"
                    "2) जवाब देने से पहले सामने वाले की पूरी बात ध्यान से सुनें।\n"
                    "3) जरूरी चर्चा के बाद एक छोटा समरी मैसेज ज़रूर साझा करें।"
                )
            if lang == "hinglish":
                return (
                    "Team ke saath strong communication rakhne ke 3 best tips:\n"
                    "1) Clear & Crisp Update: Kya kaam hai, kaun karega, aur deadline kya hai — hamesha clear rakhein.\n"
                    "2) Active Listening: Pehle poori baat sunein, phir solution par aayein.\n"
                    "3) Written Recap: Call ya meeting ke baad 2-line action summary share karein taaki confusion na ho!"
                )
            return (
                "3 tips for strong team communication:\n"
                "1) Be clear on the what, who, and by-when in every update.\n"
                "2) Listen fully before jumping to solutions.\n"
                "3) End discussions with a brief written recap of next steps."
            )

        if any(p in cleaned for p in ("time management", "daily routine", "routine")):
            if lang == "hindi_devanagari":
                return (
                    "टाइम मैनेजमेंट के लिए एक संतुलित डेली रूटीन:\n"
                    "• सुबह (पहले 60 मिनट): दिन के सबसे अहम 2-3 काम और ERP समरी चेक करें।\n"
                    "• दोपहर: रूटीन ईमेल, टीम कॉल्स और पेंडिंग फॉलो-अप्स निपटाएं।\n"
                    "• शाम (आखिरी 20 मिनट): आज के काम की समीक्षा करें और कल की टू-डू लिस्ट बनाकर जाएं।"
                )
            if lang == "hinglish":
                return (
                    "Time management ke liye best daily office routine:\n"
                    "• Morning (First 60 min): High-priority tasks aur daily ERP numbers review karein.\n"
                    "• Midday Block: Team coordination, emails, aur vendor/customer follow-ups niptayein.\n"
                    "• Closing (Last 15-20 min): Aaj ki summary close karein aur kal ke top 3 tasks note karke niklein!"
                )
            return (
                "A practical daily routine for strong time management:\n"
                "• Morning (first 60 min): Tackle your top 2-3 high-impact tasks and review key numbers.\n"
                "• Midday: Handle team check-ins, emails, and operational follow-ups.\n"
                "• End of day (last 15 min): Review progress and write tomorrow's top 3 priorities."
            )

        if any(p in cleaned for p in ("positive line", "meeting ke liye")) or (
            "meeting" in cleaned and any(p in cleaned for p in ("line", "quote", "start", "positive", "short"))
        ):
            if lang == "hindi_devanagari":
                return (
                    "आज की मीटिंग के लिए एक पॉजिटिव लाइन:\n"
                    "\"साथ मिलकर काम करने से कठिन लक्ष्य भी आसान हो जाते हैं — चलिए आज कुछ बेहतरीन हासिल करते हैं!\""
                )
            if lang == "hinglish":
                return (
                    "Aaj ki meeting ke liye ek short positive line:\n"
                    "\"Jab team ka focus aur intention ek ho, toh har target achieve ho sakta hai — let's make today count!\""
                )
            return (
                "A short positive line to open today's meeting:\n"
                "\"Great outcomes happen when clarity meets teamwork — let's focus on what moves the needle today!\""
            )

        if (
            any(p in cleaned for p in ("good afternoon", "good evening", "good night"))
            or re.search(r"\bge\b", cleaned)
            or any(h in text for h in ("शुभ संध्या", "गुड इवनिंग", "शुभ रात्रि"))
        ):
            if lang == "hindi_devanagari":
                return f"शुभ संध्या! बताइए, आपको {tbl_list} से कौन सी बिक्री या एमआईएस रिपोर्ट चाहिए?"
            if lang == "hinglish":
                return f"Good evening! Bataiye {tbl_list} mein kaunsi sales ya MIS report dekhni hai?"
            return f"Hello! How can I help you with {tbl_list} today?"

        if any(
            p in cleaned
            for p in (
                "khana", "khaya", "lunch", "dinner", "breakfast", "nashta", "chai", "coffee", "did you eat", "have you eaten",
            )
        ) or any(h in text for h in ("खाना", "खाया", "नाश्ता", "चाय", "कॉफी")):
            if lang == "hindi_devanagari":
                return (
                    f"मैं तो AI असिस्टेंट हूँ, मेरा खाना आपका डेटा और सवाल ही हैं! "
                    f"चलिए काम की बात करें — क्या आप {tbl_list} से आज की कुल बिक्री या किसी पार्टी की रिपोर्ट देखना चाहेंगे?"
                )
            if lang == "hinglish":
                return (
                    f"Main toh AI hoon, mera khana aapke sawaal aur data hi hain! "
                    f"Chaliye ab main topic par aate hain — {tbl_list} mein aaj ki total sale, GST, ya party report dekhein?"
                )
            return (
                f"I run on data and electricity rather than lunch! "
                f"Getting back to your reports — would you like to check today's total sale or top parties in {tbl_list}?"
            )

        if any(
            p in cleaned
            for p in (
                "how are you", "how r u", "how's it going", "how is it going", "kaise ho", "kya haal",
                "haal chaal", "haal samachar", "sab theek", "sab badhiya", "kaise chal raha",
                "kya chal raha", "aur batao", "whats up", "what's up", "kya haal hai",
            )
        ) or any(h in text for h in ("कैसे हैं", "कैसे हो", "क्या हाल", "हाल चाल", "समाचार", "क्या चल रहा", "सब ठीक", "और बताओ")):
            if lang == "hindi_devanagari":
                return (
                    f"सब बहुत बढ़िया चल रहा है, पूछने के लिए धन्यवाद! "
                    f"आइए अब आपके डेटा ({tbl_list}) पर चलते हैं — आज की कुल बिक्री, जीएसटी या सबसे बड़ा इनवॉइस देखें?"
                )
            if lang == "hinglish":
                return (
                    f"Sab ekdam badhiya chal raha hai, poochhne ke liye shukriya! "
                    f"Chaliye ab kaam par aate hain — {tbl_list} mein aaj ki total sale, GST, ya highest invoice check karein?"
                )
            return (
                f"Everything is going great, thanks for asking! "
                f"Let's dive back into {tbl_list} — want to check today's total sale, GST breakdown, or top parties?"
            )

        if any(p in cleaned for p in ("kya kar rahe", "free ho", "busy ho", "what are you doing")) or any(
            h in text for h in ("क्या कर रहे हो", "फ्री हो", "बिजी हो")
        ):
            if lang == "hindi_devanagari":
                return f"मैं आपके Excel डेटा का विश्लेषण करने के लिए तैयार बैठा हूँ! बताइए, {tbl_list} से कौन सी रिपोर्ट निकालूँ?"
            if lang == "hinglish":
                return f"Main aapke ERP data ko analyze karne ke liye bilkul ready hoon! Bataiye, {tbl_list} se kaunsi report nikaloon?"
            return f"Always ready here to help analyze your ERP datasets ({tbl_list})! Which report should we pull next?"

        if (
            cleaned in {"start", "begin", "ready", "lets start", "let's start", "let us start", "get started", "chalo", "shuru", "chalein"}
            or any(p in cleaned for p in ("lets start", "let's start", "get started", "shuru kare", "shuru karte", "start kare", "kaam shuru", "ready to start"))
            or any(h in text for h in ("शुरू कर", "चलो शुरू", "स्टार्ट", "तैयार"))
        ):
            if lang == "hindi_devanagari":
                return (
                    f"चलिए शुरू करते हैं! आपका डेटासेट ({tbl_list}) तैयार है। "
                    f"आप मुझसे आज की कुल बिक्री, पार्टी-वार रिपोर्ट, जीएसटी या किसी भी तारीख का सबसे बड़ा इनवॉइस पूछ सकते हैं।"
                )
            if lang == "hinglish":
                return (
                    f"Chaliye shuru karte hain! Aapka dataset ({tbl_list}) ready hai — "
                    f"aap aaj ki total sale, GST, party report, ya kisi date ka highest invoice pooch sakte hain."
                )
            return (
                f"Let's get started! Your dataset ({tbl_list}) is loaded and ready. "
                f"Try asking for today's total sale, top parties, GST breakdown, or the highest invoice on a specific date!"
            )

        scope_hi = tbl_list if schemas else "aapke ERP data"
        scope_en = tbl_list if schemas else "your ERP data"
        if (
            any(
                p in cleaned
                for p in (
                    "who are you", "what are you", "what can you do", "your name",
                    "what is your name", "whats your name", "what's your name",
                    "tumhara naam", "aapka naam", "tum kaun", "aap kaun",
                    "help", "madad", "kaun ho", "kya kar sakte", "कौन हैं", "मदद",
                )
            )
            or any(h in text for h in ("तुम कौन", "आप कौन", "तुम्हारा नाम", "आपका नाम"))
        ):
            if lang == "hindi_devanagari":
                return (
                    f"मैं आपका मैन्युफैक्चरिंग ERP AI असिस्टेंट हूँ। मैं आपके अपलोड किए गए डेटा ({tbl_list}) से "
                    f"बिक्री, पार्टी-वार रिपोर्ट, GST और तुलना दिखा सकता हूँ। जैसे: 'कुल बिक्री और जीएसटी कितना है?'"
                )
            if lang == "hinglish":
                return (
                    f"Main aapka Manufacturing ERP AI Voice Assistant hoon. Main {scope_hi} se daily sale, "
                    f"party-wise report, GST, aur comparisons nikal sakta hoon. Try karein: 'Aaj ki total sale kitni hai?'"
                )
            return (
                f"I'm your Manufacturing ERP AI Voice Assistant. I can answer sales, party-wise, GST, and trend questions "
                f"from {scope_en}. Try asking: \"What is today's total sale?\""
            )

        if any(
            p in cleaned
            for p in (
                "sun rahe", "sun paa rahe", "sun pa rahe", "aawaz aa rahi", "awaz aa rahi",
                "meri aawaz", "meri awaz", "can you hear", "are you listening", "do you hear",
                "mic check", "mic test", "voice test", "testing 1 2", "hello testing",
            )
        ) or any(h in text for h in ("सुन रहे", "सुन पा रहे", "आवाज आ रही", "आवाज़ आ रही")):
            if lang == "hindi_devanagari":
                return f"हाँ बिल्कुल! मैं आपकी आवाज़ साफ सुन रहा हूँ। बोलिए, {tbl_list} में क्या जानना चाहेंगे?"
            if lang == "hinglish":
                return f"Haan bilkul! Main aapki aawaz saaf sun raha hoon. Boliye, {scope_hi} mein kya jaanna chahenge?"
            return f"Yes, I can hear you loud and clear! Go ahead and ask me anything about {scope_en}."

        if cleaned in {
            "hi", "hii", "hiii", "hello", "helo", "hey", "yo", "namaste", "namaskar",
            "hello assistant", "hi assistant", "hey assistant", "hello erp", "hello ai", "hello bot",
        } or any(h in text for h in ("नमस्ते", "नमस्कार", "हेलो", "हाय")):
            if lang == "hinglish":
                return f"Namaste! Aap {scope_hi} ke baare me koi bhi sawaal pooch sakte hain."
            return f"Hello! Ask me anything about {scope_en}."

        if (
            cleaned in {"madam", "sir", "boss", "bhai", "ji", "aur madam", "aur sir", "aur bhai", "aur boss", "aur ji", "aur sunao", "sunao", "aur"}
            or any(p in cleaned for p in ("hello sir", "hello madam", "hi sir", "hi madam", "hey sir", "hey madam", "ji sir", "ji madam", "aur bataiye"))
        ):
            if lang == "hinglish":
                return (
                    f"Ji, sab ekdam badhiya! Batayein, {tbl_list} mein aaj sales, party report, ya GST mein kya check karna hai?"
                )
            return f"Yes, hello! How can I help you with {tbl_list} reports today?"

        if any(p in cleaned for p in ("thank", "thx", "dhanyawad", "shukriya", "धन्यवाद", "शुक्रिया")):
            if lang == "hindi_devanagari":
                return "आपका स्वागत है! जब भी किसी रिपोर्ट की ज़रूरत हो, पूछें।"
            if lang == "hinglish":
                return "Aapka swagat hai! Jab bhi kisi report ki zaroorat ho, pooch lijiye."
            return "You're welcome! Let me know anytime you need another report."

        if (
            cleaned in {
                "ok", "okay", "okey", "cool", "nice", "great", "awesome", "good", "fine",
                "alright", "all right", "all good", "sounds good", "got it", "understood",
                "badhiya", "theek hai", "achha", "bye", "goodbye", "see you", "nothing", "kuch nahi", "chhodo",
            }
            or any(
                p in cleaned
                for p in (
                    "i am fine", "im fine", "i'm fine", "are fine", "alright", "all right",
                    "okay fine", "ok fine", "sab badhiya", "main theek", "theek hoon", "theek hu",
                )
            )
            or any(h in text for h in ("ठीक है", "बढ़िया", "अच्छा", "बाय", "अलविदा", "ओके", "कुछ नहीं"))
        ):
            if cleaned in {"bye", "goodbye", "see you"} or any(h in text for h in ("बाय", "अलविदा")):
                if lang == "hindi_devanagari":
                    return "अलविदा! आपका दिन शुभ हो।"
                return "Goodbye! Have a productive day ahead."
            if lang == "hindi_devanagari":
                return "ठीक है! जब भी किसी रिपोर्ट या बिक्री की जानकारी चाहिए हो, पूछें।"
            if lang == "hinglish":
                return f"Theek hai! Jab bhi {tbl_list} se koi report ya prediction chahiye ho, zaroor poochein."
            return f"Sounds good! Feel free to ask whenever you need a report, monthly summary, or forecast from {tbl_list}."

        return None

    def _unknown_question_reply(self, schemas: list[TableSchemaInfo], lang: str, user_query: str = "") -> str:
        ql = (user_query or "").lower()
        tokens = set(re.findall(r"[a-z0-9_]+", ql))
        po_tokens = tokens if not self._is_sort_order_phrase(ql, tokens) else (tokens - {"order", "orders"})
        missing_topic: str | None = None
        if tokens & {"delivery", "due", "overdue"} or "delivery date" in ql or "due date" in ql:
            missing_topic = "Delivery Date / Overdue"
        elif tokens & {"grn"}:
            missing_topic = "GRN"
        elif tokens & {"dispatch"} or "डिस्पैच" in user_query:
            missing_topic = "Dispatch"
        elif po_tokens & {"pending", "po", "order", "orders"} or "purchase order" in ql or "पेंडिंग" in user_query or "ऑर्डर" in user_query:
            missing_topic = "PO / Pending Status"
        elif tokens & {"stock", "inventory", "reorder"} or "स्टॉक" in user_query:
            missing_topic = "Stock / Inventory"
        elif tokens & {"production", "rejection", "reject", "machine", "shift"}:
            missing_topic = "Production / Rejection"

        if missing_topic and schemas:
            tbl_names = ", ".join(s.table_name for s in schemas)
            sample_cols = [
                c["column_name"]
                for s in schemas
                for c in s.columns
                if not c["column_name"].startswith("_")
            ][:10]
            col_hint = ", ".join(sample_cols)
            if lang == "hinglish":
                return (
                    f"Uploaded Excel ({tbl_names}) mein **{missing_topic}** ka column/data available nahi hai. "
                    f"Available columns: {col_hint}. Aap in columns ya month name ke hisaab se pooch sakte hain."
                )
            return (
                f"Your uploaded Excel ({tbl_names}) does not contain a **{missing_topic}** column. "
                f"Available columns include: {col_hint}. Please query using the uploaded fields or month names."
            )

        off_topic_guard = (
            "joke", "weather", "mausam", "temperature", "mountain", "cricket", "football",
            "movie", "song", "music", "recipe", "cooking", "prime minister", "president",
            "capital", "country", "politics", "election", "salary", "payroll", "attendance",
            "employee", "employees", "leave balance", "bank balance", "profit and loss",
            "balance sheet", "school", "college", "python", "java", "javascript", "coding",
            "poem", "story", "news", "gk", "general knowledge",
            "मज़ाक", "चुटकुला", "मौसम", "तापमान", "पहाड़", "क्रिकेट", "फ़िल्म", "गाना",
            "प्रधानमंत्री", "राष्ट्रपति", "राजधानी", "सैलरी", "वेतन", "कर्मचारी", "हाजिरी",
        )
        words = re.findall(r"[a-z0-9\u0900-\u097F]+", ql)
        incomplete_cues = {"mujhe", "mujhko", "mujko", "mera", "meri", "pura", "poora", "chahiye", "chahie", "batao", "dikhao", "bataiye", "sam", "suno"}
        if (
            lang == "hinglish"
            and schemas
            and len(words) <= 5
            and (tokens & incomplete_cues)
            and not any(t in ql for t in off_topic_guard)
        ):
            tbl_names = ", ".join(s.table_name for s in schemas)
            return (
                f"Shayad main aapka sawaal poora nahi sun paaya ({tbl_names} active hai). "
                "Kripya apna sawaal phir se poore shabdon mein poochein — jaise 'poora summary dikhao' ya 'month wise purchase'."
            )

        if any(t in ql or t in (user_query or "") for t in off_topic_guard) or not schemas:
            if lang == "hinglish":
                return "Ye uploaded Excel data se alag topic hai."
            return "This topic is outside your uploaded Excel data."

        tbl_names = ", ".join(s.table_name for s in schemas)
        if lang == "hinglish":
            return (
                f"Shayad main aapki baat theek se samajh nahi paaya — **{tbl_names}** mein aap "
                "aaj ka total, month-wise summary, top party/supplier, ya agle mahine ka forecast/prediction pooch sakte hain."
            )
        return (
            f"I didn't quite catch which report you need from **{tbl_names}** — "
            "try asking for today's total, a monthly summary, top parties/suppliers, or next month's forecast."
        )

    def _resolve_followup_query(
        self,
        user_query: str,
        history: list[dict[str, Any]] | None,
        schemas: list[TableSchemaInfo],
    ) -> str:
        """Merge short/ordinal follow-ups ('same for 15 oct', 'second wale party ki invoices') with prior context."""
        if not history:
            return user_query
        q_clean = user_query.strip()
        q_lower = q_clean.lower()
        words = re.findall(r"[a-z0-9\u0900-\u097F]+", q_lower)
        if not words or len(words) > 12:
            return user_query

        # Case 0: Deep ordinal / pronoun entity reference from previous bot result rows
        # e.g., "second wale party ki saari invoices", "2nd item ka GST", "first customer ka sale", "us party ke bills"
        rank_idx: int | None = None
        ordinal_checks = (
            (0, ("first ", "1st ", "pehla ", "pehli ", "pehle ", "top 1 ", "पहला", "पहली", "पहले")),
            (1, ("second ", "2nd ", "dusra ", "dusri ", "dusre ", "doosre ", "दूसरा", "दूसरी", "दूसरे")),
            (2, ("third ", "3rd ", "teesra ", "teesri ", "teesre ", "तीसरा", "तीसरी", "तीसरे")),
            (3, ("fourth ", "4th ", "chautha ", "chauthe ", "चौथा", "चौथे")),
            (4, ("fifth ", "5th ", "panchva ", "panchve ", "पांचवा", "पांचवे")),
        )
        for idx, cues in ordinal_checks:
            if any(c in f"{q_lower} " or c in user_query for c in cues):
                rank_idx = idx
                break

        pronoun_entity_cues = (
            "uska ", "uski ", "uske ", "us party", "us customer", "us item", "us invoice",
            "is party", "is item", "is customer", "inka ", "inki ", "unke ", "unki ",
            "उसका", "उसकी", "उस पार्टी", "इस पार्टी",
        )
        has_pronoun_entity = any(c in f"{q_lower} " or c in user_query for c in pronoun_entity_cues)

        if rank_idx is not None or has_pronoun_entity:
            target_idx = rank_idx if rank_idx is not None else 0
            for msg in reversed(history):
                if msg.get("sender") in {"bot", "assistant"} or msg.get("role") in {"bot", "assistant"}:
                    rows = msg.get("rows") or msg.get("data")
                    picked_val: str | None = None
                    if isinstance(rows, list) and len(rows) > target_idx and isinstance(rows[target_idx], dict):
                        row = rows[target_idx]
                        for pref in ("partycode", "party", "customer_name", "vendor_name", "party_name", "invoicecode", "itemcode", "item_name", "ag_po", "unitcode"):
                            val = row.get(pref)
                            if val is not None and str(val).strip():
                                picked_val = str(val).strip()
                                break
                        if not picked_val:
                            for k, v in row.items():
                                if isinstance(v, str) and v.strip() and not k.startswith("_"):
                                    picked_val = v.strip()
                                    break
                    if not picked_val:
                        bot_txt = str(msg.get("text") or msg.get("content") or "")
                        codes = re.findall(r"\b(?:PC|IN|ITM|PO|UC)[-.][A-Za-z0-9./-]+\b", bot_txt, flags=re.IGNORECASE)
                        if len(codes) > target_idx:
                            picked_val = codes[target_idx]
                        elif codes and target_idx == 0:
                            picked_val = codes[0]
                    if picked_val:
                        # Clean ordinal wording so SQL planner treats it cleanly for the resolved entity
                        return f"{q_clean} ({picked_val})"
                    break

        # Find most recent valid ERP data question from user history
        prior_q = None
        for msg in reversed(history):
            if msg.get("sender") == "user" or msg.get("role") == "user":
                cand = str(msg.get("text") or msg.get("content") or "").strip()
                if cand and cand.lower() != q_lower and self._has_data_intent(cand, schemas):
                    prior_q = cand
                    break
        if not prior_q:
            return user_query

        followup_phrases = (
            "same for", "and for", "what about", "how about", "same on", "for yesterday",
            "for today", "that month", "same month", "us mahine", "usi mahine", "that day",
            "same day", "us din", "usi din", "only jw", "only sl", "only rcm", "for jw",
            "for sl", "for rcm", "inka", "uska", "isme", "usme", "is mein", "us mein",
            "in it", "of those", "उनका", "इसका", "उसका", "इसमें",
        )
        has_month_ref = bool(self._extract_month_mentions(q_clean))
        has_followup_entity_or_filter = bool(
            self._extract_date_expressions(q_clean, "dt", "t")
            or has_month_ref
            or set(words)
            & {
                "jw", "sl", "rcm", "yesterday", "today", "kal", "aaj",
                "gst", "tax", "cgst", "sgst", "igst", "sale", "sales", "bikri",
                "invoice", "invoices", "bill", "bills", "party", "parties",
                "customer", "customers", "vendor", "vendors", "supplier", "suppliers",
                "item", "items", "product", "products", "qty", "quantity",
                "crdays", "credit", "unit", "top", "bottom",
            }
            or any(ch.isdigit() for ch in q_clean)
        )
        standalone_topic_words = {
            "sale", "sales", "bikri", "revenue", "turnover", "amount", "value", "total",
            "subtotal", "grandtotal", "invoice", "invoices", "bill", "bills", "mrn", "mrns",
            "challan", "po", "so", "purchase", "order", "orders", "party", "parties",
            "customer", "customers", "vendor", "vendors", "supplier", "suppliers", "item",
            "items", "product", "products", "gst", "tax", "cgst", "sgst", "igst", "qty",
            "quantity", "billqty", "qtyreceived", "rate", "billrate", "price", "cost",
            "stock", "inventory", "crdays", "credit", "unit", "type", "itemtype", "trans_type",
            "highest", "lowest", "maximum", "minimum", "max", "min", "top", "bottom",
            "average", "avg", "count", "how", "what", "which", "who", "whose",
            "kiski", "kiska", "kiske", "kaun", "kaunsa", "kaunsi", "kis", "kitna", "kitni",
            "kitne", "kya", "ky", "sabse", "zyada", "jyada", "kam", "summary", "detail",
            "details", "list", "trend", "wise", "बिक्री", "इनवॉइस", "जीएसटी", "पार्टी", "आइटम",
            "किसकी", "किसका", "कौन",
        }
        for s in schemas:
            for col in s.columns:
                cname = col["column_name"].lower()
                if not cname.startswith("_"):
                    standalone_topic_words.add(cname)
        is_date_or_type_only = (
            len(words) <= 6
            and bool(
                self._extract_date_expressions(q_clean, "dt", "t")
                or has_month_ref
                or set(words) & {"jw", "sl", "rcm", "yesterday", "today", "kal", "aaj", "कल", "आज"}
            )
            and not (set(words) & standalone_topic_words)
        )
        is_top_only_followup = bool(
            re.fullmatch(r"(?:top|bottom|first|last)\s+\d{1,3}", q_lower)
        )
        is_sort_followup = (
            len(words) <= 8
            and bool(set(words) & {"ascending", "descending", "asc", "desc", "increasing", "decreasing"})
            and not (set(words) & (standalone_topic_words - {"order", "orders"}))
        )
        is_followup_cue = (
            any(p in q_lower for p in followup_phrases)
            or is_top_only_followup
            or is_sort_followup
            or (
                q_lower.startswith(("for ", "on ", "and ", "aur ", "only "))
                and has_followup_entity_or_filter
                and len(words) <= 4
            )
        )

        if not (is_followup_cue or is_date_or_type_only):
            return user_query

        if is_sort_followup:
            prior_clean = re.sub(
                r"\b(?:ascending|descending|asc|desc|increasing|decreasing)\b(?:\s+order)?",
                " ",
                prior_q,
                flags=re.IGNORECASE,
            )
            prior_clean = re.sub(r"\s+", " ", prior_clean).strip()
            return f"{prior_clean} {q_clean}".strip()

        month_pat = "|".join(sorted((re.escape(k) for k in self.MONTH_NAME_MAP), key=len, reverse=True))
        # Case 1: New metric on the same filter/date/party/type from prior question (e.g. "what about GST?", "Top 5 customers for that month")
        if set(words) & {
            "gst", "tax", "cgst", "sgst", "igst", "जीएसटी",
            "invoice", "invoices", "party", "parties", "customer", "customers",
            "vendor", "vendors", "supplier", "suppliers", "item", "items",
            "product", "products", "record", "records", "order", "orders",
        }:
            carried: list[str] = []
            for m in re.finditer(rf"\b(?:20\d{{2}}[-/]\d{{1,2}}[-/]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}|\d{{1,2}}\s+(?:{month_pat})(?:\s+20\d{{2}})?|20\d{{2}}[-/]\d{{1,2}}|(?:{month_pat})(?:\s*,?\s*20\d{{2}})?|IN[-/.]\S+|PC[-/.]\S+|MRN[-/.A-Za-z0-9]+|UC\d+)\b", prior_q, flags=re.IGNORECASE):
                carried.append(m.group(0))
            prior_tokens = set(re.findall(r"[a-z0-9]+", prior_q.lower()))
            for kw in (
                "yesterday", "today", "this week", "this month", "last month",
                "previous month", "pichle mahine", "pichhle mahine", "is month",
                "iss month", "current month", "latest month", "is mahine",
                "iss mahine", "jw", "sl", "rcm",
            ):
                if kw in prior_tokens or kw in prior_q.lower():
                    carried.append(kw)
            # Keep active domain ("sales" vs "purchase") when follow-up omits explicit domain word
            q_domain_words = set(words) & {"sale", "sales", "bikri", "purchase", "mrn", "customer", "customers", "vendor", "vendors", "supplier", "suppliers"}
            if not q_domain_words:
                if prior_tokens & {"sale", "sales", "bikri", "invoice", "invoices"}:
                    carried.append("sales")
                elif prior_tokens & {"purchase", "mrn", "vendor", "vendors", "supplier", "suppliers"}:
                    carried.append("purchase")
            if carried and not any(c.lower() in q_lower for c in carried):
                return f"{q_clean} ({' '.join(dict.fromkeys(carried))})"
            return q_clean

        # Case 2: Re-scope prior topic with a new date / month / type / top-N filter (e.g. "same for 15 Oct", "May", "for JW", "top 3")
        base = re.sub(
            rf"(?<![\w\u0900-\u097F])(?:on|for|in|from|to|between|of)?\s*(?:20\d{{2}}[-/]\d{{1,2}}[-/]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}|\d{{1,2}}[\s/-]+(?:{month_pat})(?:\s*,?\s*(?:20\d{{2}}|\d{{2}}))?|20\d{{2}}[-/]\d{{1,2}}|\d{{1,2}}[-/]20\d{{2}}|(?:{month_pat})(?:\s*,?\s*(?:20\d{{2}}|\d{{2}}))?|today(?:'s)?|yesterday(?:'s)?|this week|(?:this|current|latest|is|iss)\s+(?:month|mahine))(?![\w\u0900-\u097F])",
            " ",
            prior_q,
            flags=re.IGNORECASE,
        )
        base = re.sub(r"\s+", " ", base).strip()
        return f"{base} {q_clean}".strip()

    def _append_date_transparency_note(
        self,
        answer: str,
        user_query: str,
        schemas: list[TableSchemaInfo],
        lang: str,
        executed_sql: str = "",
    ) -> str:
        """Clarify when 'today' shows the latest uploaded date or when a yearless date spans multi-year data."""
        if not schemas:
            return answer
        q_lower = re.sub(
            r"\b(month|date|day|line|item|trans|party|vendor|supplier|unit)-wise\b",
            r"\1 wise",
            user_query.lower(),
        )
        tokens = set(re.findall(r"[a-z0-9\u0900-\u097F]+", q_lower))
        asks_today = bool(tokens & {"today", "aaj", "आज"}) and not any(
            k in q_lower for k in ("vs", "compar", "comprision", "mukable", "yesterday", "kal")
        )
        asks_yearless_day_month = bool(
            self._extract_date_expressions(user_query, "dt", "t")
            and not re.search(r"\b20\d{2}\b", self._normalize_devanagari_digits(user_query))
        )
        if not asks_today and not asks_yearless_day_month:
            return answer

        # Find the primary dated table actually queried (or fall back to first dated table)
        ordered_schemas = list(schemas)
        if executed_sql:
            try:
                skel, _ = _strip_sql_comments_and_literals(executed_sql)
                refs = _extract_referenced_tables(skel)
                ordered_schemas = sorted(
                    schemas,
                    key=lambda t: 0 if t.table_name.lower() in refs else 1,
                )
            except Exception:
                pass

        dated_tbl: TableSchemaInfo | None = None
        date_col: str | None = None
        for tbl in ordered_schemas:
            dcol = next(
                (
                    c["column_name"]
                    for c in tbl.columns
                    if c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"}
                    and not c["column_name"].startswith("_")
                ),
                None,
            )
            if dcol:
                dated_tbl = tbl
                date_col = dcol
                break
        if not dated_tbl or not date_col:
            return answer

        try:
            q_tbl = dated_tbl.sql_ref()
            q_col = f'"{date_col.replace(chr(34), chr(34)*2)}"'
            with self._connect(read_only=True) as conn:
                row = conn.execute(
                    f"SELECT CAST(MAX({q_col}) AS DATE), COUNT(DISTINCT YEAR(CAST({q_col} AS DATE))), MAX(YEAR(CAST({q_col} AS DATE))) "
                    f"FROM {q_tbl} WHERE {q_col} IS NOT NULL;"
                ).fetchone()
            if not row or not row[0]:
                return answer
            max_dt = row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])[:10])
            distinct_years = int(row[1] or 0)
            max_year = int(row[2] or max_dt.year)
        except Exception:
            return answer

        notes: list[str] = []
        cal_today = date.today()
        if asks_today and max_dt < cal_today:
            if lang == "hindi_devanagari":
                notes.append(
                    f"*(नोट: आज (**{cal_today.isoformat()}**) का डेटा अभी अपलोड नहीं हुआ है — इसलिए सबसे नई उपलब्ध तारीख **{max_dt.isoformat()}** का डेटा दिखाया गया है।)*"
                )
            elif lang == "hinglish":
                notes.append(
                    f"*(Note: Aaj (**{cal_today.isoformat()}**) ka data abhi upload nahi hua hai — isliye sabse latest uploaded date **{max_dt.isoformat()}** ka data dikhaya gaya hai.)*"
                )
            else:
                notes.append(
                    f"*(Note: Data for today (**{cal_today.isoformat()}**) has not been uploaded yet; showing the latest uploaded date **{max_dt.isoformat()}**.)*"
                )

        if asks_yearless_day_month and distinct_years > 1:
            if lang == "hindi_devanagari":
                notes.append(f"*(नोट: डेटासेट में कई वर्षों का डेटा है — नवीनतम वर्ष **{max_year}** का परिणाम दिखाया गया है।)*")
            elif lang == "hinglish":
                notes.append(f"*(Note: Dataset mein ek se zyada saal ka data hai — isliye latest year **{max_year}** ka data filter kiya gaya hai.)*")
            else:
                notes.append(f"*(Note: Multiple years detected in dataset — filtered for latest year **{max_year}**.)*")

        if notes:
            return f"{answer}\n\n" + " ".join(notes)
        return answer

    def ask(
        self,
        user_query: str,
        actor: str = "user",
        allowed_tables: list[str] | set[str] | None = None,
        history: list[dict[str, str]] | None = None,
        hidden_columns: dict[str, set[str] | list[str] | tuple[str, ...]] | None = None,
        allow_teaching: bool = True,
        branch: str | None = None,
    ) -> ChatQueryResult:
        """Translate a natural-language question to read-only SQL within an isolated branch, learn, and answer."""
        t0 = time.perf_counter()
        lang = detect_query_language(user_query)
        active_branch = normalize_branch(branch, allow_legacy=True) if branch is not None else None
        log_branch = active_branch or LEGACY_BRANCH
        if re.search(
            r"(?:;\s*(?:drop|delete|update|insert|alter|truncate|attach|copy|create|replace|grant|revoke)\b"
            r"|\b(?:drop|truncate|alter)\s+(?:table|database|schema|view|index)\b"
            r"|\bdelete\s+from\b"
            r"|\binsert\s+into\b"
            r"|\battach\s+database\b"
            r"|\bupdate\s+[a-z_][a-z0-9_]*\s+set\b)",
            user_query or "",
            flags=re.IGNORECASE,
        ):
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            block_msg = (
                "सुरक्षा नीति (Read-Only): डेटा हटाने, बदलने या DROP/DELETE/UPDATE/INSERT जैसे कमांड की अनुमति नहीं है।"
                if lang == "hindi_devanagari"
                else (
                    "Read-Only Security Policy: Data delete, modify, ya DROP/DELETE/UPDATE/INSERT commands strictly blocked hain."
                    if lang == "hinglish"
                    else "Read-Only Security Policy: Destructive SQL statements (DROP, DELETE, UPDATE, INSERT, ALTER, TRUNCATE) are strictly blocked."
                )
            )
            self._write_audit_log(
                "CHAT_QUERY",
                actor,
                user_query,
                None,
                "BLOCKED",
                {"latency_ms": latency_ms, "security_block": True, "language": lang, "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=block_msg,
                speech_text=block_msg,
                generated_sql="",
                execution_status="BLOCKED",
                detected_language=lang,
                latency_ms=latency_ms,
            )
        schemas = self.get_dynamic_schema(
            allowed_tables=allowed_tables,
            hidden_columns=hidden_columns,
            branch=active_branch,
        )
        schema_vocab = {
            c["column_name"].lower()
            for s in schemas
            for c in s.columns
            if not c["column_name"].startswith("_") and len(c["column_name"]) >= 6
        }
        normalized_query = self._normalize_voice_stt_text(user_query, extra_vocab=schema_vocab)
        if lang == "english":
            lang = detect_query_language(normalized_query)

        taught_res = self._handle_teaching_command(normalized_query, schemas, actor, lang, branch=log_branch) if allow_teaching else None
        if taught_res is not None:
            taught_res.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return taught_res

        small_talk = self._conversational_reply(
            normalized_query,
            schemas,
            lang,
            history=history,
            current_query=user_query,
        )
        if small_talk is not None:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._write_audit_log(
                "CHAT_QUERY",
                actor,
                user_query,
                None,
                "SUCCESS",
                {"latency_ms": latency_ms, "conversational": True, "language": lang, "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=small_talk,
                generated_sql="",
                speech_text=re.sub(r"\*\*", "", small_talk).strip(),
                execution_status="SUCCESS",
                detected_language=lang,
                latency_ms=latency_ms,
            )

        if not schemas:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            msg = (
                "आपके अकाउंट के लिए अभी कोई डेटासेट स्वीकृत नहीं है।"
                if lang == "hindi_devanagari"
                else (
                    "Aapke account ke liye abhi is branch mein koi dataset available/approved nahi hai."
                    if lang == "hinglish"
                    else "No datasets are currently uploaded or approved for your account in this branch."
                )
            )
            self._write_audit_log(
                "CHAT_QUERY",
                actor,
                user_query,
                None,
                "NO_DATASETS",
                {"latency_ms": latency_ms, "allowed_tables": list(allowed_tables or []), "language": lang, "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=msg,
                speech_text=msg,
                generated_sql="",
                execution_status="NO_DATASETS",
                detected_language=lang,
                latency_ms=latency_ms,
            )

        effective_query = self._resolve_followup_query(normalized_query, history, schemas)
        enriched_query, glossary_matches = self._apply_learned_glossary(effective_query, schemas, branch=active_branch)
        allowed_names = [s.table_name for s in schemas] if schemas else None
        learned_memories = self._retrieve_relevant_memories(effective_query, allowed_names, limit=4, branch=active_branch) if schemas else []
        if not learned_memories and enriched_query != effective_query and schemas:
            learned_memories = self._retrieve_relevant_memories(enriched_query, allowed_names, limit=4, branch=active_branch)
        verified_mem = self._find_verified_memory_match(effective_query, learned_memories) if schemas else None
        if verified_mem is None and enriched_query != effective_query and schemas:
            verified_mem = self._find_verified_memory_match(enriched_query, learned_memories)

        if (
            self.llm_provider == "mock"
            and self.custom_llm_fn is None
            and not self._has_data_intent(enriched_query, schemas, extra_data_hit=bool(glossary_matches or verified_mem))
        ):
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            reply = self._unknown_question_reply(schemas, lang, user_query=enriched_query)
            default_oos = (
                "Ye uploaded Excel data se alag topic hai."
                if lang == "hinglish"
                else "This topic is outside your approved Excel data."
            )
            short_oos = reply.split("Available columns")[0].strip() if reply != default_oos else default_oos
            self._write_audit_log(
                "CHAT_QUERY",
                actor,
                user_query,
                None,
                "SUCCESS",
                {"latency_ms": latency_ms, "out_of_scope": True, "language": lang, "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=reply,
                generated_sql="",
                speech_text=short_oos,
                execution_status="SUCCESS",
                detected_language=lang,
                latency_ms=latency_ms,
            )

        schema_prompt = self.format_schema_prompt(schemas)
        allowed_names = [s.table_name for s in schemas]
        candidate_sql = ""
        retried = False
        learned_from: str | None = None

        try:
            executed_from_memory = False
            if verified_mem is not None:
                try:
                    candidate_sql = verified_mem["generated_sql"]
                    validated_sql, columns, rows = self.execute_validated_sql(
                        candidate_sql,
                        allowed_tables=allowed_names,
                        hidden_columns=hidden_columns,
                        branch=active_branch,
                    )
                    executed_from_memory = True
                    learned_from = "verified_memory"
                except (SQLGuardrailError, duckdb.Error):
                    executed_from_memory = False

            if not executed_from_memory:
                candidate_sql = self._generate_sql(
                    enriched_query,
                    schema_prompt,
                    schemas,
                    learned_memories=learned_memories,
                    glossary_matches=glossary_matches,
                )
                try:
                    validated_sql, columns, rows = self.execute_validated_sql(
                        candidate_sql,
                        allowed_tables=allowed_names,
                        hidden_columns=hidden_columns,
                        branch=active_branch,
                    )
                except SQLGuardrailError:
                    raise
                except duckdb.Error as first_err:
                    # Self-correct once using the exact DuckDB error message
                    retried = True
                    candidate_sql = self._generate_sql(
                        enriched_query,
                        schema_prompt,
                        schemas,
                        error_feedback=str(first_err),
                        previous_sql=candidate_sql,
                        learned_memories=learned_memories,
                        glossary_matches=glossary_matches,
                    )
                    validated_sql, columns, rows = self.execute_validated_sql(
                        candidate_sql,
                        allowed_tables=allowed_names,
                        hidden_columns=hidden_columns,
                        branch=active_branch,
                    )
                if glossary_matches:
                    learned_from = "glossary"
                elif learned_memories and self.llm_provider != "mock":
                    learned_from = "few_shot"

            if len(rows) == 1 and all(
                v is None or (isinstance(v, str) and not v.strip())
                for v in rows[0].values()
            ):
                rows = []

            memory_id = self._record_learned_query(
                user_query=effective_query,
                validated_sql=validated_sql,
                rows=rows,
                actor=actor,
                source="auto_chat",
                is_verified=executed_from_memory,
                branch=log_branch,
            )
            if not rows and self.llm_provider == "mock" and self.custom_llm_fn is None:
                answer = self._empty_result_answer(schemas, lang)
                speech_text = re.sub(r"\*\*", "", answer).strip()
            else:
                answer = self._synthesize_answer(enriched_query, validated_sql, rows, lang)
                speech_text = self._build_speech_text(enriched_query, rows, lang, fallback_text=answer)
                answer = self._append_date_transparency_note(
                    answer,
                    enriched_query,
                    schemas,
                    lang,
                    executed_sql=validated_sql,
                )
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._write_audit_log(
                "CHAT_QUERY",
                actor,
                user_query,
                validated_sql,
                "SUCCESS",
                {
                    "latency_ms": latency_ms,
                    "rows_returned": len(rows),
                    "retried": retried,
                    "language": lang,
                    "memory_id": memory_id,
                    "learned_from": learned_from,
                    "branch": log_branch,
                },
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=answer,
                generated_sql=validated_sql,
                speech_text=speech_text,
                rows=rows,
                columns=columns,
                execution_status="SUCCESS",
                retried=retried,
                detected_language=lang,
                latency_ms=latency_ms,
                memory_id=memory_id,
                learned_from=learned_from,
            )

        except SQLGuardrailError as guard_err:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._write_audit_log(
                "CHAT_QUERY_BLOCKED",
                actor,
                user_query,
                candidate_sql,
                "BLOCKED",
                {"latency_ms": latency_ms, "error": str(guard_err), "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=f"Query blocked by security guardrail: {guard_err}",
                generated_sql=candidate_sql,
                execution_status="BLOCKED",
                retried=retried,
                detected_language=lang,
                latency_ms=latency_ms,
                error=str(guard_err),
            )

        except Exception as err:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._write_audit_log(
                "CHAT_QUERY_ERROR",
                actor,
                user_query,
                candidate_sql,
                "FAILED",
                {"latency_ms": latency_ms, "retried": retried, "error": str(err), "branch": log_branch},
                branch=log_branch,
            )
            return ChatQueryResult(
                user_query=user_query,
                answer=f"Unable to answer query due to execution error: {err}",
                generated_sql=candidate_sql,
                execution_status="FAILED",
                retried=retried,
                detected_language=lang,
                latency_ms=latency_ms,
                error=str(err),
            )
