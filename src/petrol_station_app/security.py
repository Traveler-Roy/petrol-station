"""站长 PIN、短时授权、本机管理重置与安全审计（仅标准库实现）。

- PIN 以 PBKDF2-HMAC-SHA256（随机盐、固定迭代数）存储，绝不落明文；
- 连续 MAX_FAILURES 次输错锁定 LOCK_DURATION_SECONDS 秒；
- 验证成功签发进程内短时授权 token（TOKEN_TTL_SECONDS 秒），
  绑定站点与 credential_version：超时、切换站点、重置 PIN、主动撤销或进程重启后失效；
- 本机管理 token 由启动器管理模式签发，只在内存中，不落盘、不写日志、一次性；
- 审计只记录时间/操作者/站点/客户业务 ID/动作/结果，不含手机号、PIN 或自由文本。
"""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from typing import Any

from . import storage


PIN_PATTERN = re.compile(r"[0-9]{6}")
PBKDF2_ITERATIONS = 100_000
MAX_FAILURES = 5
LOCK_DURATION_SECONDS = 15 * 60
TOKEN_TTL_SECONDS = 5 * 60
AUDIT_RETENTION_DAYS = 365
_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60

_MISSING_TOKENS = {"", "-", "nan", "NaN", "None", "0", "0.0"}


class SecurityError(Exception):
    """安全操作失败的基类。"""


class PinFormatError(SecurityError, ValueError):
    """PIN 格式不符合要求。"""


class PinAlreadyConfiguredError(SecurityError):
    """PIN 已设置，不能重复初始化。"""


class PinNotConfiguredError(SecurityError):
    """尚未设置 PIN。"""


class PinInvalidError(SecurityError):
    """PIN 错误。"""

    def __init__(self, remaining_attempts: int):
        super().__init__(f"PIN 错误，还可尝试 {remaining_attempts} 次。")
        self.remaining_attempts = remaining_attempts


class PinLockedError(SecurityError):
    """连续输错触发临时锁定。"""

    def __init__(self, locked_until: str):
        super().__init__(f"连续输错次数过多，已锁定至 {locked_until}。")
        self.locked_until = locked_until


class AdminTokenError(SecurityError):
    """本机管理 token 无效或已使用。"""


class StationConfirmationError(SecurityError, ValueError):
    """管理重置时站点名确认不匹配。"""


def _now() -> float:
    return time.time()


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _audit_timestamp() -> str:
    return datetime.now().isoformat(timespec="microseconds")


# ---------------------------------------------------------------------------
# 进程内授权 token（不落盘：进程重启即全部失效）

class _AuthorizationStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[str, dict[str, Any]] = {}

    def issue(self, station_name: str, credential_version: int) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._tokens[token] = {
                "station_name": station_name,
                "credential_version": credential_version,
                "expires_at": _now() + TOKEN_TTL_SECONDS,
            }
        return token

    def validate(self, token: str, station_name: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._tokens.get(token)
            if entry is None:
                return None
            if entry["expires_at"] <= _now():
                self._tokens.pop(token, None)
                return None
            if entry["station_name"] != station_name:
                return None
            return dict(entry)

    def revoke(self, token: str) -> bool:
        with self._lock:
            return self._tokens.pop(token, None) is not None

    def revoke_all(self) -> None:
        with self._lock:
            self._tokens.clear()


_AUTHORIZATIONS = _AuthorizationStore()


class _LocalAdminToken:
    """一次性本机管理 token：仅存内存哈希，校验成功后立即失效。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._digest: str | None = None

    def issue(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return token

    def validate(self, token: str) -> bool:
        if not token:
            return False
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock:
            return self._digest is not None and hmac.compare_digest(self._digest, digest)

    def consume(self) -> None:
        with self._lock:
            self._digest = None


_LOCAL_ADMIN = _LocalAdminToken()

_last_cleanup_check = 0.0


def clear_in_memory_state() -> None:
    """清空进程内授权与管理 token（测试与服务重启语义）。"""
    global _last_cleanup_check
    _AUTHORIZATIONS.revoke_all()
    _LOCAL_ADMIN.consume()
    _last_cleanup_check = 0.0


# ---------------------------------------------------------------------------
# 安全审计

def record_audit(
    actor: str,
    station_name: str,
    action: str,
    result: str,
    customer_business_id: str | None = None,
) -> None:
    """写入安全审计；只接受固定字段，不允许自由文本 detail。"""
    global _last_cleanup_check
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        connection.execute(
            """
            INSERT INTO security_audit_events(created_at, actor, station_name, customer_business_id, action, result)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                _audit_timestamp(),
                str(actor),
                str(station_name or ""),
                str(customer_business_id or ""),
                str(action),
                str(result),
            ),
        )
    if _now() - _last_cleanup_check > _CLEANUP_INTERVAL_SECONDS:
        cleanup_audit_retention()


