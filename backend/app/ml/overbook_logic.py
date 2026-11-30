"""
Logic gợi ý overbooking dựa trên risk_score đã tính từ Module 1.

Đây là rule-engine dựa trên bài toán overbooking kinh điển (critical fractile / newsvendor
problem, cách ngành hàng không tính số ghế overbook), KHÔNG phải quy tắc "cộng thô risk_score
của nhiều lịch hẹn rồi so với 1.0" như bản trước đây.

TẠI SAO PHẢI ĐỔI CÔNG THỨC:
Công thức cũ (tổng risk_score các lịch CÙNG 1 slot >= 1.0) chỉ có ý nghĩa khi 1 slot có sẵn
NHIỀU lịch hẹn để cộng — đúng với kiểu dữ liệu giả lập cũ. Nhưng hệ thống hiện chặn mỗi slot
chỉ có 1 lịch hẹn cho tới khi lễ tân CHỦ ĐỘNG chấp nhận gợi ý overbook (xem main.py). Vì vậy khi
vận hành thật, một slot thường chỉ có 1 lịch hẹn để xét — cộng "tổng" của một số duy nhất gần
như không bao giờ chạm 1.0, khiến Module 2 gần như không bao giờ gợi ý được gì. Công thức dưới
đây sửa đúng gốc: quyết định dựa trên XÁC SUẤT của slot đó, đúng với cả trường hợp 1 lịch hẹn.

CƠ SỞ TOÁN HỌC (critical fractile):
Gọi:
    p = P(slot này có ít nhất 1 người không đến)      (ước lượng từ risk_score của Module 1)
    B = lợi ích khi lấp được 1 chỗ trống nhờ có người bỏ hẹn (doanh thu 1 lượt khám cứu được)
    C = chi phí khi nhận thêm nhưng KHÔNG ai bỏ hẹn (2 khách cùng đến 1 slot: phải chờ/dời lịch,
        giảm sự hài lòng của khách)

Kỳ vọng lợi ích khi NHẬN THÊM 1 khách chờ = p * B        (có người bỏ hẹn -> suất thêm lấp đúng chỗ)
Kỳ vọng chi phí khi NHẬN THÊM              = (1-p) * C   (không ai bỏ hẹn -> 2 khách cùng đến)

Nên nhận thêm khi lợi ích kỳ vọng > chi phí kỳ vọng:
    p * B > (1-p) * C
    p / (1-p) > C / B = k        (k = "tỉ lệ chi phí/lợi ích")
    <=>  p > k / (1 + k)                                                                  (*)

Ý nghĩa của k (cost_ratio):
    k = 1.0 (mặc định, trung lập): 1 lần dồn khách coi như tệ bằng đúng 1 lượt khám bị mất
             -> ngưỡng p > 0.5
    k = 2.0 (thận trọng hơn): dồn khách bị coi là tệ gấp đôi mất 1 lượt khám -> ngưỡng p > 0.667
    k = 0.5 (ưu tiên doanh thu hơn): ngưỡng chỉ cần p > 0.333

Khi 1 slot có NHIỀU lịch hẹn (dữ liệu cũ, hoặc slot đã overbook qua nhiều vòng), p là xác suất
"có ít nhất 1 người trong số họ không đến", tính đúng theo phân phối Poisson-Binomial:
    P(tất cả đều đến) = tích (1 - risk_i) với mọi i
    p = 1 - P(tất cả đều đến)
Cách này thay cho việc cộng thô risk_score (cộng thô có thể vượt quá 1, không còn là xác suất
hợp lệ, và không tương đương phép tính xác suất đúng).

LƯU Ý QUAN TRỌNG: risk_score do XGBoost trả ra là điểm số xếp hạng (ranking score), chưa chắc là
một xác suất đã được hiệu chỉnh (calibrated probability). Công thức (*) chỉ đúng ý nghĩa khi
risk_score ~ xác suất thật. Bước tiếp theo nên làm là hiệu chỉnh mô hình bằng Platt scaling hoặc
Isotonic Regression để ngưỡng này có ý nghĩa thống kê chính xác trong thực tế.
"""

from typing import List, Dict


def probability_at_least_one_no_show(risk_scores: List[float]) -> float:
    """P(có ít nhất 1 người trong slot không đến) = 1 - P(tất cả đều đến)."""
    p_all_show = 1.0
    for r in risk_scores:
        p_all_show *= max(0.0, 1.0 - r)
    return 1.0 - p_all_show


