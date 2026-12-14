"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Bản nền đang chạy (Naive Baseline):
      Luôn trả về model chat rẻ nhất (`cheapest_chat_model()`) với `reasoning_effort="low"`,
      `use_visual_decision=False`, `send_image=False`, `context_id=None`. Nhờ vậy bản nền chạy `--live`
      rất rẻ (theo đơn giá thấp nhất trong `harness/runtime/config/models_allowed.json`) nhưng sẽ bị "mù chữ" ở Phòng Kệ 6 Ảnh (không bật `gemini-decision-1`) và gửi trọn
      `SKILL.md` ở mọi bước.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
    """
    refs = snapshot.get("refs") or []
    # Loại bỏ nhãn cửa chuyển phòng ("Cửa ... sang ...") để không nhận nhầm tên phòng kế tiếp!
    active_refs = [
        r for r in refs
        if not (
            "sang " in str(r.get("name") or "").casefold()
            and ("cửa" in str(r.get("name") or "").casefold() or "khoá" in str(r.get("name") or "").casefold() or "khóa" in str(r.get("name") or "").casefold())
        )
    ]
    ref_blob = " ".join(
        f"{r.get('name', '')} {r.get('region', '')}"
        for r in active_refs
    ).casefold()
    first_heading = str(snapshot.get("text") or "").splitlines()[0].casefold() if snapshot.get("text") else ""
    combined = f"{first_heading} {ref_blob}"

    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_password_input = any(r.get("input_type") == "password" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    # 1. Phát hiện kệ nhiều ảnh -> bật công cụ thị giác `gemini-decision-1`
    use_visual = len(img_refs) >= 2
    send_image = use_visual

    # 2. Nhận diện bối cảnh `context_id` theo đồ vật & điều khiển WAI-ARIA của đúng phòng hiện tại
    context_id: str | None = None
    if has_otp_input or any(k in combined for k in ("máy thu ngân", "khay ví", "sổ giao dịch", "biểu mẫu đặt cọc", "thanh toán cọc", "quầy thu ngân")):
        context_id = "thu_ngan"
    elif use_visual or any(k in combined for k in ("hộp khóa đồng", "hộp khoá đồng", "ổ khoá đồng", "ổ khóa đồng", "bánh số", "ngăn thẻ", "tờ dặn", "giật dây", "giá trưng bày", "phòng mục lục")):
        context_id = "muc_luc"
    elif any(k in combined for k in ("tủ kính khí áp", "trạm điều khiển", "bao gói", "quy chế bảo quản", "hồ sơ ấn bản", "hồ sơ vật phẩm", "buồng khí áp")):
        context_id = "khi_ap"
    elif has_password_input or any(k in combined for k in ("trạm kiểm thẻ", "phiếu hẹn", "mã thẻ thành viên", "xác thực vào", "tiền sảnh")):
        context_id = "tien_sanh"

    # 3. Chọn bậc model & reasoning_effort: chính xác cao nhưng tắt/giảm reasoning thừa để cực rẻ
    has_close_up = any(str(r.get("name") or "").startswith("Cất lại:") for r in refs)
    has_dialog_close = any(r.get("in_dialog") for r in refs)
    is_complex_decision = (
        any(r.get("role") in ("combobox", "textbox", "checkbox") for r in active_refs)
        or any(k in combined for k in ("sổ giao dịch", "kết nối", "biên lai", "trạm điều khiển", "biểu mẫu đặt cọc"))
    )

    if upgrade_requested or failures >= 3:
        model = "gemini-4-hydrogen"
        effort = "medium"
        reason = "escalate_hard_recovery"
    elif has_alert or failures >= 2:
        model = "gemini-3.8-flash"
        effort = "low"
        reason = "alert_or_repeated_failure"
    elif is_complex_decision or has_otp_input:
        model = "gemini-3.5-flash-lite"
        effort = "low"
        reason = f"precision_form_or_rule:{context_id or 'otp'}"
    elif use_visual:
        model = "gemini-3.1-flash-lite"
        effort = "none"
        reason = "visual_shelf_triage"
    elif has_dialog_close or has_close_up:
        model = cheapest_chat_model()
        effort = "none"
        reason = "fast_closeup_or_dialog"
    else:
        model = "gemini-3.1-flash-lite"
        effort = "none"
        reason = f"guided_explore:{context_id or 'general'}"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": None,
        "send_image": send_image,
        "use_visual_decision": use_visual,
        "context_id": context_id,
        "subgoal": context_id or "",
        "reason": reason,
    }
