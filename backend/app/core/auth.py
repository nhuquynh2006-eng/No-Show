"""
Xử lý đăng nhập bằng JWT (JSON Web Token).
Người dùng đăng nhập -> nhận token -> gửi token kèm mỗi request
tới các endpoint cần bảo vệ (dashboard, overbook...).
"""
import os
from datetime import datetime, timedelta
from jose import jwt, JWTError
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from passlib.hash import bcrypt
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.models import User

SECRET_KEY = "day-la-khoa-bi-mat-cho-do-an-doi-trong-thuc-te"  # đồ án: hardcode tạm, thực tế nên để trong .env
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480  # 8 giờ

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.verify(plain_password, hashed_password)


def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def authenticate_user(db: Session, username: str, password: str):
    user = db.query(User).filter(User.username == username).first()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        return None
    return user


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    """Dùng làm Depends() trong các endpoint cần đăng nhập mới truy cập được."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Không xác thực được, vui lòng đăng nhập lại.",
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = db.query(User).filter(User.username == username).first()
    # Tài khoản bị khóa thì token cũ cũng hết tác dụng ngay lập tức
    if user is None or not user.is_active:
        raise credentials_exception
    return user