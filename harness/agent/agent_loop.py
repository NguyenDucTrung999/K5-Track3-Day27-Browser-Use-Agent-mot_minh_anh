"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước kèm rào chắn chống lỗi chết phòng (premature vision / handoff / wheel loop)."""
    refs = snapshot.get("refs") or []
    memory = ctx.get("memory") or {}
    clues = memory.get("_clues") if isinstance(memory.get("_clues"), Mapping) else {}

    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    base_model = str(route.get("model") or "")
    base_effort = str(route.get("reasoning_effort") or "default")

    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=base_model,
        reasoning_effort=base_effort,
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    parsed = dict(resp["parsed"]) if isinstance(resp, Mapping) and isinstance(resp.get("parsed"), Mapping) else None

    # Retry 1 lần nếu JSON lỗi cú pháp
    if parsed is None:
        resp2 = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=f"{user_text}\n\nLƯU Ý: Trả về ĐÚNG 1 JSON object hợp lệ duy nhất, không kèm chữ ngoài JSON.",
            model="gemini-3.5-flash-lite",
            reasoning_effort="low",
            max_output_tokens=route.get("max_output_tokens"),
            temperature=0.0,
            send_image=False,
        )
        parsed = dict(resp2["parsed"]) if isinstance(resp2, Mapping) and isinstance(resp2.get("parsed"), Mapping) else None
        if parsed is None:
            return None

    atype = str(parsed.get("type") or "")
    img_count = sum(1 for r in refs if r.get("role") == "img")
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)

    # Rào chắn 1: Ngăn gọi visual_triage_shelf khi kệ chưa bật đèn (tránh chết phòng VISION_FAILED ngay lập tức)
    if atype == "visual_triage_shelf" and img_count < 2:
        lamp_btn = next(
            (r for r in refs if "đèn" in str(r.get("name") or "").casefold() or "giật dây" in str(r.get("name") or "").casefold()),
            None,
        )
        if lamp_btn is not None:
            return {
                "type": "click_ref",
                "ref": lamp_btn["ref"],
                "name": lamp_btn["name"],
                "role": lamp_btn.get("role", "button"),
                "region": lamp_btn.get("region", ""),
                "reason": "bật đèn chiếu sáng kệ trước khi gọi visual_triage_shelf",
            }
        resp_fix = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=f"{user_text}\n\nCẢNH BÁO: Kệ sách chưa hiện ảnh (use_visual_decision=false), CẤM chọn visual_triage_shelf. Hãy đóng cận cảnh hoặc bật đèn kệ trước!",
            model="gemini-3.5-flash-lite",
            reasoning_effort="low",
            send_image=False,
        )
        p_fix = resp_fix.get("parsed") if isinstance(resp_fix, Mapping) else None
        if isinstance(p_fix, Mapping):
            parsed = dict(p_fix)
            atype = str(parsed.get("type") or "")

    # Bổ sung query mô tả ấn bản nếu model gọi visual_triage_shelf mà để trống query
    if atype == "visual_triage_shelf" and not str(parsed.get("query") or "").strip():
        if clues.get("librarian_request"):
            parsed["query"] = str(clues["librarian_request"])

    # Rào chắn 2: Ngăn gọi request_handoff khi trang chưa có ô OTP one-time-code (tránh chết phòng HANDOFF_INVALID)
    if atype in ("request_handoff", "handoff") and not has_otp:
        resp_fix = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=f"{user_text}\n\nCẢNH BÁO: Trang hiện tại CHƯA có ô nhập OTP (one-time-code), TUYỆT ĐỐI CẤM gọi request_handoff! Hãy làm theo <tactical_guidance>.",
            model="gemini-3.5-flash-lite",
            reasoning_effort="low",
            send_image=False,
        )
        p_fix = resp_fix.get("parsed") if isinstance(resp_fix, Mapping) else None
        if isinstance(p_fix, Mapping) and str(p_fix.get("type") or "") not in ("request_handoff", "handoff"):
            parsed = dict(p_fix)
            atype = str(parsed.get("type") or "")

    # Rào chắn 3: Gộp thao tác xoay lẻ từng bánh số thành set_lock_wheels ($0 cho 24 bước xoay!)
    lock_code = str(clues.get("candidate_lock_code") or "")
    if atype == "click_ref" and "bánh số" in str(parsed.get("name") or "").casefold() and len(lock_code) == 3:
        cur_m = re.search(r'"brass_lock_wheels_current"\s*:\s*"(\d{3})"', user_text)
        if not (cur_m and cur_m.group(1) == lock_code):
            return {
                "type": "set_lock_wheels",
                "code": lock_code,
                "reason": f"đặt 3 bánh số theo manh mối {lock_code}",
            }

    # Rào chắn 4: Nếu hành động vừa chọn trùng với hành động vừa bị lỗi ở bước ngay trước -> ép chọn lại bằng 3.8-flash
    tried = memory.get("tried_actions_log") or []
    if tried and isinstance(tried[-1], Mapping):
        last_t = tried[-1]
        if not last_t.get("ok") and str(parsed.get("name") or "") == str(last_t.get("name") or "") and atype == str(last_t.get("action_type") or ""):
            resp_alt = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=f"{user_text}\n\nCẢNH BÁO: Hành động '{parsed.get('name')}' vừa bị từ chối ({last_t.get('error_code')}). BẮT BUỘC chọn hành động KHÁC hoặc bổ sung đúng `region`!",
                model="gemini-3.8-flash",
                reasoning_effort="low",
                send_image=False,
            )
            p_alt = resp_alt.get("parsed") if isinstance(resp_alt, Mapping) else None
            if isinstance(p_alt, Mapping):
                parsed = dict(p_alt)

    return parsed
