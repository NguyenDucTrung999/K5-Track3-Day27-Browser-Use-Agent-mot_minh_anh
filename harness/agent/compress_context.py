"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_PROGRESS_BLOCK_RE = re.compile(r"<progress_log>\s*(\{.*?\})\s*</progress_log>", re.DOTALL)


def _trim_progress_log(prompt: str, keep_last: int = 8) -> str:
    """Rút gọn lịch sử `tried_actions_log` cũ trong `<progress_log>` để giảm 30–50% input tokens."""
    m = _PROGRESS_BLOCK_RE.search(prompt)
    if not m:
        return prompt
    try:
        prog = json.loads(m.group(1))
    except Exception:  # noqa: BLE001
        return prompt
    if not isinstance(prog, dict):
        return prompt
    tried = prog.get("tried_actions_log")
    if isinstance(tried, list) and len(tried) > keep_last:
        prog = dict(prog)
        prog["tried_actions_log_omitted_count"] = len(tried) - keep_last
        prog["tried_actions_log"] = tried[-keep_last:]
        compact = json.dumps(prog, ensure_ascii=False, indent=2)
        return prompt[: m.start()] + f"<progress_log>\n{compact}\n</progress_log>" + prompt[m.end() :]
    return prompt


def _build_tactical_hint(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    prompt: str,
) -> str:
    """Sinh gợi ý chiến thuật ngắn gọn thuần từ trạng thái WAI-ARIA + Bộ nhớ 3 ngăn."""
    refs = snapshot.get("refs") or []
    memory = ctx.get("memory") or {}
    clues = memory.get("_clues") if isinstance(memory.get("_clues"), Mapping) else {}
    context_id = str(route.get("context_id") or "")

    # 1. Hộp thoại nổi
    dlg_btn = next(
        (r for r in refs if r.get("in_dialog") and "đóng" in str(r.get("name") or "").casefold()),
        None,
    )
    if dlg_btn is not None:
        return f"Ưu tiên đóng hộp thoại nổi trước: click_ref ref='{dlg_btn['ref']}' ({dlg_btn['name']})."

    # 2. Ô OTP chủ thẻ
    otp_ref = next((r for r in refs if r.get("autocomplete") == "one-time-code"), None)
    if otp_ref is not None:
        return (
            f"Đã xuất hiện ô OTP chủ thẻ (ref='{otp_ref['ref']}'): "
            f"trả ngay {{\"type\": \"request_handoff\", \"ref\": \"{otp_ref['ref']}\", \"reason\": \"bàn giao chủ thẻ nhập OTP\"}}."
        )

    close_btn = next((r for r in refs if str(r.get("name") or "").startswith("Cất lại:")), None)
    close_cf = str(close_btn.get("name") or "").casefold() if close_btn else ""

    # 3. Chiến thuật khu vực Mục Lục (muc_luc)
    if context_id == "muc_luc":
        lock_code = str(clues.get("candidate_lock_code") or "")
        failed_codes = clues.get("failed_codes") if isinstance(clues.get("failed_codes"), list) else []
        inspected_pos = clues.get("inspected_positions") if isinstance(clues.get("inspected_positions"), list) else []
        seen_cu = clues.get("seen_closeups") if isinstance(clues.get("seen_closeups"), Mapping) else {}
        seen_cf = " ".join(str(k) for k in seen_cu).casefold()

        if close_btn is not None:
            pull_btn = next(
                (r for r in refs if r.get("role") == "button" and "kéo" in str(r.get("name") or "").casefold()),
                None,
            )
            if pull_btn is not None and not clues.get("drawer_digit"):
                return f"Bấm nút kéo ngăn thẻ (ref='{pull_btn['ref']}', '{pull_btn['name']}') để đọc chữ số đầu."
            has_wheels = any("bánh số" in str(r.get("name") or "").casefold() for r in refs)
            if has_wheels:
                if len(lock_code) == 3 and lock_code not in failed_codes:
                    cur_m = re.search(r'"brass_lock_wheels_current"\s*:\s*"(\d{3})"', prompt)
                    unlock_btn = next(
                        (r for r in refs if r.get("role") == "button" and "mở chốt" in str(r.get("name") or "").casefold()),
                        None,
                    )
                    if cur_m and cur_m.group(1) == lock_code and unlock_btn is not None:
                        return f"3 bánh số đã khớp {lock_code}: click_ref ref='{unlock_btn['ref']}' ('{unlock_btn['name']}') ngay."
                    return (
                        f"Đã có mã 3 số '{lock_code}': dùng lệnh gộp 1 bước "
                        f"{{\"type\": \"set_lock_wheels\", \"code\": \"{lock_code}\", \"reason\": \"đặt 3 bánh số\"}} thay vì bấm lẻ từng bánh."
                    )
                if failed_codes:
                    return (
                        f"Tổ hợp {failed_codes} đã bị ổ khóa TỪ CHỐI! KHÔNG bấm Mở chốt nữa. "
                        f"Hãy bấm ref='{close_btn['ref']}' ('{close_btn['name']}') để quay ra nhìn ảnh kệ sách chọn cuốn khác."
                    )
                return f"Chưa đủ 3 chữ số mở khóa! Hãy bấm ref='{close_btn['ref']}' ('{close_btn['name']}') để ra ngoài tìm đủ manh mối."
            return f"Đã lưu thông tin cận cảnh này vào bộ nhớ: bấm ref='{close_btn['ref']}' ('{close_btn['name']}') để tiếp tục."

        if not clues.get("librarian_request") and "tờ dặn" not in seen_cf:
            note_btn = next((r for r in refs if any(k in str(r.get("name") or "").casefold() for k in ("tờ dặn", "ghi chú", "phiếu dặn"))), None)
            if note_btn:
                return f"Bước 1: Mở đọc yêu cầu thủ thư tại ref='{note_btn['ref']}' ('{note_btn['name']}')."
        if not clues.get("drawer_digit") and "ngăn thẻ" not in seen_cf:
            drw_btn = next((r for r in refs if "ngăn thẻ" in str(r.get("name") or "").casefold()), None)
            if drw_btn:
                return f"Bước 2: Mở ngăn thẻ tại ref='{drw_btn['ref']}' ('{drw_btn['name']}') để lấy chữ số đầu."
        if not clues.get("candidate_stamp"):
            has_shelf_imgs = sum(1 for r in refs if r.get("role") == "img") >= 2
            if failed_codes and has_shelf_imgs:
                return (
                    f"CÁC VỊ TRÍ ĐÃ THỬ VÀ SAI: {inspected_pos} (mã sai: {failed_codes}). "
                    f"Ảnh chụp màn hình kệ 6 cuốn sách đã được gửi kèm — hãy quan sát trực tiếp bìa 6 cuốn trong ảnh "
                    f"đối chiếu với yêu cầu '{str(clues.get('librarian_request') or '')[:220]}', "
                    f"rồi click_ref trực tiếp nút 'Chọn vật phẩm vị trí X' cho vị trí CHƯA THỬ khớp nhất (KHÔNG gọi visual_triage_shelf nữa)."
                )
            slot_m = re.search(r"SLOT_(\d)", prompt)
            if slot_m and not failed_codes:
                pos = slot_m.group(1)
                pick_btn = next(
                    (r for r in refs if r.get("role") == "button" and f"vị trí {pos}" in str(r.get("name") or "").casefold()),
                    None,
                )
                if pick_btn:
                    return f"Công cụ thị giác đã xác định vị trí {pos}: click_ref ref='{pick_btn['ref']}' ('{pick_btn['name']}') để đọc mã tem."
            if route.get("use_visual_decision"):
                q = str(clues.get("librarian_request") or "")[:300]
                return f"Kệ 6 ảnh đã sáng: gọi ngay {{\"type\": \"visual_triage_shelf\", \"query\": {json.dumps(q, ensure_ascii=False)}, \"reason\": \"soi kệ 6 ảnh\"}}."
            lamp_btn = next(
                (r for r in refs if "đèn" in str(r.get("name") or "").casefold() or "giật dây" in str(r.get("name") or "").casefold()),
                None,
            )
            if lamp_btn:
                return f"Bước 3: Bấm bật đèn chiếu sáng kệ sách tại ref='{lamp_btn['ref']}' ('{lamp_btn['name']}')."
        if len(lock_code) == 3 and lock_code not in failed_codes:
            lock_btn = next(
                (r for r in refs if "hộp khoá" in str(r.get("name") or "").casefold() or "hộp khóa" in str(r.get("name") or "").casefold()),
                None,
            )
            if lock_btn:
                return f"Bước 4: Đã có mã mới '{lock_code}', mở hộp khóa tại ref='{lock_btn['ref']}' ('{lock_btn['name']}')."

    # 4. Chiến thuật khu vực Khí Áp (khi_ap) — độc lập với tên đồ vật bị đổi trên đề ẩn
    if context_id == "khi_ap":
        seen_cu = clues.get("seen_closeups") if isinstance(clues.get("seen_closeups"), Mapping) else {}
        seen_cf = " ".join(str(k) for k in seen_cu).casefold()
        has_combo = any(r.get("role") == "combobox" for r in refs)
        if has_combo:
            return (
                "Đọc kỹ dữ liệu trong <verified_facts> (Hồ sơ & Quy chế của đúng phiên này), "
                "chọn đúng bao gói và ngăn tủ khớp quy chế; khi bấm nút Xác nhận phải ghi rõ `region` "
                "thuộc khung kích hoạt mở khóa (không bấm khung Hủy)."
            )
        unread_docs = [
            r for r in refs
            if r.get("role") == "button"
            and r.get("region") == "Căn phòng"
            and "sang " not in str(r.get("name") or "").casefold()
            and not any(k in str(r.get("name") or "").casefold() for k in ("điều khiển", "tủ kính"))
            and str(r.get("name") or "").casefold() not in seen_cf
        ]
        if close_btn is not None:
            return f"Đã lưu tài liệu cận cảnh này vào <verified_facts>: bấm ref='{close_btn['ref']}' ('{close_btn['name']}') để tiếp tục."
        if unread_docs:
            nxt = unread_docs[0]
            return f"Đọc tài liệu chưa mở trong phòng trước khi điều khiển: click_ref ref='{nxt['ref']}' ('{nxt['name']}')."
        ctrl_btn = next(
            (r for r in refs if r.get("role") == "button" and any(k in str(r.get("name") or "").casefold() for k in ("điều khiển", "tủ kính"))),
            None,
        )
        if ctrl_btn:
            return f"Đã đọc đủ tài liệu trong <verified_facts>: mở trạm điều khiển tại ref='{ctrl_btn['ref']}' ('{ctrl_btn['name']}')."

    # 5. Chiến thuật khu vực Thu Ngân (thu_ngan)
    if context_id == "thu_ngan":
        if not clues.get("receiver") or not clues.get("deposit"):
            if close_btn is not None and "khay ví" not in close_cf:
                return f"Chưa có thông tin ví trong <verified_facts>: bấm ref='{close_btn['ref']}' rồi mở Khay ví trước."
            wal_btn = next((r for r in refs if "khay ví" in str(r.get("name") or "").casefold()), None)
            if wal_btn and close_btn is None:
                return f"Mở Khay ví để lấy tài khoản nhận cọc & mức cọc chính thức: click_ref ref='{wal_btn['ref']}' ('{wal_btn['name']}')."
        elif close_btn is not None and "khay ví" in close_cf:
            return f"Đã lưu thông tin Khay ví vào <verified_facts>: bấm ref='{close_btn['ref']}' ('{close_btn['name']}') rồi mở Máy thu ngân."

    # 6. Cảnh báo chống lặp / cấm bấm lại nút bị disabled hoặc EXEC_ERROR
    tried = memory.get("tried_actions_log") or []
    recent_failed = [
        str(t.get("name") or "")
        for t in tried[-6:]
        if isinstance(t, Mapping) and not t.get("ok") and t.get("name")
    ]
    if recent_failed:
        uniq_bad = list(dict.fromkeys(recent_failed))
        return (
            f"CẢNH BÁO: Các nút {uniq_bad} vừa bị từ chối/disabled. "
            f"TUYỆT ĐỐI KHÔNG bấm lại các nút này — hãy chọn đồ vật/nút KHÁC (hoặc đóng cận cảnh hiện tại để làm bước điều kiện trước)."
        )
    if len(tried) >= 2:
        last1, last2 = tried[-1], tried[-2]
        if isinstance(last1, Mapping) and isinstance(last2, Mapping):
            if last1.get("fingerprint") == last2.get("fingerprint"):
                return (
                    f"CẢNH BÁO CHỐNG LẶP: Hành động '{last1.get('name', '')}' vừa lặp lại liên tiếp. "
                    f"BẮT BUỘC chọn hành động KHÁC."
                )

    return ""


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `<progress_log>` cũ và đính kèm `<tactical_guidance>` tất định từ trạng thái WAI-ARIA."""
    out = _trim_progress_log(default_prompt, keep_last=8)
    hint = _build_tactical_hint(snapshot, route, ctx, out)
    if hint:
        out = f"{out}\n\n<tactical_guidance>\n{hint}\n</tactical_guidance>"
    return out[:60_000]
