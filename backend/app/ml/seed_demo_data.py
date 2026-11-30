"""
Sinh dữ liệu DEMO MỚI NHẤT cho buổi bảo vệ đồ án (Tự động cập nhật theo thời gian thực).

Việc này làm:
- XÓA lịch hẹn, khung giờ, danh sách chờ, log overbook, lịch sử chat CŨ.
- GIỮ NGUYÊN tài khoản (admin/letan) và bệnh nhân đã có.
- Sinh lại 1 bộ dữ liệu MỚI tính từ mốc thời gian HIỆN TẠI:
    + Quá khứ 21 ngày (đã có kết quả thật, để tab Báo cáo có số liệu ngay).
    + Tương lai 10 ngày (để demo trực tiếp: quét cảnh báo, chấp nhận overbook, danh sách chờ, chat AI...).
- Điểm rủi ro của MỌI lịch hẹn được tính bằng đúng model thật (qua app/ml/scoring.py).

Chạy: từ thư mục backend, kích hoạt .venv rồi gõ:
    python -m app.ml.seed_demo_data
"""
import random
from datetime import datetime, timedelta

import pandas as pd
from faker import Faker

from app.core.database import SessionLocal
from app.models.models import (
    Patient, Slot, Appointment, StandbyEntry, OverbookLog,
    ConversationSession, Message, User,
)
from app.ml.scoring import compute_features_for_appointment, model, FEATURES, RISK_HIGH_THRESHOLD

fake = Faker("vi_VN")
# Sử dụng hạt giống thời gian tự nhiên để dữ liệu tươi mới
random.seed()

# Giữ đúng doctor_id 1/2/3 đã dùng từ trước
DOCTORS = [
    (1, "BS. Nguyễn Văn Minh"),
    (2, "BS. Trần Thị Hoa"),
    (3, "BS. Lê Quốc Bảo"),
]
HOURS = list(range(8, 12)) + list(range(13, 17))  # nghỉ trưa 12h-13h

PAST_DAYS = 21     # Đủ lịch "đã có kết quả thật" cho tab Báo cáo
FUTURE_DAYS = 10   # Để demo trực tiếp trên lớp
N_PATIENTS_TARGET = 260


def wipe_operational_data(db):
    """Xóa lịch hẹn/khung giờ CŨ. KHÔNG đụng đến bảng users và patients."""
    db.query(Message).delete()
    db.query(ConversationSession).delete()
    db.query(StandbyEntry).delete()
    db.query(OverbookLog).delete()
    db.query(Appointment).delete()
    db.query(Slot).delete()
    db.commit()
    print("🗑️  Đã xóa sạch lịch hẹn, khung giờ, danh sách chờ, log overbook, lịch sử chat cũ.")


def ensure_patients(db):
    """Đảm bảo có đủ bệnh nhân để sinh dữ liệu phong phú. KHÔNG xóa bệnh nhân cũ."""
    patients = db.query(Patient).all()
    if len(patients) < N_PATIENTS_TARGET:
        need = N_PATIENTS_TARGET - len(patients)
        new_patients = [
            Patient(
                full_name=fake.name(),
                phone=fake.phone_number(),
                age=random.randint(5, 85),
                gender=random.choice(["male", "female"]),
                distance_km=round(random.uniform(0.5, 30), 1),
                registered_channel=random.choice(["app", "hotline", "walk-in"]),
            )
            for _ in range(need)
        ]
        db.add_all(new_patients)
        db.commit()
        patients = db.query(Patient).all()
        print(f"👥 Có {len(patients)} bệnh nhân (vừa thêm mới {need}).")
    else:
        print(f"👥 Dùng lại {len(patients)} bệnh nhân đã có sẵn.")
    return patients


def make_slots(db, day_from: datetime, day_to: datetime):
    """Sinh khung giờ cho 3 bác sĩ trong khoảng ngày [day_from, day_to)."""
    slots = []
    day = day_from
    while day < day_to:
        for doctor_id, doctor_name in DOCTORS:
            for hour in HOURS:
                slot_time = day.replace(hour=hour, minute=0, second=0, microsecond=0)
                slots.append(Slot(doctor_id=doctor_id, doctor_name=doctor_name, slot_time=slot_time, capacity=1))
        day += timedelta(days=1)
    db.add_all(slots)
    db.commit()
    return slots


def score_risk(appt, patient) -> float:
    """Tính risk_score bằng ĐÚNG model thật app đang dùng."""
    features = compute_features_for_appointment(appt, patient)
    df = pd.DataFrame([features])[FEATURES]
    return float(model.predict_proba(df)[0][1])


def true_no_show_probability(lead_time_hours: float, past_no_show_count: int, patient_trait: float) -> float:
    """Xác suất KHÔNG ĐẾN 'thật' để mô phỏng tương quan thực tế với model."""
    lead_effect = min(lead_time_hours / (24 * 30), 1.0) * 0.25
    history_effect = min(past_no_show_count, 4) * 0.08
    p = patient_trait * 0.5 + lead_effect + history_effect
    return min(max(p, 0.02), 0.92)


