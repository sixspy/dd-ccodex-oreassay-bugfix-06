"""化验台资源争用锁 — lock_events 表。

占台锁为「占台修链锁」：同一 resource_key 同一窗口内只允许一个持有人，
抢锁败方整笔拒写并留可复核争用痕（lock_events action='denied'）。
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list

router = APIRouter(prefix="/api/locks", tags=["locks"])

# 判锁与写锁事件之间不得留检查/写入缝隙：同进程内串行化。
# 跨进程由 BEGIN IMMEDIATE 的保留锁兜底（单 uvicorn 进程下两者叠加）。
_ACQUIRE_MUTEX = threading.Lock()


class LockBody(BaseModel):
    resource_key: str
    reason: str = ""


def _last_release_id(conn, resource_key: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) AS rid FROM lock_events "
        "WHERE resource_key=? AND action='release'",
        (resource_key,),
    ).fetchone()
    return int(row["rid"])


def _holder_rows(conn, resource_key: str):
    """当前窗口（最后一笔 release 之后）的 acquire 事件行。"""
    rid = _last_release_id(conn, resource_key)
    return conn.execute(
        "SELECT id, holder FROM lock_events "
        "WHERE resource_key=? AND action='acquire' AND id > ? ORDER BY id",
        (resource_key, rid),
    ).fetchall()


def _holder(conn, resource_key: str) -> str | None:
    rows = _holder_rows(conn, resource_key)
    return rows[-1]["holder"] if rows else None


def lock_snapshot(conn, resource_key: str) -> dict:
    """复核持锁态：占用人、持锁人集合、双占冲突、争用被拒次数。"""
    rows = _holder_rows(conn, resource_key)
    holders = sorted({r["holder"] for r in rows})
    denied = conn.execute(
        "SELECT COUNT(*) c FROM lock_events WHERE resource_key=? AND action='denied'",
        (resource_key,),
    ).fetchone()["c"]
    return {
        "resource_key": resource_key,
        "occupied": bool(rows),
        "holder": rows[-1]["holder"] if rows else None,
        "holders": holders,
        "conflict": len(holders) > 1,
        "denied": denied,
    }


def _new_code(prefix: str) -> str:
    return f"{prefix}-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"


def try_acquire(conn, resource_key: str, holder: str, reason: str = "") -> bool:
    """原子抢占；已有他人持锁则拒，败方零写入正式占台区。

    BUGFIX-06 修复：恢复被注释掉的互斥判断（existing and existing != holder
    → 拒锁），并保证判锁与写锁事件在同一保留事务内完成。
    """
    # 锁序统一：先 sqlite 写锁（外层事务若已持有则沿用），再进进程互斥。
    outer_txn = conn.in_transaction
    if not outer_txn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            # 写锁拿不到不得静默退化成非原子判锁：宁可拒锁并留痕。
            return False
    with _ACQUIRE_MUTEX:
        try:
            existing = _holder(conn, resource_key)
            if existing and existing != holder:
                conn.execute(
                    "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (_new_code("LKD"), resource_key, holder, "denied", reason, time.time()),
                )
                if not outer_txn:
                    conn.commit()
                return False
            if existing:
                if not outer_txn:
                    conn.commit()
                return True
            conn.execute(
                "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (_new_code("LK"), resource_key, holder, "acquire", reason, time.time()),
            )
            if not outer_txn:
                conn.commit()
            return True
        except BaseException:
            if not outer_txn:
                conn.rollback()
            raise


def release(conn, resource_key: str, holder: str | None = None) -> bool:
    cur = _holder(conn, resource_key)
    if not cur:
        return False
    if holder and cur != holder:
        raise HTTPException(409, "仅持有者方可释放")
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (_new_code("LKR"), resource_key, holder or cur, "release", "", time.time()),
    )
    return True


@router.get("")
def list_lock_events(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute("SELECT * FROM lock_events ORDER BY id DESC LIMIT 200").fetchall()
        )


@router.get("/active")
def list_active(user=Depends(current_user)):
    with connect() as conn:
        keys = conn.execute("SELECT DISTINCT resource_key FROM lock_events").fetchall()
        out = []
        for k in keys:
            snap = lock_snapshot(conn, k["resource_key"])
            if snap["occupied"]:
                out.append(
                    {
                        "resource_key": k["resource_key"],
                        "holder": snap["holder"],
                        "holders": snap["holders"],
                        "conflict": snap["conflict"],
                        "denied": snap["denied"],
                    }
                )
        return out


@router.post("/acquire")
def acquire_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        ok = try_acquire(conn, body.resource_key, user["username"], body.reason)
        if not ok:
            snap = lock_snapshot(conn, body.resource_key)
            audit(
                conn,
                user["username"],
                "lock.acquire.denied",
                body.resource_key,
                f"争用拒锁：{snap['holder'] or '未知'}",
            )
            conn.commit()
            raise HTTPException(409, f"化验台占用中：{snap['holder'] or '未知'}")
        audit(conn, user["username"], "lock.acquire", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True, "resource_key": body.resource_key}


@router.post("/release")
def release_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        release(conn, body.resource_key, user["username"])
        audit(conn, user["username"], "lock.release", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True}
