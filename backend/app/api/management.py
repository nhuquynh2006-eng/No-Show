"""
Quản trị phòng khám: bác sĩ, lịch làm việc (khung giờ) và tài khoản nhân viên.
Chỉ chủ phòng khám (admin) dùng được, trừ chức năng đổi mật khẩu của chính mình.

Ghi chú thiết kế:
- Hệ thống không có bảng "bác sĩ" riêng: bác sĩ được nhận diện qua (doctor_id, doctor_name) trên các khung giờ.
  Vì vậy thêm bác sĩ mới = tạo lịch làm việc cho một doctor_id mới.
- Khung giờ bị khóa được đánh dấu bằng capacity = 0 (không xóa dòng, tránh lỗi khóa ngoại và có thể mở lại).
"""
import re
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from passlib.hash import bcrypt
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, verify_password
from app.core.database import get_db
from app.models.models import User, Slot, Appointment, Patient, StandbyEntry

router = APIRouter()

ACTIVE_STATUSES = ["booked", "confirmed", "rescheduled"]  # các trạng thái đang giữ chỗ trong khung giờ
ROLES = {"receptionist": "Lễ tân", "admin": "Chủ phòng khám"}
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")


class Bad(Exception):
    """Lỗi dữ liệu nhập vào: trả về cho giao diện dưới dạng {"error": "..."}."""


def require_admin(user) -> None:
    if getattr(user, "role", None) != "admin":
        raise HTTPException(status_code=403, detail="Chức năng này chỉ dành cho chủ phòng khám")


def _date(s: str) -> datetime:
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except (ValueError, TypeError):
        raise Bad("Ngày không hợp lệ")


def _time(s: str):
    try:
        return datetime.strptime(s, "%H:%M").time()
    except (ValueError, TypeError):
        raise Bad("Giờ không hợp lệ (cần dạng giờ:phút, ví dụ 08:00)")


def _doctor_names(db: Session) -> dict:
    """{doctor_id: tên bác sĩ}."""
    rows = db.query(Slot.doctor_id, func.max(Slot.doctor_name)).group_by(Slot.doctor_id).all()
    return {did: name for did, name in rows if did is not None}


def _is_closed(slot: Slot) -> bool:
    return slot.capacity is not None and slot.capacity <= 0


# ===================================================================
#                          BÁC SĨ & LỊCH LÀM VIỆC
# ===================================================================

