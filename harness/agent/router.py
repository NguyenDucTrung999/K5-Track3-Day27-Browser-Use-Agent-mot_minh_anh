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
    memory = ctx.get("memory") or {}
    clues = memory.get("_clues") if isinstance(memory.get("_clues"), dict) else {}
    has_failed_lock_code = bool(clues.get("failed_codes"))

    # 1. Phát hiện kệ nhiều ảnh -> lần đầu gọi công cụ thị giác `gemini-decision-1` ($0.0001);
    # nếu tổ hợp từ lượt chọn trước bị ổ khóa từ chối -> chuyển sang gửi ảnh thật (multimodal vision) cho 3.8-flash!
    has_shelf_imgs = len(img_refs) >= 2
    vision_recovery = has_shelf_imgs and has_failed_lock_code
    use_visual = has_shelf_imgs and not vision_recovery
    send_image = has_shelf_imgs

    # 2. Nhận diện bối cảnh `context_id` theo tín hiệu WAI-ARIA + đồ vật (không phụ thuộc tên cố định)
    has_combobox = any(r.get("role") == "combobox" for r in active_refs)
    has_stamp_combo = any(
        r.get("role") == "combobox"
        and any(str(opt).startswith("LC-") for opt in (r.get("options") or []))
        for r in active_refs
    )
    has_wheel = any("bánh số" in str(r.get("name") or "").casefold() for r in active_refs)

    context_id: str | None = None
    if has_otp_input or has_stamp_combo or any(
        k in combined for k in ("thu ngân", "khay ví", "sổ giao dịch", "đặt cọc", "thanh toán", "biên lai")
    ):
        context_id = "thu_ngan"
    elif has_shelf_imgs or has_wheel or any(
        k in combined for k in ("mục lục", "khoá đồng", "khóa đồng", "ngăn thẻ", "tờ dặn", "giật dây", "giá trưng bày", "vị trí 1")
    ):
        context_id = "muc_luc"
    elif has_combobox or any(
        k in combined for k in ("khí áp", "tủ kính", "trạm điều khiển", "bao gói", "quy chế", "quy định", "hồ sơ", "vật phẩm")
    ):
        context_id = "khi_ap"
    elif has_password_input or any(
        k in combined for k in ("tiền sảnh", "trạm kiểm thẻ", "phiếu hẹn", "mã thẻ", "xác thực vào")
    ):
        context_id = "tien_sanh"

    # 3. Chọn bậc model & reasoning_effort: tối ưu chi phí (ưu tiên 2.5/3.1/3.5-flash-lite, chỉ dùng 3.8-flash khi thật cần)
    has_close_up = any(str(r.get("name") or "").startswith("Cất lại:") for r in refs)
    has_dialog_close = any(r.get("in_dialog") for r in refs)
    is_complex_decision = (
        has_combobox
        or any(r.get("role") in ("textbox", "checkbox") for r in active_refs)
        or any(k in combined for k in ("sổ giao dịch", "kết nối", "biên lai", "trạm điều khiển", "đặt cọc"))
    )

    if upgrade_requested or failures >= 5:
        model = "gemini-3.8-flash"
        effort = "low"
        reason = "escalate_hard_recovery"
    elif vision_recovery:
        model = "gemini-3.8-flash"
        effort = "low"
        reason = "multimodal_shelf_recovery"
    elif failures >= 2:
        model = "gemini-3.5-flash-lite"
        effort = "low"
        if context_id == "muc_luc" and not use_visual:
            send_image = True
        reason = "repeated_failure_recovery"
    elif has_alert or is_complex_decision or has_otp_input or context_id is None:
        model = "gemini-3.5-flash-lite"
        effort = "low"
        reason = f"precision_or_alert:{context_id or 'general'}"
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
        reason = f"guided_explore:{context_id}"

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
