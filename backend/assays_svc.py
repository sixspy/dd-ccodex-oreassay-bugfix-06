"""化验批次。

占台口径（BUGFIX-06 修复）：开炉使用化验台须先过硬互斥锁（bench:{id}），
同台位第二路拒写并回滚；化验台台账 busy 与锁占用同窗落地，供总览对账。
"""
from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from locks import lock_snapshot, release, try_acquire

router = APIRouter(prefix="/api/assays", tags=["assays"])


class AssayBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    bench_id: int
    note: str = ""


class AssayResultBody(BaseModel):
    cu_pct: float | None = None
    fe_pct: float | None = None
    au_gpt: float | None = None
    s_pct: float | None = None
    note: str = ""


@router.get("")
def list_assays(user=Depends(current_user), sample_id: int | None = Query(None)):
    with connect() as conn:
        q = (
            "SELECT a.*, s.code sample_code, b.name bench_name FROM assay_runs a "
            "JOIN sample_seals s ON s.id=a.sample_id "
            "LEFT JOIN lab_benches b ON b.id=a.bench_id WHERE 1=1"
        )
        args: list = []
        if sample_id:
            q += " AND a.sample_id=?"
            args.append(sample_id)
        q += " ORDER BY a.id DESC"
        rows = rows_to_list(conn.execute(q, args).fetchall())
        for item in rows:
            if item.get("bench_id"):
                snap = lock_snapshot(conn, f"bench:{item['bench_id']}")
                item["bench_occupied"] = snap["occupied"]
                item["bench_lock_holder"] = snap["holder"]
                item["bench_lock_conflict"] = snap["conflict"]
            else:
                item["bench_occupied"] = False
                item["bench_lock_holder"] = None
                item["bench_lock_conflict"] = False
        return rows


@router.get("/{assay_id}")
def get_assay(assay_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM assay_runs WHERE id=?", (assay_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验单不存在")
        item = row_to_dict(row)
        if row["bench_id"]:
            snap = lock_snapshot(conn, f"bench:{row['bench_id']}")
            item["bench_occupied"] = snap["occupied"]
            item["bench_lock_holder"] = snap["holder"]
            item["bench_lock_conflict"] = snap["conflict"]
        return item


@router.post("")
def start_assay(body: AssayBody, user=Depends(require_roles("assayer", "admin"))):
    key = f"bench:{body.bench_id}"
    with connect() as conn:
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        bench = conn.execute("SELECT * FROM lab_benches WHERE id=?", (body.bench_id,)).fetchone()
        if not bench:
            raise HTTPException(404, "化验台不存在")
        if conn.execute("SELECT id FROM assay_runs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "化验编号重复")

        # 开炉须过互斥占台锁：同台位他方持锁则整笔拒写，不得双占开炉。
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            pass
        snap = lock_snapshot(conn, key)
        if snap["occupied"] and snap["holder"] != user["username"]:
            audit(
                conn,
                user["username"],
                "assay.start.denied",
                body.code,
                f"化验台占用中：{snap['holder'] or '未知'}",
            )
            conn.commit()
            raise HTTPException(409, f"化验台占用中：{snap['holder'] or '未知'}")
        if not snap["occupied"] and not try_acquire(conn, key, user["username"], "开炉占台"):
            conn.rollback()
            raise HTTPException(409, "化验台占用中")

        cur = conn.execute(
            "INSERT INTO assay_runs(code,sample_id,bench_id,status,started_at,operator,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (body.code, body.sample_id, body.bench_id, "running", time.time(), user["username"], body.note),
        )
        aid = cur.lastrowid
        conn.execute("UPDATE lab_benches SET status='busy' WHERE id=?", (body.bench_id,))
        audit(conn, user["username"], "assay.start", body.code, bench["name"])
        record_change(conn, "assay_runs", aid, "status", "", "running", user["username"])
        conn.commit()
        return get_assay(aid, user)


@router.post("/{assay_id}/complete")
def complete_assay(assay_id: int, body: AssayResultBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM assay_runs WHERE id=?", (assay_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验单不存在")
        if row["status"] != "running":
            raise HTTPException(409, "仅进行中的化验可完成")
        conn.execute(
            "UPDATE assay_runs SET status='completed', cu_pct=?, fe_pct=?, au_gpt=?, s_pct=?, "
            "finished_at=? WHERE id=?",
            (body.cu_pct, body.fe_pct, body.au_gpt, body.s_pct, time.time(), assay_id),
        )
        # 完成即让出台位：持锁者释放占台锁并回写台账空闲（账实同收）。
        if row["bench_id"]:
            key = f"bench:{row['bench_id']}"
            snap = lock_snapshot(conn, key)
            if snap["holder"] == user["username"]:
                release(conn, key, user["username"])
                conn.execute("UPDATE lab_benches SET status='idle' WHERE id=?", (row["bench_id"],))
                audit(conn, user["username"], "lab.release", row["bench_id"], "化验完成让台")
            elif snap["occupied"]:
                # 台位被他人持锁：不得越权释放，留漂移痕待复核，不阻塞化验收尾。
                audit(
                    conn,
                    user["username"],
                    "lab.release.denied",
                    row["bench_id"],
                    f"非持锁让台被拒：{snap['holder'] or '未知'}",
                )
        record_change(conn, "assay_runs", assay_id, "status", row["status"], "completed", user["username"])
        audit(conn, user["username"], "assay.complete", row["code"], body.note or "录入品位")
        conn.commit()
        return get_assay(assay_id, user)
