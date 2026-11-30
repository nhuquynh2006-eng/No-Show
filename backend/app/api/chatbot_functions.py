"""
Các hàm nghiệp vụ mà chatbot AI có thể gọi (function calling).
Mỗi hàm ở đây tương ứng với 1 hành động thật trong database.
"""
from app.core.database import SessionLocal
from app.models.models import Appointment, ConversationSession


def confirm_appointment(session_id: int) -> str:
    """Xác nhận khách vẫn đến khám đúng lịch hẹn."""
    db = SessionLocal()
    try:
        session = db.query(ConversationSession).filter(
            ConversationSession.session_id == session_id
        ).first()
        if not session:
            return "Không tìm thấy phiên hội thoại."

        session.status = "confirmed"
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == session.appointment_id
        ).first()
        if appt:
            appt.status = "booked"  # giữ nguyên trạng thái đã đặt, chỉ đánh dấu đã xác nhận

        db.commit()
        return "Đã xác nhận lịch hẹn thành công. Hẹn gặp bạn đúng giờ!"
    finally:
        db.close()


def cancel_appointment(session_id: int) -> str:
    """Hủy lịch hẹn khi khách báo không đến được."""
    db = SessionLocal()
    try:
        session = db.query(ConversationSession).filter(
            ConversationSession.session_id == session_id
        ).first()
        if not session:
            return "Không tìm thấy phiên hội thoại."

        session.status = "cancelled"
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == session.appointment_id
        ).first()
        if appt:
            appt.status = "cancelled"

        db.commit()
        return "Đã hủy lịch hẹn. Slot của bạn đã được giải phóng để khách khác đặt."
    finally:
        db.close()


def reschedule_appointment(session_id: int, new_time_description: str) -> str:
    """
    Ghi nhận yêu cầu dời lịch. Ở phiên bản demo, chỉ đánh dấu trạng thái
    và ghi chú thời gian mới mong muốn — việc gán slot mới cụ thể
    sẽ do lễ tân xử lý thủ công (an toàn hơn để AI tự động gán slot).
    """
    db = SessionLocal()
    try:
        session = db.query(ConversationSession).filter(
            ConversationSession.session_id == session_id
        ).first()
        if not session:
            return "Không tìm thấy phiên hội thoại."

        session.status = "rescheduled"
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == session.appointment_id
        ).first()
        if appt:
            appt.status = "rescheduled"

        db.commit()
        return (
            f"Đã ghi nhận yêu cầu dời lịch sang '{new_time_description}'. "
            f"Lễ tân sẽ liên hệ xác nhận khung giờ cụ thể sớm nhất."
        )
    finally:
        db.close()

if __name__ == "__main__":
 # Test thử (thay session_id=1 bằng session thật bạn đã tạo trước đó)
    print(confirm_appointment(session_id=1))