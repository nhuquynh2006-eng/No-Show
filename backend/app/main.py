import math
import os
import secrets
from datetime import datetime, timedelta
from typing import List, Optional

import joblib
import pandas as pd
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import or_, func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.auth import authenticate_user, create_access_token, get_current_user, verify_password
from app.models.models import User, Appointment, Slot, ConversationSession, Message, StandbyEntry, Patient, OverbookLog
from app.ml.overbook_logic import suggest_overbooking
from app.ml.scoring import (
    FEATURES, model, compute_features_for_appointment, risk_level_of,
    RISK_MEDIUM_THRESHOLD, RISK_HIGH_THRESHOLD, OVERBOOK_COST_RATIO,
)
from app.api.chatbot_engine import chat_with_customer
from app.api.chatbot_functions import confirm_appointment, cancel_appointment
from app.api.management import router as management_router

app = FastAPI(title="Clinic Slot & Revenue Optimization API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(management_router)


# Khung giờ có capacity = 0 là khung giờ đã bị khóa (bác sĩ nghỉ, họp...) và không được nhận lịch
SLOT_OPEN = or_(Slot.capacity.is_(None), Slot.capacity > 0)


def is_slot_open(slot) -> bool:
    return slot.capacity is None or slot.capacity > 0


# Các trạng thái vẫn đang "chiếm" một chỗ trong khung giờ (kể cả khách đang xin đổi giờ,
# vì slot cũ của họ chưa được lễ tân xử lý xong thì vẫn phải tính là chưa trống)
HOLDS_SLOT_STATUSES = ["booked", "confirmed", "rescheduled"]


def slot_capacity(slot) -> int:
    return 1 if slot.capacity is None else slot.capacity


def active_appointment_count(db, slot_id: int, exclude_appointment_id: Optional[int] = None) -> int:
    q = db.query(Appointment).filter(
        Appointment.slot_id == slot_id,
        Appointment.status.in_(HOLDS_SLOT_STATUSES),
    )
    if exclude_appointment_id is not None:
        q = q.filter(Appointment.appointment_id != exclude_appointment_id)
    return q.count()


def slot_has_room(db, slot, exclude_appointment_id: Optional[int] = None) -> bool:
    """
    Khung giờ còn chỗ khi số lịch hẹn đang giữ chỗ < capacity của slot.
    capacity mặc định là 1 (giữ đúng hành vi cũ: mỗi khung giờ 1 khách).
    capacity > 1 xảy ra khi lễ tân đã CHỦ ĐỘNG chấp nhận gợi ý overbook của mô hình
    (xem POST /overbook-alerts/{slot_id}/accept) — đây là lúc "nhận thêm lịch chờ" thật sự có nghĩa.
    """
    return active_appointment_count(db, slot.slot_id, exclude_appointment_id) < slot_capacity(slot)

class AppointmentInput(BaseModel):
    lead_time_hours: float
    hour_of_day: int
    day_of_week: int
    past_no_show_count: int
    is_first_visit: int
    gender_encoded: int
    Age: int
    SMS_received: int
    Scholarship: int
    Hipertension: int
    Diabetes: int
    Alcoholism: int
    Handcap: int


class ChatMessageInput(BaseModel):
    message: str


class ChatRescheduleInput(BaseModel):
    slot_id: int


class ChatActionInput(BaseModel):
    action: str  # "confirm" (vẫn đến) hoặc "cancel" (không đến được)


class StandbyInput(BaseModel):
    patient_id: int
    slot_id: int


class NewPatientInput(BaseModel):
    full_name: str
    phone: str
    age: int
    gender: str


class NewAppointmentInput(BaseModel):
    patient_id: int
    slot_id: int
    channel: str = "hotline"
    is_first_visit: bool = False


WEEKDAYS_VN = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]

# Lịch hẹn ở các trạng thái này thì khách mới được tự đổi giờ qua link chat, và lễ tân thao tác được
RESCHEDULABLE_STATUSES = ["booked", "confirmed", "rescheduled"]


def format_vn_datetime(dt: datetime) -> str:
    """Ví dụ: '08:30, Thứ Hai 21/09/2026'."""
    return f"{dt.strftime('%H:%M')}, {WEEKDAYS_VN[dt.weekday()]} {dt.strftime('%d/%m/%Y')}"


def build_booked_appointment(db, patient_id: int, slot, channel: str, is_first_visit: bool) -> Appointment:
    """Tạo (chưa commit) 1 lịch hẹn trạng thái 'booked'. Dùng chung cho lễ tân tạo tay và xếp khách từ danh sách chờ."""
    booking_time = datetime.now()  # dùng giờ địa phương cho khớp giờ của slot
    lead_time_hours = max((slot.slot_time - booking_time).total_seconds() / 3600, 0)

    past_count = db.query(Appointment).filter(
        Appointment.patient_id == patient_id,
        Appointment.status == "no_show"
    ).count()

    appt = Appointment(
        patient_id=patient_id,
        slot_id=slot.slot_id,
        booking_time=booking_time,
        appointment_time=slot.slot_time,
        lead_time_hours=lead_time_hours,
        channel=channel,
        is_first_visit=is_first_visit,
        past_no_show_count=past_count,
        status="booked",
    )
    db.add(appt)
    return appt


def require_admin(user) -> None:
    """Chặn chức năng chỉ dành cho chủ phòng khám (admin)."""
    if getattr(user, "role", None) != "admin":
        raise HTTPException(status_code=403, detail="Chức năng này chỉ dành cho chủ phòng khám")


def frontend_base_url() -> str:
    """
    Địa chỉ trang web mà khách sẽ mở link nhắc lịch.
    Khi triển khai thật, đặt FRONTEND_BASE_URL trong file .env (ví dụ https://phongkham-abc.vn).
    """
    return os.environ.get("FRONTEND_BASE_URL", "http://localhost:5173").rstrip("/")


def move_appointment_to_slot(db, appt: Appointment, new_slot) -> Optional[str]:
    """
    Chuyển lịch hẹn sang khung giờ mới (dùng chung cho khách tự đổi và lễ tân đổi).
    Trả về chuỗi lỗi nếu không đổi được, hoặc None nếu thành công (chưa commit).
    Người gọi phải khóa dòng slot (with_for_update) trước khi truyền vào.
    """
    if not new_slot:
        return "Không tìm thấy khung giờ này. Vui lòng chọn giờ khác."
    if not is_slot_open(new_slot):
        return "Khung giờ này hiện không nhận lịch. Vui lòng chọn giờ khác."
    if new_slot.slot_id == appt.slot_id:
        return "Lịch hẹn đang ở đúng khung giờ này rồi."
    if new_slot.slot_time < datetime.now() + timedelta(hours=1):
        return "Khung giờ này đã qua hoặc quá sát giờ. Vui lòng chọn giờ khác."

    if not slot_has_room(db, new_slot, exclude_appointment_id=appt.appointment_id):
        return "Khung giờ này đã đủ chỗ. Vui lòng chọn giờ khác."

    # Slot cũ tự được giải phóng vì không còn lịch nào trỏ tới
    appt.slot_id = new_slot.slot_id
    appt.appointment_time = new_slot.slot_time
    if appt.booking_time:
        appt.lead_time_hours = max((new_slot.slot_time - appt.booking_time).total_seconds() / 3600, 0)

    # Tính lại điểm rủi ro theo giờ hẹn mới
    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()
    if patient:
        features = compute_features_for_appointment(appt, patient)
        df = pd.DataFrame([features])[FEATURES]
        appt.risk_score = float(model.predict_proba(df)[0][1])

    return None


