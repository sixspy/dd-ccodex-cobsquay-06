"""刀6 · COBS 码点越界禁解析。

当班口径（乙路径，选定后不许改口，不与甲路径混用）：
  越界码点只进拒帧廊草稿；正式吊次册在距离码回到合法档之前必须零增；
  回到合法档后一次写入；旧的越界码点不得跟着进册。

三面同源：判帧结论（码点越界面）→ 正式册吊重栏（吊重空洞面）与
线速稳定板齐套灯（齐套灯面）都从 cobsquay.stuffing.verdict 取同一结论。
"""

from __future__ import annotations

from typing import Any

from cobsquay import db
from cobsquay.stuffing.verdict import classify_frame_hex

CUT_ID = 6
TITLE = "COBS码点越界"

#: 当班选定口径：乙路径。常量固化，运行期不可改口。
OOB_POLICY = "refuse_draft_then_write_once"

#: 复现样本：北岸干线吊具遥测，第二距离码 0xFF 跳出合法档 1..254。
SAMPLE_LABEL = "QY-COBS-OOB-06"


def _formal_count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM formal_hoist_entries").fetchone()[0])


def _find_sample_feed(conn) -> dict | None:
    row = conn.execute(
        """
        SELECT id, berth_id, hoist_label, stuffed_hex
        FROM telemetry_feeds WHERE hoist_label = ?
        ORDER BY id DESC LIMIT 1
        """,
        (SAMPLE_LABEL,),
    ).fetchone()
    return dict(row) if row else None


def _latest_kit_green(conn, berth_id: int) -> bool | None:
    row = conn.execute(
        """
        SELECT kit_green FROM lineperf_samples
        WHERE berth_id = ? ORDER BY id DESC LIMIT 1
        """,
        (berth_id,),
    ).fetchone()
    if not row:
        return None
    return bool(row["kit_green"])


def _probe_sample() -> dict[str, Any]:
    """复现 QY-COBS-OOB-06：啃之前册面行数已知，走真实升册链路。"""
    from cobsquay.hoist.service import HoistService

    with db.transaction() as conn:
        feed = _find_sample_feed(conn)
        if not feed:
            return {
                "status": "error",
                "cut_id": CUT_ID,
                "title": TITLE,
                "policy": OOB_POLICY,
                "detail": f"样本 {SAMPLE_LABEL} 未播种",
                "writes_formal": False,
            }
        formal_before = _formal_count(conn)

    attempt = HoistService().commit_formal(
        feed_id=feed["id"], frame_version_id=1, actor="cut06-probe"
    )

    with db.transaction() as conn:
        formal_after = _formal_count(conn)
        kit_green = _latest_kit_green(conn, feed["berth_id"])

    verdict = (attempt.get("verdict") or {}) if isinstance(attempt, dict) else {}
    return {
        "status": "guarded",
        "cut_id": CUT_ID,
        "title": TITLE,
        "policy": OOB_POLICY,
        "sample": SAMPLE_LABEL,
        "feed_id": feed["id"],
        "berth_id": feed["berth_id"],
        "verdict": verdict,
        "oob": bool(verdict.get("oob")),
        "refused": bool(attempt.get("refused")),
        "refuse_id": attempt.get("refuse_id"),
        "formal_before": formal_before,
        "formal_after": formal_after,
        "formal_delta": formal_after - formal_before,
        "kit_green": kit_green,
        "load_cell": "empty" if formal_after == formal_before else "dirty",
        "writes_formal": False,
    }


def _probe_frame(frame_hex: str) -> dict[str, Any]:
    """就地判帧：越界码点只进拒帧廊草稿，探测本身不写正式册。"""
    from cobsquay.refuse.service import RefuseService

    verdict = classify_frame_hex(frame_hex)
    body: dict[str, Any] = {
        "cut_id": CUT_ID,
        "title": TITLE,
        "policy": OOB_POLICY,
        "verdict": verdict.as_dict(),
        "oob": verdict.oob,
        "writes_formal": False,
    }
    if verdict.ok:
        body["status"] = "ok"
        body["detail"] = "距离码在合法档内，可经 /api/hoist/formal 一次写入"
        return body
    with db.transaction() as conn:
        refuse_id = RefuseService().record_draft(
            conn,
            source="cut6-probe",
            frame_hex=frame_hex.replace(" ", ""),
            reason_code=verdict.reason_code or "decode_fail",
            reason_text=verdict.reason_text or "判帧未过",
        )
    body["status"] = "guarded"
    body["refused"] = True
    body["refuse_id"] = refuse_id
    body["formal_delta"] = 0
    return body


def handle(payload: dict | None = None) -> dict:
    payload = payload or {}
    frame_hex = payload.get("frame_hex")
    if frame_hex:
        return _probe_frame(frame_hex)
    return _probe_sample()
