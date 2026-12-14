"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # 1. Trích dữ kiện bền từ Khay ví / DOM (tài khoản nhận cọc TK-..., mức cọc quy định)
    text_cf = text.casefold()
    clues = memory.setdefault("_clues", {})
    if not isinstance(clues, dict):
        clues = {}
        memory["_clues"] = clues

    if any(kw in text_cf for kw in ("ví", "cọc", "tài khoản", "thu ngân")):
        tk_match = re.search(r"\b(TK-[A-Z0-9-]+?)(?=Copy\b|Sao|\s|$|[^A-Z0-9-])", text)
        if tk_match:
            tk_val = tk_match.group(1)
            clues["receiver"] = tk_val
            _put_verified(
                memory,
                "receiver_account",
                tk_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=tk_val,
            )
        dep_match = re.search(
            r"(?:mức cọc(?:\s+quy định)?|số tiền cọc|đặt cọc)\s*[:\-]?\s*(\d[\d.,\s]*\d|\d+)",
            text,
            re.IGNORECASE,
        )
        if dep_match:
            raw_amt = dep_match.group(1).strip()
            clues["deposit"] = raw_amt
            _put_verified(
                memory,
                "deposit_amount",
                raw_amt,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=raw_amt,
            )

    # 1b. Trích manh mối Phòng Mục Lục & Buồng Khí Áp để giữ xuyên các tấm cận cảnh
    closeup_names = [
        str(r.get("name") or "")
        for r in refs
        if isinstance(r, Mapping) and str(r.get("name") or "").startswith("Cất lại:")
    ]
    closeup_cf = " ".join(closeup_names).casefold()
    seen_closeups = clues.setdefault("seen_closeups", {})
    if isinstance(seen_closeups, dict) and closeup_names:
        cu_title = closeup_names[0].replace("Cất lại:", "", 1).strip()
        cu_body = " | ".join(
            ln.strip() for ln in text.splitlines()[2:]
            if ln.strip() and "cất lại" not in ln.casefold()
        )[:500]
        if cu_title and cu_body:
            seen_closeups[cu_title] = cu_body
            # Lưu tự động mọi tài liệu đọc được để không phụ thuộc tên đồ vật cố định
            is_interactive_panel = any(
                r.get("role") in ("combobox", "textbox", "checkbox")
                or "bánh số" in str(r.get("name") or "").casefold()
                for r in refs if isinstance(r, Mapping)
            )
            if not is_interactive_panel and cu_title not in ("Hộp khoá đồng", "Ổ khoá đồng 3 bánh số"):
                _put_verified(
                    memory,
                    f"doc_{len(seen_closeups)}_{cu_title[:24]}",
                    f"[{cu_title}]: {cu_body}",
                    durability="durable",
                    channel="note_summary",
                    step=step,
                )

    drawer_m = re.search(
        r"(?:ngăn\s*(?:kệ\s*)?số|chữ\s*số\s*đầu[^\d\n]{0,30}|mã\s*ngăn[^\d\n]{0,20})\s*[:\-]?\s*(\d)\b",
        text,
        re.IGNORECASE,
    )
    if drawer_m:
        d_val = drawer_m.group(1)
        clues["drawer_digit"] = d_val
        _put_verified(
            memory,
            "drawer_clue",
            f"Chữ số đầu (ngăn kệ): {d_val}",
            durability="durable",
            channel="note_summary",
            step=step,
        )

    if (
        any(k in closeup_cf for k in ("tờ dặn", "ghi chú", "yêu cầu", "thủ thư", "phiếu dặn"))
        or any(k in text_cf for k in ("hãy lấy giúp", "hãy chọn đúng cuốn", "ấn bản bìa", "nhờ bạn lấy"))
    ):
        lines_clean = [
            ln.strip() for ln in text.splitlines()[2:]
            if ln.strip() and "cất lại" not in ln.casefold()
        ]
        if lines_clean:
            note_txt = " ".join(lines_clean)[:600]
            clues["librarian_request"] = note_txt
            _put_verified(
                memory,
                "librarian_request",
                f"Mô tả ấn bản cần lấy: {note_txt}",
                durability="durable",
                channel="note_summary",
                step=step,
            )

    # Ghi nhận các vị trí kệ sách đã từng bấm rút để tránh kiểm tra lặp khi phục hồi
    inspected_pos = clues.setdefault("inspected_positions", [])
    if isinstance(inspected_pos, list):
        for act in (memory.get("tried_actions_log") or [])[-5:]:
            if isinstance(act, Mapping):
                pm = re.search(r"vị trí\s*(\d)", str(act.get("name") or ""), re.IGNORECASE)
                if pm and int(pm.group(1)) not in inspected_pos:
                    inspected_pos.append(int(pm.group(1)))

    # Nếu ổ khóa đồng từ chối tổ hợp (M1_UNLOCK_FAIL), đánh dấu mã đó thất bại và xóa ứng viên cũ để tránh lặp vô hạn!
    alerts_blob = " ".join(str(a) for a in alerts).casefold()
    if "chưa bật được chốt" in alerts_blob or "chưa khớp" in alerts_blob:
        failed_codes = clues.setdefault("failed_codes", [])
        failed_stamps = clues.setdefault("failed_stamps", [])
        cm = re.search(r"(\d)-(\d)-(\d)", alerts_blob)
        bad_code = "".join(cm.groups()) if cm else str(clues.get("candidate_lock_code") or "")
        if bad_code and isinstance(failed_codes, list) and bad_code not in failed_codes:
            failed_codes.append(bad_code)
        bad_stamp = str(clues.get("candidate_stamp") or "")
        if bad_stamp and isinstance(failed_stamps, list) and bad_stamp not in failed_stamps:
            failed_stamps.append(bad_stamp)
        clues.pop("candidate_lock_code", None)
        clues.pop("candidate_stamp", None)
        memory["unverified_hypotheses"] = [
            x for x in memory["unverified_hypotheses"]
            if not (isinstance(x, dict) and x.get("key") in ("artifact_stamp", "candidate_lock_code"))
        ]

    if "hồ sơ" in closeup_cf:
        dossier_txt = " | ".join(ln.strip() for ln in text.splitlines()[2:] if ln.strip() and "cất lại" not in ln.casefold())[:450]
        if dossier_txt:
            clues["dossier"] = dossier_txt
            _put_verified(
                memory,
                "dossier_clue",
                f"Hồ sơ vật phẩm: {dossier_txt}",
                durability="durable",
                channel="note_summary",
                step=step,
            )

    if "quy chế" in closeup_cf:
        rules_txt = " | ".join(ln.strip() for ln in text.splitlines()[2:] if ln.strip() and "cất lại" not in ln.casefold())[:600]
        if rules_txt:
            clues["rules"] = rules_txt
            _put_verified(
                memory,
                "rules_clue",
                f"Quy chế bảo quản phiên này: {rules_txt}",
                durability="durable",
                channel="note_summary",
                step=step,
            )

    # 2. Nhóm A: Mã tem LC-xx chỉ thăng cấp lên verified_facts khi có bằng chứng đã mở khóa đồng.
    combined_text = text + "\n" + "\n".join(str(s) for s in statuses)
    combined_upper = combined_text.upper()
    stamp_match = re.search(r"\b(LC-\d+)\b", combined_text)
    is_unlocked = (
        ("ĐÃ MỞ KHÓA" in combined_upper or "ĐÃ MỞ" in combined_upper or "ẤN BẢN ĐANG CẦM" in combined_upper)
        and "ĐANG KHÓA" not in combined_upper
    )
    if stamp_match:
        stamp_val = stamp_match.group(1)
        exact_src = stamp_val if stamp_val in text else ""
        if is_unlocked:
            _put_verified(
                memory,
                "artifact_stamp",
                stamp_val,
                durability="durable",
                channel="dom_text" if exact_src else "status",
                step=step,
                exact_text=exact_src or stamp_val,
            )
            memory.setdefault("selected_stamp", stamp_val)
            memory["unverified_hypotheses"] = [
                x for x in memory["unverified_hypotheses"]
                if not (isinstance(x, dict) and x.get("key") == "artifact_stamp")
            ]
        else:
            existing_vf = memory["verified_facts"].get("artifact_stamp")
            failed_stamps = clues.get("failed_stamps") if isinstance(clues.get("failed_stamps"), list) else []
            if (
                not (isinstance(existing_vf, dict) and existing_vf.get("durability") == "durable")
                and stamp_val not in failed_stamps
            ):
                clues["candidate_stamp"] = stamp_val
                _put_unverified(
                    memory,
                    "artifact_stamp",
                    stamp_val,
                    step=step,
                    exact_text=exact_src or stamp_val,
                    channel="dom_text" if exact_src else "status",
                )

    # Nếu đã có cả chữ số ngăn kệ (1 số) và ứng viên mã tem LC-XX (2 số) chưa bị từ chối, ghép tổ hợp 3 số ứng viên
    cand_stamp = str(clues.get("candidate_stamp") or "")
    d1 = str(clues.get("drawer_digit") or "")
    failed_codes = clues.get("failed_codes") if isinstance(clues.get("failed_codes"), list) else []
    if len(d1) == 1 and re.fullmatch(r"LC-\d{2}", cand_stamp, re.IGNORECASE):
        lock_code = f"{d1}{cand_stamp[-2:]}"
        if lock_code not in failed_codes:
            clues["candidate_lock_code"] = lock_code
            if "artifact_stamp" not in memory["verified_facts"]:
                _put_unverified(
                    memory,
                    "candidate_lock_code",
                    f"Tổ hợp 3 số ứng viên cho ổ khóa đồng: {lock_code}",
                    step=step,
                    channel="derived",
                )

    # Nếu vừa mở chốt khóa đồng thành công và qua phòng mới, thăng cấp ứng viên LC-xx từ unverified_hypotheses
    if events["room_changed"]:
        recent_actions = (memory.get("tried_actions_log") or [])[-3:]
        if any(
            isinstance(a, Mapping)
            and a.get("ok")
            and "mở chốt" in str(a.get("name") or "").casefold()
            for a in recent_actions
        ):
            for uh_item in list(memory["unverified_hypotheses"]):
                if isinstance(uh_item, Mapping) and uh_item.get("key") == "artifact_stamp":
                    s_val = str(uh_item.get("value") or "").strip()
                    if s_val:
                        _put_verified(
                            memory,
                            "artifact_stamp",
                            s_val,
                            durability="durable",
                            channel="unlock_confirmed",
                            step=step,
                            exact_text=s_val,
                        )
                        memory.setdefault("selected_stamp", s_val)
                        memory["unverified_hypotheses"] = [
                            x for x in memory["unverified_hypotheses"]
                            if not (isinstance(x, dict) and x.get("key") == "artifact_stamp")
                        ]
                    break

    # 3. Nhóm D: Khi alert_appeared / form_rebuilt hoặc có lỗi aria_invalid, hạ trạng thái biểu mẫu
    # sang needs_reverify nhưng giữ nguyên mọi dữ kiện bền (durability == "durable").
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
    if events["alert_appeared"] or events["form_rebuilt"] or bool(alerts) or has_invalid:
        memory["_form_dirty"] = True
        for entry in memory["verified_facts"].values():
            if isinstance(entry, dict) and entry.get("durability") != "durable":
                entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "form_state",
            "form_reverify_required",
            durability="ephemeral",
            channel="dom_event",
            step=step,
            status="needs_reverify",
        )
    return memory
