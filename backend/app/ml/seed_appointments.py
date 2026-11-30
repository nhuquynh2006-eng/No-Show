"""
Sinh dữ liệu appointments giả lập, gắn với patient_id và slot_id
THẬT đã có sẵn trong DB (từ seed_operational_data.py).
Mục đích: có dữ liệu để demo/test các API (overbook, chatbot),
KHÔNG dùng để train model (model train từ dataset Kaggle riêng).
"""
import random
from datetime import timedelta

from app.core.database import SessionLocal
from app.models.models import Patient, Slot, Appointment

random.seed(42)
CHANNELS = ["app", "hotline", "walk-in"]


def seed():
    db = SessionLocal()
    try:
        patients = db.query(Patient).all()
        slots = db.query(Slot).all()

        if not patients or not slots:
            print("❌ Chưa có patients hoặc slots trong DB. Chạy seed_operational_data.py trước.")
            return

        # Cố tình gán NHIỀU lịch hẹn vào CÙNG một vài slot đầu tiên
        # để dễ thấy rõ hiện tượng "quá tải" khi test overbook-suggestions
        appointments = []

        # Lấy 5 slot đầu tiên, mỗi slot gán 3 bệnh nhân khác nhau (giả lập tình huống dồn khách)
        busy_slots = slots[:5]
        for slot in busy_slots:
            chosen_patients = random.sample(patients, k=3)
            for patient in chosen_patients:
                lead_time_hours = round(random.uniform(1, 200), 1)
                booking_time = slot.slot_time - timedelta(hours=lead_time_hours)
                appt = Appointment(
                    patient_id=patient.patient_id,
                    slot_id=slot.slot_id,
                    booking_time=booking_time,
                    appointment_time=slot.slot_time,
                    lead_time_hours=lead_time_hours,
                    channel=random.choice(CHANNELS),
                    is_first_visit=random.random() < 0.3,
                    past_no_show_count=random.randint(0, 3),
                    status="booked",
                )
                appointments.append(appt)

        # Các slot còn lại: gán ngẫu nhiên 1 lịch/slot cho có dữ liệu rải rác
        for slot in slots[5:100]:
            patient = random.choice(patients)
            lead_time_hours = round(random.uniform(1, 200), 1)
            booking_time = slot.slot_time - timedelta(hours=lead_time_hours)
            appt = Appointment(
                patient_id=patient.patient_id,
                slot_id=slot.slot_id,
                booking_time=booking_time,
                appointment_time=slot.slot_time,
                lead_time_hours=lead_time_hours,
                channel=random.choice(CHANNELS),
                is_first_visit=random.random() < 0.3,
                past_no_show_count=random.randint(0, 3),
                status="booked",
            )
            appointments.append(appt)

        db.add_all(appointments)
        db.commit()
        print(f"✅ Đã tạo {len(appointments)} lịch hẹn.")
        print(f"   Trong đó {len(busy_slots)} slot đầu tiên mỗi slot có 3 lịch hẹn (để test overbook).")
        print(f"   Các slot_id nên thử: {[s.slot_id for s in busy_slots]}")

    finally:
        db.close()


if __name__ == "__main__":
    seed()