def suggest_overbooking(
    appointments_in_slot: List[Dict],
    threshold: float = 0.3,
    cost_ratio: float = 1.0,
) -> dict:
    """
    appointments_in_slot: danh sách các lịch hẹn CÙNG khung giờ, mỗi item dạng:
        {"appointment_id": int, "risk_score": float}
    threshold: từ mức risk_score này, một lịch hẹn được coi là "rủi ro cao" — chỉ dùng để gợi ý
        hành động "gửi xác nhận lại", KHÔNG dùng để quyết định overbook (xem cost_ratio).
        Mặc định 0.3, khớp với ngưỡng "cao" đã chọn lại dựa trên dữ liệu thật SAU KHI hiệu chỉnh
        model — xem RISK_HIGH_THRESHOLD ở app/main.py và bảng quét ngưỡng ở app/ml/train.py.
        Ngưỡng cũ 0.6 chỉ còn bắt được ~3% ca bỏ hẹn thật sau khi hiệu chỉnh, gần như vô dụng.
    cost_ratio (k): chi phí khi dồn khách (2 người cùng đến 1 slot) so với lợi ích lấp được
        1 chỗ trống nhờ có người bỏ hẹn. Xem công thức (*) ở đầu file. Tăng k để hệ thống
        thận trọng hơn (ít gợi ý overbook hơn).
        LƯU Ý: đây là LỰA CHỌN KINH DOANH của phòng khám, không phải con số suy ra từ dữ liệu.
        Mặc định của hàm là k=1.0 (trung lập, ngưỡng quyết định p > 50%) — theo bảng quét ngưỡng
        thật, p > 50% chỉ xảy ra ở ~2% lịch hẹn nên gần như không bao giờ gợi ý. Vì vậy ỨNG DỤNG
        không dùng mặc định này mà truyền OVERBOOK_COST_RATIO=0.43 (định nghĩa ở app/ml/scoring.py),
        cho ngưỡng quyết định ~30%, trùng mốc "rủi ro cao". Muốn hệ thống thận trọng hơn thì tăng
        k, muốn chủ động nhận thêm khách hơn thì giảm k.
    """
    if not appointments_in_slot:
        return {"error": "Không có lịch hẹn nào trong slot này"}

    risk_scores = [a["risk_score"] for a in appointments_in_slot]
    high_risk = [a for a in appointments_in_slot if a["risk_score"] >= threshold]

    # Xác suất thật của việc "có ít nhất 1 người không đến" trong slot này (Poisson-Binomial).
    # Với đúng 1 lịch hẹn (trường hợp phổ biến nhất khi vận hành thật), p_no_show = risk_score đó.
    p_no_show = probability_at_least_one_no_show(risk_scores)

    # Ngưỡng theo công thức critical fractile của bài toán overbooking — xem lời giải ở đầu file
    critical_threshold = cost_ratio / (1 + cost_ratio)
    recommend_overbook = p_no_show > critical_threshold

    # expected_no_shows: số ca không đến KỲ VỌNG trong slot (tổng risk_score) — vẫn giữ để hiển thị
    # cho lễ tân biết quy mô rủi ro, nhưng KHÔNG dùng số này để ra quyết định (khác bản cũ).
    expected_no_shows = sum(risk_scores)

    actions = []
    if recommend_overbook:
        actions.append(
            f"Có thể nhận thêm 1 lịch chờ cho khung giờ này "
            f"(xác suất có người bỏ hẹn ước tính {p_no_show * 100:.0f}%, "
            f"ngưỡng cần vượt {critical_threshold * 100:.0f}%)"
        )
    for a in high_risk:
        actions.append(f"Gửi xác nhận lại cho appointment_id={a['appointment_id']} (risk={a['risk_score']:.2f})")

    return {
        "total_appointments": len(appointments_in_slot),
        "high_risk_count": len(high_risk),
        "expected_no_shows": round(expected_no_shows, 2),
        "probability_no_show": round(p_no_show, 4),
        "critical_threshold": round(critical_threshold, 4),
        "recommend_overbook": recommend_overbook,
        "actions": actions,
    }


if __name__ == "__main__":
    import json

    print("== Ca 1: slot chỉ có 1 lịch hẹn rủi ro cao — TRƯỜNG HỢP PHỔ BIẾN NHẤT khi vận hành thật ==")
    print(json.dumps(
        suggest_overbooking([{"appointment_id": 101, "risk_score": 0.75}]),
        indent=2, ensure_ascii=False,
    ))
    print("(Công thức cũ sẽ KHÔNG gợi ý gì ở đây vì tổng = 0.75 < 1.0, dù rủi ro rất cao)")

    print("\n== Ca 2: giống dữ liệu cũ — slot có nhiều lịch hẹn (kiểu dữ liệu giả lập) ==")
    sample = [
        {"appointment_id": 101, "risk_score": 0.75},
        {"appointment_id": 102, "risk_score": 0.20},
        {"appointment_id": 103, "risk_score": 0.68},
    ]
    print(json.dumps(suggest_overbooking(sample), indent=2, ensure_ascii=False))

    print("\n== Ca 3: cùng ca 1 nhưng phòng khám thận trọng hơn (cost_ratio=2.0 -> ngưỡng 66.7%) ==")
    print(json.dumps(
        suggest_overbooking([{"appointment_id": 101, "risk_score": 0.55}], cost_ratio=2.0),
        indent=2, ensure_ascii=False,
    ))