def build_reminder_text(patient_name: str, doctor_name: str, appointment_time: datetime, link: str) -> str:
    """Nội dung tin nhắn nhắc lịch để lễ tân sao chép gửi khách qua Zalo/SMS."""
    return (
        f"Phòng khám ABC nhắc lịch khám của {patient_name}: {format_vn_datetime(appointment_time)}, "
        f"{doctor_name}. Vui lòng bấm vào link để xác nhận, đổi giờ hoặc hủy lịch: {link}"
    )


def create_conversation_session(db, appointment_id: int, trigger_stage: str = "T-2h"):
    token = secrets.token_urlsafe(24)
    session = ConversationSession(
        appointment_id=appointment_id,
        channel="web_widget",
        trigger_stage=trigger_stage,
        status="pending",
        magic_link_token=token,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


# ===================== ENDPOINT CÔNG KHAI (không cần đăng nhập) =====================

@app.get("/")
def root():
    return {"status": "ok", "message": "Clinic API is running"}


@app.post("/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        # Nếu đúng mật khẩu nhưng tài khoản bị khóa thì nói rõ để nhân viên biết liên hệ chủ phòng khám
        existing = db.query(User).filter(User.username == form_data.username).first()
        if existing and not existing.is_active and verify_password(form_data.password, existing.password_hash):
            return {"error": "Tài khoản đã bị khóa. Vui lòng liên hệ chủ phòng khám."}
        return {"error": "Sai tên đăng nhập hoặc mật khẩu"}

    token = create_access_token(data={"sub": user.username, "role": user.role})
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "username": user.username,
    }


@app.get("/me")
def get_me(current_user=Depends(get_current_user)):
    return {"username": current_user.username, "role": current_user.role}


@app.post("/chat/{session_token}")
def chat_endpoint(session_token: str, payload: ChatMessageInput, db: Session = Depends(get_db)):
    """Endpoint công khai - khách dùng qua magic link, không cần đăng nhập."""
    session = db.query(ConversationSession).filter(
        ConversationSession.magic_link_token == session_token
    ).first()

    if not session:
        return {"error": "Link không hợp lệ hoặc đã hết hạn"}

    reply = chat_with_customer(session_id=session.session_id, user_message=payload.message)

    # Chatbot có thể đã đổi trạng thái lịch hẹn ở một phiên DB khác -> làm mới để đọc giá trị mới nhất
    db.expire_all()
    appt = db.query(Appointment).filter(Appointment.appointment_id == session.appointment_id).first()

    return {
        "reply": reply,
        "session_status": session.status,
        "appointment_status": appt.status if appt else None,
    }


@app.get("/chat/{session_token}/history")
def get_chat_history(session_token: str, db: Session = Depends(get_db)):
    """Endpoint công khai - khách dùng qua magic link, không cần đăng nhập."""
    session = db.query(ConversationSession).filter(
        ConversationSession.magic_link_token == session_token
    ).first()

    if not session:
        return {"error": "Link không hợp lệ hoặc đã hết hạn"}

    messages = db.query(Message).filter(
        Message.session_id == session.session_id
    ).order_by(Message.created_at).all()

    # Thông tin lịch hẹn để khách biết mình đang xác nhận lịch nào (không gồm số điện thoại)
    appt = db.query(Appointment).filter(Appointment.appointment_id == session.appointment_id).first()
    appointment_info = None
    if appt:
        patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()
        slot = db.query(Slot).filter(Slot.slot_id == appt.slot_id).first()
        appointment_info = {
            "patient_name": patient.full_name if patient else "",
            "doctor_name": slot.doctor_name if slot else "",
            "appointment_time": appt.appointment_time.isoformat(),
            "status": appt.status,
        }

    return {
        "session_status": session.status,
        "appointment": appointment_info,
        "messages": [{"sender": m.sender, "content": m.content} for m in messages]
    }


def _get_session_and_appointment(db, session_token: str):
    session = db.query(ConversationSession).filter(
        ConversationSession.magic_link_token == session_token
    ).first()
    if not session:
        return None, None
    appt = db.query(Appointment).filter(Appointment.appointment_id == session.appointment_id).first()
    return session, appt


@app.post("/chat/{session_token}/action")
def chat_quick_action(session_token: str, payload: ChatActionInput, db: Session = Depends(get_db)):
    """
    Công khai (qua magic link): xử lý hai nút bấm nhanh "Vẫn đến" / "Không đến được".
    Không đi qua AI nên luôn chạy được, nhanh, và không tốn hạn mức Gemini.
    (Khách gõ chữ tự do thì vẫn đi qua chatbot AI ở endpoint POST /chat/{token}.)
    """
    session, appt = _get_session_and_appointment(db, session_token)
    if not session or not appt:
        return {"error": "Link không hợp lệ hoặc đã hết hạn"}
    if payload.action not in ("confirm", "cancel"):
        return {"error": "Thao tác không hợp lệ"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Lịch hẹn này đã được xử lý, không thể thay đổi nữa. Vui lòng gọi lễ tân nếu cần."}

    session_id = session.session_id

    # Dùng lại đúng các hàm nghiệp vụ của chatbot để dữ liệu ghi vào database giống hệt khi đi qua AI
    if payload.action == "confirm":
        confirm_appointment(session_id)
        customer_text = "Dạ em vẫn đến đúng giờ ạ"
        bot_text = "Phòng khám đã ghi nhận bạn sẽ đến khám đúng giờ. Hẹn gặp bạn nhé!"
    else:
        cancel_appointment(session_id)
        customer_text = "Dạ em không đến được ạ, xin hủy lịch"
        bot_text = "Phòng khám đã hủy lịch khám của bạn. Khi cần khám lại, bạn vui lòng gọi lễ tân để đặt lịch mới nhé."

    # Ghi vào lịch sử chat. Commit riêng từng tin để thứ tự luôn đúng.
    db.add(Message(session_id=session_id, sender="customer", content=customer_text))
    db.commit()
    db.add(Message(session_id=session_id, sender="bot", content=bot_text))
    db.commit()

    # Hàm nghiệp vụ ghi ở phiên DB khác, nên đọc lại giá trị mới nhất
    db.expire_all()
    session = db.query(ConversationSession).filter(ConversationSession.session_id == session_id).first()
    appt = db.query(Appointment).filter(Appointment.appointment_id == session.appointment_id).first()

    return {
        "messages": [
            {"sender": "customer", "content": customer_text},
            {"sender": "bot", "content": bot_text},
        ],
        "session_status": session.status,
        "appointment_status": appt.status if appt else None,
    }


@app.get("/chat/{session_token}/available-slots")
def get_chat_available_slots(session_token: str, db: Session = Depends(get_db)):
    """Công khai (qua magic link): các giờ còn trống trong 14 ngày tới để khách chọn khi đổi lịch."""
    session, appt = _get_session_and_appointment(db, session_token)
    if not session or not appt:
        return {"error": "Link không hợp lệ hoặc đã hết hạn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Lịch hẹn này không thể đổi giờ nữa. Vui lòng gọi lễ tân."}

    current_slot = db.query(Slot).filter(Slot.slot_id == appt.slot_id).first()

    now = datetime.now()
    earliest = now + timedelta(hours=1)  # không cho chọn giờ đã qua hoặc quá sát
    latest = now + timedelta(days=14)

    taken_counts = dict(
        db.query(Appointment.slot_id, func.count(Appointment.appointment_id))
        .filter(Appointment.status.in_(HOLDS_SLOT_STATUSES))
        .group_by(Appointment.slot_id)
        .all()
    )

    slots = (
        db.query(Slot)
        .filter(Slot.slot_time >= earliest, Slot.slot_time <= latest, SLOT_OPEN)
        .order_by(Slot.slot_time)
        .all()
    )

    result = []
    for s in slots:
        if s.slot_id == appt.slot_id:
            continue
        if taken_counts.get(s.slot_id, 0) >= slot_capacity(s):
            continue
        result.append({
            "slot_id": s.slot_id,
            "doctor_name": s.doctor_name,
            "slot_time": s.slot_time.isoformat(),
            "same_doctor": bool(current_slot and s.doctor_id == current_slot.doctor_id),
        })

    return {"slots": result[:150]}


@app.post("/chat/{session_token}/reschedule")
def chat_reschedule(session_token: str, payload: ChatRescheduleInput, db: Session = Depends(get_db)):
    """
    Công khai (qua magic link): khách tự chọn giờ mới từ danh sách và xác nhận đổi lịch.
    AI không tham gia quyết định. Backend khóa dòng slot và kiểm tra lại để tránh 2 người cùng đặt 1 giờ.
    """
    session, appt = _get_session_and_appointment(db, session_token)
    if not session or not appt:
        return {"error": "Link không hợp lệ hoặc đã hết hạn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Lịch hẹn này không thể đổi giờ nữa. Vui lòng gọi lễ tân."}

    # Khóa dòng slot mới: 2 yêu cầu cùng lúc cho 1 slot sẽ được xử lý lần lượt
    new_slot = db.query(Slot).filter(Slot.slot_id == payload.slot_id).with_for_update().first()
    error = move_appointment_to_slot(db, appt, new_slot)
    if error:
        return {"error": error}

    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()

    # Đồng bộ với confirm_appointment: giữ status 'booked' (để lịch vẫn nằm trong tính toán overbooking),
    # còn việc "khách đã xác nhận giờ mới" được ghi ở trạng thái phiên chat.
    appt.status = "booked"
    session.status = "confirmed"

    new_time_text = format_vn_datetime(new_slot.slot_time)

    # Ghi vào lịch sử chat để lễ tân xem lại được. Commit riêng từng tin để thứ tự luôn đúng.
    customer_text = f"Em đổi lịch sang {new_time_text} ạ"
    db.add(Message(session_id=session.session_id, sender="customer", content=customer_text))
    db.commit()

    bot_text = (
        f"Phòng khám đã đổi lịch khám của bạn sang {new_time_text} với {new_slot.doctor_name}. "
        f"Hẹn gặp bạn đúng giờ nhé!"
    )
    db.add(Message(session_id=session.session_id, sender="bot", content=bot_text))
    db.commit()

    return {
        "ok": True,
        "session_status": session.status,
        "appointment": {
            "patient_name": patient.full_name if patient else "",
            "doctor_name": new_slot.doctor_name,
            "appointment_time": new_slot.slot_time.isoformat(),
            "status": appt.status,
        },
        "messages": [
            {"sender": "customer", "content": customer_text},
            {"sender": "bot", "content": bot_text},
        ],
    }


# ===================== ENDPOINT NỘI BỘ (bắt buộc đăng nhập) =====================

@app.get("/users")
def get_users(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    users = db.query(User).all()
    return [{"user_id": u.user_id, "username": u.username, "role": u.role} for u in users]


@app.post("/predict-risk")
def predict_risk(appointment: AppointmentInput, current_user=Depends(get_current_user)):
    df = pd.DataFrame([appointment.dict()])[FEATURES]
    risk_score = model.predict_proba(df)[0][1]
    return {
        "risk_score": round(float(risk_score), 4),
        "risk_level": risk_level_of(risk_score),
    }


@app.get("/overbook-suggestions/{slot_id}")
def get_overbook_suggestion(slot_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    appointments = (
        db.query(Appointment)
        .filter(Appointment.slot_id == slot_id, Appointment.status == "booked")
        .all()
    )

    if not appointments:
        return {"message": "Không có lịch hẹn nào (status=booked) trong slot này"}

    appointments_data = []
    for appt in appointments:
        patient = appt.patient
        features = compute_features_for_appointment(appt, patient)
        df = pd.DataFrame([features])[FEATURES]
        risk_score = float(model.predict_proba(df)[0][1])
        appt.risk_score = risk_score
        appointments_data.append({"appointment_id": appt.appointment_id, "risk_score": risk_score})

    db.commit()
    return suggest_overbooking(appointments_data, cost_ratio=OVERBOOK_COST_RATIO)


@app.get("/dashboard/overbook-alerts")
def get_overbook_alerts(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    now = datetime.now()

    # Chỉ xét các khung giờ CHƯA TỚI: giờ đã qua thì không còn gì để "nhận thêm lịch chờ" nữa
    all_slot_ids = [
        row[0] for row in
        db.query(Appointment.slot_id)
        .join(Slot, Appointment.slot_id == Slot.slot_id)
        .filter(Appointment.status == "booked", Slot.slot_time > now)
        .distinct()
        .all()
    ]

    alerts = []
    for slot_id in all_slot_ids:
        appointments = (
            db.query(Appointment)
            .filter(Appointment.slot_id == slot_id, Appointment.status == "booked")
            .all()
        )
        if not appointments:
            continue

        appointments_data = []
        for appt in appointments:
            patient = appt.patient
            features = compute_features_for_appointment(appt, patient)
            df = pd.DataFrame([features])[FEATURES]
            risk_score = float(model.predict_proba(df)[0][1])
            appt.risk_score = risk_score
            appointments_data.append({"appointment_id": appt.appointment_id, "risk_score": risk_score})

        result = suggest_overbooking(appointments_data, cost_ratio=OVERBOOK_COST_RATIO)

        if result.get("recommend_overbook"):
            slot = db.query(Slot).filter(Slot.slot_id == slot_id).first()

            # Ghi lại việc mô hình đã gợi ý overbook cho slot này, để sau đo được tỉ lệ lễ tân
            # chấp nhận gợi ý và so sánh expected_no_shows với actual_no_shows thật.
            # Mỗi slot chỉ giữ 1 log "đang mở" (actual_no_shows chưa có), quét lại thì cập nhật
            # ước tính mới nhất thay vì tạo log trùng.
            open_log = (
                db.query(OverbookLog)
                .filter(OverbookLog.slot_id == slot_id, OverbookLog.actual_no_shows.is_(None))
                .first()
            )
            if open_log:
                open_log.expected_no_shows = result["expected_no_shows"]
            else:
                db.add(OverbookLog(
                    slot_id=slot_id,
                    suggested_by_model=True,
                    expected_no_shows=result["expected_no_shows"],
                ))

            alerts.append({
                "slot_id": slot_id,
                "doctor_name": slot.doctor_name if slot else "N/A",
                "slot_time": slot.slot_time.isoformat() if slot else None,
                "total_appointments": result["total_appointments"],
                "high_risk_count": result["high_risk_count"],
                "expected_no_shows": result["expected_no_shows"],
                "probability_no_show": result.get("probability_no_show"),
                "critical_threshold": result.get("critical_threshold"),
                "actions": result["actions"],
                "capacity": slot_capacity(slot) if slot else 1,
                "already_accepted": bool(open_log and open_log.accepted_by_user_id is not None),
            })

    db.commit()
    alerts.sort(key=lambda a: a["slot_time"] or "")
    return alerts


@app.post("/overbook-alerts/{slot_id}/accept")
def accept_overbook_alert(slot_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Lễ tân/chủ phòng khám CHỦ ĐỘNG chấp nhận gợi ý overbook của mô hình cho 1 khung giờ:
    mở thêm 1 suất khám (tăng capacity của slot lên 1) để có thể xếp thêm 1 khách nữa vào
    đúng khung giờ đang có rủi ro cao, và ghi lại việc chấp nhận vào overbook_logs.

    Sau khi chấp nhận, dùng "Danh sách chờ" (Xếp lịch) hoặc "Tạo lịch hẹn mới" để thật sự
    xếp một khách vào suất mới vừa mở — bước này không tự động, để tránh AI tự quyết thay người.
    """
    slot = db.query(Slot).filter(Slot.slot_id == slot_id).with_for_update().first()
    if not slot:
        return {"error": "Không tìm thấy khung giờ này"}
    if not is_slot_open(slot):
        return {"error": "Khung giờ này đã bị khóa, không thể nhận thêm lịch"}
    if slot.slot_time <= datetime.now():
        return {"error": "Khung giờ này đã qua"}

    appointments = (
        db.query(Appointment)
        .filter(Appointment.slot_id == slot_id, Appointment.status == "booked")
        .all()
    )
    if not appointments:
        return {"error": "Khung giờ này hiện không có lịch hẹn nào để tính rủi ro"}

    appointments_data = []
    for appt in appointments:
        patient = appt.patient
        features = compute_features_for_appointment(appt, patient)
        df = pd.DataFrame([features])[FEATURES]
        risk_score = float(model.predict_proba(df)[0][1])
        appt.risk_score = risk_score
        appointments_data.append({"appointment_id": appt.appointment_id, "risk_score": risk_score})

    result = suggest_overbooking(appointments_data, cost_ratio=OVERBOOK_COST_RATIO)
    if not result.get("recommend_overbook"):
        db.commit()
        return {"error": "Khung giờ này hiện không còn đủ rủi ro để cần nhận thêm lịch chờ (đã cập nhật lại)."}

    active_count = active_appointment_count(db, slot_id)  # số lịch đang giữ thật (kể cả 'rescheduled')
    if not slot_has_room(db, slot):
        # Chỉ mở thêm khi slot đang đủ/hết chỗ. Nếu đã có sẵn 1 suất trống (do lần accept trước,
        # hoặc slot vốn có capacity cao), bấm "chấp nhận" lại không được cộng thêm capacity vô hạn.
        slot.capacity = active_count + 1
    new_capacity = slot_capacity(slot)

    open_log = (
        db.query(OverbookLog)
        .filter(OverbookLog.slot_id == slot_id, OverbookLog.actual_no_shows.is_(None))
        .first()
    )
    if not open_log:
        open_log = OverbookLog(slot_id=slot_id, suggested_by_model=True)
        db.add(open_log)
    open_log.expected_no_shows = result["expected_no_shows"]
    open_log.accepted_by_user_id = current_user.user_id

    db.commit()
    return {
        "message": (
            f"Đã mở thêm 1 suất khám tại khung giờ này (tổng {new_capacity} suất). "
            "Hãy dùng Danh sách chờ hoặc Tạo lịch hẹn mới để xếp khách vào suất mới."
        ),
        "new_capacity": new_capacity,
    }


@app.post("/appointments/{appointment_id}/trigger-reminder")
def trigger_reminder(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}

    session = create_conversation_session(db, appointment_id, trigger_stage="T-2h")

    magic_link = f"{frontend_base_url()}/chat/{session.magic_link_token}"
    return {
        "session_id": session.session_id,
        "magic_link": magic_link,
        "message": "Đã tạo phiên nhắc lịch (giả lập việc gửi link qua SMS/Zalo)"
    }


@app.get("/dashboard/doctors")
def get_dashboard_doctors(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Danh sách tên bác sĩ (không trùng) để đổ vào dropdown lọc theo bác sĩ."""
    rows = db.query(Slot.doctor_name).distinct().order_by(Slot.doctor_name).all()
    return [r[0] for r in rows if r[0]]


@app.get("/dashboard/appointments")
def get_dashboard_appointments(
    status: str = "active",     # active | booked | confirmed | completed | cancelled | rescheduled | no_show | all
    q: str = "",                # tìm theo tên hoặc số điện thoại bệnh nhân
    date: str = "all",          # today | tomorrow | all
    doctor: str = "all",        # tên bác sĩ hoặc all
    risk: str = "all",          # high | medium | low | none | all
    page: int = 1,
    page_size: int = 10,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Danh sách lịch hẹn cho Dashboard, có lọc + tìm kiếm + phân trang (làm ở phía server).
    'active' = đang chờ khám (booked + confirmed). Muốn xem lịch đã hoàn thành/đã hủy thì chọn status tương ứng.
    """
    query = (
        db.query(Appointment, Patient, Slot)
        .join(Patient, Appointment.patient_id == Patient.patient_id)
        .join(Slot, Appointment.slot_id == Slot.slot_id)
    )

    # --- Lọc theo trạng thái ---
    if status == "active":
        query = query.filter(Appointment.status.in_(["booked", "confirmed"]))
    elif status != "all":
        query = query.filter(Appointment.status == status)

    # --- Tìm theo tên hoặc số điện thoại ---
    q = q.strip()
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Patient.full_name.ilike(like), Patient.phone.ilike(like)))

    # --- Lọc theo ngày ---
    if date in ("today", "tomorrow"):
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        day_start = today_start if date == "today" else today_start + timedelta(days=1)
        day_end = day_start + timedelta(days=1)
        query = query.filter(
            Appointment.appointment_time >= day_start,
            Appointment.appointment_time < day_end,
        )

    # --- Lọc theo bác sĩ ---
    if doctor != "all":
        query = query.filter(Slot.doctor_name == doctor)

    # --- Lọc theo mức rủi ro ---
    if risk == "high":
        query = query.filter(Appointment.risk_score >= RISK_HIGH_THRESHOLD)
    elif risk == "medium":
        query = query.filter(
            Appointment.risk_score >= RISK_MEDIUM_THRESHOLD,
            Appointment.risk_score < RISK_HIGH_THRESHOLD,
        )
    elif risk == "low":
        query = query.filter(Appointment.risk_score.isnot(None), Appointment.risk_score < RISK_MEDIUM_THRESHOLD)
    elif risk == "none":
        query = query.filter(Appointment.risk_score.is_(None))

    # --- Sắp xếp: lịch đang chờ thì giờ gần nhất lên đầu; lịch đã xử lý thì mới nhất lên đầu ---
    if status == "active":
        query = query.order_by(Appointment.appointment_time.asc())
    else:
        query = query.order_by(Appointment.appointment_time.desc())

    # --- Phân trang ---
    page_size = min(max(page_size, 1), 100)
    total = query.count()
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(page, 1), total_pages)  # nếu xin trang quá lớn thì trả về trang cuối

    rows = query.offset((page - 1) * page_size).limit(page_size).all()

    items = [
        {
            "appointment_id": appt.appointment_id,
            "patient_name": patient.full_name if patient else "N/A",
            "patient_phone": patient.phone if patient else "",
            "doctor_name": slot.doctor_name if slot else "N/A",
            "appointment_time": appt.appointment_time.isoformat(),
            "status": appt.status,
            "risk_score": appt.risk_score,
            "slot_id": appt.slot_id,
        }
        for appt, patient, slot in rows
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


@app.get("/dashboard/stats")
def get_dashboard_stats(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    # Chỉ tính các lịch hẹn SẮP TỚI (chưa đến giờ) để số liệu luôn theo thời gian thực
    upcoming = [
        Appointment.status.in_(["booked", "confirmed"]),
        Appointment.appointment_time >= datetime.now(),
    ]

    total = db.query(Appointment).filter(*upcoming).count()

    high_risk = db.query(Appointment).filter(
        *upcoming,
        Appointment.risk_score >= RISK_HIGH_THRESHOLD
    ).count()

    avg_risk_query = db.query(Appointment).filter(
        *upcoming,
        Appointment.risk_score.isnot(None)
    ).all()
    avg_risk = (
        sum(a.risk_score for a in avg_risk_query) / len(avg_risk_query)
        if avg_risk_query else 0
    )

    hourly_data = {}
    for a in avg_risk_query:
        hour = a.appointment_time.hour
        hourly_data.setdefault(hour, []).append(a.risk_score)

    chart_data = [
        {"hour": f"{h}h", "avg_risk": round(sum(v) / len(v) * 100, 1)}
        for h, v in sorted(hourly_data.items())
    ]

    return {
        "total_appointments": total,
        "high_risk_count": high_risk,
        "avg_risk_percent": round(avg_risk * 100, 1),
        "chart_data": chart_data,
    }


@app.get("/dashboard/chat-sessions")
def get_chat_sessions(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    sessions = (
        db.query(ConversationSession)
        .order_by(ConversationSession.started_at.desc())
        .limit(30)
        .all()
    )

    result = []
    for s in sessions:
        appt = db.query(Appointment).filter(Appointment.appointment_id == s.appointment_id).first()
        patient_name = appt.patient.full_name if appt and appt.patient else "N/A"

        messages = (
            db.query(Message)
            .filter(Message.session_id == s.session_id)
            .order_by(Message.created_at)
            .all()
        )

        result.append({
            "session_id": s.session_id,
            "patient_name": patient_name,
            "trigger_stage": s.trigger_stage,
            "status": s.status,
            "started_at": s.started_at.isoformat(),
            "messages": [{"sender": m.sender, "content": m.content} for m in messages],
        })

    return result


@app.post("/standby/add")
def add_to_standby(payload: StandbyInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    patient = db.query(Patient).filter(Patient.patient_id == payload.patient_id).first()
    if not patient:
        return {"error": "Không tìm thấy bệnh nhân"}

    slot = db.query(Slot).filter(Slot.slot_id == payload.slot_id).first()
    if not slot:
        return {"error": "Không tìm thấy khung giờ"}
    if slot.slot_time <= datetime.now():
        return {"error": "Khung giờ này đã qua, không thể thêm vào danh sách chờ"}
    if not is_slot_open(slot):
        return {"error": "Khung giờ này đã bị khóa, không thể thêm vào danh sách chờ"}

    duplicate = db.query(StandbyEntry).filter(
        StandbyEntry.patient_id == payload.patient_id,
        StandbyEntry.slot_id == payload.slot_id,
        StandbyEntry.status.in_(["waiting", "notified"]),
    ).first()
    if duplicate:
        return {"error": "Khách này đã có trong danh sách chờ của khung giờ này"}

    already_booked = db.query(Appointment).filter(
        Appointment.patient_id == payload.patient_id,
        Appointment.slot_id == payload.slot_id,
        Appointment.status.in_(["booked", "confirmed"]),
    ).first()
    if already_booked:
        return {"error": "Khách này đã có lịch hẹn ở khung giờ này rồi"}

    entry = StandbyEntry(
        patient_id=payload.patient_id,
        slot_id=payload.slot_id,
        status="waiting",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"standby_id": entry.standby_id, "message": "Đã thêm vào danh sách chờ"}


@app.get("/standby/list")
def get_standby_list(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    entries = (
        db.query(StandbyEntry)
        .filter(StandbyEntry.status != "removed")
        .order_by(StandbyEntry.added_at.desc())
        .all()
    )

    now = datetime.now()
    taken_slot_ids = {
        row[0] for row in
        db.query(Appointment.slot_id)
        .filter(Appointment.status.in_(["booked", "confirmed"]))
        .all()
    }

    result = []
    for e in entries:
        slot = db.query(Slot).filter(Slot.slot_id == e.slot_id).first()
        is_past = bool(slot and slot.slot_time <= now)
        # "Giờ đang trống" = còn ở tương lai, không ai giữ chỗ, và khách chờ chưa được xử lý xong
        slot_available = bool(
            slot
            and not is_past
            and is_slot_open(slot)
            and slot.slot_id not in taken_slot_ids
            and e.status in ("waiting", "notified")
        )
        result.append({
            "standby_id": e.standby_id,
            "patient_name": e.patient.full_name if e.patient else "N/A",
            "slot_id": e.slot_id,
            "slot_time": slot.slot_time.isoformat() if slot else None,
            "doctor_name": slot.doctor_name if slot else None,
            "status": e.status,
            "added_at": e.added_at.isoformat(),
            "slot_available": slot_available,
            "is_past": is_past,
        })

    # Việc cần làm ngay (giờ trống + chưa báo khách) lên đầu, còn lại giữ thứ tự mới nhất trước
    result.sort(key=lambda r: not (r["slot_available"] and r["status"] == "waiting"))
    return result


@app.post("/standby/{standby_id}/notify")
def notify_standby_patient(standby_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    entry = db.query(StandbyEntry).filter(StandbyEntry.standby_id == standby_id).first()
    if not entry:
        return {"error": "Không tìm thấy"}

    entry.status = "notified"
    entry.notified_at = datetime.utcnow()
    db.commit()

    return {"message": f"Đã đánh dấu thông báo cho {entry.patient.full_name}"}


@app.post("/standby/{standby_id}/assign")
def assign_standby_to_slot(standby_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Khách chờ đồng ý vào khám: tạo lịch hẹn cho họ ở đúng khung giờ đã chờ, và đóng mục chờ."""
    entry = db.query(StandbyEntry).filter(StandbyEntry.standby_id == standby_id).first()
    if not entry:
        return {"error": "Không tìm thấy"}
    if entry.status not in ("waiting", "notified"):
        return {"error": "Mục này đã được xử lý rồi"}

    # Khóa slot để không trùng với lễ tân tạo lịch tay hoặc khách đổi lịch cùng lúc
    slot = db.query(Slot).filter(Slot.slot_id == entry.slot_id).with_for_update().first()
    if not slot or slot.slot_time <= datetime.now():
        return {"error": "Khung giờ này đã qua, không thể xếp lịch"}
    if not is_slot_open(slot):
        return {"error": "Khung giờ này đã bị khóa, không thể xếp lịch"}

    if not slot_has_room(db, slot):
        return {
            "error": "Khung giờ này đã đủ chỗ. Chỉ xếp được khi có khách hủy/dời/không đến, "
                     "hoặc lễ tân đã chấp nhận gợi ý overbook để mở thêm suất."
        }

    prior_visits = db.query(Appointment).filter(Appointment.patient_id == entry.patient_id).count()
    appt = build_booked_appointment(
        db,
        patient_id=entry.patient_id,
        slot=slot,
        channel="hotline",
        is_first_visit=(prior_visits == 0),
    )
    entry.status = "assigned"
    db.commit()
    db.refresh(appt)

    return {"appointment_id": appt.appointment_id, "message": "Đã xếp lịch cho khách chờ"}


@app.post("/standby/{standby_id}/remove")
def remove_standby_entry(standby_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Gỡ khách khỏi danh sách chờ (khách không cần nữa, hoặc thêm nhầm)."""
    entry = db.query(StandbyEntry).filter(StandbyEntry.standby_id == standby_id).first()
    if not entry:
        return {"error": "Không tìm thấy"}
    if entry.status == "assigned":
        return {"error": "Khách này đã được xếp lịch, không thể gỡ"}

    entry.status = "removed"
    db.commit()
    return {"message": "Đã gỡ khỏi danh sách chờ"}


@app.get("/patients/search")
def search_patients(q: str = "", db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Tìm bệnh nhân theo tên (dùng khi lễ tân tạo lịch hẹn cho khách quen)."""
    if not q:
        return []
    patients = (
        db.query(Patient)
        .filter(Patient.full_name.ilike(f"%{q}%"))
        .limit(10)
        .all()
    )
    return [
        {"patient_id": p.patient_id, "full_name": p.full_name, "phone": p.phone, "age": p.age}
        for p in patients
    ]


@app.post("/patients/new")
def create_patient(payload: NewPatientInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Tạo bệnh nhân mới (khách lần đầu đến khám)."""
    patient = Patient(
        full_name=payload.full_name,
        phone=payload.phone,
        age=payload.age,
        gender=payload.gender,
        distance_km=5.0,  # giá trị mặc định hợp lý, chưa có thông tin thật
        registered_channel="hotline",
    )
    db.add(patient)
    db.commit()
    db.refresh(patient)
    return {"patient_id": patient.patient_id, "full_name": patient.full_name}


@app.get("/slots/available")
def get_available_slots(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Lấy các slot còn trống (số lịch hẹn đang giữ chỗ < capacity của slot)
    trong 14 ngày tới, để lễ tân chọn khi tạo lịch hẹn mới.
    """
    now = datetime.now()
    future_limit = now + timedelta(days=14)

    taken_counts = dict(
        db.query(Appointment.slot_id, func.count(Appointment.appointment_id))
        .filter(Appointment.status.in_(HOLDS_SLOT_STATUSES))
        .group_by(Appointment.slot_id)
        .all()
    )

    slots = (
        db.query(Slot)
        .filter(Slot.slot_time >= now, Slot.slot_time <= future_limit, SLOT_OPEN)
        .order_by(Slot.slot_time)
        .all()
    )

    available = [s for s in slots if taken_counts.get(s.slot_id, 0) < slot_capacity(s)]

    return [
        {
            "slot_id": s.slot_id,
            "doctor_name": s.doctor_name,
            "slot_time": s.slot_time.isoformat(),
            # >0 nghĩa là slot này đã được chấp nhận overbook và đang có khách khác giữ 1 suất
            "already_taken": taken_counts.get(s.slot_id, 0),
            "capacity": slot_capacity(s),
        }
        for s in available[:100]
    ]


@app.post("/appointments/new")
def create_appointment(payload: NewAppointmentInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Lễ tân tạo lịch hẹn mới cho bệnh nhân (đã có sẵn hoặc vừa tạo)."""
    slot = db.query(Slot).filter(Slot.slot_id == payload.slot_id).with_for_update().first()
    if not slot:
        return {"error": "Không tìm thấy khung giờ này"}
    if not is_slot_open(slot):
        return {"error": "Khung giờ này đã bị khóa, không nhận lịch"}

    if not slot_has_room(db, slot):
        return {"error": "Khung giờ này đã đủ chỗ (đã đủ số khách theo capacity hiện tại)"}

    booked_appt = build_booked_appointment(
        db,
        patient_id=payload.patient_id,
        slot=slot,
        channel=payload.channel,
        is_first_visit=payload.is_first_visit,
    )
    db.commit()
    db.refresh(booked_appt)

    return {"appointment_id": booked_appt.appointment_id, "message": "Đã tạo lịch hẹn thành công"}


@app.get("/appointments/{appointment_id}/detail")
def get_appointment_detail(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Chi tiết 1 lịch hẹn: thông tin lịch, bệnh nhân, rủi ro, lịch sử khám và các phiên chat AI."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}

    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()
    slot = db.query(Slot).filter(Slot.slot_id == appt.slot_id).first()

    # Nếu lịch này chưa có điểm rủi ro thì tính luôn bây giờ
    if appt.risk_score is None and patient:
        features = compute_features_for_appointment(appt, patient)
        df = pd.DataFrame([features])[FEATURES]
        appt.risk_score = float(model.predict_proba(df)[0][1])
        db.commit()

    # Thống kê lịch sử của bệnh nhân này theo từng trạng thái
    status_counts = {
        status: count
        for status, count in db.query(Appointment.status, func.count(Appointment.appointment_id))
        .filter(Appointment.patient_id == appt.patient_id)
        .group_by(Appointment.status)
        .all()
    }

    # 5 lịch hẹn gần nhất của bệnh nhân (kể cả lịch đang xem)
    recent_rows = (
        db.query(Appointment, Slot)
        .join(Slot, Appointment.slot_id == Slot.slot_id)
        .filter(Appointment.patient_id == appt.patient_id)
        .order_by(Appointment.appointment_time.desc())
        .limit(5)
        .all()
    )

    # Các phiên chat AI gắn với lịch hẹn này
    sessions = (
        db.query(ConversationSession)
        .filter(ConversationSession.appointment_id == appointment_id)
        .order_by(ConversationSession.started_at.desc())
        .all()
    )
    chat_sessions = []
    for s in sessions:
        messages = (
            db.query(Message)
            .filter(Message.session_id == s.session_id)
            .order_by(Message.created_at)
            .all()
        )
        chat_sessions.append({
            "session_id": s.session_id,
            "trigger_stage": s.trigger_stage,
            "status": s.status,
            "started_at": s.started_at.isoformat(),
            "magic_link": f"{frontend_base_url()}/chat/{s.magic_link_token}",
            "messages": [{"sender": m.sender, "content": m.content} for m in messages],
        })

    return {
        "appointment_id": appt.appointment_id,
        "status": appt.status,
        "risk_score": appt.risk_score,
        "appointment_time": appt.appointment_time.isoformat(),
        "booking_time": appt.booking_time.isoformat() if appt.booking_time else None,
        "lead_time_days": round((appt.lead_time_hours or 0) / 24, 1),
        "channel": appt.channel,
        "is_first_visit": bool(appt.is_first_visit),
        "past_no_show_count": appt.past_no_show_count or 0,
        "doctor_name": slot.doctor_name if slot else "N/A",
        "patient": {
            "patient_id": patient.patient_id,
            "full_name": patient.full_name,
            "phone": patient.phone,
            "age": patient.age,
            "gender": patient.gender,
            "distance_km": patient.distance_km,
        } if patient else None,
        "history_counts": status_counts,
        "recent_appointments": [
            {
                "appointment_id": a.appointment_id,
                "appointment_time": a.appointment_time.isoformat(),
                "doctor_name": s.doctor_name,
                "status": a.status,
            }
            for a, s in recent_rows
        ],
        "chat_sessions": chat_sessions,
    }


@app.post("/appointments/{appointment_id}/complete")
def mark_appointment_completed(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Đánh dấu khách đã đến khám xong."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Chỉ đánh dấu hoàn thành được cho lịch đang chờ khám"}

    appt.status = "completed"
    db.commit()
    return {"message": "Đã đánh dấu hoàn thành"}


@app.post("/appointments/{appointment_id}/no-show")
def mark_appointment_no_show(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Đánh dấu khách KHÔNG đến. Đây là dữ liệu thật để đo độ chính xác của mô hình dự đoán
    và để tính số lần bỏ hẹn của từng khách cho các lần đặt sau.
    """
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Chỉ đánh dấu 'Không đến' được cho lịch đang chờ khám"}
    if appt.appointment_time > datetime.now():
        return {"error": "Chưa đến giờ hẹn nên chưa thể đánh dấu là không đến"}

    appt.status = "no_show"
    db.commit()
    return {"message": "Đã đánh dấu khách không đến"}


@app.post("/appointments/{appointment_id}/cancel")
def staff_cancel_appointment(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Lễ tân hủy lịch (ví dụ khách gọi điện báo không đến được). Giờ đó được trả lại để người khác đặt."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Chỉ hủy được lịch đang chờ khám"}

    appt.status = "cancelled"
    db.commit()
    return {"message": "Đã hủy lịch hẹn"}


class StaffRescheduleInput(BaseModel):
    slot_id: int


@app.post("/appointments/{appointment_id}/reschedule")
def staff_reschedule_appointment(
    appointment_id: int,
    payload: StaffRescheduleInput,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Lễ tân đổi giờ cho khách (khách gọi điện, hoặc xử lý yêu cầu 'xin đổi giờ' mà chatbot đã ghi nhận)."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}
    if appt.status not in RESCHEDULABLE_STATUSES:
        return {"error": "Chỉ đổi giờ được cho lịch đang chờ khám"}

    # Khóa dòng slot mới để không trùng với khách tự đổi hoặc lễ tân khác cùng lúc
    new_slot = db.query(Slot).filter(Slot.slot_id == payload.slot_id).with_for_update().first()
    error = move_appointment_to_slot(db, appt, new_slot)
    if error:
        return {"error": error}

    appt.status = "booked"  # yêu cầu 'rescheduled' (nếu có) đã được xử lý xong
    db.commit()
    return {"message": f"Đã đổi lịch sang {format_vn_datetime(new_slot.slot_time)}"}


@app.post("/appointments/{appointment_id}/reopen")
def reopen_appointment(appointment_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Hoàn tác khi lễ tân bấm nhầm 'Hoàn thành' hoặc 'Không đến'."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"error": "Không tìm thấy lịch hẹn"}
    if appt.status not in ("completed", "no_show"):
        return {"error": "Chỉ hoàn tác được lịch đã khám xong hoặc đã đánh dấu không đến"}

    other = db.query(Appointment).filter(
        Appointment.slot_id == appt.slot_id,
        Appointment.status.in_(["booked", "confirmed"]),
        Appointment.appointment_id != appt.appointment_id,
    ).first()
    if other:
        return {"error": "Khung giờ này hiện đã có lịch khác nên không thể hoàn tác"}

    appt.status = "booked"
    db.commit()
    return {"message": "Đã hoàn tác, lịch hẹn trở lại trạng thái đang chờ khám"}


# ===================== NHẮC LỊCH HÀNG LOẠT =====================

class ReminderCreateInput(BaseModel):
    appointment_ids: List[int]


def _day_range(date: str):
    """'today' | 'tomorrow' | 'YYYY-MM-DD' -> (đầu ngày, đầu ngày kế tiếp). Sai định dạng thì trả (None, None)."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if date == "today":
        start = today
    elif date == "tomorrow":
        start = today + timedelta(days=1)
    else:
        try:
            start = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            return None, None
    return start, start + timedelta(days=1)


@app.get("/reminders")
def get_reminders(date: str = "tomorrow", db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Danh sách lịch hẹn của 1 ngày kèm tình trạng nhắc lịch, để lễ tân nhắc hàng loạt."""
    start, end = _day_range(date)
    if not start:
        return {"error": "Ngày không hợp lệ"}

    rows = (
        db.query(Appointment, Patient, Slot)
        .join(Patient, Appointment.patient_id == Patient.patient_id)
        .join(Slot, Appointment.slot_id == Slot.slot_id)
        .filter(
            Appointment.status.in_(RESCHEDULABLE_STATUSES),
            Appointment.appointment_time >= start,
            Appointment.appointment_time < end,
        )
        .order_by(Appointment.appointment_time)
        .all()
    )

    base = frontend_base_url()
    items = []
    for appt, patient, slot in rows:
        session = (
            db.query(ConversationSession)
            .filter(ConversationSession.appointment_id == appt.appointment_id)
            .order_by(ConversationSession.started_at.desc())
            .first()
        )
        link = f"{base}/chat/{session.magic_link_token}" if session else None

        if appt.status == "rescheduled":
            state = "reschedule_requested"   # khách đã xin đổi giờ, cần lễ tân xử lý
        elif not session:
            state = "not_sent"               # chưa tạo link nhắc
        elif session.status == "confirmed":
            state = "confirmed"              # khách đã xác nhận
        else:
            state = "waiting_reply"          # đã tạo link, khách chưa phản hồi

        items.append({
            "appointment_id": appt.appointment_id,
            "patient_name": patient.full_name,
            "phone": patient.phone,
            "doctor_name": slot.doctor_name,
            "appointment_time": appt.appointment_time.isoformat(),
            "risk_score": appt.risk_score,
            "state": state,
            "magic_link": link,
            "message": build_reminder_text(patient.full_name, slot.doctor_name, appt.appointment_time, link) if link else None,
        })

    return {"date": start.strftime("%Y-%m-%d"), "items": items}


@app.post("/reminders/create")
def create_reminders(payload: ReminderCreateInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Tạo link nhắc lịch cho nhiều lịch hẹn một lúc. Lịch nào đã có link rồi thì bỏ qua (không tạo trùng)."""
    created = 0
    for appointment_id in payload.appointment_ids:
        appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
        if not appt or appt.status not in RESCHEDULABLE_STATUSES:
            continue
        already = db.query(ConversationSession).filter(
            ConversationSession.appointment_id == appointment_id
        ).first()
        if already:
            continue

        hours_left = (appt.appointment_time - datetime.now()).total_seconds() / 3600
        stage = "T-24h" if hours_left > 12 else "T-2h"
        create_conversation_session(db, appointment_id, trigger_stage=stage)
        created += 1

    return {"created": created}


# ===================== BÁO CÁO (chỉ admin) =====================

def close_finished_overbook_logs(db: Session) -> None:
    """
    Với các log overbook mà giờ hẹn đã qua nhưng chưa có kết quả thật (actual_no_shows),
    tính số ca không đến thật của slot đó và ghi vào log để so sánh với expected_no_shows.
    """
    now = datetime.now()
    open_logs = (
        db.query(OverbookLog, Slot)
        .join(Slot, OverbookLog.slot_id == Slot.slot_id)
        .filter(OverbookLog.actual_no_shows.is_(None), Slot.slot_time < now)
        .all()
    )
    if not open_logs:
        return
    for log, slot in open_logs:
        log.actual_no_shows = (
            db.query(Appointment)
            .filter(Appointment.slot_id == slot.slot_id, Appointment.status == "no_show")
            .count()
        )
    db.commit()


@app.get("/reports/overview")
def get_report_overview(days: int = 30, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    So sánh dự đoán của mô hình với kết quả thực tế trong N ngày gần nhất,
    kèm hiệu quả của khâu overbooking/danh sách chờ. Chỉ chủ phòng khám xem được.
    """
    require_admin(current_user)

    days = min(max(days, 1), 365)
    now = datetime.now()
    since = now - timedelta(days=days)

    close_finished_overbook_logs(db)

    # Chỉ tính các lịch đã có kết quả thật (đã khám xong hoặc đã đánh dấu không đến)
    outcomes = db.query(Appointment).filter(
        Appointment.appointment_time >= since,
        Appointment.appointment_time <= now,
        Appointment.status.in_(["completed", "no_show"]),
    ).all()

    total = len(outcomes)
    no_shows = sum(1 for a in outcomes if a.status == "no_show")
    scored = [a for a in outcomes if a.risk_score is not None]
    predicted_avg = sum(a.risk_score for a in scored) / len(scored) if scored else None

    labels = {"low": "Thấp (<20%)", "medium": "Trung bình (20-30%)", "high": "Cao (≥30%)"}
    buckets = {"low": [], "medium": [], "high": []}
    for a in scored:
        key = risk_level_of(a.risk_score)
        buckets[key].append(a)

    groups = []
    for key in ("low", "medium", "high"):
        items = buckets[key]
        n = len(items)
        ns = sum(1 for a in items if a.status == "no_show")
        groups.append({
            "key": key,
            "label": labels[key],
            "count": n,
            "no_shows": ns,
            "actual_rate": round(ns / n * 100, 1) if n else None,
            "predicted_rate": round(sum(a.risk_score for a in items) / n * 100, 1) if n else None,
        })

    low_rate, high_rate = groups[0]["actual_rate"], groups[2]["actual_rate"]
    high_vs_low = None
    if low_rate is not None and high_rate is not None and low_rate > 0:
        high_vs_low = round(high_rate / low_rate, 1)

    cancelled = db.query(Appointment).filter(
        Appointment.appointment_time >= since,
        Appointment.appointment_time <= now,
        Appointment.status == "cancelled",
    ).count()

    standby_assigned = db.query(StandbyEntry).filter(
        StandbyEntry.status == "assigned",
        StandbyEntry.added_at >= since,
    ).count()
    standby_waiting = db.query(StandbyEntry).filter(StandbyEntry.status == "waiting").count()

    top_rows = (
        db.query(Patient.full_name, Patient.phone, func.count(Appointment.appointment_id))
        .join(Appointment, Appointment.patient_id == Patient.patient_id)
        .filter(Appointment.status == "no_show")
        .group_by(Patient.patient_id, Patient.full_name, Patient.phone)
        .order_by(func.count(Appointment.appointment_id).desc())
        .limit(5)
        .all()
    )

    # Hiệu quả của việc gợi ý overbook: mô hình gợi ý bao nhiêu lần, lễ tân chấp nhận bao nhiêu lần,
    # và với các lần đã có kết quả thật, dự đoán số ca không đến lệch so với thực tế bao nhiêu.
    overbook_logs = db.query(OverbookLog).filter(OverbookLog.created_at >= since).all()
    overbook_suggested = len(overbook_logs)
    overbook_accepted = sum(1 for l in overbook_logs if l.accepted_by_user_id is not None)
    overbook_closed = [l for l in overbook_logs if l.actual_no_shows is not None]
    overbook_avg_expected = (
        round(sum(l.expected_no_shows for l in overbook_closed) / len(overbook_closed), 2)
        if overbook_closed else None
    )
    overbook_avg_actual = (
        round(sum(l.actual_no_shows for l in overbook_closed) / len(overbook_closed), 2)
        if overbook_closed else None
    )

    # "Cứu được doanh thu thật": chỉ tính các lần lễ tân ĐÃ CHẤP NHẬN mở thêm suất, VÀ đã biết
    # kết quả (slot đã qua giờ), VÀ thực sự có người bỏ hẹn ở đúng slot đó (actual_no_shows >= 1).
    # Khác với chỉ đếm "số lần xếp khách chờ" (standby_assigned) — số đó gồm cả trường hợp khách
    # gốc vẫn đến (2 khách cùng đến 1 slot, không phải "cứu" được gì, chỉ là dồn khách).
    overbook_accepted_closed = [
        l for l in overbook_closed if l.accepted_by_user_id is not None
    ]
    overbook_paid_off = sum(1 for l in overbook_accepted_closed if l.actual_no_shows >= 1)

    return {
        "days": days,
        "total_outcomes": total,
        "attended": total - no_shows,
        "no_shows": no_shows,
        "actual_rate": round(no_shows / total * 100, 1) if total else None,
        "predicted_rate": round(predicted_avg * 100, 1) if predicted_avg is not None else None,
        "missing_score": total - len(scored),
        "groups": groups,
        "high_vs_low_ratio": high_vs_low,
        "cancelled": cancelled,
        "standby_assigned": standby_assigned,
        "standby_waiting": standby_waiting,
        "overbook_suggested": overbook_suggested,
        "overbook_accepted": overbook_accepted,
        "overbook_acceptance_rate": round(overbook_accepted / overbook_suggested * 100, 1) if overbook_suggested else None,
        "overbook_avg_expected_no_shows": overbook_avg_expected,
        "overbook_avg_actual_no_shows": overbook_avg_actual,
        "overbook_accepted_closed": len(overbook_accepted_closed),
        "overbook_paid_off": overbook_paid_off,
        "top_no_show_patients": [
            {"full_name": name, "phone": phone, "no_show_count": count}
            for name, phone, count in top_rows
        ],
    }