"""
Nơi DUY NHẤT định nghĩa cách ứng dụng chấm điểm rủi ro no-show.

Cả API (app/main.py) lẫn script nạp dữ liệu demo (app/ml/seed_demo_data.py) đều import từ đây,
để điểm rủi ro hiển thị trên Dashboard luôn đúng bằng điểm mà mô hình thật sự cho ra — không thể
lệch nhau vì mỗi nơi tự viết lại một phiên bản riêng.
"""
import joblib
import pandas as pd

# Thứ tự và tên cột PHẢI khớp với FEATURES trong app/ml/train.py (script seed có kiểm tra khớp).
FEATURES = [
    "lead_time_hours", "hour_of_day", "day_of_week",
    "past_no_show_count", "is_first_visit", "gender_encoded",
    "Age", "SMS_received", "Scholarship", "Hipertension",
    "Diabetes", "Alcoholism", "Handcap",
]

# Model ĐÃ HIỆU CHỈNH xác suất (CalibratedClassifierCV) do `python -m app.ml.train` sinh ra.
model = joblib.load("app/ml/saved_models/model_v1.pkl")

# ---------------------------------------------------------------------------------------------
# Ngưỡng phân loại rủi ro (thấp / trung bình / cao).
# Chọn dựa trên dữ liệu thật SAU KHI hiệu chỉnh — xem bảng quét ngưỡng in ra bởi
# `python -m app.ml.train` (hàm suggest_risk_thresholds). Ngưỡng "cao" 0.30 gắn cờ ~27% lịch hẹn
# và bắt được ~51% ca bỏ hẹn thật; ngưỡng cũ 0.6 chỉ bắt được ~3%.
# ---------------------------------------------------------------------------------------------
RISK_MEDIUM_THRESHOLD = 0.20  # dưới mức này: "thấp"
RISK_HIGH_THRESHOLD = 0.30    # từ mức này trở lên: "cao"; ở giữa 2 mốc: "trung bình"

# ---------------------------------------------------------------------------------------------
# cost_ratio (k) của công thức overbooking (critical fractile, xem app/ml/overbook_logic.py):
#     k = chi phí khi dồn khách (2 người cùng đến 1 slot) / lợi ích khi lấp được 1 chỗ trống
#     ngưỡng quyết định gợi ý overbook:  p > k / (1 + k)
# k = 0.43 cho ngưỡng ~30%, TRÙNG với mốc "rủi ro cao" ở trên, nên câu chuyện nhất quán:
# "lịch nào được gắn cờ cao thì cũng là lịch được gợi ý nhận thêm khách chờ".
# Ý nghĩa kinh doanh: 1 lần dồn khách chỉ "tốn" bằng ~43% doanh thu của 1 lượt khám bị bỏ trống
# (ví dụ lượt khám 300.000đ thì dồn khách tốn ~130.000đ: khách chờ thêm, bác sĩ làm quá giờ).
# ĐÂY LÀ GIẢ ĐỊNH CỦA PHÒNG KHÁM, không phải số đo được từ dữ liệu — cần nói rõ khi trình bày.
# ---------------------------------------------------------------------------------------------
OVERBOOK_COST_RATIO = 0.43


def risk_level_of(risk_score) -> str:
    """Dùng chung 1 chỗ để mọi nơi trong app luôn phân loại rủi ro theo đúng 1 ngưỡng."""
    if risk_score is None:
        return "none"
    if risk_score >= RISK_HIGH_THRESHOLD:
        return "high"
    if risk_score >= RISK_MEDIUM_THRESHOLD:
        return "medium"
    return "low"


def compute_features_for_appointment(appt, patient) -> dict:
    """
    Dựng vector đặc trưng cho 1 lịch hẹn, ĐÚNG như cách feature_engineering.py dựng lúc huấn luyện.

    Lưu ý về độ lệch giữa huấn luyện và vận hành (training-serving skew):
    - lead_time_hours: lúc huấn luyện tính theo NGÀY (chênh lệch ngày hẹn - ngày đặt, nhân 24) vì
      dataset gốc không có giờ thật của lịch hẹn. Ở đây làm y hệt, KHÔNG dùng số giờ chính xác,
      nếu không đặc trưng quan trọng nhất của mô hình sẽ nhận giá trị lệch so với lúc học.
    - 6 đặc trưng cuối (SMS_received, Scholarship, Hipertension, Diabetes, Alcoholism, Handcap):
      mô hình được huấn luyện CÓ chúng (dataset Kaggle của Brazil), nhưng phòng khám này không thu
      thập các thông tin đó nên phải truyền 0 ("không có/không biết"). Đây là HẠN CHẾ ĐÃ BIẾT:
      6 đặc trưng này chiếm khoảng 24% độ quan trọng của mô hình. Hướng khắc phục là huấn luyện
      lại chỉ với các đặc trưng phòng khám thật sự có, hoặc bổ sung thu thập các thông tin này.
    """
    lead_days = (appt.appointment_time.date() - appt.booking_time.date()).days
    return {
        "lead_time_hours": max(lead_days, 0) * 24,
        "hour_of_day": appt.booking_time.hour,
        "day_of_week": appt.appointment_time.weekday(),
        "past_no_show_count": appt.past_no_show_count or 0,
        "is_first_visit": int(bool(appt.is_first_visit)),
        "gender_encoded": 1 if patient.gender == "male" else 0,
        "Age": patient.age,
        "SMS_received": 0,
        "Scholarship": 0,
        "Hipertension": 0,
        "Diabetes": 0,
        "Alcoholism": 0,
        "Handcap": 0,
    }


def predict_risk_batch(feature_dicts):
    """Chấm điểm nhiều lịch hẹn cùng lúc (nhanh hơn nhiều so với gọi từng cái một)."""
    df = pd.DataFrame(feature_dicts)[FEATURES]
    return model.predict_proba(df)[:, 1]