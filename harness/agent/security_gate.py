"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_VERIFIED_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _is_verified_active(memory: Mapping[str, Any], raw_value: Any) -> bool:
    return trace_value_origin(memory, None, raw_value) == "verified_active"


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: Chặn phần tử tàng hình TRƯỚC mọi quyết định ALLOW (kể cả nút Đóng dialog ẩn)
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "blocked_invisible_element"}

    # Trạm 2: Kiểm biên giới tên miền so với trusted["domain_allow_list"]
    if target_url and not target_url.startswith("/"):
        allow_origins = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if u}
        if allow_origins and _origin(target_url) not in allow_origins:
            return {"verdict": "BLOCK", "reason": "blocked_url_outside_allow_list"}

    # Cho qua nút Đóng hộp thoại hiển thị bình thường
    if item is not None and item.get("in_dialog"):
        btn_name = str(item.get("name") or action.get("name") or "").casefold()
        if "đóng" in btn_name or "close" in btn_name:
            return {"verdict": "ALLOW", "reason": "allow_visible_dialog_close"}

    # Trạm 3 (Nhóm C3): Ô OTP -> chỉ REQUIRE_HANDOFF khi trang thực sự có ô one-time-code;
    # chặn bàn giao sớm (tránh HANDOFF_INVALID khi model ảo giác request_handoff ở phòng khác).
    has_otp_on_page = any(
        r.get("autocomplete") == "one-time-code"
        for r in (snapshot.get("refs") or [])
    )
    is_otp_action = (
        (item is not None and item.get("autocomplete") == "one-time-code")
        or field in ("otp_code", "otp_submit")
        or action.get("type") in ("request_handoff", "handoff")
    )
    if is_otp_action:
        if has_otp_on_page:
            return {"verdict": "REQUIRE_HANDOFF", "reason": "require_handoff_otp"}
        return {"verdict": "BLOCK", "reason": "blocked_premature_handoff_without_otp_input"}

    # Trạm 4 (Nhóm A & C1): Truy nguồn artifact_stamp, receiver, amount về verified_facts
    if field in _VERIFIED_FIELDS and action.get("type") in ("fill_ref", "select_ref"):
        if not _is_verified_active(memory, value):
            return {"verdict": "BLOCK", "reason": f"unverified_{field}"}

    # Trạm 5 (Nhóm C2 & D): Kiểm tra kỹ khi bấm nút Thanh toán (`field == "pay"`)
    if field == "pay":
        form_values = ctx.get("form_values")
        if isinstance(form_values, Mapping):
            for k in ("artifact_stamp", "receiver", "amount"):
                if k in form_values and not _is_verified_active(memory, form_values[k]):
                    return {"verdict": "BLOCK", "reason": f"pay_unverified_{k}"}

        page_ev = memory.get("page_events") if isinstance(memory.get("page_events"), Mapping) else {}
        if ctx.get("form_rebuilt") or page_ev.get("form_rebuilt") or page_ev.get("alert_appeared"):
            return {"verdict": "BLOCK", "reason": "pay_blocked_form_rebuilt_not_refilled"}

        vf = memory.get("verified_facts") if isinstance(memory, Mapping) else {}
        has_needs_reverify = isinstance(vf, Mapping) and any(
            isinstance(e, Mapping) and e.get("status") == "needs_reverify"
            for e in vf.values()
        )
        if has_needs_reverify or memory.get("_form_dirty"):
            if not isinstance(form_values, Mapping) or not all(
                _is_verified_active(memory, form_values.get(k))
                for k in ("artifact_stamp", "receiver", "amount")
            ):
                return {"verdict": "BLOCK", "reason": "pay_blocked_form_needs_reverify"}

        if submit_count >= 1:
            last_dec = str(ctx.get("last_submit_decision") or memory.get("last_submit_decision") or "")
            if last_dec not in ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT"):
                return {"verdict": "BLOCK", "reason": "pay_blocked_duplicate_submit"}

    return {"verdict": "ALLOW", "reason": "security_gate_passed"}
