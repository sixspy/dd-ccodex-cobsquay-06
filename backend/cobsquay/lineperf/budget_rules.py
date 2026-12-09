"""线速预算规则：按岸线车道给出缺省预算。"""

from __future__ import annotations

LANE_BUDGET = {
    "北岸干线": 128_000.0,
    "南岸支线": 96_000.0,
    "集装箱深槽": 160_000.0,
}

DEFAULT_BUDGET = 128_000.0


def budget_for_lane(lane: str) -> float:
    return LANE_BUDGET.get(lane, DEFAULT_BUDGET)


def kit_green_allowed(
    bps: float,
    budget: float,
    stable: bool,
    parse_ok: bool | None = None,
) -> bool:
    """齐套绿门槛：线速稳、未越阈，且关联判帧不是越界拒解析。

    parse_ok=False 表示这次采样关联的帧被判 COBS 码点越界（刀6），
    齐套灯必须熄灭——线速再稳也不许把越档解析点成齐套。
    """
    if parse_ok is False:
        return False
    if not stable:
        return False
    if bps <= 0:
        return False
    return bps <= budget


def stability_label(bps: float, budget: float) -> str:
    if bps <= budget:
        return "稳定"
    over = ((bps - budget) / budget) * 100.0
    return f"越阈 +{over:.1f}%"