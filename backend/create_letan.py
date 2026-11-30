from app.core.database import SessionLocal
from app.models.models import User
from passlib.hash import bcrypt

db = SessionLocal()

existing = db.query(User).filter(User.username == "letan").first()
if existing:
    print("⚠️ Tài khoản letan đã tồn tại rồi.")
else:
    new_user = User(
        username="letan",
        password_hash=bcrypt.hash("letan123"),
        role="receptionist"
    )
    db.add(new_user)
    db.commit()
    print("✅ Đã tạo tài khoản letan / letan123, role=receptionist")

db.close()