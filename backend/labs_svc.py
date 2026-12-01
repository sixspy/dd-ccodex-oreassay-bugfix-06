"""化验台档案。

占台写路径（BUGFIX-06 修复口径·甲路）：占台必须先过硬互斥锁
（locks.try_acquire，resource_key=bench:{id}）。抢锁败方整笔拒写并回滚，
正式占台册零增，仅留可复核争用痕；不得以影子占台草案混写正式占台区。
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict
from locks import lock_snapshot, release, try_acquire

router = APIRouter(prefix="/api/labs", tags=["labs"])

BENCH_ROLES = ("admin", "assayer")


class BenchBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str
    location: str
    instrument: str
    status: str = "idle"
    note: str = ""


def bench_key(bench_id: int) -> str:
    return f"bench:{bench_id}"


def bench_lock_state(conn, bench_id: int, status: str) -> dict:
    """占台锁态 + 账实对账（台账 busy 与锁占用须一致且不得双占）。"""
    snap = lock_snapshot(conn, bench_key(bench_id))
    is_busy = status == "busy"
    occupied = bool(snap["occupied"] or is_busy)
    return {
        "occupied": occupied,
        "lock_holder": snap["holder"],
        "lock_holders": snap["holders"],
        "lock_conflict": snap["conflict"],
        "denied_count": snap["denied"],
        "ledger_sync": (not snap["conflict"]) and (occupied == is_busy),
    }


def bench_lock_summary(conn) -> list[dict]:
    """总览/各页共用的占台锁对账口径。"""
    rows = conn.execute("SELECT id, code, name, status FROM lab_benches ORDER BY id").fetchall()
    out = []
    for r in rows:
        state = bench_lock_state(conn, r["id"], r["status"])
        out.append({"id": r["id"], "code": r["code"], "name": r["name"], "status": r["status"], **state})
    return out


def _bench_view(conn, row) -> dict:
    item = row_to_dict(row)
    item.update(bench_lock_state(conn, row["id"], row["status"]))
    return item


@router.get("")
def list_benches(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lab_benches ORDER BY id").fetchall()
        out = []
        for r in rows:
            item = _bench_view(conn, r)
            item["running_assays"] = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs WHERE bench_id=? AND status='running'", (r["id"],)
            ).fetchone()["c"]
            out.append(item)
        return out


@router.get("/{bench_id}")
def get_bench(bench_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        return _bench_view(conn, row)


@router.post("")
def upsert_bench(body: BenchBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        ex = conn.execute("SELECT id FROM lab_benches WHERE code=?", (body.code,)).fetchone()
        if ex:
            conn.execute(
                "UPDATE lab_benches SET name=?, location=?, instrument=?, status=?, note=? WHERE id=?",
                (body.name, body.location, body.instrument, body.status, body.note, ex["id"]),
            )
            audit(conn, user["username"], "lab.update", body.code, body.name)
            conn.commit()
            return get_bench(ex["id"], user)
        cur = conn.execute(
            "INSERT INTO lab_benches(code,name,location,instrument,status,note) VALUES(?,?,?,?,?,?)",
            (body.code, body.name, body.location, body.instrument, body.status, body.note),
        )
        audit(conn, user["username"], "lab.create", body.code, body.name)
        conn.commit()
        return get_bench(cur.lastrowid, user)


@router.post("/{bench_id}/acquire")
def acquire_bench(bench_id: int, user=Depends(require_roles(*BENCH_ROLES))):
    """占台锁：必过互斥；败方整笔拒写，正式占台册零增。"""
    key = bench_key(bench_id)
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        # 占台与台账状态回写同窗：锁事件与 busy 原子落地。
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            pass
        # BUGFIX-06 修复：占台不再跳过 locks.try_acquire，抢锁败方整笔拒写。
        if not try_acquire(conn, key, user["username"], "占台"):
            snap = lock_snapshot(conn, key)
            # 争用痕可复核：败方不刷绿、不写正式占台区。
            audit(
                conn,
                user["username"],
                "lab.acquire.denied",
                row["code"],
                f"争用拒锁，当前持有人：{snap['holder'] or '未知'}",
            )
            conn.commit()
            raise HTTPException(409, f"化验台占用中：{snap['holder'] or '未知'}")
        conn.execute("UPDATE lab_benches SET status='busy' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.acquire", row["code"], "占台成功")
        conn.commit()
        return get_bench(bench_id, user)


@router.post("/{bench_id}/release")
def release_bench(bench_id: int, user=Depends(require_roles(*BENCH_ROLES))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        release(conn, bench_key(bench_id), user["username"])
        conn.execute("UPDATE lab_benches SET status='idle' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.release", row["code"], "释放占台")
        conn.commit()
        return get_bench(bench_id, user)


@router.post("/{bench_id}/calibrate")
def mark_calibrating(bench_id: int, user=Depends(require_roles(*BENCH_ROLES))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        snap = lock_snapshot(conn, bench_key(bench_id))
        if snap["occupied"] and snap["holder"] != user["username"]:
            raise HTTPException(409, f"化验台占用中：{snap['holder'] or '未知'}")
        conn.execute("UPDATE lab_benches SET status='calibrating' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.calibrate", row["code"], "进入标定")
        conn.commit()
        return get_bench(bench_id, user)
