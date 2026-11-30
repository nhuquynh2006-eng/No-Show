from app.core.database import SessionLocal
from app.models.models import User
from passlib.hash import bcrypt

db = SessionLocal()

new_user = User(
    username="admin",
    password_hash=bcrypt.hash("admin123"),  # mật khẩu được mã hóa, không lưu chữ thường
    role="admin"
)
db.add(new_user)
db.commit()

print("✅ Đã thêm user:", new_user.user_id, new_user.username)
db.close()