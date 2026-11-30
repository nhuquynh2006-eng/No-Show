"""
Sinh dữ liệu giả lập cho patients và slots — phục vụ demo
Module 2 (Overbooking) và Module 3 (Chatbot).
Không dùng để train model chính (model chính dùng dataset Kaggle thật).
"""
import random
from datetime import datetime, timedelta

from faker import Faker
from app.core.database import SessionLocal
from app.models.models import Patient, Slot

fake = Faker("vi_VN")
random.seed(42)

CHANNELS = ["app", "hotline", "walk-in"]
DOCTORS = [
    (1, "BS. Nguyễn Văn Minh"),
    (2, "BS. Trần Thị Hoa"),
    (3, "BS. Lê Quốc Bảo"),
]

N_PATIENTS = 200
N_DAYS = 20          # sinh slot cho 20 ngày tới
HOURS_PER_DAY = range(8, 17)  # 8h - 16h mỗi ngày


def seed():
    db = SessionLocal()
    try:
        # 1. Sinh bệnh nhân
        patients = []
        for _ in range(N_PATIENTS):
            p = Patient(
                full_name=fake.name(),
                phone=fake.phone_number(),
                age=random.randint(5, 85),
                gender=random.choice(["male", "female"]),
                distance_km=round(random.uniform(0.5, 30), 1),
                registered_channel=random.choice(CHANNELS),
            )
            patients.append(p)
        db.add_all(patients)
        db.commit()
        print(f"✅ Đã tạo {len(patients)} bệnh nhân")

        # 2. Sinh slot (khoảng 300 slot: 20 ngày x 9 giờ x 3 bác sĩ ~ 540,
        #    nên giới hạn lại để đúng ~300)
        slots = []
        start_date = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
        count = 0
        for day in range(N_DAYS):
            for hour in HOURS_PER_DAY:
                for doctor_id, doctor_name in DOCTORS:
                    if count >= 300:
                        break
                    slot_time = start_date + timedelta(days=day, hours=hour - 8)
                    slots.append(
                        Slot(
                            doctor_id=doctor_id,
                            doctor_name=doctor_name,
                            slot_time=slot_time,
                            capacity=1,
                        )
                    )
                    count += 1
        db.add_all(slots)
        db.commit()
        print(f"✅ Đã tạo {len(slots)} slot")

    finally:
        db.close()


if __name__ == "__main__":
    seed()