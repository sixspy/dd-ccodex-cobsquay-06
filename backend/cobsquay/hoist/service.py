"""遥测投喂、沙箱试解、正式吊次册写入。"""

from __future__ import annotations

import sqlite3
from typing import Any

from cobsquay import db
from cobsquay.berth.service import BerthService
from cobsquay.hoist.pipeline import build_stuffed_frame, parse_payload_input, verify_roundtrip
from cobsquay.lineperf.budget_rules import budget_for_lane
from cobsquay.lineperf.service import LinePerfService
from cobsquay.refuse.service import RefuseService
from cobsquay.stuffing.cobs import cobs_decode
from cobsquay.stuffing.slip import slip_decode
from cobsquay.stuffing.verdict import classify_frame


class HoistService:
    def feed_telemetry(
        self,
        *,
        berth_id: int,
        hoist_label: str,
        payload_raw: str,
        actor: str,
    ) -> dict[str, Any]:
        payload, perr = parse_payload_input(payload_raw)
        if perr:
            return {"ok": False, "error": perr}
        berth = BerthService().get(berth_id)
        if not berth:
            return {"ok": False, "error": "unknown_berth"}
        built = build_stuffed_frame(payload)
        with db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO telemetry_feeds
                (berth_id, hoist_label, raw_hex, payload_preview, stuffed_hex, created_by)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    berth_id,
                    hoist_label,
                    payload.hex(),
                    built["payload_preview"],
                    built["stuffed_hex"],
                    actor,
                ),
            )
            feed_id = cur.lastrowid
            BerthService(conn).audit(
                "feed",
                f"泊位{berth['code']} 吊具{hoist_label} 投喂 feed={feed_id}",
                actor,
            )
        return {"ok": True, "feed_id": feed_id, **built, "berth": berth}

    def sandbox_decode(self, *, frame_hex: str, feed_id: int | None = None) -> dict[str, Any]:
        rt = verify_roundtrip(frame_hex)
        slip_err = None
        cobs_err = None
        try:
            frame = bytes.fromhex(frame_hex.replace(" ", ""))
            inner, slip_err = slip_decode(frame, require_boundaries=True)
            if slip_err is None and inner:
                _, cobs_err = cobs_decode(inner)
        except ValueError:
            slip_err = "bad_hex"
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sandbox_runs (feed_id, frame_hex, decode_ok, slip_error, cobs_error, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    feed_id,
                    frame_hex.replace(" ", ""),
                    1 if rt.get("ok") else 0,
                    slip_err,
                    cobs_err,
                    "sandbox_probe",
                ),
            )
        return {
            "decode_ok": bool(rt.get("ok")),
            "roundtrip": rt,
            "slip_error": slip_err,
            "cobs_error": cobs_err,
        }

    def commit_formal(
        self,
        *,
        feed_id: int,
        frame_version_id: int,
        actor: str,
    ) -> dict[str, Any]:
        with db.transaction() as conn:
            feed = conn.execute(
                "SELECT * FROM telemetry_feeds WHERE id = ?", (feed_id,)
            ).fetchone()
            if not feed:
                return {"ok": False, "error": "unknown_feed"}
            ver = conn.execute(
                "SELECT * FROM frame_versions WHERE id = ? AND registered = 1",
                (frame_version_id,),
            ).fetchone()
            if not ver:
                return {"ok": False, "error": "version_unregistered"}

            # 刀6 同源判帧：距离码越界 → 解析立刻停住，正式册零增。
            verdict = classify_frame(bytes.fromhex(feed["stuffed_hex"]))
            if not verdict.ok:
                return self._refuse(conn, feed=feed, verdict=verdict, actor=actor)

            # 乙路径「一次写入」：该投喂已在册则不再长行。
            existing = conn.execute(
                "SELECT sequence_no FROM formal_hoist_entries WHERE feed_id = ?",
                (feed_id,),
            ).fetchone()
            if existing:
                return {
                    "ok": False,
                    "error": "already_committed",
                    "sequence_no": int(existing["sequence_no"]),
                }

            seq = BerthService(conn).next_sequence(feed["berth_id"])
            try:
                conn.execute(
                    """
                    INSERT INTO formal_hoist_entries
                    (feed_id, berth_id, hoist_label, sequence_no, payload_hex, frame_version_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        feed_id,
                        feed["berth_id"],
                        feed["hoist_label"],
                        seq,
                        feed["raw_hex"],
                        frame_version_id,
                    ),
                )
            except sqlite3.IntegrityError:
                # 左右两路并发：ux_formal_feed 截停同投喂双写；
                # (berth_id, sequence_no) 截停同泊位序号撞车。
                conn.rollback()
                row = conn.execute(
                    "SELECT sequence_no FROM formal_hoist_entries WHERE feed_id = ?",
                    (feed_id,),
                ).fetchone()
                if row:
                    return {
                        "ok": False,
                        "error": "already_committed",
                        "sequence_no": int(row["sequence_no"]),
                    }
                return {"ok": False, "error": "sequence_conflict"}
            BerthService(conn).audit(
                "formal_commit",
                f"feed={feed_id} seq={seq} ver={ver['label']}",
                actor,
            )
        return {"ok": True, "sequence_no": seq, "version": ver["label"]}

    def _refuse(self, conn, *, feed, verdict, actor: str) -> dict[str, Any]:
        """判拒帧的统一归宿：拒帧廊草稿 + 齐套灯熄灭，正式册零增。"""
        source = f"feed:{feed['id']}"
        refuse_id = RefuseService().record_draft(
            conn,
            source=source,
            frame_hex=feed["stuffed_hex"],
            reason_code=verdict.reason_code or "decode_fail",
            reason_text=verdict.reason_text or "判帧未过",
        )
        # 齐套灯面同源：这次越档解析在线速稳定板上只许是未齐套。
        berth = BerthService(conn).get(feed["berth_id"])
        budget = budget_for_lane(berth["lane"]) if berth else LinePerfService.DEFAULT_BUDGET
        LinePerfService().record_sample(
            berth_id=feed["berth_id"],
            bps=budget,
            budget_bps=budget,
            parse_ok=False,
            conn=conn,
        )
        BerthService(conn).audit(
            "formal_refuse",
            f"feed={feed['id']} reason={verdict.reason_code} refuse={refuse_id}",
            actor,
        )
        return {
            "ok": False,
            "error": verdict.reason_code or "frame_decode_fail",
            "refused": True,
            "refuse_id": refuse_id,
            "oob": verdict.oob,
            "verdict": verdict.as_dict(),
        }

    def list_formal(self, berth_id: int | None = None) -> list[dict[str, Any]]:
        q = """
        SELECT f.id, f.sequence_no, f.hoist_label, f.payload_hex, f.committed_at,
               b.code AS berth_code, v.label AS version_label
        FROM formal_hoist_entries f
        JOIN berths b ON b.id = f.berth_id
        LEFT JOIN frame_versions v ON v.id = f.frame_version_id
        """
        args: tuple = ()
        if berth_id is not None:
            q += " WHERE f.berth_id = ?"
            args = (berth_id,)
        q += " ORDER BY f.id DESC LIMIT 200"
        with db.transaction() as conn:
            rows = conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def list_feeds(self, limit: int = 50) -> list[dict[str, Any]]:
        with db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT t.id, t.hoist_label, t.payload_preview, t.stuffed_hex, t.created_at,
                       b.code AS berth_code
                FROM telemetry_feeds t
                JOIN berths b ON b.id = t.berth_id
                ORDER BY t.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