def audit_events(limit: int = 500) -> list[dict[str, Any]]:
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        rows = connection.execute(
            """
            SELECT id, created_at, actor, station_name, customer_business_id, action, result
            FROM security_audit_events ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def cleanup_audit_retention() -> int:
    """删除超过保留期（365 天）的审计事件，返回删除条数。"""
    global _last_cleanup_check
    _last_cleanup_check = _now()
    cutoff = (datetime.now() - timedelta(days=AUDIT_RETENTION_DAYS)).isoformat(timespec="microseconds")
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        cursor = connection.execute("DELETE FROM security_audit_events WHERE created_at < ?", (cutoff,))
        return int(cursor.rowcount or 0)


# ---------------------------------------------------------------------------
# PIN 凭据

def _credential_row(connection) -> dict[str, Any] | None:
    row = connection.execute("SELECT * FROM station_pin_credentials WHERE id = 1").fetchone()
    return dict(row) if row else None


def _hash_pin(pin: str, salt_hex: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), bytes.fromhex(salt_hex), iterations
    ).hex()


def pin_status() -> dict[str, Any]:
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        row = _credential_row(connection)
    configured = bool(row and row["pin_hash"])
    locked_until = str(row["locked_until"]) if row else ""
    locked = bool(locked_until and locked_until > _now_text())
    return {
        "configured": configured,
        "locked": locked,
        "locked_until": locked_until if locked else "",
        "max_failures": MAX_FAILURES,
        "token_ttl_seconds": TOKEN_TTL_SECONDS,
    }


def setup_pin(pin: str, station_name: str, actor: str = "station_manager") -> None:
    pin = str(pin or "").strip()
    if not PIN_PATTERN.fullmatch(pin):
        raise PinFormatError("PIN 必须是 6 位数字。")
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        row = _credential_row(connection)
        if row and row["pin_hash"]:
            raise PinAlreadyConfiguredError("PIN 已设置；忘记 PIN 请走本机管理员重置流程。")
        now = _now_text()
        salt = secrets.token_hex(16)
        version = int(row["credential_version"]) if row else 1
        connection.execute(
            """
            INSERT INTO station_pin_credentials(
                id, pin_hash, salt, iterations, failed_attempts, locked_until,
                credential_version, created_at, updated_at
            ) VALUES (1, ?, ?, ?, 0, '', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                pin_hash = excluded.pin_hash,
                salt = excluded.salt,
                iterations = excluded.iterations,
                failed_attempts = 0,
                locked_until = '',
                updated_at = excluded.updated_at
            """,
            (_hash_pin(pin, salt, PBKDF2_ITERATIONS), salt, PBKDF2_ITERATIONS, version, now, now),
        )
    record_audit(actor=actor, station_name=station_name, action="pin_setup", result="success")


def verify_pin(pin: str, station_name: str) -> dict[str, Any]:
    pin = str(pin or "").strip()
    storage.ensure_runtime_dirs()
    # 先在事务内确定结果并更新计数/锁定，事务外再写审计，避免嵌套连接写锁冲突。
    result = ""
    failure: SecurityError | None = None
    version = 0
    with storage.connect() as connection:
        row = _credential_row(connection)
        if not row or not row["pin_hash"]:
            raise PinNotConfiguredError("尚未设置 PIN，请先完成首次设置。")
        locked_until = str(row["locked_until"] or "")
        now = _now_text()
        if locked_until and locked_until > now:
            result = "locked"
            failure = PinLockedError(locked_until)
        else:
            if locked_until:
                connection.execute(
                    "UPDATE station_pin_credentials SET locked_until = '', failed_attempts = 0, updated_at = ? WHERE id = 1",
                    (now,),
                )
            digest = _hash_pin(pin, str(row["salt"]), int(row["iterations"]))
            if not hmac.compare_digest(digest, str(row["pin_hash"])):
                failures = int(row["failed_attempts"]) + 1
                if failures >= MAX_FAILURES:
                    until = (datetime.now() + timedelta(seconds=LOCK_DURATION_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
                    connection.execute(
                        "UPDATE station_pin_credentials SET failed_attempts = 0, locked_until = ?, updated_at = ? WHERE id = 1",
                        (until, now),
                    )
                    result = "locked"
                    failure = PinLockedError(until)
                else:
                    connection.execute(
                        "UPDATE station_pin_credentials SET failed_attempts = ?, updated_at = ? WHERE id = 1",
                        (failures, now),
                    )
                    result = "denied"
                    failure = PinInvalidError(MAX_FAILURES - failures)
            else:
                connection.execute(
                    "UPDATE station_pin_credentials SET failed_attempts = 0, locked_until = '', updated_at = ? WHERE id = 1",
                    (now,),
                )
                result = "success"
                version = int(row["credential_version"])
    record_audit(actor="station_manager", station_name=station_name, action="pin_verify", result=result)
    if failure is not None:
        raise failure
    token = _AUTHORIZATIONS.issue(station_name, version)
    return {"token": token, "expires_in": TOKEN_TTL_SECONDS, "station_name": station_name}


def validate_authorization(token: str, station_name: str) -> bool:
    entry = _AUTHORIZATIONS.validate(token, station_name)
    if entry is None:
        return False
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        row = _credential_row(connection)
    current_version = int(row["credential_version"]) if row else 0
    return entry["credential_version"] == current_version


def revoke_authorization(token: str) -> bool:
    return _AUTHORIZATIONS.revoke(token)


def revoke_all_authorizations() -> None:
    _AUTHORIZATIONS.revoke_all()


# ---------------------------------------------------------------------------
# 本机管理员重置

def issue_local_admin_token() -> str:
    """签发一次性本机管理 token；只在内存，任何接口都不能创建它。"""
    return _LOCAL_ADMIN.issue()


def reset_pin(admin_token: str, station_name_confirmation: str, active_station: str) -> None:
    if not _LOCAL_ADMIN.validate(admin_token):
        record_audit(actor="local_admin", station_name=active_station, action="pin_reset", result="denied")
        raise AdminTokenError("本机管理 token 无效或已使用。")
    if str(station_name_confirmation or "").strip() != active_station:
        record_audit(actor="local_admin", station_name=active_station, action="pin_reset", result="denied")
        raise StationConfirmationError("站点名确认不匹配，请输入当前站点完整名称。")
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        row = _credential_row(connection)
        now = _now_text()
        next_version = int(row["credential_version"]) + 1 if row else 1
        connection.execute(
            """
            INSERT INTO station_pin_credentials(
                id, pin_hash, salt, iterations, failed_attempts, locked_until,
                credential_version, created_at, updated_at
            ) VALUES (1, '', '', 0, 0, '', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                pin_hash = '',
                salt = '',
                iterations = 0,
                failed_attempts = 0,
                locked_until = '',
                credential_version = excluded.credential_version,
                updated_at = excluded.updated_at
            """,
            (next_version, now, now),
        )
    _LOCAL_ADMIN.consume()
    _AUTHORIZATIONS.revoke_all()
    record_audit(actor="local_admin", station_name=active_station, action="pin_reset", result="success")


# ---------------------------------------------------------------------------
# 受控手机号查询

def _clean_token(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\.0$", "", str(value).strip())
    return None if text in _MISSING_TOKENS else text


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def latest_customer_phone(station_name: str, customer_business_id: str) -> str | None:
    """从当前站点订单 payload 中取该客户最近一次记录的手机号，找不到返回 None。"""
    target = _clean_token(customer_business_id)
    if not target:
        return None
    storage.ensure_runtime_dirs()
    # 真实导出中客户子编号可能是 JSON 数字（"客户子编号": 76296603）而不是
    # 字符串，手机号也可能是浮点（13785180791.0）。预筛放宽为子串匹配，
    # 误中（如订单号包含该数字）由下面的 JSON 精确比对过滤。
    pattern = f"%{_like_escape(target)}%"
    with storage.connect() as connection:
        rows = connection.execute(
            """
            SELECT r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.payload_json LIKE ? ESCAPE '\\'
            ORDER BY r.payment_time DESC, r.id DESC
            """,
            (station_name, pattern),
        ).fetchall()
    for row in rows:
        try:
            payload = json.loads(str(row["payload_json"]))
        except (TypeError, ValueError):
            continue
        if _clean_token(payload.get("客户子编号")) != target:
            continue
        phone = _clean_token(payload.get("手机号"))
        if phone:
            return phone
    return None
