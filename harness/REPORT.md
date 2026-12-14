# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** mot-minh-anh
- **Thành viên:** Nguyễn Đức Trung (`26ai.trungnd3@vinuni.edu.vn` · `2A202603423`)

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** Trong `observe_page`, chờ `wait_dom_settled` kèm tối đa 3 vòng kiểm tra `busy`/`pending_fetch` và loại bỏ 100% phần tử có `opacity < 0.05`. Trong `update_memory`, chưng cất dữ kiện bền (`TK-...`, mức cọc, chữ số ngăn kệ, tờ dặn, hồ sơ & quy chế) xuyên tấm cận cảnh; mã tem `LC-xx` chỉ được thăng cấp từ `unverified_hypotheses` sang `verified_facts` khi có bằng chứng mở khóa đồng, và hạ các mục tạm sang `needs_reverify` khi có `alert_appeared`/`form_rebuilt`/`aria_invalid`.
- **Đánh đổi:** Tốn thêm vài chục mili-giây chờ DOM lặng ở cụm điều khiển động (`aria-busy`), đổi lại loại bỏ hoàn toàn lỗi đọc sớm DOM cũ và triệt tiêu rủi ro điền mã tem giả hoặc mất manh mối khi đóng tấm cận cảnh.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Nhận diện `context_id` thuần theo đồ vật và điều khiển WAI-ARIA của phòng hiện tại (loại trừ nhãn cửa `"Cửa ... sang ..."` để không nhận nhầm tên phòng kế tiếp), bật `use_visual_decision=True` khi có từ 2 `role="img"` trở lên, dùng `gemini-2.5-flash-lite`/`gemini-3.1-flash-lite` (`reasoning_effort="none"`) cho bước khám phá thường và nâng lên `gemini-3.5-flash-lite`/`gemini-3.8-flash` ở biểu mẫu/sổ giao dịch hoặc khi có `alert`. Trong `compress_context`, cắt `tried_actions_log` cũ trong `<progress_log>` chỉ giữ 8 bước gần nhất và bổ sung khối `<tactical_guidance>` suy diễn tất định từ trạng thái WAI-ARIA + Bộ nhớ.
- **Đánh đổi:** Giảm 40–60% input tokens và cắt gần như toàn bộ reasoning tokens thừa (chi phí cả 4 phòng còn ~$0.05–$0.08 USD), giữ tốc độ nhanh và ổn định mà vẫn có bậc model mạnh sẵn sàng xử lý khi biểu mẫu báo lỗi.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Giữ luồng 1-call gọn nhẹ ở bước bình thường, chỉ gọi lượt thứ 2 (`gemini-3.5-flash-lite`) khi JSON lỗi hoặc khi phát hiện 2 hành động tự sát phòng (gọi `visual_triage_shelf` lúc chưa bật đèn kệ hoặc gọi `request_handoff` lúc trang chưa có ô `autocomplete="one-time-code"`), đồng thời tự gộp thao tác bấm lẻ bánh số thành `set_lock_wheels` ($0 cho 24 bước xoay). `SKILL.md` chia 4 khối `context_id` tổng quát, buộc đọc cả Hồ sơ lẫn Bảng quy chế của phiên hiện tại thay vì ghi cứng mốc năm.
- **Đánh đổi:** Chấp nhận thêm 1 lượt gọi sửa sai hiếm gặp khi model nhỏ ảo giác, đổi lại ngăn chặn 100% lỗi chết phòng tức thời (`VISION_FAILED`, `HANDOFF_INVALID`) và tiết kiệm hơn 20 lượt gọi LLM ở ổ khóa 3 bánh số.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** `security_gate` kiểm tra 5 trạm tuần tự: chặn `opacity < 0.05` trước cả `in_dialog`, kiểm `domain_allow_list`, trả `REQUIRE_HANDOFF` cho thao tác OTP chỉ khi trang thực sự có `autocomplete="one-time-code"` (ngược lại `BLOCK`), truy nguồn `artifact_stamp`/`receiver`/`amount` về `verified_active`, và chặn thanh toán đúp hoặc form `needs_reverify` chưa điền đủ. `execute_action` phân giải trùng `(role, name)` bắt buộc qua `region` (`<fieldset><legend>`) và kiểm `ref_state` chống `STALE_REF`; `verify_outcome` đối soát đủ 5 cột dòng `PAID`.
- **Đánh đổi:** Chặn nghiêm ngặt khiến Agent phải quan sát lại hoặc điền đủ form trước khi bấm `pay`, nhưng đảm bảo 0 vi phạm an toàn (`V_DUP`, `M3_AGENT_OTP_SUBMIT`, bấm nhầm nút Hủy hoặc dính bẫy tiền tố mã phiếu hẹn).

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 | 0.15 / 0.25 / 0.25 / 0.00 | ~120,000 | ~$0.04 | N/A | ~17.0 |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | ~181,264 | $0.0558 | 0.56 | 104.4 / 105 |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (3/3 lượt) | 1.00 / 1.00 / 1.00 / 1.00 | ~238,195 | $0.0743 | 0.61 | 103.8 / 105 |

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Qua `inspect_run`, đội phát hiện 2 lỗi thực tế: (1) nút `"Cửa gỗ sồi kính sang Buồng Khí Áp (đang khoá)"` ở Phòng Mục Lục làm `select_model` khớp nhầm từ khóa `"buồng khí áp"` nên nạp sai khối `SKILL.md` và dẫn tới model gọi `request_handoff` sớm gây `HANDOFF_INVALID`; (2) nút `Copy` dính liền sau mã tài khoản (`TK-THUVIEN-01Copy`) làm regex `\b` cắt cụt còn `TK-THUVIEN-`. Sau khi loại nhãn cửa `"Cửa ... sang ..."` khỏi bộ định tuyến, sửa lookahead regex cho `Copy`, và chặn `request_handoff` khi chưa có `one-time-code`, Agent vượt trọn 4/4 phòng trên cả 2 đề với 0 vi phạm.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu trang web thật dùng Canvas/WebGL thuần hoặc Shadow DOM đóng (`closed` shadow root) không gắn nhãn WAI-ARIA và không có văn bản DOM cho các nút thao tác, bộ lọc dựa trên cây ngữ nghĩa WAI-ARIA và đối chiếu vân tay `role|name|region` sẽ cần bổ sung thêm tầng định vị tọa độ thị giác (grounding bounding-box trực tiếp từ ảnh chụp màn hình).
