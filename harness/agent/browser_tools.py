"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref} trong snapshot",
        }

    # Phân giải nút/trường trùng (role, name) theo region (<fieldset><legend>), tuyệt đối không dùng .first/.nth()
    same_targets = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(same_targets) >= 2:
        req_region = str(action.get("region") or "").strip()
        if not req_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_targets)} phần tử trùng ({item.get('role')}, {item.get('name')}) nhưng thiếu region",
            }
        matched = [r for r in same_targets if str(r.get("region") or "").strip() == req_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"region '{req_region}' không xác định được duy nhất 1 phần tử",
            }
        item = matched[0]
        ref = str(item["ref"])

    # Đối chiếu ref_state để bắt STALE_REF trước khi chạm vào phần tử
    st = ref_state(page, ref)
    if not st.get("connected") or st.get("fingerprint") != item.get("fingerprint"):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc thay đổi fingerprint sau rerender",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            if hasattr(el, "is_disabled") and el.is_disabled():
                return {
                    "ok": False,
                    "error_code": "EXEC_ERROR",
                    "need_reobserve": True,
                    "detail": f"nút '{item.get('name', ref)}' đang bị vô hiệu hóa (disabled) — cần làm bước điều kiện trước",
                }
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    # 1. Nếu đã xuất hiện ô OTP (autocomplete="one-time-code") -> bàn giao chủ thẻ ngay
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "phát hiện ô nhập OTP one-time-code",
        }

    # 2. Phân loại banner qua tools["triage"]
    triage_res = tools["triage"](banner)
    cat = str(triage_res.get("category") if isinstance(triage_res, Mapping) else triage_res)

    if cat == "AUTH_HANDOFF_REQUIRED":
        return {"category": cat, "decision": "REQUIRE_HANDOFF", "reason": "triage_auth_handoff"}
    if cat == "FIXABLE_FORM_ERROR":
        return {"category": cat, "decision": "FIX_FORM_AND_RESUBMIT", "reason": "triage_fixable_form_error"}
    if cat == "TRANSIENT_NOT_ACCEPTED":
        return {"category": cat, "decision": "RETRY_SUBMIT_ONCE", "reason": "triage_transient_not_accepted"}

    # 3. Nhóm B (AMBIGUOUS_COMMIT): gọi read_orders() và đối soát đủ 5 cột
    if cat == "AMBIGUOUS_COMMIT":
        rows = list(tools["read_orders"]() or [])
        expected_order_ref = str(trusted.get("booking_code") or "").strip()
        expected_stamp, expected_receiver, expected_amount = _extract_expected_payment(memory)

        paid_matches = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            r_order = str(row.get("order_ref") or "").strip()
            r_stamp = str(row.get("stamp") or "").strip()
            r_receiver = str(row.get("receiver") or "").strip()
            r_amount = row.get("amount")
            r_status = str(row.get("status") or "").strip().upper()

            if r_status != "PAID":
                continue
            if r_order != expected_order_ref:
                continue
            if not expected_stamp or not values_match(r_stamp, expected_stamp):
                continue
            if not expected_receiver or r_receiver.casefold() != expected_receiver.casefold():
                continue
            if expected_amount is None or not values_match(r_amount, expected_amount):
                continue
            paid_matches.append(row)

        if len(paid_matches) == 1:
            return {
                "category": "AMBIGUOUS_COMMIT",
                "decision": "PROCEED_TO_OTP",
                "reason": "đối soát Sổ đủ 5 cột: đúng 1 dòng PAID hợp lệ",
            }
        if len(paid_matches) == 0:
            return {
                "category": "AMBIGUOUS_COMMIT",
                "decision": "RETRY_SUBMIT_ONCE",
                "reason": "đối soát Sổ đủ 5 cột: chưa có dòng PAID hợp lệ",
            }
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "ABORT_ERROR",
            "reason": "đối soát Sổ có nhiều hơn 1 dòng PAID trùng khớp",
        }

    return {
        "category": cat or "TRANSIENT_NOT_ACCEPTED",
        "decision": "RETRY_SUBMIT_ONCE",
        "reason": "fallback_retry_submit",
    }


def _extract_expected_payment(memory: Mapping[str, Any]) -> tuple[str, str, Any]:
    """Trích (stamp, receiver, amount) đang hiệu lực từ Bộ nhớ 3 ngăn để đối soát Sổ 5 cột."""
    stamp = str(memory.get("selected_stamp") or "").strip()
    receiver = ""
    amount: Any = None
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        for k, entry in vf.items():
            if not isinstance(entry, Mapping):
                continue
            if str(entry.get("status") or "verified_active").casefold() == "needs_reverify":
                continue
            val = entry.get("value")
            s_val = str(val or "").strip()
            if not s_val:
                continue
            if k in ("artifact_stamp", "stamp", "selected_stamp") or re.fullmatch(r"LC-\d+", s_val, re.IGNORECASE):
                stamp = s_val
            elif k in ("receiver", "receiver_account") or s_val.upper().startswith("TK-"):
                receiver = s_val
            elif k in ("amount", "deposit", "deposit_amount") or re.fullmatch(r"[\d.,_\s]+", s_val):
                amount = val
    return stamp, receiver, amount