def add_backup_patient(db, patients, patient_history, original_appt, outcome_status: str):
    """Mở suất thứ 2 cho slot của original_appt và xếp 1 bệnh nhân khác vào."""
    slot = db.query(Slot).filter(Slot.slot_id == original_appt.slot_id).first()
    slot.capacity = 2
    backup_patient = random.choice(patients)
    backup = Appointment(
        patient_id=backup_patient.patient_id,
        slot_id=slot.slot_id,
        booking_time=original_appt.appointment_time - timedelta(hours=random.choice([1, 2, 3])),
        appointment_time=slot.slot_time,
        lead_time_hours=random.choice([1, 2, 3]),
        channel="hotline",
        is_first_visit=False,
        past_no_show_count=patient_history.get(backup_patient.patient_id, 0),
        status=outcome_status,
    )
    db.add(backup)
    db.flush()
    backup.risk_score = score_risk(backup, backup_patient)
    db.add(StandbyEntry(
        patient_id=backup_patient.patient_id, slot_id=slot.slot_id,
        status="assigned", added_at=backup.booking_time, notified_at=backup.booking_time,
    ))
    return backup


def seed():
    db = SessionLocal()
    try:
        wipe_operational_data(db)
        patients = ensure_patients(db)

        # Lấy mốc thời gian thực hiện tại
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        today = now.replace(hour=0)
        past_start = today - timedelta(days=PAST_DAYS)
        future_end = today + timedelta(days=FUTURE_DAYS + 1)

        print(f"🕒 Mốc thời gian làm mới dữ liệu: {now.strftime('%d/%m/%Y %H:%M')}")
        print(f"📅 Quá khứ từ: {past_start.strftime('%d/%m/%Y')} -> Tương lai đến: {future_end.strftime('%d/%m/%Y')}")

        make_slots(db, past_start, future_end)
        all_slots = db.query(Slot).order_by(Slot.slot_time).all()
        past_slots = [s for s in all_slots if s.slot_time < now]
        future_slots = [s for s in all_slots if s.slot_time >= now]

        patient_trait = {p.patient_id: random.betavariate(2, 8) for p in patients}
        patient_history = {p.patient_id: 0 for p in patients}

        admin = db.query(User).filter(User.role == "admin").first()
        admin_id = admin.user_id if admin else None

        # ============================= QUÁ KHỨ =============================
        n_past_booked = int(len(past_slots) * 0.55)
        booked_past_slots = random.sample(past_slots, k=n_past_booked)
        booked_past_slots.sort(key=lambda s: s.slot_time)

        created_appts = []
        for slot in booked_past_slots:
            patient = random.choice(patients)
            booking_time = slot.slot_time - timedelta(hours=random.choice([2, 6, 24, 48, 72, 168, 336]))
            appt = Appointment(
                patient_id=patient.patient_id,
                slot_id=slot.slot_id,
                booking_time=booking_time,
                appointment_time=slot.slot_time,
                lead_time_hours=max((slot.slot_time - booking_time).total_seconds() / 3600, 0),
                channel=random.choice(["app", "hotline", "walk-in"]),
                is_first_visit=(patient_history[patient.patient_id] == 0 and random.random() < 0.3),
                past_no_show_count=patient_history[patient.patient_id],
                status="booked",
            )
            db.add(appt)
            db.flush()
            appt.risk_score = score_risk(appt, patient)

            p_true = true_no_show_probability(appt.lead_time_hours, appt.past_no_show_count, patient_trait[patient.patient_id])
            is_no_show = random.random() < p_true
            appt.status = "no_show" if is_no_show else "completed"
            if is_no_show:
                patient_history[patient.patient_id] += 1

            created_appts.append(appt)
        db.commit()
        print(f"📅 Đã tạo {n_past_booked} lịch hẹn QUÁ KHỨ (đã có kết quả).")

        # -- Log overbook quá khứ
        high_risk_past = [a for a in created_appts if a.risk_score is not None and a.risk_score >= RISK_HIGH_THRESHOLD]
        random.shuffle(high_risk_past)
        no_show_high_risk = [a for a in high_risk_past if a.status == "no_show"]

        n_paid_off = min(6, len(no_show_high_risk))
        rest_high_risk = [a for a in high_risk_past if a not in no_show_high_risk[:n_paid_off]]
        n_collision = min(4, len(rest_high_risk))
        n_not_accepted = min(5, max(len(rest_high_risk) - n_collision, 0))

        for appt in no_show_high_risk[:n_paid_off]:
            add_backup_patient(db, patients, patient_history, appt, "completed")
            db.add(OverbookLog(
                slot_id=appt.slot_id, suggested_by_model=True, accepted_by_user_id=admin_id,
                expected_no_shows=round(appt.risk_score, 2), actual_no_shows=1,
                created_at=appt.booking_time,
            ))

        for appt in rest_high_risk[:n_collision]:
            add_backup_patient(db, patients, patient_history, appt, "completed")
            db.add(OverbookLog(
                slot_id=appt.slot_id, suggested_by_model=True, accepted_by_user_id=admin_id,
                expected_no_shows=round(appt.risk_score, 2),
                actual_no_shows=1 if appt.status == "no_show" else 0,
                created_at=appt.booking_time,
            ))

        for appt in rest_high_risk[n_collision:n_collision + n_not_accepted]:
            db.add(OverbookLog(
                slot_id=appt.slot_id, suggested_by_model=True, accepted_by_user_id=None,
                expected_no_shows=round(appt.risk_score, 2),
                actual_no_shows=1 if appt.status == "no_show" else 0,
                created_at=appt.booking_time,
            ))
        db.commit()
        print(f"🎯 Log overbook: {n_paid_off} 'cứu được thật', {n_collision} 'dồn khách', {n_not_accepted} 'chưa chấp nhận'.")

        # -- Hủy một số lịch hẹn quá khứ
        used_slot_ids = {a.slot_id for a in no_show_high_risk[:n_paid_off]} | {a.slot_id for a in rest_high_risk[:n_collision]}
        cancel_pool = [a for a in created_appts if a.slot_id not in used_slot_ids]
        for appt in random.sample(cancel_pool, k=min(8, len(cancel_pool))):
            appt.status = "cancelled"
        db.commit()

        # ============================= TƯƠNG LAI =============================
        n_future_booked = int(len(future_slots) * 0.5)
        booked_future_slots = random.sample(future_slots, k=n_future_booked)
        booked_future_slots.sort(key=lambda s: s.slot_time)

        future_appts = []
        for slot in booked_future_slots:
            patient = random.choice(patients)
            lead_choice = random.choice([2, 6, 24, 48, 72, 168, 336, 504])
            booking_time = min(datetime.now(), slot.slot_time - timedelta(hours=lead_choice))
            appt = Appointment(
                patient_id=patient.patient_id,
                slot_id=slot.slot_id,
                booking_time=booking_time,
                appointment_time=slot.slot_time,
                lead_time_hours=max((slot.slot_time - booking_time).total_seconds() / 3600, 0),
                channel=random.choice(["app", "hotline", "walk-in"]),
                is_first_visit=(patient_history[patient.patient_id] == 0 and random.random() < 0.3),
                past_no_show_count=patient_history[patient.patient_id],
                status="booked",
            )
            db.add(appt)
            db.flush()
            appt.risk_score = score_risk(appt, patient)
            future_appts.append(appt)
        db.commit()
        print(f"📅 Đã tạo {n_future_booked} lịch hẹn TƯƠNG LAI.")

        high_risk_future = [a for a in future_appts if a.risk_score is not None and a.risk_score >= RISK_HIGH_THRESHOLD]
        print(f"🔔 {len(high_risk_future)} lịch tương lai rủi ro CAO chưa xử lý (sẵn sàng demo overbook).")

        # -- Danh sách chờ (Standby)
        for appt in random.sample(high_risk_future, k=min(3, len(high_risk_future))):
            standby_patient = random.choice(patients)
            db.add(StandbyEntry(
                patient_id=standby_patient.patient_id, slot_id=appt.slot_id, status="waiting",
                added_at=datetime.now() - timedelta(hours=random.randint(1, 20)),
            ))
        db.commit()

        # -- Đổi lịch & Xác nhận qua AI Chat
        other_future = [a for a in future_appts if a not in high_risk_future]
        reschedule_candidates = other_future[:2]
        for appt in reschedule_candidates:
            appt.status = "rescheduled"

        confirm_candidates = other_future[2:4]
        for appt in confirm_candidates:
            session = ConversationSession(
                appointment_id=appt.appointment_id, channel="web_widget", trigger_stage="T-24h",
                status="confirmed", magic_link_token=fake.uuid4(),
                started_at=datetime.now() - timedelta(hours=random.randint(2, 10)),
            )
            db.add(session)
            db.flush()
            db.add(Message(session_id=session.session_id, sender="bot",
                            content="Phòng khám nhắc bạn có lịch khám sắp tới. Bạn có đến được không ạ?"))
            db.add(Message(session_id=session.session_id, sender="customer", content="Dạ em vẫn đến đúng giờ ạ"))
            db.add(Message(session_id=session.session_id, sender="bot",
                            content="Phòng khám đã ghi nhận bạn sẽ đến khám đúng giờ. Hẹn gặp bạn nhé!"))
        db.commit()

        print("\n✅ CẬP NHẬT DỮ LIỆU THÀNH CÔNG!")
        print(f"   - Quá khứ: {n_past_booked} lịch hẹn đã xong (Xem ngay tab Báo cáo)")
        print(f"   - Tương lai: {n_future_booked} lịch hẹn ({len(high_risk_future)} rủi ro cao để demo Overbook)")
    finally:
        db.close()


if __name__ == "__main__":
    seed()