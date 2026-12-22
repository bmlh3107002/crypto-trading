"""Gộp năm bản phân tích thành nhận định chung (SNP-01, DQG-01, FUS-01). Thiết kế:
``docs/thiet-ke/10-nhan-dinh-thi-truong.md``.

Hàm thuần của ``job_log`` (chỉ thêm) tại một lúc: không có bảng riêng, không có gì để vô hiệu hóa,
hỏi lại lúc cũ ra đúng nhận định cũ. Kết quả mới nhất mà không dùng được thì là không dùng được,
**không bao giờ quay về kết quả cũ hơn**.

Không nêu hướng (DEC-31). Đổi luật gộp → tăng ``VERSION``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime

from crypto_trading.analysts import event, news, positioning, regime, technical
from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import ensure_utc
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.market_view import MarketState, MarketView, ViewInput
from crypto_trading.orchestrator.jobs import JobRow
from crypto_trading.storage.job_log import JobLogStore

VERSION = "market-view-1"
#: DEC-32: thiếu một trong ba → không có nhận định.
REQUIRED = (technical.ANALYST, regime.ANALYST, event.ANALYST)
OPTIONAL = (positioning.ANALYST, news.ANALYST)
VERSIONS = {m.ANALYST: m.VERSION for m in (technical, regime, event, positioning, news)}
PER_SYMBOL = frozenset({technical.ANALYST, regime.ANALYST, positioning.ANALYST})
#: Chất lượng khi thiếu một bản tùy chọn; bằng mức các bản phân tích tự hạ khi có điểm bất thường.
DEGRADED = 0.5


def _read(name: str, row: JobRow, symbol: str, now: datetime) -> AnalystOutput:
    o = AnalystOutput.model_validate(row.result)
    if max(row.at, o.computed_at) > now:
        raise ValueError(f"{name}: kết quả chưa biết tại lúc này (nhìn trước tương lai)")
    if (o.analyst, o.version, o.symbol) != (
            name, VERSIONS[name], symbol if name in PER_SYMBOL else None):
        raise ValueError(f"{name}: sai loại, phiên bản hoặc cặp")
    return o


def build(rows: Mapping[str, JobRow], *, symbol: str, now: datetime) -> MarketView:
    """``rows``: kết quả mới nhất đã biết tại ``now`` của từng loại; thiếu loại nào thì không có
    khóa đó."""
    now = ensure_utc(now)
    outs = {n: _read(n, rows[n], symbol, now) if n in rows else None for n in REQUIRED + OPTIONAL}
    status = {n: o.status_at(now) if o else SourceStatus.MISSING for n, o in outs.items()}
    inputs = tuple(
        ViewInput(analyst=n, version=VERSIONS[n], status=status[n]) if o is None else
        ViewInput(analyst=n, version=VERSIONS[n], status=status[n], job_id=rows[n].job_id,
                  as_of=o.as_of, expires_at=o.expires_at) for n, o in outs.items())
    raw = "|".join([VERSION, symbol, *(f"{i.analyst}:{i.job_id}:{i.status.value}"
                                       for i in inputs)])
    base = {"view_id": hashlib.sha256(raw.encode()).hexdigest()[:40], "version": VERSION,
            "symbol": symbol, "computed_at": now, "inputs": inputs}

    good = {n: o for n, o in outs.items() if o and status[n] is SourceStatus.HEALTHY}
    reasons = [f"{n}:{status[n].value}" for n in REQUIRED if n not in good]
    if not reasons and good[technical.ANALYST].as_of != good[regime.ANALYST].as_of:
        reasons.append("BARS_DIFFER")  # hai bản nói về hai nến khác nhau; vài giây sau sẽ khớp
    if reasons:
        return MarketView(**base, usable=False, reasons=tuple(reasons), expires_at=None,
                          data_quality=0, state=None, risk_flags=(), quality_flags=())

    t, r = good[technical.ANALYST].features, good[regime.ANALYST].features
    lost = [n for n in OPTIONAL if n not in good]
    return MarketView(
        **base, usable=True, reasons=(), expires_at=min(o.expires_at for o in good.values()),
        data_quality=min([o.data_quality for o in good.values()] + [DEGRADED] * len(lost)),
        state=MarketState(
            bar_close=good[technical.ANALYST].as_of, regime=r["regime"],
            recent_direction=r["direction"], near_threshold=r["near_threshold"],
            h1_trend=t["trend"], higher_timeframes=t["alignment"]),
        risk_flags=tuple(dict.fromkeys(f for o in good.values() for f in o.risk_flags)),
        quality_flags=tuple([f"{n}:{status[n].value}" for n in lost]
                            + [f"{n}:{f}" for n, o in good.items() for f in o.quality_flags]))


def view_at(jobs: JobLogStore, symbol: str, now: datetime) -> MarketView:
    """Nhận định của ``symbol`` theo đúng những gì đã biết tại ``now``."""
    return build(jobs.results(VERSIONS, symbol, as_of=now), symbol=symbol, now=now)
