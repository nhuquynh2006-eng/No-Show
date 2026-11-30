import { useState, useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";

const API_URL = "http://127.0.0.1:8000";
const CLINIC_PHONE = "19001234";

interface ChatMsg {
  sender: "customer" | "bot";
  content: string;
}

interface AppointmentInfo {
  patient_name: string;
  doctor_name: string;
  appointment_time: string;
  status: string;
}

type Stage = "pending" | "confirmed" | "cancelled" | "rescheduled" | "completed";

interface SlotOption {
  slot_id: number;
  doctor_name: string;
  slot_time: string;
  same_doctor: boolean;
}

// Suy ra tình trạng lịch hẹn từ trạng thái lịch hẹn (ưu tiên) hoặc trạng thái phiên chat
function toStage(apptStatus?: string | null, sessionStatus?: string | null): Stage {
  const a = (apptStatus ?? "").toLowerCase();
  if (a === "confirmed") return "confirmed";
  if (a.startsWith("cancel")) return "cancelled";
  if (a.startsWith("resched")) return "rescheduled";
  if (a === "completed") return "completed";

  const s = (sessionStatus ?? "").toLowerCase();
  if (s === "confirmed") return "confirmed";
  if (s.startsWith("cancel")) return "cancelled";
  if (s.startsWith("resched")) return "rescheduled";
  return "pending";
}

const STAGE_INFO: Record<Stage, { pill: string; pillClass: string; banner: string; bannerClass: string }> = {
  pending: {
    pill: "Chờ xác nhận",
    pillClass: "bg-amber-100 text-amber-800",
    banner: "",
    bannerClass: "",
  },
  confirmed: {
    pill: "Đã xác nhận",
    pillClass: "bg-emerald-100 text-emerald-800",
    banner: "Phòng khám đã ghi nhận bạn sẽ đến khám. Hẹn gặp bạn đúng giờ.",
    bannerClass: "bg-emerald-50 border-emerald-200 text-emerald-900",
  },
  cancelled: {
    pill: "Đã hủy",
    pillClass: "bg-slate-200 text-slate-700",
    banner: "Lịch khám này đã được hủy. Nếu cần đặt lại, bạn vui lòng gọi lễ tân.",
    bannerClass: "bg-slate-50 border-slate-200 text-slate-700",
  },
  rescheduled: {
    pill: "Chờ đổi giờ",
    pillClass: "bg-blue-100 text-blue-800",
    banner: "Phòng khám đã nhận yêu cầu đổi giờ. Bạn có thể chọn giờ mới ngay bên dưới, hoặc chờ lễ tân liên hệ.",
    bannerClass: "bg-blue-50 border-blue-200 text-blue-900",
  },
  completed: {
    pill: "Đã khám xong",
    pillClass: "bg-slate-200 text-slate-700",
    banner: "Lịch khám này đã hoàn thành. Cảm ơn bạn đã đến phòng khám.",
    bannerClass: "bg-slate-50 border-slate-200 text-slate-700",
  },
};

function formatDate(iso: string): string {
  const d = new Date(iso);
  const weekday = d.toLocaleDateString("vi-VN", { weekday: "long" });
  const date = d.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
  return `${weekday}, ${date}`;
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
}

// Gom các giờ trống theo ngày để hiển thị: "Hôm nay", "Ngày mai", hoặc "Thứ Ba, 22/09/2026"
function groupSlotsByDate(slots: SlotOption[]): { key: string; label: string; slots: SlotOption[] }[] {
  const todayKey = new Date().toLocaleDateString("en-CA");
  const tomorrowKey = new Date(Date.now() + 24 * 60 * 60 * 1000).toLocaleDateString("en-CA");
  const groups: { key: string; label: string; slots: SlotOption[] }[] = [];

  for (const s of slots) {
    const key = s.slot_time.slice(0, 10);
    let group = groups.find((g) => g.key === key);
    if (!group) {
      const prefix = key === todayKey ? "Hôm nay · " : key === tomorrowKey ? "Ngày mai · " : "";
      group = { key, label: prefix + formatDate(s.slot_time), slots: [] };
      groups.push(group);
    }
    group.slots.push(s);
  }
  return groups;
}

export default function ChatPage() {
  const { token } = useParams<{ token: string }>();
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [appointment, setAppointment] = useState<AppointmentInfo | null>(null);
  const [sessionStatus, setSessionStatus] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false); // đã tải xong lịch sử chưa
  const [sending, setSending] = useState(false); // đang chờ bot trả lời
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  // ===== Bảng chọn giờ khám mới =====
  const [pickerOpen, setPickerOpen] = useState(false);
  const [slotsLoading, setSlotsLoading] = useState(false);
  const [slots, setSlots] = useState<SlotOption[]>([]);
  const [pickerError, setPickerError] = useState("");
  const [showAllDoctors, setShowAllDoctors] = useState(false);
  const [selectedSlotId, setSelectedSlotId] = useState<number | null>(null);
  const [rescheduling, setRescheduling] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Tải thông tin lịch hẹn + lịch sử chat khi mở trang
  useEffect(() => {
    if (!token) return;
    axios
      .get(`${API_URL}/chat/${token}/history`)
      .then((res) => {
        if (res.data.error) {
          setError(res.data.error);
        } else {
          setMessages(res.data.messages);
          setAppointment(res.data.appointment ?? null);
          setSessionStatus(res.data.session_status ?? null);
          setLoaded(true);
        }
      })
      .catch(() => setError("Không kết nối được đến máy chủ."));
  }, [token]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  const sendMessage = async (text: string) => {
    const clean = text.trim();
    if (!token || sending || !clean) return;
    setSending(true);
    setMessages((prev) => [...prev, { sender: "customer", content: clean }]);

    try {
      const res = await axios.post(
        `${API_URL}/chat/${token}`,
        { message: clean },
        { timeout: 25000 } // quá 25 giây thì báo lỗi, không để khách chờ mãi
      );
      setMessages((prev) => [...prev, { sender: "bot", content: res.data.reply }]);
      if (res.data.session_status) setSessionStatus(res.data.session_status);
      if (res.data.appointment_status) {
        setAppointment((prev) => (prev ? { ...prev, status: res.data.appointment_status } : prev));
      }
    } catch {
      setMessages((prev) => [
        ...prev,
        { sender: "bot", content: "Xin lỗi, có lỗi xảy ra. Vui lòng gọi lễ tân giúp em ạ." },
      ]);
    } finally {
      setSending(false);
    }
  };

  // Hai nút "Vẫn đến" / "Không đến được": gọi thẳng backend, không qua AI nên luôn nhanh và ổn định
  const sendQuickAction = async (action: "confirm" | "cancel") => {
    if (!token || sending) return;
    if (action === "cancel" && !window.confirm("Bạn chắc chắn muốn hủy lịch khám này?")) return;

    setSending(true);
    try {
      const res = await axios.post(`${API_URL}/chat/${token}/action`, { action }, { timeout: 15000 });
      if (res.data.error) {
        setMessages((prev) => [...prev, { sender: "bot", content: res.data.error }]);
      } else {
        setMessages((prev) => [...prev, ...res.data.messages]);
        if (res.data.session_status) setSessionStatus(res.data.session_status);
        if (res.data.appointment_status) {
          setAppointment((prev) => (prev ? { ...prev, status: res.data.appointment_status } : prev));
        }
      }
    } catch {
      setMessages((prev) => [
        ...prev,
        { sender: "bot", content: "Xin lỗi, có lỗi xảy ra. Vui lòng gọi lễ tân giúp em ạ." },
      ]);
    } finally {
      setSending(false);
    }
  };

  const loadSlots = async () => {
    setSlotsLoading(true);
    setPickerError("");
    try {
      const res = await axios.get(`${API_URL}/chat/${token}/available-slots`);
      if (res.data.error) {
        setPickerError(res.data.error);
        setSlots([]);
      } else {
        setSlots(res.data.slots);
      }
    } catch {
      setPickerError("Không tải được danh sách giờ trống. Vui lòng thử lại hoặc gọi lễ tân.");
    } finally {
      setSlotsLoading(false);
    }
  };

  const openPicker = () => {
    if (!token) return;
    setPickerOpen(true);
    setSelectedSlotId(null);
    setShowAllDoctors(false);
    loadSlots();
  };

  const confirmReschedule = async () => {
    if (!token || selectedSlotId === null || rescheduling) return;
    setRescheduling(true);
    setPickerError("");
    try {
      const res = await axios.post(`${API_URL}/chat/${token}/reschedule`, { slot_id: selectedSlotId });
      if (res.data.error) {
        // Thường là giờ vừa bị người khác đặt: tải lại danh sách rồi báo lý do
        setSelectedSlotId(null);
        await loadSlots();
        setPickerError(res.data.error);
      } else {
        setAppointment(res.data.appointment);
        if (res.data.session_status) setSessionStatus(res.data.session_status);
        setMessages((prev) => [...prev, ...res.data.messages]);
        setPickerOpen(false);
      }
    } catch {
      setPickerError("Có lỗi xảy ra. Vui lòng thử lại hoặc gọi lễ tân.");
    } finally {
      setRescheduling(false);
    }
  };

  const submitDraft = (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.trim()) return;
    sendMessage(draft);
    setDraft("");
  };

  if (error) {
    return (
      <div className="min-h-screen bg-slate-100 px-4 pt-16">
        <div className="mx-auto max-w-md rounded-2xl bg-white p-6 text-center shadow-sm">
          <p className="text-base font-semibold text-slate-800">Không mở được trang này</p>
          <p className="mt-2 text-sm text-slate-600">{error}</p>
          <a
            href={`tel:${CLINIC_PHONE}`}
            className="mt-5 inline-flex h-12 items-center justify-center rounded-xl bg-blue-600 px-6 text-base font-semibold text-white"
          >
            📞 Gọi lễ tân
          </a>
        </div>
      </div>
    );
  }

  const stage = toStage(appointment?.status, sessionStatus);
  const info = STAGE_INFO[stage];

  const visibleSlots = showAllDoctors ? slots : slots.filter((s) => s.same_doctor);
  const slotsByDate = groupSlotsByDate(visibleSlots);
  const selectedSlot = slots.find((s) => s.slot_id === selectedSlotId) ?? null;

  return (
    <div className="min-h-screen bg-slate-100">
      <div className="mx-auto flex min-h-screen w-full max-w-md flex-col bg-white sm:shadow-sm">
        {/* Đầu trang */}
        <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600">
            <svg viewBox="0 0 24 24" className="h-5 w-5 text-white" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
          </div>
          <div>
            <p className="text-base font-semibold leading-tight text-slate-900">Phòng khám ABC</p>
            <p className="text-xs text-slate-500">Nhắc lịch khám</p>
          </div>
        </header>

        {/* Thẻ thông tin lịch hẹn */}
        {appointment && (
          <section className="mx-4 mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs text-slate-500">Lịch khám của</p>
                <p className="text-base font-semibold text-slate-900">{appointment.patient_name}</p>
              </div>
              <span className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold ${info.pillClass}`}>
                {info.pill}
              </span>
            </div>

            <div className="mt-3 flex items-end justify-between gap-3 border-t border-slate-200 pt-3">
              <div>
                <p className="text-xs text-slate-500">Giờ khám</p>
                <p className="text-3xl font-semibold leading-none text-slate-900">
                  {formatTime(appointment.appointment_time)}
                </p>
              </div>
              <div className="text-right">
                <p className="text-sm font-medium text-slate-800">{formatDate(appointment.appointment_time)}</p>
                <p className="mt-0.5 text-sm text-slate-600">{appointment.doctor_name}</p>
              </div>
            </div>
          </section>
        )}

        {/* Hội thoại */}
        <main className="flex-1 space-y-3 px-4 py-4">
          {!loaded && <p className="text-center text-sm text-slate-400">Đang tải...</p>}

          {loaded && messages.length === 0 && (
            <p className="rounded-xl bg-slate-50 px-4 py-3 text-center text-sm text-slate-500">
              Phòng khám nhắc bạn xác nhận lịch khám. Hãy chọn một lựa chọn bên dưới.
            </p>
          )}

          {messages.map((m, i) => (
            <div key={i} className={`flex ${m.sender === "customer" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] whitespace-pre-wrap px-4 py-2.5 text-base leading-relaxed ${
                  m.sender === "customer"
                    ? "rounded-2xl rounded-br-md bg-blue-600 text-white"
                    : "rounded-2xl rounded-bl-md bg-slate-100 text-slate-800"
                }`}
              >
                {m.content}
              </div>
            </div>
          ))}

          {sending && (
            <div className="flex justify-start">
              <div className="flex items-center gap-1.5 rounded-2xl rounded-bl-md bg-slate-100 px-4 py-3.5">
                {[0, 150, 300].map((delay) => (
                  <span
                    key={delay}
                    className="h-2 w-2 animate-bounce rounded-full bg-slate-400"
                    style={{ animationDelay: `${delay}ms` }}
                  />
                ))}
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </main>

        {/* Khu vực thao tác, dính đáy màn hình */}
        <footer className="sticky bottom-0 border-t border-slate-200 bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
          {stage === "pending" ? (
            <div className="space-y-2">
              <button
                disabled={sending}
                onClick={() => sendQuickAction("confirm")}
                className="h-14 w-full rounded-xl bg-emerald-600 text-base font-semibold text-white active:bg-emerald-700 disabled:opacity-50"
              >
                ✓ Vẫn đến
              </button>
              <div className="grid grid-cols-2 gap-2">
                <button
                  disabled={sending}
                  onClick={openPicker}
                  className="h-12 rounded-xl border border-slate-300 bg-white text-[15px] font-semibold text-slate-700 active:bg-slate-100 disabled:opacity-50"
                >
                  Đổi giờ khác
                </button>
                <button
                  disabled={sending}
                  onClick={() => sendQuickAction("cancel")}
                  className="h-12 rounded-xl border border-red-200 bg-white text-[15px] font-semibold text-red-600 active:bg-red-50 disabled:opacity-50"
                >
                  Không đến được
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <p className={`rounded-xl border px-4 py-3 text-sm leading-relaxed ${info.bannerClass}`}>
                {info.banner}
              </p>
              {stage === "rescheduled" && (
                <button
                  onClick={openPicker}
                  className="h-14 w-full rounded-xl bg-blue-600 text-base font-semibold text-white active:bg-blue-700"
                >
                  📅 Chọn giờ khám mới
                </button>
              )}
              {stage === "confirmed" && (
                <div className="grid grid-cols-2 gap-2">
                  <button
                    disabled={sending}
                    onClick={openPicker}
                    className="h-11 rounded-xl border border-slate-300 bg-white text-sm font-semibold text-slate-700 active:bg-slate-100 disabled:opacity-50"
                  >
                    Cần đổi giờ
                  </button>
                  <button
                    disabled={sending}
                    onClick={() => sendQuickAction("cancel")}
                    className="h-11 rounded-xl border border-red-200 bg-white text-sm font-semibold text-red-600 active:bg-red-50 disabled:opacity-50"
                  >
                    Hủy lịch
                  </button>
                </div>
              )}
            </div>
          )}

          <form onSubmit={submitDraft} className="mt-3 flex gap-2">
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Hoặc nhắn tin cho phòng khám..."
              className="h-11 min-w-0 flex-1 rounded-xl border border-slate-300 px-3 text-base text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
            />
            <button
              type="submit"
              disabled={sending || !draft.trim()}
              className="h-11 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white active:bg-blue-700 disabled:opacity-40"
            >
              Gửi
            </button>
          </form>

          <a
            href={`tel:${CLINIC_PHONE}`}
            className="mt-2 flex h-11 items-center justify-center gap-2 rounded-xl text-[15px] font-semibold text-blue-700 active:bg-blue-50"
          >
            📞 Gọi lễ tân
          </a>
        </footer>
      </div>

      {/* Bảng chọn giờ khám mới */}
      {pickerOpen && (
        <div
          className="fixed inset-0 z-30 flex items-end justify-center bg-black/40"
          onClick={() => !rescheduling && setPickerOpen(false)}
        >
          <div
            className="flex max-h-[88vh] w-full max-w-md flex-col rounded-t-2xl bg-white"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
              <div>
                <p className="text-base font-semibold text-slate-900">Chọn giờ khám mới</p>
                {appointment && (
                  <p className="mt-0.5 text-xs text-slate-500">
                    Lịch hiện tại: {formatTime(appointment.appointment_time)} · {formatDate(appointment.appointment_time)}
                  </p>
                )}
              </div>
              <button
                onClick={() => setPickerOpen(false)}
                disabled={rescheduling}
                aria-label="Đóng"
                className="h-9 w-9 shrink-0 rounded-full text-slate-500 active:bg-slate-100"
              >
                ✕
              </button>
            </div>

            <div className="flex-1 overflow-y-auto px-4 py-3">
              {slotsLoading && <p className="py-6 text-center text-sm text-slate-400">Đang tìm giờ trống...</p>}

              {!slotsLoading && slots.length > 0 && (
                <div className="mb-4 grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1">
                  <button
                    onClick={() => {
                      setShowAllDoctors(false);
                      setSelectedSlotId(null);
                    }}
                    className={`truncate rounded-lg px-2 py-2 text-sm font-semibold ${
                      !showAllDoctors ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"
                    }`}
                  >
                    {appointment?.doctor_name || "Bác sĩ của bạn"}
                  </button>
                  <button
                    onClick={() => {
                      setShowAllDoctors(true);
                      setSelectedSlotId(null);
                    }}
                    className={`rounded-lg px-2 py-2 text-sm font-semibold ${
                      showAllDoctors ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"
                    }`}
                  >
                    Tất cả bác sĩ
                  </button>
                </div>
              )}

              {!slotsLoading && !pickerError && visibleSlots.length === 0 && (
                <div className="rounded-xl bg-slate-50 px-4 py-5 text-center text-sm text-slate-600">
                  {!showAllDoctors && slots.length > 0 ? (
                    <>
                      <p>Bác sĩ của bạn chưa còn giờ trống trong 14 ngày tới.</p>
                      <button
                        onClick={() => setShowAllDoctors(true)}
                        className="mt-3 h-11 rounded-xl border border-slate-300 bg-white px-4 font-semibold text-slate-700"
                      >
                        Xem giờ của bác sĩ khác
                      </button>
                    </>
                  ) : (
                    <p>Hiện chưa có giờ trống trong 14 ngày tới. Vui lòng gọi lễ tân để được sắp xếp.</p>
                  )}
                </div>
              )}

              {slotsByDate.map((group) => (
                <div key={group.key} className="mb-4">
                  <p className="mb-2 text-sm font-semibold text-slate-700">{group.label}</p>
                  <div className={`grid gap-2 ${showAllDoctors ? "grid-cols-2" : "grid-cols-3"}`}>
                    {group.slots.map((s) => {
                      const selected = s.slot_id === selectedSlotId;
                      return (
                        <button
                          key={s.slot_id}
                          onClick={() => setSelectedSlotId(s.slot_id)}
                          className={`min-h-[48px] rounded-xl border px-2 py-2 text-center ${
                            selected
                              ? "border-blue-600 bg-blue-600 text-white"
                              : "border-slate-300 bg-white text-slate-800 active:bg-slate-100"
                          }`}
                        >
                          <span className="block text-base font-semibold">{formatTime(s.slot_time)}</span>
                          {showAllDoctors && (
                            <span className={`block truncate text-xs ${selected ? "text-blue-100" : "text-slate-500"}`}>
                              {s.doctor_name}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            <div className="border-t border-slate-200 px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
              {pickerError && (
                <p className="mb-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{pickerError}</p>
              )}
              {selectedSlot ? (
                <p className="mb-2 text-sm text-slate-700">
                  Đổi sang <span className="font-semibold">{formatTime(selectedSlot.slot_time)}</span>,{" "}
                  {formatDate(selectedSlot.slot_time)} · {selectedSlot.doctor_name}
                </p>
              ) : (
                <p className="mb-2 text-sm text-slate-500">Chọn một khung giờ ở trên.</p>
              )}
              <button
                disabled={!selectedSlot || rescheduling}
                onClick={confirmReschedule}
                className="h-14 w-full rounded-xl bg-emerald-600 text-base font-semibold text-white active:bg-emerald-700 disabled:opacity-40"
              >
                {rescheduling ? "Đang đổi lịch..." : "Xác nhận đổi lịch"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}