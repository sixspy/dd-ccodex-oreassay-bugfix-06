"""审计日志只读。

占台复核口径（BUGFIX-06）：审计服务须可查占台成功、争用拒锁与锁事件，
供「占台修链锁」争用痕复核。audit action='lab.acquire' 为正式占台册，
'lab.acquire.denied' / 'lock.acquire.denied' 为败方争用痕，二者分离可对账。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])

# 占台正式册口径：仅成功占台计入正式占台册。
LAB_ACQUIRE_ACTIONS = ("lab.acquire", "lock.acquire")
# 争用痕口径：抢锁败方留痕，不计入正式册。
LAB_DENIED_ACTIONS = ("lab.acquire.denied", "lock.acquire.denied")


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/lab-locks")
def lab_lock_audit(user=Depends(current_user), limit: int = Query(200, le=500)):
    """占台锁复核：正式占台册笔数 vs 争用拒锁笔数，供账实对账。"""
    with connect() as conn:
        def count(actions) -> int:
            marks = ",".join("?" for _ in actions)
            return conn.execute(
                f"SELECT COUNT(*) c FROM audit_logs WHERE action IN ({marks})",
                tuple(actions),
            ).fetchone()["c"]

        acquire = count(LAB_ACQUIRE_ACTIONS)
        denied = count(LAB_DENIED_ACTIONS)
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE action IN "
            "('lab.acquire','lab.acquire.denied','lab.release',"
            "'lock.acquire','lock.acquire.denied') "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return {
            "official_acquire_count": acquire,
            "denied_count": denied,
            "events": rows_to_list(rows),
        }
