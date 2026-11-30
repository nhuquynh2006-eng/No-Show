import pandas as pd


def load_and_engineer_features(csv_path: str = "data/raw_no_show.csv") -> pd.DataFrame:
    df = pd.read_csv(csv_path)

    df["PatientId"] = df["PatientId"].astype("int64")
    df["ScheduledDay"] = pd.to_datetime(df["ScheduledDay"])
    df["AppointmentDay"] = pd.to_datetime(df["AppointmentDay"])

    # SỬA: tính lead_time theo NGÀY (bỏ phần giờ), vì AppointmentDay
    # trong dataset gốc không có thông tin giờ thật, chỉ có ngày.
    scheduled_date = df["ScheduledDay"].dt.normalize()   # về 00:00:00 cùng ngày
    appointment_date = df["AppointmentDay"].dt.normalize()
    df["lead_time_days"] = (appointment_date - scheduled_date).dt.days
    df["lead_time_hours"] = df["lead_time_days"] * 24

    # Vẫn loại các dòng âm thật sự (lỗi nhập liệu: hẹn trước khi đặt)
    df = df[df["lead_time_days"] >= 0]

    df["hour_of_day"] = df["ScheduledDay"].dt.hour  # giờ THẬT lúc đặt lịch
    df["day_of_week"] = df["AppointmentDay"].dt.dayofweek

    df = df.sort_values(["PatientId", "ScheduledDay"])
    df["no_show_flag"] = (df["No-show"] == "Yes").astype(int)
    df["past_no_show_count"] = (
        df.groupby("PatientId")["no_show_flag"].cumsum() - df["no_show_flag"]
    )
    df["visit_order"] = df.groupby("PatientId").cumcount()
    df["is_first_visit"] = (df["visit_order"] == 0).astype(int)
    df["gender_encoded"] = (df["Gender"] == "M").astype(int)
    df["target"] = df["no_show_flag"]

    return df


if __name__ == "__main__":
    df = load_and_engineer_features()
    print("Số dòng sau xử lý:", len(df))
    print("\nCác feature quan trọng, xem thử 5 dòng:")
    cols_to_check = [
        "PatientId", "lead_time_hours", "hour_of_day", "day_of_week",
        "past_no_show_count", "is_first_visit", "gender_encoded",
        "Age", "SMS_received", "target"
    ]
    print(df[cols_to_check].head(10))
    print("\nThống kê nhanh lead_time_hours:")
    print(df["lead_time_hours"].describe())