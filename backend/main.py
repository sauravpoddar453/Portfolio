"""FastAPI backend server for the Manufacturing ERP Chatbot & Analytics Dashboard."""

from __future__ import annotations

import calendar
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import inspect
import io
import json
from pathlib import Path
import re
from typing import Any

import duckdb
import edge_tts
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import pandas as pd
from pydantic import BaseModel, Field

from backend.auth import (
    ApiClientContext,
    UserContext,
    authenticate_user_with_status,
    create_access_token,
    create_api_client_key,
    delete_user_account,
    ensure_bootstrap_admin,
    get_allowed_dataset_keys,
    get_allowed_tables,
    get_current_user,
    list_api_clients,
    list_users,
    record_api_client_push,
    register_user,
    require_admin,
    require_api_client,
    require_branch_access,
    require_chatbot_access,
    require_dashboard_access,
    update_api_client_status,
    update_user_permissions,
)
from backend.chat_engine import ChatEngine
from backend.etl_engine import ETLEngine, sanitize_identifier
from backend.oracle_sync import OracleSyncConfig, OracleSyncService
from backend.portfolio_chat import PortfolioChatEngine
from backend.portfolio_data import PORTFOLIO_DATA
from database.schema import (
    BRANCH_DEFINITIONS,
    DEFAULT_BRANCH,
    DEFAULT_DB_PATH,
    LEGACY_BRANCH,
    VALID_BRANCHES,
    duckdb_connection,
    get_branch_display_name,
    initialize_database,
    make_physical_table,
    normalize_branch,
    quote_table_ref,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_UPLOADS_DIR = PROJECT_ROOT / "uploads"
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}


class LoginRequest(BaseModel):
    employee_id: str | None = Field(default=None)
    username: str | None = Field(default=None)
    password: str = Field(..., min_length=1)


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=80)
    employee_id: str | None = Field(default=None)
    username: str | None = Field(default=None)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    requested_department: str = Field(default="sales", max_length=40)
    requested_branch: str = Field(default=DEFAULT_BRANCH, max_length=40)


class ApproveUserRequest(BaseModel):
    role: str = Field(default="user")
    access_mode: str = Field(default="selected")
    allowed_branches: list[str] | None = None
    allowed_tables: list[str] = Field(default_factory=list)
    hidden_columns: dict[str, list[str]] = Field(default_factory=dict)
    can_view_dashboard: bool = True
    can_use_chatbot: bool = True


class UpdateUserRequest(BaseModel):
    status: str | None = None
    role: str | None = None
    access_mode: str | None = None
    allowed_branches: list[str] | None = None
    allowed_tables: list[str] | None = None
    hidden_columns: dict[str, list[str]] | None = None
    can_view_dashboard: bool | None = None
    can_use_chatbot: bool | None = None
    new_password: str | None = None


class ApiClientCreateRequest(BaseModel):
    client_name: str = Field(..., min_length=2, max_length=80)
    environment: str = Field(default="sandbox")


class ApiClientStatusRequest(BaseModel):
    status: str = Field(..., min_length=4, max_length=20)


class ErpSyncIngestRequest(BaseModel):
    branch: str | None = Field(default=None, max_length=40)
    table_name: str = Field(..., min_length=2, max_length=64)
    department: str = Field(default="auto", max_length=64)
    primary_key_col: str = Field(default="auto", max_length=64)
    sync_mode: str = Field(default="upsert")
    source_name: str | None = Field(default=None, max_length=120)
    records: list[dict[str, Any]] = Field(..., min_length=1, max_length=10000)


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    history: list[dict[str, Any]] = Field(default_factory=list)
    branch: str | None = Field(default=None, max_length=40)


class ChatFeedbackRequest(BaseModel):
    question: str = Field(..., min_length=1)
    memory_id: int | None = None
    is_helpful: bool
    correction_note: str | None = None
    branch: str | None = Field(default=None, max_length=40)


class TeachQARequest(BaseModel):
    question: str = Field(..., min_length=1)
    sql_query: str = Field(..., min_length=1)
    branch: str | None = Field(default=None, max_length=40)


class TeachGlossaryRequest(BaseModel):
    term: str = Field(..., min_length=1, max_length=120)
    meaning: str = Field(..., min_length=1, max_length=300)
    target_table: str | None = None
    target_column: str | None = None
    replace_phrase: str | None = None
    branch: str | None = Field(default=None, max_length=40)


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    lang: str = Field(default="en-IN")
    gender: str = Field(default="male")
    rate: str = Field(default="+12%")


class ExportExcelRequest(BaseModel):
    columns: list[str] = Field(default_factory=list)
    data: list[dict[str, Any]] = Field(default_factory=list)
    sheet_name: str = Field(default="ERP_Export")


class ContactInquiryRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=150)
    subject: str = Field(default="Portfolio Inquiry", max_length=150)
    message: str = Field(..., min_length=5, max_length=3000)


class OracleScheduleUpdateRequest(BaseModel):
    auto_refresh_enabled: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)


def _quote_ident(ident: str) -> str:
    return f'"{ident.replace(chr(34), chr(34) * 2)}"'


def _json_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    if hasattr(val, "isoformat"):
        return val.isoformat()
    if hasattr(val, "item"):
        return val.item()
    return val


