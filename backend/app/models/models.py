from sqlalchemy import (
    Column, Integer, String, Float, Boolean, TIMESTAMP, ForeignKey, Text, text
)
from sqlalchemy.sql import func
from app.core.database import Base
from sqlalchemy.orm import relationship

class User(Base):
    __tablename__ = "users"
    user_id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), default="receptionist")
    # False = tài khoản đã bị khóa (nhân viên nghỉ việc...): không đăng nhập được nhưng vẫn giữ dữ liệu
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(TIMESTAMP, server_default=func.now())


class Patient(Base):
    __tablename__ = "patients"
    patient_id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(100))
    phone = Column(String(20))
    age = Column(Integer)
    gender = Column(String(10))
    distance_km = Column(Float)
    registered_channel = Column(String(20))
    created_at = Column(TIMESTAMP, server_default=func.now())


class Slot(Base):
    __tablename__ = "slots"
    slot_id = Column(Integer, primary_key=True, index=True)
    doctor_id = Column(Integer)
    doctor_name = Column(String(100))
    slot_time = Column(TIMESTAMP, nullable=False)
    capacity = Column(Integer, default=1)  # 0 = khung giờ đã bị khóa (không nhận lịch)
    overbooked = Column(Boolean, default=False)


class Appointment(Base):
    __tablename__ = "appointments"
    appointment_id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("patients.patient_id"))
    slot_id = Column(Integer, ForeignKey("slots.slot_id"))
    booking_time = Column(TIMESTAMP, nullable=False)
    appointment_time = Column(TIMESTAMP, nullable=False)
    lead_time_hours = Column(Float)
    channel = Column(String(20))
    is_first_visit = Column(Boolean, default=False)
    past_no_show_count = Column(Integer, default=0)
    past_late_count = Column(Integer, default=0)
    status = Column(String(20), default="booked")
    risk_score = Column(Float)
    created_at = Column(TIMESTAMP, server_default=func.now())
    patient = relationship("Patient")


class OverbookLog(Base):
    __tablename__ = "overbook_logs"
    log_id = Column(Integer, primary_key=True, index=True)
    slot_id = Column(Integer, ForeignKey("slots.slot_id"))
    suggested_by_model = Column(Boolean, default=True)
    accepted_by_user_id = Column(Integer, ForeignKey("users.user_id"))
    expected_no_shows = Column(Float)
    actual_no_shows = Column(Integer)
    created_at = Column(TIMESTAMP, server_default=func.now())


class ConversationSession(Base):
    __tablename__ = "conversation_sessions"
    session_id = Column(Integer, primary_key=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.appointment_id"))
    channel = Column(String(20), default="web_widget")
    trigger_stage = Column(String(10))
    status = Column(String(20), default="pending")
    magic_link_token = Column(String(100), unique=True)
    started_at = Column(TIMESTAMP, server_default=func.now())


class Message(Base):
    __tablename__ = "messages"
    message_id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("conversation_sessions.session_id"))
    sender = Column(String(10))
    content = Column(Text)
    created_at = Column(TIMESTAMP, server_default=func.now())

class StandbyEntry(Base):
    __tablename__ = "standby_list"
    standby_id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("patients.patient_id"))
    slot_id = Column(Integer, ForeignKey("slots.slot_id"))
    status = Column(String(20), default="waiting")
    added_at = Column(TIMESTAMP, server_default=func.now())
    notified_at = Column(TIMESTAMP)

    patient = relationship("Patient")