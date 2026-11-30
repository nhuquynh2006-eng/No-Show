"""
Engine chính của chatbot: nhận tin nhắn từ khách, dùng Gemini để hiểu ý định,
tự động gọi đúng hàm nghiệp vụ (confirm/cancel/reschedule).
"""
import os
import traceback

from dotenv import load_dotenv
from google import genai
from google.genai import types

from app.api.chatbot_functions import (
    confirm_appointment,
    cancel_appointment,
    reschedule_appointment,
)
from app.core.database import SessionLocal
from app.models.models import Message

load_dotenv()

# timeout tính bằng MILI-GIÂY: mỗi lần gọi Gemini chờ tối đa 12 giây rồi báo lỗi,
# thay vì để khách chờ vô hạn khi mạng chậm hoặc Gemini quá tải.
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(timeout=12000),
)

SYSTEM_PROMPT = """
Bạn là lễ tân AI của một phòng khám, nói chuyện thân thiện, ngắn gọn, dễ hiểu.
Đối tượng khách hàng gồm cả người lớn tuổi, nên PHẢI:
- Dùng câu ngắn, không thuật ngữ y khoa phức tạp
- Xưng hô lịch sự (anh/chị/cô/chú)
- Khi khách xác nhận đến khám -> gọi hàm confirm_appointment
- Khi khách nói không đến được / muốn hủy -> gọi hàm cancel_appointment
- Khi khách muốn đổi giờ khác -> gọi hàm reschedule_appointment
- Nếu khách nói điều không rõ ràng, hỏi lại ngắn gọn, đừng đoán bừa
"""

# Câu trả lời khi Gemini gặp sự cố (hết hạn mức, mất mạng, quá thời gian chờ...)
FALLBACK_REPLY = (
    "Xin lỗi, hệ thống trả lời tự động đang bận nên chưa xử lý được tin nhắn này. "
    "Bạn vui lòng dùng các nút bên dưới hoặc gọi lễ tân giúp phòng khám nhé."
)


def save_message(session_id: int, sender: str, content: str):
    db = SessionLocal()
    try:
        msg = Message(session_id=session_id, sender=sender, content=content)
        db.add(msg)
        db.commit()
    finally:
        db.close()


def chat_with_customer(session_id: int, user_message: str) -> str:
    """
    session_id: phiên hội thoại hiện tại (dùng để gọi đúng hàm nghiệp vụ)
    user_message: tin nhắn khách vừa gửi
    """
    # Lưu tin nhắn của khách trước
    save_message(session_id, sender="customer", content=user_message)

    def confirm() -> str:
        """Xác nhận khách vẫn đến khám đúng lịch hẹn."""
        return confirm_appointment(session_id)

    def cancel() -> str:
        """Hủy lịch hẹn khi khách không đến được."""
        return cancel_appointment(session_id)

    def reschedule(new_time_description: str) -> str:
        """Ghi nhận yêu cầu dời lịch sang thời gian khác. new_time_description mô tả thời gian mới, ví dụ '16h hôm nay' hoặc 'sáng mai'."""
        return reschedule_appointment(session_id, new_time_description)

    bot_reply = None
    try:
        chat = client.chats.create(
            model="gemini-3.6-flash",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=[confirm, cancel, reschedule],
            ),
        )
        response = chat.send_message(user_message)
        bot_reply = response.text
    except Exception as e:
        # In rõ nguyên nhân ra Terminal backend để biết vì sao (429 hết hạn mức, 404 sai model, timeout...)
        print(f"[CHATBOT] Lỗi khi gọi Gemini: {type(e).__name__}: {e}")
        traceback.print_exc()

    # response.text có thể rỗng (None) nếu Gemini không trả về chữ -> dùng câu dự phòng
    if not bot_reply:
        bot_reply = FALLBACK_REPLY

    # Lưu tin nhắn trả lời của bot
    save_message(session_id, sender="bot", content=bot_reply)

    return bot_reply


if __name__ == "__main__":
    # Test thử (nhớ dùng session_id còn ở trạng thái "pending", chưa test qua)
    reply = chat_with_customer(session_id=4, user_message="Cho em đổi sang chiều mai được không ạ")
    print("Bot trả lời:", reply)