def _sheets_to_excel_response(
    sheets: dict[str, pd.DataFrame],
    download_filename: str = "erp_export.xlsx",
) -> StreamingResponse:
    """Serialize one or more DataFrames into a styled openpyxl StreamingResponse."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for raw_name, df in sheets.items():
            safe_sheet = re.sub(r"[\\/*?:\[\]]", "_", str(raw_name or "Report"))[:31] or "Report"
            df.to_excel(writer, index=False, sheet_name=safe_sheet)
            ws = writer.sheets[safe_sheet]
            for idx, col in enumerate(df.columns, start=1):
                max_len = max([len(str(col))] + [len(str(v)) for v in df[col].head(50).tolist()])
                ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = min(max_len + 4, 42)
    buffer.seek(0)
    safe_dl = Path(download_filename).name.replace('"', "") or "erp_export.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{safe_dl}"'},
    )


def _upload_subdir(department: str, uploads_root: Path, branch: str | None = None) -> Path:
    dept_lower = department.lower()
    if any(k in dept_lower for k in ("store", "inventory", "warehouse", "stock")):
        sub = "store"
    elif any(k in dept_lower for k in ("purchase", "procurement", "vendor")):
        sub = "purchase"
    elif any(k in dept_lower for k in ("sales", "dispatch", "order", "customer")):
        sub = "sales"
    else:
        sub = sanitize_identifier(department, fallback_prefix="general")
    base = (uploads_root / branch) if branch in VALID_BRANCHES else uploads_root
    target = base / sub
    target.mkdir(parents=True, exist_ok=True)
    return target


def create_app(
    db_path: Path = DEFAULT_DB_PATH,
    uploads_dir: Path = DEFAULT_UPLOADS_DIR,
    llm_provider: str | None = None,
    enable_oracle_auto_sync: bool | None = None,
    logs_dir: Path | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_db = Path(db_path)
    resolved_uploads = Path(uploads_dir)
    resolved_uploads.mkdir(parents=True, exist_ok=True)
    initialize_database(resolved_db)
    ensure_bootstrap_admin(resolved_db)

    etl_engine = ETLEngine(db_path=resolved_db)
    chat_engine = ChatEngine(db_path=resolved_db, llm_provider=llm_provider)
    portfolio_chat = PortfolioChatEngine(llm_provider=llm_provider)
    oracle_sync = OracleSyncService(db_path=resolved_db)

    should_start_oracle_scheduler = (
        enable_oracle_auto_sync
        if enable_oracle_auto_sync is not None
        else (resolved_db.resolve() == DEFAULT_DB_PATH.resolve() and OracleSyncConfig.from_env().is_configured)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if should_start_oracle_scheduler:
            oracle_sync.start_background_scheduler(run_initial_sync=True)
        try:
            yield
        finally:
            oracle_sync.stop_background_scheduler()

    app = FastAPI(
        title="Saurav Poddar — AI Portfolio & Chatbot API",
        version="2.0.0",
        description="Public Personal Portfolio API & Multilingual Voice/Text AI Assistant (Saurav AI).",
        lifespan=lifespan,
    )

    app.state.db_path = resolved_db
    app.state.uploads_dir = resolved_uploads
    app.state.logs_dir = Path(logs_dir) if logs_dir else (PROJECT_ROOT / "logs")
    app.state.etl_engine = etl_engine
    app.state.chat_engine = chat_engine
    app.state.portfolio_chat = portfolio_chat
    app.state.oracle_sync = oracle_sync
    tts_cache: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()

    cors_kwargs: dict[str, Any] = {
        "allow_origins": [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        "allow_origin_regex": (
            r"^(?:https?|capacitor|ionic)://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|"
            r"192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$"
        ),
        "allow_credentials": True,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
    }
    if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
        cors_kwargs["allow_private_network"] = True
    app.add_middleware(CORSMiddleware, **cors_kwargs)

    @app.middleware("http")
    async def add_private_network_header(request: Request, call_next):
        response = await call_next(request)
        if request.headers.get("access-control-request-private-network") == "true" or request.headers.get("origin"):
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    @app.get("/health")
    def health_check() -> dict[str, str]:
        return {"status": "ok", "mode": "portfolio"}

    @app.get("/api/portfolio")
    def get_portfolio() -> dict[str, Any]:
        """Public endpoint returning Saurav Poddar's structured portfolio data."""
        return PORTFOLIO_DATA

    @app.post("/api/contact")
    def submit_contact_inquiry(payload: ContactInquiryRequest) -> dict[str, Any]:
        """Public endpoint to save a visitor contact inquiry locally."""
        logs_dir_path = app.state.logs_dir
        logs_dir_path.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "name": payload.name.strip(),
            "email": payload.email.strip(),
            "subject": payload.subject.strip() or "Portfolio Inquiry",
            "message": payload.message.strip(),
        }
        with (logs_dir_path / "portfolio_inquiries.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return {
            "status": "received",
            "message": f"Thanks {entry['name']}! Your message for {PORTFOLIO_DATA['profile']['name']} has been saved.",
        }

    def _serialize_auth_user(user: UserContext, branch: str | None = None) -> dict[str, Any]:
        emp_id = user.employee_id or user.username
        allowed_branches = list(VALID_BRANCHES) if user.role == "admin" else list(user.allowed_branches)
        return {
            "user_id": user.user_id,
            "username": user.username,
            "employee_id": emp_id,
            "full_name": user.full_name or emp_id,
            "email": user.email,
            "requested_department": user.requested_department,
            "requested_branch": user.requested_branch,
            "role": user.role,
            "status": user.status,
            "access_mode": user.access_mode,
            "can_view_dashboard": user.can_view_dashboard,
            "can_use_chatbot": user.can_use_chatbot,
            "allowed_branches": allowed_branches,
            "allowed_tables": get_allowed_tables(user, app.state.db_path, branch=branch),
            "allowed_dataset_keys": get_allowed_dataset_keys(user, app.state.db_path),
            "hidden_columns": {tbl: sorted(cols) for tbl, cols in user.hidden_columns_map().items()},
            "branches": [BRANCH_DEFINITIONS[b] for b in allowed_branches if b in BRANCH_DEFINITIONS],
        }

    @app.get("/api/branches")
    def list_branches(current_user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
        """List company branches with dataset counts scoped strictly to the current user's permissions."""
        user_branches = set(VALID_BRANCHES) if current_user.role == "admin" else set(current_user.allowed_branches)
        allowed_keys = set(get_allowed_dataset_keys(current_user, app.state.db_path))

        counts: dict[str, dict[str, int]] = {
            b: {"dataset_count": 0, "total_records": 0} for b in VALID_BRANCHES
        }
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            rows = conn.execute(
                "SELECT branch, table_name, physical_table FROM dataset_registry;"
            ).fetchall()
            for br, tbl, phys in rows:
                br_str = str(br)
                if br_str not in counts or br_str not in user_branches:
                    continue
                if f"{br_str}.{tbl}" not in allowed_keys:
                    continue
                counts[br_str]["dataset_count"] += 1
                try:
                    c_row = conn.execute(
                        f"SELECT COUNT(*) FROM {quote_table_ref(str(phys or make_physical_table(br_str, str(tbl))))};"
                    ).fetchone()
                    counts[br_str]["total_records"] += int(c_row[0]) if c_row else 0
                except duckdb.Error:
                    pass

        return {
            "branches": [
                {
                    **BRANCH_DEFINITIONS[b],
                    "has_access": b in user_branches,
                    "dataset_count": counts[b]["dataset_count"],
                    "total_records": counts[b]["total_records"],
                }
                for b in VALID_BRANCHES
            ]
        }

    @app.post("/auth/register", status_code=status.HTTP_201_CREATED)
    def register(payload: RegisterRequest) -> dict[str, Any]:
        raw_emp = payload.employee_id if payload.employee_id is not None else (payload.username or "")
        try:
            created = register_user(
                app.state.db_path,
                full_name=payload.full_name,
                employee_id=raw_emp,
                email=payload.email,
                password=payload.password,
                requested_department=payload.requested_department,
                requested_branch=payload.requested_branch,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "USER_REGISTER",
            created["employee_id"],
            None,
            None,
            "PENDING_APPROVAL",
            {
                "employee_id": created["employee_id"],
                "requested_department": created["requested_department"],
                "requested_branch": created["requested_branch"],
                "email": created["email"],
            },
        )
        return {
            "status": "pending",
            "message": f"Registration submitted. Your Employee / Registration ID is {created['employee_id']}. You can sign in once Admin approves your access.",
            "user": created,
        }

    @app.post("/auth/login")
    def login(payload: LoginRequest) -> dict[str, Any]:
        login_id = (payload.employee_id or payload.username or "").strip()
        user, code, err_msg = authenticate_user_with_status(
            login_id,
            payload.password,
            db_path=app.state.db_path,
        )
        if not user:
            app.state.chat_engine._write_audit_log(
                "AUTH_LOGIN",
                login_id.lower() or "anonymous",
                None,
                None,
                "DENIED",
                {"reason": err_msg, "status_code": code},
            )
            raise HTTPException(status_code=code, detail=err_msg)

        token = create_access_token(user)
        app.state.chat_engine._write_audit_log(
            "AUTH_LOGIN",
            user.employee_id or user.username,
            None,
            None,
            "SUCCESS",
            {"role": user.role, "access_mode": user.access_mode},
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            **_serialize_auth_user(user),
        }

    @app.get("/auth/me")
    def auth_me(
        branch: str | None = None,
        current_user: UserContext = Depends(get_current_user),
    ) -> dict[str, Any]:
        clean_branch = normalize_branch(branch) if branch else None
        return _serialize_auth_user(current_user, branch=clean_branch)

    @app.get("/api/admin/users")
    def admin_list_users(
        status_filter: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        users = list_users(app.state.db_path, status_filter=status_filter)
        pending_count = sum(1 for u in users if u["status"] == "pending")
        available_datasets: list[dict[str, Any]] = []
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            reg_rows = conn.execute(
                "SELECT branch, table_name, department, column_schema_json FROM dataset_registry ORDER BY branch, department, table_name;"
            ).fetchall()
            for br, tname, dept, col_json in reg_rows:
                cols = [
                    str(c.get("column_name", ""))
                    for c in (json.loads(col_json) if col_json else [])
                    if c.get("column_name") and not str(c.get("column_name")).startswith("_")
                ]
                available_datasets.append(
                    {
                        "branch": str(br),
                        "branch_name": get_branch_display_name(str(br)),
                        "dataset_key": f"{br}.{tname}",
                        "table_name": tname,
                        "department": dept,
                        "columns": cols,
                    }
                )
        return {
            "users": users,
            "pending_count": pending_count,
            "available_datasets": available_datasets,
            "branches": [BRANCH_DEFINITIONS[b] for b in VALID_BRANCHES],
        }

    @app.post("/api/admin/users/{user_id}/approve")
    def admin_approve_user(
        user_id: int,
        payload: ApproveUserRequest,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            updated = update_user_permissions(
                app.state.db_path,
                user_id,
                new_status="approved",
                role=payload.role,
                access_mode=payload.access_mode,
                allowed_branches=payload.allowed_branches,
                allowed_tables=payload.allowed_tables,
                hidden_columns=payload.hidden_columns,
                can_view_dashboard=payload.can_view_dashboard,
                can_use_chatbot=payload.can_use_chatbot,
                actor_username=admin.username,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "USER_APPROVED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {
                "target_user": updated["username"],
                "access_mode": updated["access_mode"],
                "allowed_branches": updated["allowed_branches"],
                "allowed_tables": updated["allowed_tables"],
                "can_view_dashboard": updated["can_view_dashboard"],
                "can_use_chatbot": updated["can_use_chatbot"],
            },
        )
        return {"user": updated}

    @app.post("/api/admin/users/{user_id}/reject")
    def admin_reject_user(
        user_id: int,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            updated = update_user_permissions(
                app.state.db_path,
                user_id,
                new_status="rejected",
                allowed_tables=[],
                hidden_columns={},
                actor_username=admin.username,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "USER_REJECTED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {"target_user": updated["username"]},
        )
        return {"user": updated}

    @app.patch("/api/admin/users/{user_id}")
    def admin_update_user(
        user_id: int,
        payload: UpdateUserRequest,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            updated = update_user_permissions(
                app.state.db_path,
                user_id,
                new_status=payload.status,
                role=payload.role,
                access_mode=payload.access_mode,
                allowed_branches=payload.allowed_branches,
                allowed_tables=payload.allowed_tables,
                hidden_columns=payload.hidden_columns,
                can_view_dashboard=payload.can_view_dashboard,
                can_use_chatbot=payload.can_use_chatbot,
                new_password=payload.new_password,
                actor_username=admin.username,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "USER_PERMISSIONS_UPDATED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {
                "target_user": updated["username"],
                "status": updated["status"],
                "access_mode": updated["access_mode"],
                "allowed_tables": updated["allowed_tables"],
            },
        )
        return {"user": updated}

    @app.delete("/api/admin/users/{user_id}")
    def admin_delete_user(
        user_id: int,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            deleted = delete_user_account(
                app.state.db_path,
                user_id,
                actor_username=admin.username,
            )
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "USER_DELETED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {
                "target_user": deleted["username"],
                "employee_id": deleted["employee_id"],
                "full_name": deleted["full_name"],
                "previous_status": deleted["status"],
            },
        )
        return {
            "deleted": True,
            "user": deleted,
            "message": f"User {deleted['employee_id']} deleted and access revoked.",
        }

    @app.get("/api/admin/integrations/clients")
    def admin_list_api_clients(
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        clients = list_api_clients(app.state.db_path)
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            sync_rows = conn.execute(
                """
                SELECT batch_id, COALESCE(branch, 'alfa_cotec_erp'), table_name, department, file_name, rows_inserted,
                       rows_updated, status, uploaded_by, upload_timestamp
                FROM upload_history
                WHERE uploaded_by LIKE 'api:%'
                ORDER BY upload_timestamp DESC
                LIMIT 25;
                """
            ).fetchall()
        recent_syncs = [
            {
                "batch_id": r[0],
                "branch": str(r[1]),
                "branch_name": get_branch_display_name(str(r[1])),
                "table_name": r[2],
                "department": r[3],
                "source_name": r[4],
                "rows_inserted": int(r[5] or 0),
                "rows_updated": int(r[6] or 0),
                "status": r[7],
                "uploaded_by": r[8],
                "upload_timestamp": _json_safe(r[9]),
            }
            for r in sync_rows
        ]
        return {"clients": clients, "recent_syncs": recent_syncs}

    @app.post("/api/admin/integrations/clients", status_code=status.HTTP_201_CREATED)
    def admin_create_api_client(
        payload: ApiClientCreateRequest,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            created = create_api_client_key(
                app.state.db_path,
                client_name=payload.client_name,
                environment=payload.environment,
                created_by=admin.username,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "API_CLIENT_CREATED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {"client_name": created["client_name"], "environment": created["environment"]},
        )
        return {"client": created}

    @app.patch("/api/admin/integrations/clients/{client_id}")
    def admin_update_api_client(
        client_id: int,
        payload: ApiClientStatusRequest,
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            updated = update_api_client_status(app.state.db_path, client_id, payload.status)
        except LookupError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        app.state.chat_engine._write_audit_log(
            "API_CLIENT_STATUS_UPDATED",
            admin.username,
            None,
            None,
            "SUCCESS",
            {"client_name": updated["client_name"], "status": updated["status"]},
        )
        return {"client": updated}

    @app.get("/api/integrations/status")
    def erp_integration_status(
        branch: str | None = None,
        client: ApiClientContext = Depends(require_api_client),
    ) -> dict[str, Any]:
        """Connectivity and auth verification endpoint for 3rd-party ERP clients."""
        clean_branch = normalize_branch(branch) if branch else None
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch:
                rows = conn.execute(
                    "SELECT branch, table_name, department, primary_key_col FROM dataset_registry WHERE branch = ? ORDER BY table_name;",
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT branch, table_name, department, primary_key_col FROM dataset_registry ORDER BY branch, table_name;"
                ).fetchall()
            tables = [
                {
                    "branch": str(r[0]),
                    "branch_name": get_branch_display_name(str(r[0])),
                    "table_name": r[1],
                    "department": r[2],
                    "primary_key_col": r[3],
                }
                for r in rows
            ]
        return {
            "status": "ok",
            "client_name": client.client_name,
            "environment": client.environment,
            "active_tables": tables,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    @app.post("/api/integrations/erp-sync")
    def erp_integration_sync(
        payload: ErpSyncIngestRequest,
        client: ApiClientContext = Depends(require_api_client),
    ) -> dict[str, Any]:
        """Receive JSON ERP batches pushed by an authenticated 3rd-party ERP system into an isolated branch."""
        try:
            clean_branch = normalize_branch(payload.branch)
            res = app.state.etl_engine.ingest_records(
                payload.records,
                table_name=payload.table_name,
                department=payload.department,
                primary_key_col=payload.primary_key_col,
                source_name=payload.source_name,
                uploaded_by=f"api:{client.client_name}",
                sync_mode=payload.sync_mode,
                branch=clean_branch,
            )
            record_api_client_push(app.state.db_path, client.client_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"ERP sync ingestion failed: {exc}",
            ) from exc

        return {
            "status": "COMPLETED",
            "batch_id": res.batch_id,
            "branch": res.branch,
            "branch_name": get_branch_display_name(res.branch),
            "client_name": client.client_name,
            "environment": client.environment,
            "table_name": res.table_name,
            "department": res.department,
            "primary_key_col": res.primary_key_col,
            "sync_mode": payload.sync_mode.lower(),
            "rows_total": res.rows_total,
            "rows_inserted": res.rows_inserted,
            "rows_updated": res.rows_updated,
            "added_columns": res.added_columns,
            "missing_columns": res.missing_columns,
            "warnings": res.warnings,
        }

    @app.get("/api/admin/oracle-sync/status")
    def get_oracle_sync_status(
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        return app.state.oracle_sync.get_status()

    @app.post("/api/admin/oracle-sync/now")
    def trigger_oracle_sync_now(
        admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            run_summary = app.state.oracle_sync.sync_now(
                trigger_type="manual",
                triggered_by=admin.username,
            )
        except RuntimeError as exc:
            msg = str(exc)
            code = (
                status.HTTP_409_CONFLICT
                if "already running" in msg.lower()
                else status.HTTP_502_BAD_GATEWAY
            )
            raise HTTPException(status_code=code, detail=msg) from exc
        return {**app.state.oracle_sync.get_status(), "run": run_summary}

    @app.patch("/api/admin/oracle-sync/schedule")
    def update_oracle_sync_schedule(
        payload: OracleScheduleUpdateRequest,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        return app.state.oracle_sync.update_schedule(
            auto_refresh_enabled=payload.auto_refresh_enabled,
            interval_minutes=payload.interval_minutes,
        )

    @app.get("/api/datasets")
    def list_datasets(
        branch: str | None = None,
        current_user: UserContext = Depends(get_current_user),
    ) -> dict[str, Any]:
        clean_branch = require_branch_access(current_user, branch) if branch is not None else None
        allowed_keys = set(get_allowed_dataset_keys(current_user, app.state.db_path))
        datasets: list[dict[str, Any]] = []

        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    WHERE branch = ?
                    ORDER BY department, table_name;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    ORDER BY branch, department, table_name;
                    """
                ).fetchall()

            for br, table_name, physical_table, department, pk_col, col_json, last_updated in rows:
                br_str = str(br)
                if f"{br_str}.{table_name}" not in allowed_keys:
                    continue
                phys = str(physical_table or make_physical_table(br_str, str(table_name)))
                row_count = 0
                try:
                    cnt_row = conn.execute(
                        f"SELECT COUNT(*) FROM {quote_table_ref(phys)};"
                    ).fetchone()
                    row_count = int(cnt_row[0]) if cnt_row else 0
                except duckdb.Error:
                    row_count = 0

                hidden_map = current_user.hidden_columns_for_branch(br_str)
                blocked_cols = hidden_map.get(table_name.lower(), set())
                raw_cols = json.loads(col_json) if col_json else []
                visible_cols = [
                    c for c in raw_cols
                    if str(c.get("column_name", "")).lower() not in blocked_cols
                ]

                datasets.append(
                    {
                        "branch": br_str,
                        "branch_name": get_branch_display_name(br_str),
                        "dataset_key": f"{br_str}.{table_name}",
                        "table_name": table_name,
                        "department": department,
                        "primary_key_col": pk_col if (not pk_col or pk_col.lower() not in blocked_cols) else None,
                        "columns": visible_cols,
                        "row_count": row_count,
                        "last_updated": _json_safe(last_updated),
                    }
                )

        return {"role": current_user.role, "branch": clean_branch, "datasets": datasets}

    @app.get("/api/datasets/{table_name}/preview")
    def preview_dataset(
        table_name: str,
        limit: int = 20,
        branch: str | None = None,
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        clean_branch = normalize_branch(branch) if branch is not None else None
        safe_limit = max(1, min(limit, 100))
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                reg = conn.execute(
                    "SELECT branch, physical_table FROM dataset_registry WHERE branch = ? AND table_name = ?;",
                    [clean_branch, table_name],
                ).fetchone()
            else:
                reg = conn.execute(
                    "SELECT branch, physical_table FROM dataset_registry WHERE table_name = ? ORDER BY branch LIMIT 1;",
                    [table_name],
                ).fetchone()
            if not reg:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Dataset '{table_name}' not found.",
                )
            br_str = str(reg[0])
            phys = str(reg[1] or make_physical_table(br_str, table_name))
            cur = conn.execute(
                f"SELECT * FROM {quote_table_ref(phys)} LIMIT ?;",
                [safe_limit],
            )
            columns = [desc[0] for desc in cur.description] if cur.description else []
            raw_rows = cur.fetchall()

        rows = [{col: _json_safe(val) for col, val in zip(columns, r)} for r in raw_rows]
        return {"branch": br_str, "table_name": table_name, "columns": columns, "rows": rows}

    @app.delete("/api/datasets/{table_name}")
    def delete_uploaded_dataset(
        table_name: str,
        branch: str | None = None,
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            clean_branch = normalize_branch(branch) if branch is not None else None
            return app.state.etl_engine.delete_dataset(
                table_name=table_name,
                deleted_by=current_user.username,
                uploads_dir=app.state.uploads_dir,
                branch=clean_branch,
            )
        except ValueError as exc:
            msg = str(exc)
            code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
            raise HTTPException(status_code=code, detail=msg) from exc

    @app.get("/api/admin/reports")
    def get_admin_reports(
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        """Return dataset summaries, metrics, and recent system audit logs for Admin (filtered by branch if supplied)."""
        clean_branch = normalize_branch(branch) if branch is not None else None
        datasets_summary: list[dict[str, Any]] = []
        active_excel_files: list[dict[str, Any]] = []
        audit_entries: list[dict[str, Any]] = []

        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                reg_rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    WHERE branch = ?
                    ORDER BY last_updated DESC, table_name;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                reg_rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    ORDER BY branch, last_updated DESC, table_name;
                    """
                ).fetchall()

            for br, table_name, physical_table, department, pk_col, col_json, last_updated in reg_rows:
                br_str = str(br)
                q_tbl = quote_table_ref(str(physical_table or make_physical_table(br_str, str(table_name))))
                cols = json.loads(col_json) if col_json else []
                has_batch_col = any(c["column_name"] == "_batch_id" for c in cols)
                biz_cols = [c for c in cols if not c["column_name"].startswith("_")]
                col_names_set = {c["column_name"] for c in biz_cols}

                try:
                    cnt_row = conn.execute(f"SELECT COUNT(*) FROM {q_tbl};").fetchone()
                    row_count = int(cnt_row[0]) if cnt_row else 0
                except duckdb.Error:
                    row_count = 0

                live_batch_counts: dict[str, int] = {}
                if has_batch_col and row_count > 0:
                    try:
                        b_rows = conn.execute(
                            f'SELECT "_batch_id", COUNT(*) FROM {q_tbl} GROUP BY 1;'
                        ).fetchall()
                        live_batch_counts = {
                            str(bid): int(cnt or 0)
                            for bid, cnt in b_rows
                            if bid is not None and int(cnt or 0) > 0
                        }
                    except duckdb.Error:
                        live_batch_counts = {}

                highlights: dict[str, Any] = {}
                amt_col = next((c for c in ("amount", "total_amount", "grandtotalrupee", "subtotal", "value") if c in col_names_set), None)
                if amt_col and row_count > 0:
                    s_row = conn.execute(f"SELECT ROUND(SUM(COALESCE({_quote_ident(amt_col)}, 0)), 2) FROM {q_tbl};").fetchone()
                    highlights["total_value"] = round(float(s_row[0] or 0), 2)
                    highlights["value_column"] = amt_col

                if {"cgst_amt", "sgst_amt", "igst_amt"}.issubset(col_names_set) and row_count > 0:
                    g_row = conn.execute(
                        f"SELECT ROUND(SUM(COALESCE(cgst_amt, 0) + COALESCE(sgst_amt, 0) + COALESCE(igst_amt, 0)), 2) FROM {q_tbl};"
                    ).fetchone()
                    highlights["total_gst"] = round(float(g_row[0] or 0), 2)

                date_col = next((c["column_name"] for c in biz_cols if c["data_type"] in {"DATE", "TIMESTAMP"}), None)
                if date_col and row_count > 0:
                    d_row = conn.execute(
                        f"SELECT CAST(MIN({_quote_ident(date_col)}) AS DATE), CAST(MAX({_quote_ident(date_col)}) AS DATE) FROM {q_tbl};"
                    ).fetchone()
                    if d_row and d_row[0] and d_row[1]:
                        highlights["date_range"] = f"{str(d_row[0])[:10]} to {str(d_row[1])[:10]}"

                hist_rows = conn.execute(
                    """
                    SELECT batch_id, file_name, rows_inserted, rows_updated, status, uploaded_by, upload_timestamp
                    FROM upload_history
                    WHERE COALESCE(branch, 'alfa_cotec_erp') = ?
                      AND table_name = ?
                      AND status NOT IN ('ROLLED_BACK', 'DELETED', 'SUPERSEDED')
                    ORDER BY upload_timestamp DESC;
                    """,
                    [br_str, table_name],
                ).fetchall()

                active_files: list[dict[str, Any]] = []
                for bid, fname, r_ins, r_upd, h_status, up_by, up_ts in hist_rows:
                    bid_str = str(bid)
                    if has_batch_col:
                        live_rows = live_batch_counts.get(bid_str, 0)
                        if live_rows <= 0:
                            continue
                    else:
                        live_rows = int(r_ins or 0) + int(r_upd or 0)

                    entry = {
                        "batch_id": bid_str,
                        "file_name": str(fname),
                        "branch": br_str,
                        "branch_name": get_branch_display_name(br_str),
                        "table_name": table_name,
                        "department": department,
                        "live_rows": live_rows,
                        "rows_inserted": int(r_ins or 0),
                        "rows_updated": int(r_upd or 0),
                        "uploaded_by": up_by or "admin",
                        "upload_timestamp": _json_safe(up_ts),
                        "date_range": highlights.get("date_range"),
                        "status": "ACTIVE",
                    }
                    active_files.append(entry)
                    active_excel_files.append(entry)

                if not active_files and row_count > 0:
                    fallback_entry = {
                        "batch_id": None,
                        "file_name": str(table_name),
                        "branch": br_str,
                        "branch_name": get_branch_display_name(br_str),
                        "table_name": table_name,
                        "department": department,
                        "live_rows": row_count,
                        "rows_inserted": row_count,
                        "rows_updated": 0,
                        "uploaded_by": "admin",
                        "upload_timestamp": _json_safe(last_updated),
                        "date_range": highlights.get("date_range"),
                        "status": "ACTIVE",
                    }
                    active_files.append(fallback_entry)
                    active_excel_files.append(fallback_entry)

                datasets_summary.append(
                    {
                        "branch": br_str,
                        "branch_name": get_branch_display_name(br_str),
                        "dataset_key": f"{br_str}.{table_name}",
                        "table_name": table_name,
                        "department": department,
                        "primary_key_col": pk_col,
                        "row_count": row_count,
                        "column_count": len(biz_cols),
                        "last_updated": _json_safe(last_updated),
                        "highlights": highlights,
                        "active_files": active_files,
                    }
                )

            if clean_branch is not None:
                log_rows = conn.execute(
                    """
                    SELECT event_timestamp, event_type, actor, user_query, execution_status, COALESCE(branch, 'alfa_cotec_erp')
                    FROM audit_logs
                    WHERE branch = ?
                    ORDER BY event_timestamp DESC
                    LIMIT 30;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                log_rows = conn.execute(
                    """
                    SELECT event_timestamp, event_type, actor, user_query, execution_status, COALESCE(branch, 'alfa_cotec_erp')
                    FROM audit_logs
                    ORDER BY event_timestamp DESC
                    LIMIT 30;
                    """
                ).fetchall()
            audit_entries = [
                {
                    "timestamp": _json_safe(r[0]),
                    "event_type": r[1],
                    "actor": r[2],
                    "summary": r[3] or "-",
                    "status": r[4],
                    "branch": str(r[5]),
                }
                for r in log_rows
            ]

        return {
            "branch": clean_branch,
            "datasets": datasets_summary,
            "active_excel_files": active_excel_files,
            "audit_logs": audit_entries,
        }

    @app.get("/api/admin/datasets/{table_name}/export")
    def export_full_dataset(
        table_name: str,
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> StreamingResponse:
        clean_branch = normalize_branch(branch) if branch is not None else None
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                reg = conn.execute(
                    "SELECT branch, table_name, physical_table FROM dataset_registry WHERE branch = ? AND table_name = ?;",
                    [clean_branch, table_name],
                ).fetchone()
            else:
                reg = conn.execute(
                    "SELECT branch, table_name, physical_table FROM dataset_registry WHERE table_name = ? ORDER BY branch LIMIT 1;",
                    [table_name],
                ).fetchone()
            if not reg:
                raise HTTPException(status_code=404, detail=f"Dataset '{table_name}' not found.")

            phys = str(reg[2] or make_physical_table(str(reg[0]), str(reg[1])))
            cur = conn.execute(f"SELECT * FROM {quote_table_ref(phys)};")
            cols = [desc[0] for desc in cur.description] if cur.description else []
            keep_indices = [i for i, c in enumerate(cols) if not c.startswith("_")]
            clean_cols = [cols[i] for i in keep_indices]
            raw_rows = cur.fetchall()

        records = [[_json_safe(row[i]) for i in keep_indices] for row in raw_rows]
        df = pd.DataFrame(records, columns=clean_cols)
        dl_name = f"{reg[0]}_{table_name}_full_report.xlsx" if clean_branch else f"{table_name}_full_report.xlsx"
        return _sheets_to_excel_response({table_name: df}, dl_name)

    @app.get("/api/admin/reports/export-all")
    def export_all_admin_reports(
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> StreamingResponse:
        clean_branch = normalize_branch(branch) if branch is not None else None
        sheets: dict[str, pd.DataFrame] = {}
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                reg_rows = conn.execute(
                    "SELECT branch, table_name, physical_table, department, primary_key_col, last_updated "
                    "FROM dataset_registry WHERE branch = ? ORDER BY table_name;",
                    [clean_branch],
                ).fetchall()
            else:
                reg_rows = conn.execute(
                    "SELECT branch, table_name, physical_table, department, primary_key_col, last_updated "
                    "FROM dataset_registry ORDER BY branch, table_name;"
                ).fetchall()

            exec_rows: list[dict[str, Any]] = []
            for br, table_name, physical_table, department, pk_col, last_updated in reg_rows:
                br_str = str(br)
                q_tbl = quote_table_ref(str(physical_table or make_physical_table(br_str, str(table_name))))
                cur = conn.execute(f"SELECT * FROM {q_tbl};")
                cols = [desc[0] for desc in cur.description] if cur.description else []
                keep_idx = [i for i, c in enumerate(cols) if not c.startswith("_")]
                clean_cols = [cols[i] for i in keep_idx]
                raw_rows = cur.fetchall()
                exec_rows.append(
                    {
                        "Branch": get_branch_display_name(br_str),
                        "Table": table_name,
                        "Department": department,
                        "Primary Key": pk_col,
                        "Total Rows": len(raw_rows),
                        "Columns": len(clean_cols),
                        "Last Updated": _json_safe(last_updated),
                    }
                )
                df_tbl = pd.DataFrame([[_json_safe(r[i]) for i in keep_idx] for r in raw_rows], columns=clean_cols)
                br_tag = "HRBL_" if (not clean_branch and br_str == "hrbl_alfa_cotec") else ("ACI_" if not clean_branch else "")
                sheets[f"{br_tag}Data_{table_name}"] = df_tbl

                col_set = set(clean_cols)
                amt_col = next((c for c in ("amount", "total_amount", "grandtotalrupee", "subtotal") if c in col_set), None)
                if amt_col:
                    party_col = next((c for c in ("partycode", "party_name", "customer_name", "vendor_name") if c in col_set), None)
                    if party_col:
                        p_df = conn.execute(
                            f"""
                            SELECT {_quote_ident(party_col)} AS party, COUNT(*) AS line_items,
                                   ROUND(SUM(COALESCE({_quote_ident(amt_col)}, 0)), 2) AS total_amount
                            FROM {q_tbl} GROUP BY 1 ORDER BY total_amount DESC;
                            """
                        ).fetchdf()
                        sheets[f"{br_tag}Party_{table_name}"] = p_df

                    date_col = next((c for c in clean_cols if "date" in c.lower()), None)
                    if date_col:
                        d_df = conn.execute(
                            f"""
                            SELECT CAST({_quote_ident(date_col)} AS DATE) AS date, COUNT(*) AS line_items,
                                   ROUND(SUM(COALESCE({_quote_ident(amt_col)}, 0)), 2) AS total_amount
                            FROM {q_tbl} WHERE {_quote_ident(date_col)} IS NOT NULL GROUP BY 1 ORDER BY 1 DESC;
                            """
                        ).fetchdf()
                        sheets[f"{br_tag}Daily_{table_name}"] = d_df

            sheets["Executive_Summary"] = pd.DataFrame(exec_rows)
            if clean_branch is not None:
                hist_df = conn.execute(
                    "SELECT batch_id, branch, table_name, department, file_name, rows_inserted, rows_updated, status, uploaded_by, upload_timestamp "
                    "FROM upload_history WHERE branch = ? ORDER BY upload_timestamp DESC LIMIT 100;",
                    [clean_branch],
                ).fetchdf()
                audit_df = conn.execute(
                    "SELECT event_timestamp, branch, event_type, actor, user_query, execution_status "
                    "FROM audit_logs WHERE branch = ? ORDER BY event_timestamp DESC LIMIT 200;",
                    [clean_branch],
                ).fetchdf()
            else:
                hist_df = conn.execute(
                    "SELECT batch_id, branch, table_name, department, file_name, rows_inserted, rows_updated, status, uploaded_by, upload_timestamp "
                    "FROM upload_history ORDER BY upload_timestamp DESC LIMIT 100;"
                ).fetchdf()
                audit_df = conn.execute(
                    "SELECT event_timestamp, branch, event_type, actor, user_query, execution_status "
                    "FROM audit_logs ORDER BY event_timestamp DESC LIMIT 200;"
                ).fetchdf()
            sheets["Upload_History"] = hist_df
            sheets["Audit_Logs"] = audit_df

        ordered_sheets = {"Executive_Summary": sheets.pop("Executive_Summary")}
        ordered_sheets.update(sheets)
        dl_name = f"{clean_branch}_reports.xlsx" if clean_branch else "erp_all_reports.xlsx"
        return _sheets_to_excel_response(ordered_sheets, dl_name)

    @app.post("/api/upload-excel")
    async def upload_excel(
        file: UploadFile = File(...),
        branch: str = Form(DEFAULT_BRANCH),
        department: str = Form("auto"),
        table_name: str = Form("auto"),
        primary_key_col: str = Form("auto"),
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        try:
            clean_branch = normalize_branch(branch)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        original_name = Path(file.filename or "upload.xlsx").name
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file type '{suffix}'. Allowed: .xlsx, .xls, .csv",
            )

        target_dir = _upload_subdir(
            original_name if department == "auto" else department,
            app.state.uploads_dir,
            branch=clean_branch,
        )
        ts_prefix = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        saved_path = target_dir / f"{ts_prefix}_{original_name}"

        contents = await file.read()
        if not contents:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )
        saved_path.write_bytes(contents)

        try:
            result = app.state.etl_engine.ingest_file(
                file_path=saved_path,
                table_name=table_name,
                department=department,
                primary_key_col=primary_key_col,
                uploaded_by=current_user.username,
                branch=clean_branch,
            )
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        return {
            "batch_id": result.batch_id,
            "branch": result.branch,
            "branch_name": get_branch_display_name(result.branch),
            "table_name": result.table_name,
            "department": result.department,
            "file_name": original_name,
            "saved_path": str(saved_path),
            "primary_key_col": result.primary_key_col,
            "rows_total": result.rows_total,
            "rows_inserted": result.rows_inserted,
            "rows_updated": result.rows_updated,
            "added_columns": result.added_columns,
            "missing_columns": result.missing_columns,
            "warnings": result.warnings,
            "status": result.status,
        }

    @app.get("/api/upload-history")
    def get_upload_history(
        limit: int = 100,
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        clean_branch = normalize_branch(branch) if branch is not None else None
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT batch_id, COALESCE(branch, 'alfa_cotec_erp'), table_name, department, file_name, primary_key_col,
                           rows_inserted, rows_updated, status, uploaded_by, upload_timestamp
                    FROM upload_history
                    WHERE branch = ?
                      AND status != 'SUPERSEDED'
                    ORDER BY upload_timestamp DESC
                    LIMIT ?;
                    """,
                    [clean_branch, limit],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT batch_id, COALESCE(branch, 'alfa_cotec_erp'), table_name, department, file_name, primary_key_col,
                           rows_inserted, rows_updated, status, uploaded_by, upload_timestamp
                    FROM upload_history
                    WHERE status != 'SUPERSEDED'
                    ORDER BY upload_timestamp DESC
                    LIMIT ?;
                    """,
                    [limit],
                ).fetchall()

        history = [
            {
                "batch_id": r[0],
                "branch": str(r[1]),
                "branch_name": get_branch_display_name(str(r[1])),
                "table_name": r[2],
                "department": r[3],
                "file_name": r[4],
                "primary_key_col": r[5],
                "rows_inserted": r[6],
                "rows_updated": r[7],
                "status": r[8],
                "uploaded_by": r[9],
                "upload_timestamp": _json_safe(r[10]),
            }
            for r in rows
        ]
        return {"branch": clean_branch, "history": history}

    @app.post("/api/rollback/{batch_id}")
    def rollback_upload_batch(
        batch_id: str,
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        if str(batch_id).startswith("ora_"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Oracle synced datasets cannot be rolled back manually — use Sync Now instead.",
            )
        try:
            rb = app.state.etl_engine.rollback_batch(
                batch_id=batch_id,
                rolled_back_by=current_user.username,
            )
        except ValueError as exc:
            msg = str(exc)
            code = (
                status.HTTP_404_NOT_FOUND
                if "not found" in msg.lower()
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(status_code=code, detail=msg) from exc

        return {
            "batch_id": rb.batch_id,
            "branch": rb.branch,
            "table_name": rb.table_name,
            "rows_deleted": rb.rows_deleted,
            "rows_restored": rb.rows_restored,
            "status": rb.status,
        }

    @app.post("/api/chat")
    def chat_with_portfolio(payload: ChatRequest) -> dict[str, Any]:
        """Public AI Portfolio Chatbot endpoint (English, Hinglish, Hindi)."""
        res = app.state.portfolio_chat.ask(
            question=payload.question,
            history=payload.history,
        )
        return {
            "bot_name": PORTFOLIO_DATA["profile"]["chatbot_name"],
            "answer": res.answer,
            "speech_text": res.speech_text or res.answer,
            "data": res.rows,
            "columns": res.columns,
            "detected_language": res.detected_language,
            "latency_ms": res.latency_ms,
            "error": res.error,
            "llm_provider": app.state.portfolio_chat.llm_provider,
        }

    @app.post("/api/chat/feedback")
    def submit_chat_feedback(
        payload: ChatFeedbackRequest,
        current_user: UserContext = Depends(require_chatbot_access),
    ) -> dict[str, Any]:
        """Record user thumbs-up/down feedback to reinforce or flag learned Q&A memory."""
        clean_branch = require_branch_access(current_user, payload.branch) if payload.branch is not None else None
        return app.state.chat_engine.record_feedback(
            question=payload.question,
            memory_id=payload.memory_id,
            is_helpful=payload.is_helpful,
            correction_note=payload.correction_note,
            actor=current_user.username,
            branch=clean_branch,
        )

    @app.get("/api/admin/learning")
    def get_learning_center(
        limit: int = 25,
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        """Return learned Q&A patterns, glossary rules, and flagged unseen queries for Admin."""
        clean_branch = normalize_branch(branch) if branch is not None else None
        return app.state.chat_engine.get_learning_summary(limit=limit, branch=clean_branch)

    @app.post("/api/admin/learning/teach-qa")
    def admin_teach_qa(
        payload: TeachQARequest,
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        """Validate, dry-run, and save an Admin-taught Question -> SQL rule."""
        clean_branch = normalize_branch(payload.branch) if payload.branch is not None else None
        allowed_tables = get_allowed_tables(current_user.role, app.state.db_path, branch=clean_branch)
        try:
            return app.state.chat_engine.teach_qa_pair(
                question=payload.question,
                sql_query=payload.sql_query,
                actor=current_user.username,
                allowed_tables=allowed_tables,
                branch=clean_branch,
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.post("/api/admin/learning/glossary")
    def admin_add_glossary(
        payload: TeachGlossaryRequest,
        current_user: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        """Save or update a business term / synonym rule."""
        clean_branch = normalize_branch(payload.branch) if payload.branch is not None else None
        try:
            return app.state.chat_engine.add_glossary_rule(
                term=payload.term,
                meaning=payload.meaning,
                target_table=payload.target_table,
                target_column=payload.target_column,
                replace_phrase=payload.replace_phrase,
                created_by=current_user.username,
                branch=clean_branch,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.delete("/api/admin/learning/glossary/{rule_id}")
    def admin_delete_glossary(
        rule_id: int,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        if not app.state.chat_engine.delete_glossary_rule(rule_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Glossary rule not found.")
        return {"status": "deleted", "rule_id": rule_id}

    @app.delete("/api/admin/learning/qa/{memory_id}")
    def admin_delete_learned_qa(
        memory_id: int,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        if not app.state.chat_engine.delete_learned_qa(memory_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learned Q&A entry not found.")
        return {"status": "deleted", "memory_id": memory_id}

    @app.post("/api/tts")
    async def synthesize_speech(payload: TTSRequest) -> StreamingResponse:
        """Synthesize natural Indian neural audio via edge-tts (Madhur/Swara/Prabhat/Neerja)."""
        voice_map = {
            ("hi-in", "male"): "hi-IN-MadhurNeural",
            ("hi-in", "female"): "hi-IN-SwaraNeural",
            ("en-in", "male"): "en-IN-PrabhatNeural",
            ("en-in", "female"): "en-IN-NeerjaNeural",
        }
        lang_key = "hi-in" if payload.lang.lower().startswith("hi") else "en-in"
        gender_key = "female" if payload.gender.lower() == "female" else "male"
        voice_name = voice_map[(lang_key, gender_key)]
        raw_rate = (payload.rate or "").strip()
        tts_rate = raw_rate if re.fullmatch(r"[+-](?:[0-4]?\d|50)%", raw_rate) else "+12%"
        clean_text = payload.text.strip()
        cache_key = (voice_name, tts_rate, clean_text)

        cached_audio = tts_cache.get(cache_key)
        if cached_audio is not None:
            tts_cache.move_to_end(cache_key)
            return StreamingResponse(io.BytesIO(cached_audio), media_type="audio/mpeg")

        audio_buf = io.BytesIO()
        try:
            communicate = edge_tts.Communicate(clean_text, voice=voice_name, rate=tts_rate)
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    audio_buf.write(chunk["data"])
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Neural TTS unavailable: {exc}",
            ) from exc

        if audio_buf.tell() == 0:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Neural TTS returned empty audio.",
            )
        audio_bytes = audio_buf.getvalue()
        tts_cache[cache_key] = audio_bytes
        if len(tts_cache) > 96:
            tts_cache.popitem(last=False)
        return StreamingResponse(io.BytesIO(audio_bytes), media_type="audio/mpeg")

    @app.get("/api/admin/question-analytics")
    def get_question_analytics(
        limit: int = 10,
        branch: str | None = None,
        _admin: UserContext = Depends(require_admin),
    ) -> dict[str, Any]:
        """Return staff chatbot usage, top questions, and off-topic/blocked logs for Admin."""
        safe_limit = max(1, min(limit, 50))
        clean_branch = normalize_branch(branch) if branch is not None else None
        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                rows = conn.execute(
                    """
                    SELECT event_type, actor, user_query, execution_status, details, event_timestamp
                    FROM audit_logs
                    WHERE event_type LIKE 'CHAT_QUERY%' AND branch = ?
                    ORDER BY event_timestamp DESC
                    LIMIT 500;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT event_type, actor, user_query, execution_status, details, event_timestamp
                    FROM audit_logs
                    WHERE event_type LIKE 'CHAT_QUERY%'
                    ORDER BY event_timestamp DESC
                    LIMIT 500;
                    """
                ).fetchall()

        total_queries = len(rows)
        conversational_count = 0
        out_of_scope_count = 0
        blocked_or_failed = 0
        latencies: list[float] = []
        lang_counts = {"english": 0, "hinglish": 0, "hindi_devanagari": 0, "other": 0}
        question_freq: dict[str, dict[str, Any]] = {}
        recent_flagged: list[dict[str, Any]] = []

        for event_type, actor, user_query, exec_status, details_raw, created_at in rows:
            details: dict[str, Any] = {}
            if details_raw:
                try:
                    details = json.loads(details_raw)
                except Exception:
                    details = {}

            if isinstance(details.get("latency_ms"), (int, float)):
                latencies.append(float(details["latency_ms"]))

            lang_val = details.get("language")
            if lang_val in lang_counts:
                lang_counts[lang_val] += 1
            elif lang_val:
                lang_counts["other"] += 1

            is_conv = bool(details.get("conversational"))
            is_oos = bool(details.get("out_of_scope"))
            if is_conv:
                conversational_count += 1
            if is_oos:
                out_of_scope_count += 1
            if exec_status in {"BLOCKED", "FAILED"}:
                blocked_or_failed += 1

            q_str = (user_query or "").strip()
            if q_str and not is_conv:
                q_key = q_str.lower()
                if q_key not in question_freq:
                    question_freq[q_key] = {
                        "question": q_str,
                        "count": 0,
                        "out_of_scope": is_oos,
                        "last_asked": _json_safe(created_at),
                    }
                question_freq[q_key]["count"] += 1

            if (is_oos or exec_status in {"BLOCKED", "FAILED"}) and len(recent_flagged) < safe_limit:
                recent_flagged.append(
                    {
                        "question": q_str,
                        "actor": actor,
                        "reason": "Off-topic / Not in Excel" if is_oos else exec_status,
                        "timestamp": _json_safe(created_at),
                    }
                )

        top_questions = sorted(
            question_freq.values(),
            key=lambda x: x["count"],
            reverse=True,
        )[:safe_limit]

        data_queries = max(0, total_queries - conversational_count - out_of_scope_count - blocked_or_failed)
        avg_latency_ms = round(sum(latencies) / len(latencies), 1) if latencies else 0.0

        return {
            "total_queries": total_queries,
            "data_queries": data_queries,
            "conversational_queries": conversational_count,
            "out_of_scope_queries": out_of_scope_count,
            "blocked_or_failed": blocked_or_failed,
            "avg_latency_ms": avg_latency_ms,
            "language_breakdown": lang_counts,
            "top_questions": top_questions,
            "recent_flagged": recent_flagged,
        }

    @app.get("/api/dashboard-kpis")
    def get_dashboard_kpis(
        start_date: str | None = None,
        end_date: str | None = None,
        month: str | None = None,
        inv_type: str | None = None,
        unitcode: str | None = None,
        branch: str | None = None,
        current_user: UserContext = Depends(require_dashboard_access),
    ) -> dict[str, Any]:
        if start_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_date):
            raise HTTPException(status_code=400, detail="Invalid start_date format (expected YYYY-MM-DD).")
        if end_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_date):
            raise HTTPException(status_code=400, detail="Invalid end_date format (expected YYYY-MM-DD).")
        parsed_month: tuple[int | None, int] | None = None
        if month and month.strip() and month.strip().upper() != "ALL":
            parsed_month = ChatEngine.parse_month_query(month)
            if parsed_month is None:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid month filter (expected e.g. 'April', 'May 2026', or '2026-05').",
                )

        clean_branch = require_branch_access(current_user, branch) if branch is not None else None
        allowed_keys = set(get_allowed_dataset_keys(current_user, app.state.db_path))
        total_records = 0
        latest_sync: datetime | None = None
        table_kpis: list[dict[str, Any]] = []

        with duckdb_connection(app.state.db_path, read_only=True) as conn:
            if clean_branch is not None:
                reg_rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    WHERE branch = ?
                    ORDER BY department, table_name;
                    """,
                    [clean_branch],
                ).fetchall()
            else:
                reg_rows = conn.execute(
                    """
                    SELECT branch, table_name, physical_table, department, primary_key_col, column_schema_json, last_updated
                    FROM dataset_registry
                    ORDER BY branch, department, table_name;
                    """
                ).fetchall()

            for br, table_name, physical_table, department, pk_col, col_json, last_updated in reg_rows:
                br_str = str(br)
                if f"{br_str}.{table_name}" not in allowed_keys:
                    continue

                q_tbl = quote_table_ref(str(physical_table or make_physical_table(br_str, str(table_name))))
                hidden_map = current_user.hidden_columns_for_branch(br_str)
                blocked_cols = hidden_map.get(table_name.lower(), set())
                raw_columns = json.loads(col_json) if col_json else []
                columns = [
                    c for c in raw_columns
                    if str(c.get("column_name", "")).lower() not in blocked_cols
                ]
                visible_pk = pk_col if (not pk_col or str(pk_col).lower() not in blocked_cols) else None
                col_names_set = {c["column_name"] for c in columns}

                date_col = next(
                    (
                        c["column_name"]
                        for c in columns
                        if c["data_type"] in {"DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"}
                        and not c["column_name"].startswith("_")
                    ),
                    None,
                )

                # Collect available filter options before applying user filters
                available_filters: dict[str, Any] = {
                    "min_date": None,
                    "max_date": None,
                    "months": [],
                    "inv_types": [],
                    "unitcodes": [],
                }
                if date_col:
                    q_dt_opt = _quote_ident(date_col)
                    rng = conn.execute(
                        f"SELECT CAST(MIN({q_dt_opt}) AS DATE), CAST(MAX({q_dt_opt}) AS DATE) FROM {q_tbl};"
                    ).fetchone()
                    if rng and rng[0] and rng[1]:
                        available_filters["min_date"] = str(rng[0])[:10]
                        available_filters["max_date"] = str(rng[1])[:10]
                    month_rows = conn.execute(
                        f"""
                        SELECT STRFTIME(CAST({q_dt_opt} AS DATE), '%Y-%m') AS ym,
                               STRFTIME(CAST({q_dt_opt} AS DATE), '%B %Y') AS label,
                               STRFTIME(CAST({q_dt_opt} AS DATE), '%b %Y') AS short_label,
                               COUNT(*) AS cnt
                        FROM {q_tbl}
                        WHERE {q_dt_opt} IS NOT NULL
                        GROUP BY 1, 2, 3
                        ORDER BY 1 ASC;
                        """
                    ).fetchall()
                    month_items: list[dict[str, Any]] = []
                    for ym_val, m_label, m_short, m_cnt in month_rows:
                        if not ym_val:
                            continue
                        yr_i, mo_i = int(str(ym_val)[:4]), int(str(ym_val)[5:7])
                        last_day = calendar.monthrange(yr_i, mo_i)[1]
                        month_items.append(
                            {
                                "value": str(ym_val),
                                "label": str(m_label or ym_val),
                                "short_label": str(m_short or ym_val),
                                "start_date": f"{ym_val}-01",
                                "end_date": f"{ym_val}-{last_day:02d}",
                                "records": int(m_cnt or 0),
                            }
                        )
                    available_filters["months"] = month_items
                if "inv_type" in col_names_set:
                    available_filters["inv_types"] = [
                        str(r[0])
                        for r in conn.execute(
                            f"SELECT DISTINCT inv_type FROM {q_tbl} WHERE inv_type IS NOT NULL ORDER BY 1 LIMIT 20;"
                        ).fetchall()
                    ]
                if "unitcode" in col_names_set:
                    available_filters["unitcodes"] = [
                        str(r[0])
                        for r in conn.execute(
                            f"SELECT DISTINCT unitcode FROM {q_tbl} WHERE unitcode IS NOT NULL ORDER BY 1 LIMIT 20;"
                        ).fetchall()
                    ]

                where_parts: list[str] = []
                params: list[Any] = []
                if date_col and start_date:
                    where_parts.append(f"CAST({_quote_ident(date_col)} AS DATE) >= CAST(? AS DATE)")
                    params.append(start_date)
                if date_col and end_date:
                    where_parts.append(f"CAST({_quote_ident(date_col)} AS DATE) <= CAST(? AS DATE)")
                    params.append(end_date)
                if date_col and parsed_month is not None:
                    p_yr, p_mon = parsed_month
                    q_dt_f = _quote_ident(date_col)
                    if p_yr is not None:
                        where_parts.append(f"YEAR(CAST({q_dt_f} AS DATE)) = ?")
                        params.append(p_yr)
                    where_parts.append(f"MONTH(CAST({q_dt_f} AS DATE)) = ?")
                    params.append(p_mon)
                if inv_type and inv_type != "ALL" and "inv_type" in col_names_set:
                    where_parts.append("UPPER(COALESCE(inv_type, '')) = ?")
                    params.append(inv_type.upper())
                if unitcode and unitcode != "ALL" and "unitcode" in col_names_set:
                    where_parts.append("UPPER(COALESCE(unitcode, '')) = ?")
                    params.append(unitcode.upper())

                where_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ""
                and_sql = f" AND {' AND '.join(where_parts)}" if where_parts else ""

                row_count_res = conn.execute(f"SELECT COUNT(*) FROM {q_tbl}{where_sql};", params).fetchone()
                row_count = int(row_count_res[0]) if row_count_res else 0
                total_records += row_count

                if isinstance(last_updated, datetime):
                    if latest_sync is None or last_updated > latest_sync:
                        latest_sync = last_updated

                numeric_summaries: list[dict[str, Any]] = []
                categorical_breakdowns: list[dict[str, Any]] = []
                time_series: list[dict[str, Any]] = []
                top_entities: list[dict[str, Any]] = []
                period_comparison: dict[str, Any] | None = None
                extra_metrics: dict[str, Any] = {}

                all_numeric_cols = [
                    c["column_name"]
                    for c in columns
                    if c["data_type"] in {"BIGINT", "INTEGER", "DOUBLE", "FLOAT", "DECIMAL"}
                    and not c["column_name"].startswith("_")
                    and c["column_name"] != visible_pk
                ]
                skip_metric_hints = ("inv_no", "srno", "s_no", "crdays", "fycode", "year", "code", "id")

                def _metric_rank(col_name: str) -> tuple[int, str]:
                    cl = col_name.lower()
                    if cl in {"amount", "total_sale", "sale_amount", "net_amount", "value"}:
                        return (0, cl)
                    if any(k in cl for k in ("amount", "sale", "revenue", "total")):
                        if "grand" in cl or "sub" in cl:
                            return (2, cl)
                        return (1, cl)
                    if any(k in cl for k in ("gst", "tax", "qty", "quantity", "stock", "cost", "value")):
                        return (3, cl)
                    if any(h in cl for h in skip_metric_hints):
                        return (9, cl)
                    return (5, cl)

                ranked_numeric = sorted(all_numeric_cols, key=_metric_rank)
                numeric_cols = ranked_numeric[:4]
                primary_metric_col = ranked_numeric[0] if ranked_numeric else None

                for ncol in numeric_cols:
                    q_col = _quote_ident(ncol)
                    agg = conn.execute(
                        f"""
                        SELECT
                            COALESCE(SUM({q_col}), 0),
                            COALESCE(AVG({q_col}), 0),
                            MIN({q_col}),
                            MAX({q_col})
                        FROM {q_tbl}{where_sql};
                        """,
                        params,
                    ).fetchone()
                    if agg:
                        numeric_summaries.append(
                            {
                                "column": ncol,
                                "sum": round(float(agg[0]), 2),
                                "avg": round(float(agg[1]), 2),
                                "min": _json_safe(agg[2]),
                                "max": _json_safe(agg[3]),
                            }
                        )

                # GST / Tax breakdown if available
                tax_cols = [
                    c for c in all_numeric_cols
                    if any(t in c.lower() for t in ("cgst", "sgst", "igst", "gst", "tax"))
                ]
                if tax_cols:
                    tax_sums: dict[str, float] = {}
                    for tc in tax_cols[:4]:
                        val = conn.execute(f"SELECT COALESCE(SUM({_quote_ident(tc)}), 0) FROM {q_tbl}{where_sql};", params).fetchone()
                        tax_sums[tc] = round(float(val[0]) if val else 0.0, 2)
                    extra_metrics["tax_breakdown"] = tax_sums
                    extra_metrics["total_tax"] = round(sum(tax_sums.values()), 2)

                # Quantity & unique dimension counts
                qty_col = next((c for c in all_numeric_cols if "qty" in c.lower() or "quantity" in c.lower()), None)
                if qty_col:
                    q_val = conn.execute(f"SELECT COALESCE(SUM({_quote_ident(qty_col)}), 0) FROM {q_tbl}{where_sql};", params).fetchone()
                    extra_metrics["total_quantity"] = round(float(q_val[0]) if q_val else 0.0, 2)

                dim_candidates = [
                    c["column_name"]
                    for c in columns
                    if not c["column_name"].startswith("_")
                ]
                for key, hints in (
                    ("unique_parties", ("partyname", "party_name", "partycode", "party", "customer", "vendor")),
                    ("unique_items", ("itemname", "item_name", "itemcode", "item", "product")),
                    ("unique_invoices", ("invoicecode", "invoice_no", "bill_no", "po_number", "ag_po")),
                ):
                    match_col = next((c for c in dim_candidates if any(h in c.lower() for h in hints)), None)
                    if match_col:
                        cnt_val = conn.execute(
                            f"SELECT COUNT(DISTINCT {_quote_ident(match_col)}) FROM {q_tbl} WHERE {_quote_ident(match_col)} IS NOT NULL{and_sql};",
                            params,
                        ).fetchone()
                        extra_metrics[key] = int(cnt_val[0]) if cnt_val else 0

                # Daily/Date Time-Series Trend (latest 60 active dates in chronological order) & Latest vs Previous comparison
                if date_col and primary_metric_col:
                    q_dt = _quote_ident(date_col)
                    q_val = _quote_ident(primary_metric_col)
                    ts_rows = conn.execute(
                        f"""
                        SELECT CAST({q_dt} AS DATE) AS dt,
                               ROUND(SUM(COALESCE({q_val}, 0)), 2) AS total_val,
                               COUNT(*) AS cnt
                        FROM {q_tbl}
                        WHERE {q_dt} IS NOT NULL{and_sql}
                        GROUP BY 1
                        ORDER BY 1 DESC
                        LIMIT 60;
                        """,
                        params,
                    ).fetchall()
                    time_series = [
                        {
                            "date": str(r[0])[:10],
                            "value": round(float(r[1] or 0), 2),
                            "records": int(r[2] or 0),
                        }
                        for r in reversed(ts_rows)
                    ]
                    if len(time_series) >= 2:
                        latest_pt = time_series[-1]
                        prev_pt = time_series[-2]
                        pct = (
                            round(((latest_pt["value"] - prev_pt["value"]) / prev_pt["value"]) * 100, 1)
                            if prev_pt["value"] > 0
                            else 0.0
                        )
                        period_comparison = {
                            "metric": primary_metric_col,
                            "latest_date": latest_pt["date"],
                            "latest_value": latest_pt["value"],
                            "latest_records": latest_pt["records"],
                            "prev_date": prev_pt["date"],
                            "prev_value": prev_pt["value"],
                            "change_pct": pct,
                        }

                # Top Contributors (Party / Customer / Vendor / Item)
                varchar_cols = [
                    c["column_name"]
                    for c in columns
                    if c["data_type"] == "VARCHAR"
                    and not c["column_name"].startswith("_")
                    and c["column_name"] != visible_pk
                ]
                entity_col = next(
                    (
                        c for c in varchar_cols
                        if any(h in c.lower() for h in ("party", "customer", "vendor", "supplier", "item", "category"))
                    ),
                    varchar_cols[0] if varchar_cols else None,
                )
                if entity_col and primary_metric_col:
                    q_ent = _quote_ident(entity_col)
                    q_val = _quote_ident(primary_metric_col)
                    top_rows = conn.execute(
                        f"""
                        SELECT COALESCE({q_ent}, 'Unknown') AS name,
                               ROUND(SUM(COALESCE({q_val}, 0)), 2) AS total_val,
                               COUNT(*) AS cnt
                        FROM {q_tbl}
                        WHERE {q_ent} IS NOT NULL AND TRIM(CAST({q_ent} AS VARCHAR)) != ''{and_sql}
                        GROUP BY 1
                        ORDER BY total_val DESC
                        LIMIT 6;
                        """,
                        params,
                    ).fetchall()
                    top_entities = [
                        {
                            "column": entity_col,
                            "name": str(r[0]),
                            "value": round(float(r[1] or 0), 2),
                            "records": int(r[2] or 0),
                        }
                        for r in top_rows
                    ]

                # Dynamic Business Alert Strip
                alerts: list[dict[str, str]] = []
                if period_comparison:
                    chg = period_comparison["change_pct"]
                    if chg <= -15:
                        alerts.append(
                            {
                                "level": "warning",
                                "title": f"Latest Day Dip ({chg}%)",
                                "message": f"{period_comparison['latest_date']} dropped vs {period_comparison['prev_date']} — review dispatch/orders.",
                            }
                        )
                    elif chg >= 15:
                        alerts.append(
                            {
                                "level": "success",
                                "title": f"Daily Surge (+{chg}%)",
                                "message": f"{period_comparison['latest_date']} jumped above {period_comparison['prev_date']}.",
                            }
                        )
                if top_entities and numeric_summaries and numeric_summaries[0]["sum"] > 0:
                    top1 = top_entities[0]
                    share_pct = round((top1["value"] / numeric_summaries[0]["sum"]) * 100, 1)
                    if share_pct >= 20:
                        alerts.append(
                            {
                                "level": "info",
                                "title": f"Top Contributor Share ({share_pct}%)",
                                "message": f"{top1['name']} drives {share_pct}% of current {primary_metric_col or 'total'}.",
                            }
                        )
                if "crdays" in col_names_set and entity_col:
                    hi_cr = conn.execute(
                        f"""
                        SELECT { _quote_ident(entity_col) }, ROUND(AVG(COALESCE(crdays, 0)), 1) AS avg_cr
                        FROM {q_tbl}
                        WHERE crdays IS NOT NULL{and_sql}
                        GROUP BY 1
                        HAVING AVG(COALESCE(crdays, 0)) >= 45
                        ORDER BY avg_cr DESC
                        LIMIT 1;
                        """,
                        params,
                    ).fetchone()
                    if hi_cr:
                        alerts.append(
                            {
                                "level": "warning",
                                "title": f"High Credit Days ({hi_cr[1]}d)",
                                "message": f"{hi_cr[0]} carries {hi_cr[1]} average credit days — monitor collections.",
                            }
                        )

                # Categorical Breakdowns (prefer 2..25 distinct values over single-value codes like fycode)
                def _cat_priority(col_name: str) -> tuple[int, str]:
                    cl = col_name.lower()
                    if any(h in cl for h in ("type", "status", "unit", "dept", "department", "category", "mode")):
                        return (0, cl)
                    if "fy" in cl or "code" in cl:
                        return (2, cl)
                    return (1, cl)

                for vcol in sorted(varchar_cols, key=_cat_priority):
                    if len(categorical_breakdowns) >= 2:
                        break
                    q_col = _quote_ident(vcol)
                    distinct_res = conn.execute(
                        f"SELECT COUNT(DISTINCT {q_col}) FROM {q_tbl} WHERE {q_col} IS NOT NULL;"
                    ).fetchone()
                    distinct_cnt = int(distinct_res[0]) if distinct_res else 0
                    if 2 <= distinct_cnt <= 25 or (distinct_cnt == 1 and len(varchar_cols) <= 2):
                        grp_rows = conn.execute(
                            f"""
                            SELECT COALESCE({q_col}, 'Unknown') AS label, COUNT(*) AS cnt
                            FROM {q_tbl}{where_sql}
                            GROUP BY 1
                            ORDER BY cnt DESC
                            LIMIT 8;
                            """,
                            params,
                        ).fetchall()
                        categorical_breakdowns.append(
                            {
                                "column": vcol,
                                "items": [
                                    {"label": str(gr[0]), "count": int(gr[1])}
                                    for gr in grp_rows
                                ],
                            }
                        )

                table_kpis.append(
                    {
                        "branch": br_str,
                        "branch_name": get_branch_display_name(br_str),
                        "table_name": table_name,
                        "department": department,
                        "primary_key_col": visible_pk,
                        "row_count": row_count,
                        "last_updated": _json_safe(last_updated),
                        "primary_metric": primary_metric_col,
                        "numeric_summaries": numeric_summaries,
                        "categorical_breakdowns": categorical_breakdowns,
                        "time_series": time_series,
                        "top_entities": top_entities,
                        "period_comparison": period_comparison,
                        "extra_metrics": extra_metrics,
                        "available_filters": available_filters,
                        "alerts": alerts,
                    }
                )

        return {
            "role": current_user.role,
            "branch": clean_branch,
            "branch_name": get_branch_display_name(clean_branch) if clean_branch else None,
            "total_tables": len(table_kpis),
            "total_records": total_records,
            "last_sync_timestamp": _json_safe(latest_sync),
            "tables": table_kpis,
        }

    @app.post("/api/export-excel")
    def export_excel(
        payload: ExportExcelRequest,
        _current_user: UserContext = Depends(require_admin),
    ) -> StreamingResponse:
        if payload.data:
            df = pd.DataFrame(payload.data)
            if payload.columns:
                ordered = [c for c in payload.columns if c in df.columns]
                remaining = [c for c in df.columns if c not in ordered]
                df = df[ordered + remaining]
        else:
            df = pd.DataFrame(columns=payload.columns)

        return _sheets_to_excel_response({payload.sheet_name or "ERP_Export": df}, "erp_export.xlsx")

    return app


app = create_app()