@router.get("/admin/doctors")
def list_doctors(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Danh sách bác sĩ kèm thống kê các khung giờ sắp tới."""
    require_admin(current_user)

    now = datetime.now()
    taken = {
        r[0] for r in
        db.query(Appointment.slot_id).filter(Appointment.status.in_(ACTIVE_STATUSES)).all()
    }

    stats = {}
    for s in db.query(Slot).filter(Slot.slot_time > now).all():
        st = stats.setdefault(s.doctor_id, {"future_total": 0, "free": 0, "booked": 0, "closed": 0})
        st["future_total"] += 1
        if _is_closed(s):
            st["closed"] += 1
        elif s.slot_id in taken:
            st["booked"] += 1
        else:
            st["free"] += 1

    empty = {"future_total": 0, "free": 0, "booked": 0, "closed": 0}
    return [
        {"doctor_id": did, "doctor_name": name, **stats.get(did, empty)}
        for did, name in sorted(_doctor_names(db).items())
    ]


class RenameInput(BaseModel):
    name: str


@router.post("/admin/doctors/{doctor_id}/rename")
def rename_doctor(doctor_id: int, payload: RenameInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Đổi tên bác sĩ (áp dụng cho mọi khung giờ của bác sĩ, kể cả lịch sử)."""
    require_admin(current_user)

    name = payload.name.strip()
    if not name or len(name) > 100:
        return {"error": "Tên bác sĩ không hợp lệ (1 đến 100 ký tự)"}
    if not db.query(Slot).filter(Slot.doctor_id == doctor_id).first():
        return {"error": "Không tìm thấy bác sĩ"}
    if db.query(Slot).filter(Slot.doctor_name == name, Slot.doctor_id != doctor_id).first():
        return {"error": "Đã có bác sĩ khác trùng tên này"}

    db.query(Slot).filter(Slot.doctor_id == doctor_id).update({Slot.doctor_name: name})
    db.commit()
    return {"message": "Đã đổi tên bác sĩ"}


class Period(BaseModel):
    start: str  # "08:00"
    end: str    # "12:00"


class GenerateInput(BaseModel):
    doctor_id: Optional[int] = None        # bỏ trống = tạo bác sĩ mới
    new_doctor_name: Optional[str] = None
    date_from: str                         # "YYYY-MM-DD"
    date_to: str
    weekdays: List[int]                    # 0 = Thứ Hai ... 6 = Chủ nhật
    periods: List[Period]                  # các ca làm việc trong ngày
    slot_minutes: int = 60
    dry_run: bool = False                  # True = chỉ đếm để xem trước, chưa tạo


@router.post("/admin/schedule/generate")
def generate_schedule(payload: GenerateInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Tạo lịch làm việc: sinh các khung giờ cho bác sĩ trong một khoảng ngày. Khung giờ đã có thì bỏ qua."""
    require_admin(current_user)

    try:
        d_from, d_to = _date(payload.date_from), _date(payload.date_to)
        if d_to < d_from:
            raise Bad("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu")
        if (d_to - d_from).days > 92:
            raise Bad("Mỗi lần chỉ tạo tối đa khoảng 3 tháng")

        weekdays = set(payload.weekdays)
        if not weekdays or any(d < 0 or d > 6 for d in weekdays):
            raise Bad("Hãy chọn ít nhất một ngày trong tuần")

        if not 15 <= payload.slot_minutes <= 240:
            raise Bad("Độ dài mỗi khung giờ phải từ 15 đến 240 phút")

        periods = []
        for p in payload.periods:
            start, end = _time(p.start), _time(p.end)
            if start >= end:
                raise Bad("Giờ kết thúc của ca làm việc phải sau giờ bắt đầu")
            periods.append((start, end))
        if not periods:
            raise Bad("Hãy nhập ít nhất một ca làm việc")
    except Bad as e:
        return {"error": str(e)}

    # Xác định bác sĩ (có sẵn hoặc mới)
    names = _doctor_names(db)
    if payload.doctor_id is None:
        doctor_name = (payload.new_doctor_name or "").strip()
        if not doctor_name or len(doctor_name) > 100:
            return {"error": "Hãy nhập tên bác sĩ mới"}
        if doctor_name in names.values():
            return {"error": "Bác sĩ này đã có trong danh sách, hãy chọn từ danh sách bác sĩ"}
        doctor_id = (max(names) if names else 0) + 1
    else:
        doctor_id = payload.doctor_id
        if doctor_id not in names:
            return {"error": "Không tìm thấy bác sĩ"}
        doctor_name = names[doctor_id]

    existing = {
        row[0] for row in
        db.query(Slot.slot_time)
        .filter(
            Slot.doctor_id == doctor_id,
            Slot.slot_time >= d_from,
            Slot.slot_time < d_to + timedelta(days=1),
        )
        .all()
    }

    now = datetime.now()
    step = timedelta(minutes=payload.slot_minutes)
    new_times = []
    skipped_existing = skipped_past = 0

    day = d_from
    while day <= d_to:
        if day.weekday() in weekdays:
            for start, end in periods:
                cur = datetime.combine(day.date(), start)
                end_dt = datetime.combine(day.date(), end)
                while cur + step <= end_dt:
                    if cur <= now:
                        skipped_past += 1
                    elif cur in existing:
                        skipped_existing += 1
                    else:
                        new_times.append(cur)
                        existing.add(cur)  # tránh tạo trùng nếu 2 ca chồng nhau
                    cur += step
        day += timedelta(days=1)

    if len(new_times) > 3000:
        return {"error": "Số khung giờ quá lớn, hãy chọn khoảng ngày ngắn hơn"}

    if not payload.dry_run and new_times:
        db.add_all([
            Slot(doctor_id=doctor_id, doctor_name=doctor_name, slot_time=t, capacity=1, overbooked=False)
            for t in new_times
        ])
        db.commit()

    return {
        "dry_run": payload.dry_run,
        "doctor_id": doctor_id,
        "doctor_name": doctor_name,
        "new_doctor": payload.doctor_id is None,
        "created": len(new_times),
        "skipped_existing": skipped_existing,
        "skipped_past": skipped_past,
    }


class BlockInput(BaseModel):
    doctor_id: int
    date_from: str
    date_to: str
    time_from: str = "00:00"
    time_to: str = "23:59"
    closed: bool = True  # True = khóa, False = mở lại


@router.post("/admin/schedule/block")
def block_slots(payload: BlockInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Khóa (hoặc mở lại) các khung giờ của một bác sĩ, ví dụ khi bác sĩ nghỉ phép hoặc đi họp.
    Chỉ tác động các khung giờ chưa tới. Khung giờ đã có khách giữ chỗ sẽ KHÔNG bị khóa và được báo lại.
    """
    require_admin(current_user)

    try:
        d_from, d_to = _date(payload.date_from), _date(payload.date_to)
        if d_to < d_from:
            raise Bad("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu")
        t_from, t_to = _time(payload.time_from), _time(payload.time_to)
        if t_from >= t_to:
            raise Bad("Giờ kết thúc phải sau giờ bắt đầu")
    except Bad as e:
        return {"error": str(e)}

    if payload.doctor_id not in _doctor_names(db):
        return {"error": "Không tìm thấy bác sĩ"}

    now = datetime.now()
    slots = (
        db.query(Slot)
        .filter(
            Slot.doctor_id == payload.doctor_id,
            Slot.slot_time > now,
            Slot.slot_time >= d_from,
            Slot.slot_time < d_to + timedelta(days=1),
        )
        .all()
    )
    # Chỉ lấy các khung giờ BẮT ĐẦU trong khoảng [giờ bắt đầu, giờ kết thúc)
    slots = [s for s in slots if t_from <= s.slot_time.time() < t_to]

    taken = {
        r[0] for r in
        db.query(Appointment.slot_id).filter(Appointment.status.in_(ACTIVE_STATUSES)).all()
    }

    changed = 0
    blocked_by_appointments = []
    for s in slots:
        if payload.closed:
            if _is_closed(s):
                continue
            if s.slot_id in taken:
                blocked_by_appointments.append(s.slot_id)
                continue
            s.capacity = 0
            changed += 1
        else:
            if _is_closed(s):
                s.capacity = 1
                changed += 1
    db.commit()

    # Cho lễ tân biết những lịch hẹn nào đang vướng để xử lý (đổi giờ hoặc hủy) rồi khóa lại
    skipped = []
    if blocked_by_appointments:
        rows = (
            db.query(Appointment, Patient)
            .join(Patient, Appointment.patient_id == Patient.patient_id)
            .filter(
                Appointment.slot_id.in_(blocked_by_appointments),
                Appointment.status.in_(ACTIVE_STATUSES),
            )
            .order_by(Appointment.appointment_time)
            .limit(30)
            .all()
        )
        skipped = [
            {
                "appointment_id": a.appointment_id,
                "patient_name": p.full_name,
                "appointment_time": a.appointment_time.isoformat(),
            }
            for a, p in rows
        ]

    return {
        "closed": payload.closed,
        "changed": changed,
        "skipped_count": len(blocked_by_appointments),
        "skipped": skipped,
    }


class DeleteInput(BaseModel):
    doctor_id: int
    date_from: str
    date_to: str
    time_from: str = "00:00"
    time_to: str = "23:59"
    only_free: bool = True   # True = chỉ xóa giờ còn trống (chưa khóa, chưa có khách); False = xóa cả giờ đã khóa
    dry_run: bool = False


@router.post("/admin/schedule/delete")
def delete_slots(payload: DeleteInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """
    Xóa hẳn các khung giờ khỏi lịch làm việc (dùng khi tạo nhầm ca, nhầm ngày...).
    Khác với "khóa": khóa chỉ ẩn tạm và mở lại được, còn xóa thì bỏ hẳn dòng đó.
    Khung giờ đang có khách giữ chỗ KHÔNG BAO GIỜ bị xóa, để không mất lịch hẹn của khách.
    """
    require_admin(current_user)

    try:
        d_from, d_to = _date(payload.date_from), _date(payload.date_to)
        if d_to < d_from:
            raise Bad("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu")
        t_from, t_to = _time(payload.time_from), _time(payload.time_to)
        if t_from >= t_to:
            raise Bad("Giờ kết thúc phải sau giờ bắt đầu")
    except Bad as e:
        return {"error": str(e)}

    if payload.doctor_id not in _doctor_names(db):
        return {"error": "Không tìm thấy bác sĩ"}

    now = datetime.now()
    slots = (
        db.query(Slot)
        .filter(
            Slot.doctor_id == payload.doctor_id,
            Slot.slot_time > now,  # không đụng tới giờ đã qua, để không ảnh hưởng dữ liệu lịch sử
            Slot.slot_time >= d_from,
            Slot.slot_time < d_to + timedelta(days=1),
        )
        .all()
    )
    slots = [s for s in slots if t_from <= s.slot_time.time() < t_to]
    if payload.only_free:
        slots = [s for s in slots if not _is_closed(s)]

    taken = {
        r[0] for r in
        db.query(Appointment.slot_id).filter(Appointment.status.in_(ACTIVE_STATUSES)).all()
    }
    to_delete = [s for s in slots if s.slot_id not in taken]
    kept_booked = [s for s in slots if s.slot_id in taken]

    if not payload.dry_run and to_delete:
        # Khách chờ (standby) đang nhắm vào các giờ này thì cũng dọn theo, tránh còn sót mục chờ vô nghĩa
        ids = [s.slot_id for s in to_delete]
        db.query(StandbyEntry).filter(StandbyEntry.slot_id.in_(ids)).delete(synchronize_session=False)
        db.query(Slot).filter(Slot.slot_id.in_(ids)).delete(synchronize_session=False)
        db.commit()

    return {
        "dry_run": payload.dry_run,
        "deleted": len(to_delete),
        "kept_booked_count": len(kept_booked),
        "kept_booked": [
            {"slot_id": s.slot_id, "slot_time": s.slot_time.isoformat()}
            for s in sorted(kept_booked, key=lambda s: s.slot_time)[:30]
        ],
    }


@router.get("/admin/schedule/day")
def schedule_day(doctor_id: int, date: str, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Xem các khung giờ của một bác sĩ trong một ngày và tình trạng từng khung."""
    require_admin(current_user)

    try:
        day = _date(date)
    except Bad as e:
        return {"error": str(e)}

    slots = (
        db.query(Slot)
        .filter(Slot.doctor_id == doctor_id, Slot.slot_time >= day, Slot.slot_time < day + timedelta(days=1))
        .order_by(Slot.slot_time)
        .all()
    )

    booked = {}
    if slots:
        rows = (
            db.query(Appointment, Patient)
            .join(Patient, Appointment.patient_id == Patient.patient_id)
            .filter(
                Appointment.slot_id.in_([s.slot_id for s in slots]),
                Appointment.status.in_(ACTIVE_STATUSES),
            )
            .all()
        )
        booked = {a.slot_id: (a, p) for a, p in rows}

    now = datetime.now()
    items = []
    for s in slots:
        if _is_closed(s):
            state = "closed"
        elif s.slot_id in booked:
            state = "booked"
        elif s.slot_time <= now:
            state = "past"
        else:
            state = "free"
        appt_p = booked.get(s.slot_id)
        items.append({
            "slot_id": s.slot_id,
            "slot_time": s.slot_time.isoformat(),
            "state": state,
            "patient_name": appt_p[1].full_name if appt_p else None,
            "appointment_id": appt_p[0].appointment_id if appt_p else None,
        })
    return {"items": items}


# ===================================================================
#                          TÀI KHOẢN NHÂN VIÊN
# ===================================================================

def _check_password(pw: str) -> None:
    if len(pw) < 6:
        raise Bad("Mật khẩu phải có ít nhất 6 ký tự")
    if len(pw.encode("utf-8")) > 72:
        raise Bad("Mật khẩu quá dài (tối đa 72 ký tự)")


@router.get("/admin/users")
def list_users(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    require_admin(current_user)
    users = db.query(User).order_by(User.user_id).all()
    return [
        {
            "user_id": u.user_id,
            "username": u.username,
            "role": u.role,
            "role_label": ROLES.get(u.role, u.role),
            "is_active": bool(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


class NewUserInput(BaseModel):
    username: str
    password: str
    role: str = "receptionist"


@router.post("/admin/users")
def create_user(payload: NewUserInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    require_admin(current_user)

    username = payload.username.strip()
    try:
        if not USERNAME_RE.match(username):
            raise Bad("Tên đăng nhập gồm 3 đến 50 ký tự: chữ không dấu, số, dấu chấm, gạch dưới hoặc gạch ngang")
        if payload.role not in ROLES:
            raise Bad("Vai trò không hợp lệ")
        _check_password(payload.password)
    except Bad as e:
        return {"error": str(e)}

    if db.query(User).filter(func.lower(User.username) == username.lower()).first():
        return {"error": "Tên đăng nhập này đã tồn tại"}

    user = User(
        username=username,
        password_hash=bcrypt.hash(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    return {"message": f"Đã tạo tài khoản {username}"}


class ResetPasswordInput(BaseModel):
    new_password: str


@router.post("/admin/users/{user_id}/reset-password")
def reset_password(user_id: int, payload: ResetPasswordInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Chủ phòng khám đặt lại mật khẩu cho nhân viên (khi nhân viên quên mật khẩu)."""
    require_admin(current_user)

    try:
        _check_password(payload.new_password)
    except Bad as e:
        return {"error": str(e)}

    user = db.query(User).filter(User.user_id == user_id).first()
    if not user:
        return {"error": "Không tìm thấy tài khoản"}

    user.password_hash = bcrypt.hash(payload.new_password)
    db.commit()
    return {"message": f"Đã đặt lại mật khẩu cho {user.username}"}


class SetActiveInput(BaseModel):
    active: bool


@router.post("/admin/users/{user_id}/set-active")
def set_user_active(user_id: int, payload: SetActiveInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Khóa hoặc mở lại tài khoản. Tài khoản bị khóa không đăng nhập được và token cũ cũng hết hiệu lực."""
    require_admin(current_user)

    user = db.query(User).filter(User.user_id == user_id).first()
    if not user:
        return {"error": "Không tìm thấy tài khoản"}

    if not payload.active:
        if user.user_id == current_user.user_id:
            return {"error": "Bạn không thể tự khóa tài khoản của chính mình"}
        if user.role == "admin":
            other_admins = db.query(User).filter(
                User.role == "admin", User.is_active == True, User.user_id != user.user_id  # noqa: E712
            ).count()
            if other_admins == 0:
                return {"error": "Không thể khóa tài khoản chủ phòng khám cuối cùng"}

    user.is_active = payload.active
    db.commit()
    return {"message": ("Đã mở lại tài khoản " if payload.active else "Đã khóa tài khoản ") + user.username}


class ChangePasswordInput(BaseModel):
    old_password: str
    new_password: str


@router.post("/me/change-password")
def change_my_password(payload: ChangePasswordInput, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Bất kỳ người dùng đăng nhập nào cũng tự đổi được mật khẩu của mình."""
    try:
        _check_password(payload.new_password)
    except Bad as e:
        return {"error": str(e)}

    user = db.query(User).filter(User.user_id == current_user.user_id).first()
    if not user or not verify_password(payload.old_password, user.password_hash):
        return {"error": "Mật khẩu hiện tại không đúng"}
    if payload.old_password == payload.new_password:
        return {"error": "Mật khẩu mới phải khác mật khẩu hiện tại"}

    user.password_hash = bcrypt.hash(payload.new_password)
    db.commit()
    return {"message": "Đã đổi mật khẩu"}