"""拒帧廊：记录与展示不可升册帧。"""

from __future__ import annotations

from typing import Any

from cobsquay import db
from cobsquay.stuffing.verdict import classify_frame_hex


class RefuseService:
    def list_entries(self, limit: int = 100) -> list[dict[str, Any]]:
        with db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, source, frame_hex, reason_code, reason_text, created_at
                FROM refuse_frames ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["display_status"] = self._display_status(item["reason_code"])
            out.append(item)
        return out

    def _display_status(self, code: str) -> str:
        mapping = {
            "decode_fail": "拒收",
            "missing_end": "缺END",
            "missing_leading_end": "缺起始END",
            "missing_trailing_end": "缺结束END",
            "esc_truncated": "ESC半截",
            "esc_bad_follow": "ESC非法",
            "cobs_code_oob": "COBS越界",
            "cobs_missing_zero": "COBS缺零界",
            "cobs_truncated": "COBS截断",
            "empty_cobs": "空COBS",
            "tail_garbage": "尾垃圾",
        }
        return mapping.get(code, "拒收")

    def record_draft(
        self,
        conn,
        *,
        source: str,
        frame_hex: str,
        reason_code: str,
        reason_text: str,
    ) -> int:
        """登记拒帧草稿（乙路径：越界码点只进这里）。

        同一来源同一帧同一原因去重——越档风暴反复冲击时草稿廊
        不重复长行，内存与库面都保持平稳。返回草稿行 id。
        """
        row = conn.execute(
            """
            SELECT id FROM refuse_frames
            WHERE source = ? AND frame_hex = ? AND reason_code = ?
            ORDER BY id LIMIT 1
            """,
            (source, frame_hex, reason_code),
        ).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute(
            """
            INSERT INTO refuse_frames (source, frame_hex, reason_code, reason_text)
            VALUES (?, ?, ?, ?)
            """,
            (source, frame_hex, reason_code, reason_text),
        )
        return int(cur.lastrowid)

    def ingest_probe(self, frame_hex: str, source: str = "manual") -> dict[str, Any]:
        verdict = classify_frame_hex(frame_hex)
        if not verdict.ok:
            return self._store(
                source,
                frame_hex.replace(" ", ""),
                verdict.reason_code or "decode_fail",
                verdict.reason_text or "判帧未过",
            )
        return {"ok": True, "accepted": False, "reason": None}

    def _store(self, source: str, frame_hex: str, code: str, text: str) -> dict[str, Any]:
        with db.transaction() as conn:
            rid = self.record_draft(
                conn,
                source=source,
                frame_hex=frame_hex,
                reason_code=code,
                reason_text=text,
            )
        return {"ok": True, "refuse_id": rid, "reason_code": code, "reason_text": text}

    def summary(self) -> dict[str, Any]:
        with db.transaction() as conn:
            total = conn.execute("SELECT COUNT(*) FROM refuse_frames").fetchone()[0]
            by_code = conn.execute(
                """
                SELECT reason_code, COUNT(*) AS c FROM refuse_frames
                GROUP BY reason_code ORDER BY c DESC
                """
            ).fetchall()
        return {"total": total, "by_code": [dict(r) for r in by_code]}
