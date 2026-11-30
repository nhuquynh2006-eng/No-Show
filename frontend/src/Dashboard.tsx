import { useState, useEffect, useRef } from "react";
import api from "./api";
import RemindersPanel from "./RemindersPanel";
import ReportPanel from "./ReportPanel";
import SchedulePanel from "./SchedulePanel";
import UsersPanel from "./UsersPanel";
import ChangePasswordModal from "./ChangePasswordModal";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend,
} from "recharts";

const BASELINE_NO_SHOW_RATE = 0.2019;
const PAGE_SIZE = 10;
const OVERBOOK_PAGE_SIZE = 4; // Tối đa 4 thẻ cảnh báo / trang

interface AppointmentRow {
  appointment_id: number;
  patient_name: string;
  patient_phone: string;
  doctor_name: string;
  appointment_time: string;
  status: string;
  risk_score: number | null;
  slot_id: number;
}

interface AppointmentPage {
  items: AppointmentRow[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

interface Stats {
  total_appointments: number;
  high_risk_count: number;
  avg_risk_percent: number;
  chart_data: { hour: string; avg_risk: number }[];
}

interface OverbookAlert {
  slot_id: number;
  doctor_name: string;
  slot_time: string | null;
  total_appointments: number;
  high_risk_count: number;
  expected_no_shows: number;
  probability_no_show: number | null;
  critical_threshold: number | null;
  actions: string[];
  capacity: number;
  already_accepted: boolean;
}

interface ChatSession {
  session_id: number;
  patient_name: string;
  trigger_stage: string;
  status: string;
  started_at: string;
  messages: { sender: string; content: string }[];
}

interface StandbyRow {
  standby_id: number;
  patient_name: string;
  slot_id: number;
  slot_time: string | null;
  doctor_name: string | null;
  status: string;
  added_at: string;
  slot_available: boolean;
  is_past: boolean;
}

interface PatientSearchResult {
  patient_id: number;
  full_name: string;
  phone: string;
  age: number;
}

interface AvailableSlot {
  slot_id: number;
  doctor_name: string;
  slot_time: string;
}

interface AppointmentDetail {
  appointment_id: number;
  status: string;
  risk_score: number | null;
  appointment_time: string;
  booking_time: string | null;
  lead_time_days: number;
  channel: string;
  is_first_visit: boolean;
  past_no_show_count: number;
  doctor_name: string;
  patient: {
    patient_id: number;
    full_name: string;
    phone: string;
    age: number;
    gender: string;
    distance_km: number;
  } | null;
  history_counts: Record<string, number>;
  recent_appointments: {
    appointment_id: number;
    appointment_time: string;
    doctor_name: string;
    status: string;
  }[];
  chat_sessions: {
    session_id: number;
    trigger_stage: string;
    status: string;
    started_at: string;
    magic_link: string;
    messages: { sender: string; content: string }[];
  }[];
}

const STATUS_LABELS: Record<string, { label: string; className: string }> = {
  booked: { label: "Đã đặt", className: "bg-blue-50 text-blue-700" },
  confirmed: { label: "Đã xác nhận", className: "bg-green-50 text-green-700" },
  completed: { label: "Đã khám xong", className: "bg-slate-100 text-slate-600" },
  cancelled: { label: "Đã hủy", className: "bg-red-50 text-red-700" },
  rescheduled: { label: "Yêu cầu dời", className: "bg-amber-50 text-amber-700" },
  no_show: { label: "Không đến", className: "bg-red-50 text-red-700" },
};

const RISK_MEDIUM_THRESHOLD = 0.2;
const RISK_HIGH_THRESHOLD = 0.3;

function getRiskColor(risk: number | null): string {
  if (risk === null) return "bg-gray-400";
  if (risk >= RISK_HIGH_THRESHOLD) return "bg-red-600";
  if (risk >= RISK_MEDIUM_THRESHOLD) return "bg-amber-500";
  return "bg-green-600";
}

function formatRisk(risk: number | null): string {
  if (risk === null) return "Chưa tính";
  return `${(risk * 100).toFixed(0)}%`;
}

function formatVND(n: number): string {
  return n.toLocaleString("vi-VN") + "đ";
}

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [chatSessions, setChatSessions] = useState<ChatSession[]>([]);
  const [standbyList, setStandbyList] = useState<StandbyRow[]>([]);
  const [doctors, setDoctors] = useState<string[]>([]);
  const [overbookAlerts, setOverbookAlerts] = useState<OverbookAlert[]>([]);
  const [overbookPage, setOverbookPage] = useState(1);
  const [scanning, setScanning] = useState(false);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<
    "appointments" | "chats" | "revenue" | "standby" | "reminders" | "report" | "schedule" | "users"
  >("appointments");
  const [showChangePassword, setShowChangePassword] = useState(false);

  const [appointments, setAppointments] = useState<AppointmentRow[]>([]);
  const [totalAppointments, setTotalAppointments] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [page, setPage] = useState(1);
  const [tableLoading, setTableLoading] = useState(false);
  const [filterStatus, setFilterStatus] = useState<string>("active");
  const [filterDate, setFilterDate] = useState<string>("all");
  const [filterDoctor, setFilterDoctor] = useState<string>("all");
  const [filterRisk, setFilterRisk] = useState<string>("all");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const requestIdRef = useRef(0);

  const [standbySlot, setStandbySlot] = useState<OverbookAlert | null>(null);
  const [sbIsNew, setSbIsNew] = useState(false);
  const [sbQuery, setSbQuery] = useState("");
  const [sbResults, setSbResults] = useState<PatientSearchResult[]>([]);
  const [sbPatientId, setSbPatientId] = useState<number | null>(null);
  const [sbName, setSbName] = useState("");
  const [sbPhone, setSbPhone] = useState("");
  const [sbAge, setSbAge] = useState(30);
  const [sbGender, setSbGender] = useState("female");
  const [sbMessage, setSbMessage] = useState("");
  const [sbSubmitting, setSbSubmitting] = useState(false);
  const [standbyNotice, setStandbyNotice] = useState<{ type: "ok" | "error"; text: string } | null>(null);

  const [detailId, setDetailId] = useState<number | null>(null);
  const [detail, setDetail] = useState<AppointmentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [reminderLink, setReminderLink] = useState("");
  const [copied, setCopied] = useState(false);

  const [moveOpen, setMoveOpen] = useState(false);
  const [moveSlots, setMoveSlots] = useState<AvailableSlot[]>([]);
  const [moveDoctor, setMoveDoctor] = useState("all");
  const [moveSlotId, setMoveSlotId] = useState<number | null>(null);
  const [moveMessage, setMoveMessage] = useState("");
  const [moving, setMoving] = useState(false);

  const [monthlyAppointments, setMonthlyAppointments] = useState(500);
  const [revenuePerVisit, setRevenuePerVisit] = useState(300000);
  const [captureRate, setCaptureRate] = useState(65);

  const [showNewAppointmentForm, setShowNewAppointmentForm] = useState(false);
  const [patientSearchQuery, setPatientSearchQuery] = useState("");
  const [patientSearchResults, setPatientSearchResults] = useState<PatientSearchResult[]>([]);
  const [selectedPatientId, setSelectedPatientId] = useState<number | null>(null);
  const [isNewPatient, setIsNewPatient] = useState(false);
  const [newPatientName, setNewPatientName] = useState("");
  const [newPatientPhone, setNewPatientPhone] = useState("");
  const [newPatientAge, setNewPatientAge] = useState(30);
  const [newPatientGender, setNewPatientGender] = useState("female");
  const [availableSlots, setAvailableSlots] = useState<AvailableSlot[]>([]);
  const [selectedSlotId, setSelectedSlotId] = useState<number | null>(null);
  const [creatingAppointment, setCreatingAppointment] = useState(false);
  const [formMessage, setFormMessage] = useState("");

  const loadData = () => {
    return Promise.all([
      api.get("/dashboard/stats"),
      api.get("/dashboard/chat-sessions"),
      api.get("/standby/list"),
      api.get("/dashboard/doctors"),
    ])
      .then(([statsRes, chatRes, standbyRes, doctorsRes]) => {
        setStats(statsRes.data);
        setChatSessions(chatRes.data);
        setStandbyList(standbyRes.data);
        setDoctors(doctorsRes.data);
      })
      .finally(() => setLoading(false));
  };

  const loadAppointments = async () => {
    const requestId = ++requestIdRef.current;
    const requestedPage = page;
    setTableLoading(true);
    try {
      const res = await api.get<AppointmentPage>("/dashboard/appointments", {
        params: {
          status: filterStatus,
          q: search,
          date: filterDate,
          doctor: filterDoctor,
          risk: filterRisk,
          page: requestedPage,
          page_size: PAGE_SIZE,
        },
      });
      if (requestId !== requestIdRef.current) return;
      setAppointments(res.data.items);
      setTotalAppointments(res.data.total);
      setTotalPages(res.data.total_pages);
      if (res.data.page !== requestedPage) setPage(res.data.page);
    } finally {
      if (requestId === requestIdRef.current) setTableLoading(false);
    }
  };

  const refreshAll = () => {
    loadData();
    loadAppointments();
  };

  const scanOverbookAlerts = async () => {
    setScanning(true);
    try {
      const res = await api.get("/dashboard/overbook-alerts");
      setOverbookAlerts(res.data);
      setOverbookPage(1);
      refreshAll();
    } finally {
      setScanning(false);
    }
  };

  useEffect(() => {
    loadData();
    scanOverbookAlerts();
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    loadAppointments();
  }, [filterStatus, filterDate, filterDoctor, filterRisk, search, page]);

  const fetchDetail = async (id: number) => {
    const res = await api.get(`/appointments/${id}/detail`);
    if (res.data.error) {
      setDetailError(res.data.error);
      setDetail(null);
    } else {
      setDetail(res.data);
    }
  };

  const openDetail = async (id: number) => {
    setDetailId(id);
    setDetail(null);
    setDetailError("");
    setReminderLink("");
    setCopied(false);
    setDetailLoading(true);
    try {
      await fetchDetail(id);
    } catch {
      setDetailError("Không tải được chi tiết lịch hẹn. Vui lòng thử lại.");
    } finally {
      setDetailLoading(false);
    }
  };

  const closeDetail = () => {
    setDetailId(null);
    setDetail(null);
  };

  const completeFromDetail = async () => {
    if (detailId === null) return;
    await api.post(`/appointments/${detailId}/complete`);
    closeDetail();
    refreshAll();
  };

  const createReminderLink = async () => {
    if (detailId === null) return;
    const res = await api.post(`/appointments/${detailId}/trigger-reminder`);
    if (res.data.magic_link) {
      setReminderLink(res.data.magic_link);
      setCopied(false);
      await fetchDetail(detailId);
      loadData();
    }
  };

  const copyLink = async (link: string) => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const runAppointmentAction = async (id: number, action: string, confirmText?: string): Promise<boolean> => {
    if (confirmText && !window.confirm(confirmText)) return false;
    try {
      const res = await api.post(`/appointments/${id}/${action}`);
      if (res.data.error) {
        window.alert(res.data.error);
        return false;
      }
      return true;
    } catch {
      window.alert("Có lỗi xảy ra. Vui lòng thử lại.");
      return false;
    }
  };

  const detailAction = async (action: string, confirmText?: string) => {
    if (detailId === null) return;
    if (await runAppointmentAction(detailId, action, confirmText)) {
      closeDetail();
      scanOverbookAlerts();
    }
  };

  const markNoShowFromRow = async (row: AppointmentRow) => {
    if (await runAppointmentAction(row.appointment_id, "no-show", `Đánh dấu ${row.patient_name} là KHÔNG ĐẾN?`)) {
      scanOverbookAlerts();
    }
  };

  const openMove = async () => {
    if (!detail) return;
    setMoveOpen(true);
    setMoveSlotId(null);
    setMoveMessage("");
    setMoveDoctor(detail.doctor_name);
    const res = await api.get("/slots/available");
    setMoveSlots(res.data);
  };

  const submitMove = async () => {
    if (detailId === null || moveSlotId === null) return;
    setMoving(true);
    setMoveMessage("");
    try {
      const res = await api.post(`/appointments/${detailId}/reschedule`, { slot_id: moveSlotId });
      if (res.data.error) {
        setMoveMessage(res.data.error);
      } else {
        setMoveOpen(false);
        await fetchDetail(detailId);
        scanOverbookAlerts();
      }
    } finally {
      setMoving(false);
    }
  };

  const acceptOverbook = async (alert: OverbookAlert) => {
    const res = await api.post(`/overbook-alerts/${alert.slot_id}/accept`);
    if (res.data.error) {
      window.alert(res.data.error);
    } else {
      window.alert(res.data.message);
      scanOverbookAlerts();
    }
  };

  const openStandbyModal = (alert: OverbookAlert) => {
    setStandbySlot(alert);
    setSbIsNew(false);
    setSbQuery("");
    setSbResults([]);
    setSbPatientId(null);
    setSbName("");
    setSbPhone("");
    setSbMessage("");
  };

  const closeStandbyModal = () => setStandbySlot(null);

  const searchStandbyPatients = async (q: string) => {
    setSbQuery(q);
    setSbPatientId(null);
    if (q.length < 2) {
      setSbResults([]);
      return;
    }
    const res = await api.get(`/patients/search?q=${encodeURIComponent(q)}`);
    setSbResults(res.data);
  };

  const submitStandby = async () => {
    if (!standbySlot) return;
    setSbSubmitting(true);
    setSbMessage("");
    try {
      let patientId = sbPatientId;

      if (sbIsNew) {
        if (!sbName.trim() || !sbPhone.trim()) {
          setSbMessage("Vui lòng điền đủ tên và số điện thoại.");
          return;
        }
        const created = await api.post("/patients/new", {
          full_name: sbName.trim(),
          phone: sbPhone.trim(),
          age: sbAge,
          gender: sbGender,
        });
        patientId = created.data.patient_id;
      }

      if (!patientId) {
        setSbMessage("Vui lòng chọn khách cần thêm vào danh sách chờ.");
        return;
      }

      const res = await api.post("/standby/add", {
        patient_id: patientId,
        slot_id: standbySlot.slot_id,
      });

      if (res.data.error) {
        setSbMessage(res.data.error);
      } else {
        setSbMessage("✅ Đã thêm vào danh sách chờ!");
        loadData();
        setTimeout(closeStandbyModal, 1000);
      }
    } finally {
      setSbSubmitting(false);
    }
  };

  const assignStandby = async (row: StandbyRow) => {
    const when = row.slot_time ? new Date(row.slot_time).toLocaleString("vi-VN") : "khung giờ này";
    if (!window.confirm(`Xếp lịch cho ${row.patient_name} vào ${when} (${row.doctor_name})?`)) return;

    const res = await api.post(`/standby/${row.standby_id}/assign`);
    if (res.data.error) {
      setStandbyNotice({ type: "error", text: res.data.error });
    } else {
      setStandbyNotice({ type: "ok", text: `✅ Đã xếp lịch cho ${row.patient_name}. Lịch hẹn mới nằm ở tab Lịch hẹn.` });
      scanOverbookAlerts();
    }
  };

  const removeStandby = async (row: StandbyRow) => {
    if (!window.confirm(`Gỡ ${row.patient_name} khỏi danh sách chờ?`)) return;

    const res = await api.post(`/standby/${row.standby_id}/remove`);
    if (res.data.error) {
      setStandbyNotice({ type: "error", text: res.data.error });
    } else {
      setStandbyNotice({ type: "ok", text: `Đã gỡ ${row.patient_name} khỏi danh sách chờ.` });
      loadData();
    }
  };

  const handleLogout = () => {
    localStorage.removeItem("access_token");
    localStorage.removeItem("role");
    localStorage.removeItem("username");
    window.location.href = "/";
  };

  const clearFilters = () => {
    setFilterStatus("active");
    setFilterDate("all");
    setFilterDoctor("all");
    setFilterRisk("all");
    setSearchInput("");
    setSearch("");
    setPage(1);
  };

  const openNewAppointmentForm = async () => {
    setShowNewAppointmentForm(true);
    setFormMessage("");
    const res = await api.get("/slots/available");
    setAvailableSlots(res.data);
  };

  const searchPatients = async (q: string) => {
    setPatientSearchQuery(q);
    if (q.length < 2) {
      setPatientSearchResults([]);
      return;
    }
    const res = await api.get(`/patients/search?q=${encodeURIComponent(q)}`);
    setPatientSearchResults(res.data);
  };

  const submitNewAppointment = async () => {
    setCreatingAppointment(true);
    setFormMessage("");
    try {
      let patientId = selectedPatientId;

      if (isNewPatient) {
        if (!newPatientName || !newPatientPhone) {
          setFormMessage("Vui lòng điền đủ tên và số điện thoại bệnh nhân mới.");
          setCreatingAppointment(false);
          return;
        }
        const res = await api.post("/patients/new", {
          full_name: newPatientName,
          phone: newPatientPhone,
          age: newPatientAge,
          gender: newPatientGender,
        });
        patientId = res.data.patient_id;
      }

      if (!patientId || !selectedSlotId) {
        setFormMessage("Vui lòng chọn bệnh nhân và khung giờ.");
        setCreatingAppointment(false);
        return;
      }

      const res = await api.post("/appointments/new", {
        patient_id: patientId,
        slot_id: selectedSlotId,
        channel: "hotline",
        is_first_visit: isNewPatient,
      });

      if (res.data.error) {
        setFormMessage(res.data.error);
      } else {
        setFormMessage("✅ Đã tạo lịch hẹn thành công!");
        refreshAll();
        scanOverbookAlerts();
        setTimeout(() => {
          setShowNewAppointmentForm(false);
          setSelectedPatientId(null);
          setSelectedSlotId(null);
          setIsNewPatient(false);
          setNewPatientName("");
          setNewPatientPhone("");
          setPatientSearchQuery("");
          setPatientSearchResults([]);
        }, 1200);
      }
    } finally {
      setCreatingAppointment(false);
    }
  };

  if (loading) {
    return <p className="p-6 text-slate-500">Đang tải dữ liệu...</p>;
  }

  const currentRole = localStorage.getItem("role");
  const isAdmin = currentRole === "admin";

  const hasActiveFilter =
    filterStatus !== "active" ||
    filterDate !== "all" ||
    filterDoctor !== "all" ||
    filterRisk !== "all" ||
    searchInput !== "";

  const firstShown = totalAppointments === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const lastShown = Math.min(page * PAGE_SIZE, totalAppointments);

  const totalOverbookPages = Math.ceil(overbookAlerts.length / OVERBOOK_PAGE_SIZE) || 1;
  const paginatedOverbookAlerts = overbookAlerts.slice(
    (overbookPage - 1) * OVERBOOK_PAGE_SIZE,
    overbookPage * OVERBOOK_PAGE_SIZE
  );

  const expectedNoShows = Math.round(monthlyAppointments * BASELINE_NO_SHOW_RATE);
  const slotsRecovered = Math.round(expectedNoShows * (captureRate / 100));
  const extraRevenue = slotsRecovered * revenuePerVisit;
  const revenueWithoutSystem = (monthlyAppointments - expectedNoShows) * revenuePerVisit;
  const revenueWithSystem = revenueWithoutSystem + extraRevenue;
  const revenueChartData = [
    { name: "Không dùng hệ thống", "Doanh thu": revenueWithoutSystem },
    { name: "Có Overbooking + AI Agent", "Doanh thu": revenueWithSystem },
  ];

  const waitingCount = standbyList.filter((s) => s.status === "waiting" && !s.is_past).length;
  const readyCount = standbyList.filter((s) => s.status === "waiting" && s.slot_available).length;

  return (
    <div className="min-h-screen bg-slate-50 p-8 font-sans">
      {/* Modal: Tạo lịch hẹn mới */}
      {showNewAppointmentForm && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-center mb-4">
              <h2 className="text-lg font-bold text-slate-800">➕ Tạo lịch hẹn mới</h2>
              <button
                onClick={() => setShowNewAppointmentForm(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                ✕
              </button>
            </div>

            <div className="flex gap-2 mb-4">
              <button
                onClick={() => setIsNewPatient(false)}
                className={`flex-1 py-2 rounded-lg text-sm font-medium ${
                  !isNewPatient ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600"
                }`}
              >
                Khách quen
              </button>
              <button
                onClick={() => setIsNewPatient(true)}
                className={`flex-1 py-2 rounded-lg text-sm font-medium ${
                  isNewPatient ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600"
                }`}
              >
                Khách mới
              </button>
            </div>

            {!isNewPatient ? (
              <div className="mb-4">
                <label className="block text-sm text-slate-600 mb-1">Tìm bệnh nhân theo tên</label>
                <input
                  type="text"
                  value={patientSearchQuery}
                  onChange={(e) => searchPatients(e.target.value)}
                  placeholder="Nhập tên bệnh nhân..."
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm mb-2"
                />
                <div className="space-y-1 max-h-32 overflow-y-auto">
                  {patientSearchResults.map((p) => (
                    <button
                      key={p.patient_id}
                      onClick={() => {
                        setSelectedPatientId(p.patient_id);
                        setPatientSearchQuery(p.full_name);
                        setPatientSearchResults([]);
                      }}
                      className={`w-full text-left px-3 py-2 rounded-lg text-sm ${
                        selectedPatientId === p.patient_id ? "bg-blue-50 border border-blue-300" : "hover:bg-slate-50"
                      }`}
                    >
                      {p.full_name} — {p.phone} ({p.age} tuổi)
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-3 mb-4">
                <input
                  type="text"
                  placeholder="Họ tên bệnh nhân"
                  value={newPatientName}
                  onChange={(e) => setNewPatientName(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
                <input
                  type="text"
                  placeholder="Số điện thoại"
                  value={newPatientPhone}
                  onChange={(e) => setNewPatientPhone(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
                <div className="flex gap-3">
                  <input
                    type="number"
                    placeholder="Tuổi"
                    value={newPatientAge}
                    onChange={(e) => setNewPatientAge(Number(e.target.value))}
                    className="w-1/2 border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  />
                  <select
                    value={newPatientGender}
                    onChange={(e) => setNewPatientGender(e.target.value)}
                    className="w-1/2 border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  >
                    <option value="female">Nữ</option>
                    <option value="male">Nam</option>
                  </select>
                </div>
              </div>
            )}

            <div className="mb-4">
              <label className="block text-sm text-slate-600 mb-1">Chọn khung giờ</label>
              <select
                value={selectedSlotId ?? ""}
                onChange={(e) => setSelectedSlotId(Number(e.target.value))}
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              >
                <option value="">-- Chọn khung giờ trống --</option>
                {availableSlots.map((s) => (
                  <option key={s.slot_id} value={s.slot_id}>
                    {s.doctor_name} — {new Date(s.slot_time).toLocaleString("vi-VN")}
                  </option>
                ))}
              </select>
            </div>

            {formMessage && (
              <p className={`text-sm mb-3 ${formMessage.startsWith("✅") ? "text-green-600" : "text-red-600"}`}>
                {formMessage}
              </p>
            )}

            <button
              onClick={submitNewAppointment}
              disabled={creatingAppointment}
              className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50"
            >
              {creatingAppointment ? "Đang tạo..." : "Xác nhận tạo lịch hẹn"}
            </button>
          </div>
        </div>
      )}

      {/* Modal: Chi tiết lịch hẹn */}
      {detailId !== null && (
        <div
          className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50"
          onClick={closeDetail}
        >
          <div
            className="bg-white rounded-xl shadow-xl w-full max-w-2xl p-6 max-h-[90vh] overflow-y-auto"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex justify-between items-start mb-4">
              <h2 className="text-lg font-bold text-slate-800">📄 Chi tiết lịch hẹn #{detailId}</h2>
              <button onClick={closeDetail} className="text-slate-400 hover:text-slate-600">
                ✕
              </button>
            </div>

            {detailLoading && <p className="text-sm text-slate-500">Đang tải chi tiết...</p>}
            {detailError && <p className="text-sm text-red-600">{detailError}</p>}

            {detail && (
              <div className="space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xl font-semibold text-slate-800">
                      {detail.patient?.full_name ?? "N/A"}
                    </p>
                    <p className="text-sm text-slate-500">
                      {detail.patient?.phone} · {detail.patient?.age} tuổi ·{" "}
                      {detail.patient?.gender === "male" ? "Nam" : "Nữ"}
                    </p>
                  </div>
                  <span
                    className={`text-xs px-3 py-1 rounded-full font-medium ${
                      (STATUS_LABELS[detail.status] ?? { className: "bg-slate-100 text-slate-600" }).className
                    }`}
                  >
                    {(STATUS_LABELS[detail.status] ?? { label: detail.status }).label}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div className="bg-slate-50 rounded-lg p-3">
                    <p className="text-xs text-slate-500">Bác sĩ</p>
                    <p className="font-medium text-slate-800">{detail.doctor_name}</p>
                  </div>
                  <div className="bg-slate-50 rounded-lg p-3">
                    <p className="text-xs text-slate-500">Giờ hẹn</p>
                    <p className="font-medium text-slate-800">
                      {new Date(detail.appointment_time).toLocaleString("vi-VN")}
                    </p>
                  </div>
                  <div className="bg-slate-50 rounded-lg p-3">
                    <p className="text-xs text-slate-500">Đặt lịch lúc</p>
                    <p className="font-medium text-slate-800">
                      {detail.booking_time ? new Date(detail.booking_time).toLocaleString("vi-VN") : "N/A"}
                    </p>
                  </div>
                  <div className="bg-slate-50 rounded-lg p-3">
                    <p className="text-xs text-slate-500">Kênh đặt lịch</p>
                    <p className="font-medium text-slate-800">{detail.channel}</p>
                  </div>
                </div>

                <div className="border border-slate-200 rounded-xl p-4">
                  <div className="flex items-center gap-3 mb-3">
                    <span
                      className={`text-white ${getRiskColor(detail.risk_score)} px-3 py-1 rounded-full text-sm font-semibold`}
                    >
                      {formatRisk(detail.risk_score)}
                    </span>
                    <p className="text-sm font-semibold text-slate-700">
                      Rủi ro không đến:{" "}
                      {detail.risk_score === null
                        ? "chưa tính"
                        : detail.risk_score >= RISK_HIGH_THRESHOLD
                        ? "cao"
                        : detail.risk_score >= RISK_MEDIUM_THRESHOLD
                        ? "trung bình"
                        : "thấp"}
                    </p>
                  </div>
                  <p className="text-xs text-slate-400 mb-2">Thông tin đầu vào mô hình dùng để dự đoán:</p>
                  <ul className="text-sm text-slate-600 space-y-1">
                    <li>Đặt trước {detail.lead_time_days} ngày so với giờ hẹn</li>
                    <li>Đã từng không đến {detail.past_no_show_count} lần</li>
                    <li>{detail.is_first_visit ? "Khám lần đầu" : "Đã khám tại phòng khám trước đây"}</li>
                    <li>Tuổi {detail.patient?.age}</li>
                  </ul>
                </div>

                <div>
                  <p className="text-sm font-semibold text-slate-700 mb-2">Lịch sử của bệnh nhân này</p>
                  <div className="flex flex-wrap gap-2 mb-3">
                    {Object.entries(detail.history_counts).map(([st, count]) => (
                      <span
                        key={st}
                        className={`text-xs px-2.5 py-1 rounded-full ${
                          (STATUS_LABELS[st] ?? { className: "bg-slate-100 text-slate-600" }).className
                        }`}
                      >
                        {(STATUS_LABELS[st] ?? { label: st }).label}: {count}
                      </span>
                    ))}
                  </div>
                  <div className="space-y-1">
                    {detail.recent_appointments.map((r) => (
                      <div
                        key={r.appointment_id}
                        className={`flex justify-between text-sm px-3 py-2 rounded-lg ${
                          r.appointment_id === detail.appointment_id ? "bg-blue-50" : "bg-slate-50"
                        }`}
                      >
                        <span className="text-slate-600">
                          {new Date(r.appointment_time).toLocaleString("vi-VN")} · {r.doctor_name}
                        </span>
                        <span className="text-slate-500">
                          {(STATUS_LABELS[r.status] ?? { label: r.status }).label}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="text-sm font-semibold text-slate-700 mb-2">
                    💬 Nhắc lịch qua chat AI ({detail.chat_sessions.length} phiên)
                  </p>
                  {detail.chat_sessions.length === 0 && (
                    <p className="text-sm text-slate-400 italic mb-2">
                      Chưa gửi nhắc lịch cho lịch hẹn này.
                    </p>
                  )}
                  <div className="space-y-3">
                    {detail.chat_sessions.map((s) => (
                      <div key={s.session_id} className="border border-slate-200 rounded-lg p-3">
                        <div className="flex justify-between text-xs text-slate-400 mb-2">
                          <span>
                            {s.trigger_stage} · {new Date(s.started_at).toLocaleString("vi-VN")}
                          </span>
                          <span>{s.status}</span>
                        </div>
                        <div className="space-y-1">
                          {s.messages.map((m, i) => (
                            <div
                              key={i}
                              className={`text-sm p-2 rounded-lg max-w-[85%] ${
                                m.sender === "customer"
                                  ? "bg-blue-50 text-blue-900 ml-auto"
                                  : "bg-slate-50 text-slate-700"
                              }`}
                            >
                              {m.content}
                            </div>
                          ))}
                          {s.messages.length === 0 && (
                            <p className="text-xs text-slate-400 italic">Khách chưa phản hồi</p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>

                  {reminderLink && (
                    <div className="mt-3 bg-green-50 border border-green-200 rounded-lg p-3">
                      <p className="text-xs text-green-700 mb-1">
                        Đã tạo link nhắc lịch. Gửi link này cho khách (SMS/Zalo):
                      </p>
                      <div className="flex items-center gap-2">
                        <input
                          readOnly
                          value={reminderLink}
                          className="flex-1 border border-green-200 bg-white rounded px-2 py-1 text-xs text-slate-600"
                        />
                        <button
                          onClick={() => copyLink(reminderLink)}
                          className="text-xs bg-green-600 text-white px-3 py-1.5 rounded hover:bg-green-700"
                        >
                          {copied ? "Đã sao chép" : "Sao chép"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2 pt-2 border-t border-slate-100">
                  {["booked", "confirmed", "rescheduled"].includes(detail.status) && (
                    <>
                      <button
                        onClick={createReminderLink}
                        className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700"
                      >
                        📨 Tạo link nhắc lịch
                      </button>
                      <button
                        onClick={openMove}
                        className="px-4 py-2 text-sm rounded-lg bg-white border border-blue-300 text-blue-700 hover:bg-blue-50"
                      >
                        📅 Đổi giờ
                      </button>
                      <button
                        onClick={completeFromDetail}
                        className="px-4 py-2 text-sm rounded-lg bg-slate-100 text-slate-700 hover:bg-slate-200"
                      >
                        ✓ Đã khám xong
                      </button>
                      {new Date(detail.appointment_time).getTime() < Date.now() && (
                        <button
                          onClick={() =>
                            detailAction("no-show", `Đánh dấu ${detail.patient?.full_name ?? "khách"} là KHÔNG ĐẾN?`)
                          }
                          className="px-4 py-2 text-sm rounded-lg bg-white border border-amber-300 text-amber-700 hover:bg-amber-50"
                        >
                          ✗ Không đến
                        </button>
                      )}
                      <button
                        onClick={() =>
                          detailAction("cancel", `Hủy lịch của ${detail.patient?.full_name ?? "khách"}? Giờ này sẽ được trả lại.`)
                        }
                        className="px-4 py-2 text-sm rounded-lg bg-white border border-red-300 text-red-600 hover:bg-red-50"
                      >
                        Hủy lịch
                      </button>
                    </>
                  )}
                  {(detail.status === "completed" || detail.status === "no_show") && (
                    <button
                      onClick={() => detailAction("reopen", "Hoàn tác và đưa lịch hẹn này về trạng thái đang chờ khám?")}
                      className="px-4 py-2 text-sm rounded-lg bg-white border border-slate-300 text-slate-700 hover:bg-slate-50"
                    >
                      ↩ Hoàn tác
                    </button>
                  )}
                  <button
                    onClick={closeDetail}
                    className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-600 hover:bg-slate-50 ml-auto"
                  >
                    Đóng
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Modal: Lễ tân đổi giờ */}
      {moveOpen && detail && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-[60]">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-start mb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-800">📅 Đổi giờ cho {detail.patient?.full_name}</h2>
                <p className="text-sm text-slate-500 mt-1">
                  Hiện tại: {detail.doctor_name} — {new Date(detail.appointment_time).toLocaleString("vi-VN")}
                </p>
              </div>
              <button onClick={() => setMoveOpen(false)} className="text-slate-400 hover:text-slate-600">
                ✕
              </button>
            </div>

            <div className="mb-3">
              <label className="block text-sm text-slate-600 mb-1">Bác sĩ</label>
              <select
                value={moveDoctor}
                onChange={(e) => {
                  setMoveDoctor(e.target.value);
                  setMoveSlotId(null);
                }}
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              >
                <option value="all">Tất cả bác sĩ</option>
                {doctors.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
            </div>

            <div className="mb-4">
              <label className="block text-sm text-slate-600 mb-1">Khung giờ trống (14 ngày tới)</label>
              <select
                value={moveSlotId ?? ""}
                onChange={(e) => setMoveSlotId(e.target.value ? Number(e.target.value) : null)}
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              >
                <option value="">-- Chọn khung giờ mới --</option>
                {moveSlots
                  .filter((s) => moveDoctor === "all" || s.doctor_name === moveDoctor)
                  .map((s) => (
                    <option key={s.slot_id} value={s.slot_id}>
                      {s.doctor_name} — {new Date(s.slot_time).toLocaleString("vi-VN")}
                    </option>
                  ))}
              </select>
            </div>

            {moveMessage && <p className="text-sm text-red-600 mb-3">{moveMessage}</p>}

            <button
              onClick={submitMove}
              disabled={moving || moveSlotId === null}
              className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-40"
            >
              {moving ? "Đang đổi giờ..." : "Xác nhận đổi giờ"}
            </button>
          </div>
        </div>
      )}

      {/* Modal: Thêm khách vào danh sách chờ */}
      {standbySlot && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-start mb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-800">⏳ Thêm vào danh sách chờ</h2>
                <p className="text-sm text-slate-500 mt-1">
                  {standbySlot.doctor_name} —{" "}
                  {standbySlot.slot_time && new Date(standbySlot.slot_time).toLocaleString("vi-VN")}
                </p>
              </div>
              <button onClick={closeStandbyModal} className="text-slate-400 hover:text-slate-600">
                ✕
              </button>
            </div>

            <p className="text-xs text-slate-500 bg-slate-50 rounded-lg p-3 mb-4">
              Khách sẽ được ghi nhận là "chờ" khung giờ này. Nếu khách đang giữ chỗ bỏ hẹn hoặc hủy,
              hệ thống sẽ báo để bạn gọi khách vào.
            </p>

            <div className="flex gap-2 mb-4">
              <button
                onClick={() => setSbIsNew(false)}
                className={`flex-1 py-2 rounded-lg text-sm font-medium ${
                  !sbIsNew ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600"
                }`}
              >
                Khách quen
              </button>
              <button
                onClick={() => setSbIsNew(true)}
                className={`flex-1 py-2 rounded-lg text-sm font-medium ${
                  sbIsNew ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600"
                }`}
              >
                Khách mới
              </button>
            </div>

            {!sbIsNew ? (
              <div className="mb-4">
                <label className="block text-sm text-slate-600 mb-1">Tìm bệnh nhân theo tên</label>
                <input
                  type="text"
                  value={sbQuery}
                  onChange={(e) => searchStandbyPatients(e.target.value)}
                  placeholder="Nhập tên bệnh nhân..."
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm mb-2"
                />
                <div className="space-y-1 max-h-32 overflow-y-auto">
                  {sbResults.map((p) => (
                    <button
                      key={p.patient_id}
                      onClick={() => {
                        setSbPatientId(p.patient_id);
                        setSbQuery(p.full_name);
                        setSbResults([]);
                      }}
                      className="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-slate-50"
                    >
                      {p.full_name} — {p.phone} ({p.age} tuổi)
                    </button>
                  ))}
                </div>
                {sbPatientId !== null && (
                  <p className="text-xs text-green-600 mt-1">✓ Đã chọn: {sbQuery}</p>
                )}
              </div>
            ) : (
              <div className="space-y-3 mb-4">
                <input
                  type="text"
                  placeholder="Họ tên bệnh nhân"
                  value={sbName}
                  onChange={(e) => setSbName(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
                <input
                  type="text"
                  placeholder="Số điện thoại"
                  value={sbPhone}
                  onChange={(e) => setSbPhone(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
                <div className="flex gap-3">
                  <input
                    type="number"
                    placeholder="Tuổi"
                    value={sbAge}
                    onChange={(e) => setSbAge(Number(e.target.value))}
                    className="w-1/2 border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  />
                  <select
                    value={sbGender}
                    onChange={(e) => setSbGender(e.target.value)}
                    className="w-1/2 border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  >
                    <option value="female">Nữ</option>
                    <option value="male">Nam</option>
                  </select>
                </div>
              </div>
            )}

            {sbMessage && (
              <p className={`text-sm mb-3 ${sbMessage.startsWith("✅") ? "text-green-600" : "text-red-600"}`}>
                {sbMessage}
              </p>
            )}

            <button
              onClick={submitStandby}
              disabled={sbSubmitting}
              className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50"
            >
              {sbSubmitting ? "Đang thêm..." : "Thêm vào danh sách chờ"}
            </button>
          </div>
        </div>
      )}

      {showChangePassword && <ChangePasswordModal onClose={() => setShowChangePassword(false)} />}

      {/* Header */}
      <div className="flex justify-between items-center mb-6">
        <h1 className="text-2xl font-bold text-slate-800">
          📋 Dashboard — Quản lý lịch hẹn
        </h1>
        <div className="flex items-center gap-3">
          <span className="text-sm text-slate-500">
            👤 {localStorage.getItem("username")} ({localStorage.getItem("role")})
          </span>
          <button onClick={() => setShowChangePassword(true)} className="text-sm text-blue-600 hover:underline">
            Đổi mật khẩu
          </button>
          <button onClick={handleLogout} className="text-sm text-red-600 hover:underline">
            Đăng xuất
          </button>
        </div>
      </div>

      {/* Thẻ tổng quan */}
      {stats && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8">
          <div className="bg-white rounded-xl shadow p-5 border border-slate-100">
            <p className="text-sm text-slate-500">Lịch hẹn sắp tới</p>
            <p className="text-3xl font-bold text-slate-800 mt-1">{stats.total_appointments}</p>
          </div>
          <div className="bg-white rounded-xl shadow p-5 border border-slate-100">
            <p className="text-sm text-slate-500">Rủi ro cao (≥30%), sắp tới</p>
            <p className="text-3xl font-bold text-red-600 mt-1">{stats.high_risk_count}</p>
          </div>
          <div className="bg-white rounded-xl shadow p-5 border border-slate-100">
            <p className="text-sm text-slate-500">Rủi ro no-show trung bình, sắp tới</p>
            <p className="text-3xl font-bold text-amber-600 mt-1">{stats.avg_risk_percent}%</p>
          </div>
        </div>
      )}

      {/* Biểu đồ rủi ro theo giờ */}
      {stats && stats.chart_data.length > 0 && (
        <div className="bg-white rounded-xl shadow p-5 border border-slate-100 mb-8">
          <p className="text-sm font-semibold text-slate-600 mb-3">
            Rủi ro no-show trung bình theo giờ trong ngày (các lịch sắp tới)
          </p>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={stats.chart_data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="hour" fontSize={12} />
              <YAxis fontSize={12} unit="%" />
              <Tooltip formatter={(v) => `${v}%`} />
              <Bar dataKey="avg_risk" fill="#2563eb" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* Tab chuyển đổi */}
      <div className="flex flex-wrap gap-2 mb-6">
        <button
          onClick={() => setActiveTab("appointments")}
          className={`px-4 py-2 rounded-lg text-sm font-medium ${
            activeTab === "appointments" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
          }`}
        >
          📋 Lịch hẹn
        </button>
        <button
          onClick={() => setActiveTab("chats")}
          className={`px-4 py-2 rounded-lg text-sm font-medium ${
            activeTab === "chats" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
          }`}
        >
          💬 Lịch sử chat AI
        </button>
        {isAdmin && (
          <button
            onClick={() => setActiveTab("revenue")}
            className={`px-4 py-2 rounded-lg text-sm font-medium ${
              activeTab === "revenue" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
            }`}
          >
            💰 Tác động doanh thu
          </button>
        )}
        <button
          onClick={() => setActiveTab("standby")}
          className={`px-4 py-2 rounded-lg text-sm font-medium ${
            activeTab === "standby" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
          }`}
        >
          ⏳ Danh sách chờ ({waitingCount})
          {readyCount > 0 && (
            <span className="ml-2 rounded-full bg-red-600 px-2 py-0.5 text-xs font-semibold text-white">
              {readyCount} giờ trống
            </span>
          )}
        </button>
        <button
          onClick={() => setActiveTab("reminders")}
          className={`px-4 py-2 rounded-lg text-sm font-medium ${
            activeTab === "reminders" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
          }`}
        >
          📨 Nhắc lịch
        </button>
        {isAdmin && (
          <button
            onClick={() => setActiveTab("report")}
            className={`px-4 py-2 rounded-lg text-sm font-medium ${
              activeTab === "report" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
            }`}
          >
            📊 Báo cáo
          </button>
        )}
        {isAdmin && (
          <button
            onClick={() => setActiveTab("schedule")}
            className={`px-4 py-2 rounded-lg text-sm font-medium ${
              activeTab === "schedule" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
            }`}
          >
            🗓️ Lịch làm việc
          </button>
        )}
        {isAdmin && (
          <button
            onClick={() => setActiveTab("users")}
            className={`px-4 py-2 rounded-lg text-sm font-medium ${
              activeTab === "users" ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300"
            }`}
          >
            👥 Tài khoản
          </button>
        )}
      </div>

      {/* Nội dung các Tab phụ */}
      {activeTab === "reminders" && <RemindersPanel />}
      {activeTab === "report" && isAdmin && <ReportPanel />}
      {activeTab === "schedule" && isAdmin && <SchedulePanel />}
      {activeTab === "users" && isAdmin && <UsersPanel />}

      {/* Tab: Mô phỏng doanh thu */}
      {activeTab === "revenue" && isAdmin && (
        <div className="space-y-6">
          <div className="bg-white rounded-xl shadow border border-slate-100 p-6">
            <h2 className="font-semibold text-slate-800 mb-1">
              Mô phỏng tác động doanh thu của Overbooking
            </h2>
            <p className="text-xs text-slate-400 mb-5">
              Tỉ lệ no-show cơ sở {(BASELINE_NO_SHOW_RATE * 100).toFixed(1)}% được đo thực tế
              từ dataset huấn luyện (110,522 lịch hẹn). Các tham số dưới đây có thể tùy chỉnh
              theo quy mô phòng khám thật.
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-5 mb-6">
              <div>
                <label className="block text-sm text-slate-600 mb-1">Số lịch hẹn / tháng</label>
                <input
                  type="number"
                  value={monthlyAppointments}
                  onChange={(e) => setMonthlyAppointments(Number(e.target.value))}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-sm text-slate-600 mb-1">Doanh thu / lượt khám (đ)</label>
                <input
                  type="number"
                  value={revenuePerVisit}
                  onChange={(e) => setRevenuePerVisit(Number(e.target.value))}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-sm text-slate-600 mb-1">Tỉ lệ lấp slot thành công (%)</label>
                <input
                  type="number"
                  value={captureRate}
                  onChange={(e) => setCaptureRate(Number(e.target.value))}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
                  min={0}
                  max={100}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
              <div className="bg-slate-50 rounded-lg p-4">
                <p className="text-xs text-slate-500">Số ca no-show kỳ vọng/tháng</p>
                <p className="text-2xl font-bold text-slate-800">{expectedNoShows}</p>
              </div>
              <div className="bg-slate-50 rounded-lg p-4">
                <p className="text-xs text-slate-500">Số slot lấp lại được nhờ standby</p>
                <p className="text-2xl font-bold text-blue-600">{slotsRecovered}</p>
              </div>
              <div className="bg-green-50 rounded-lg p-4">
                <p className="text-xs text-slate-500">Doanh thu tăng thêm / tháng</p>
                <p className="text-2xl font-bold text-green-700">{formatVND(extraRevenue)}</p>
              </div>
            </div>

            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={revenueChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" fontSize={12} />
                <YAxis fontSize={12} tickFormatter={(v) => `${(v / 1000000).toFixed(0)}tr`} />
                <Tooltip formatter={(v: any) => formatVND(Number(v))} />
                <Legend />
                <Bar dataKey="Doanh thu" fill="#16a34a" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>

            <p className="text-xs text-slate-400 mt-4">
              Đây là mô phỏng dựa trên giả định người dùng có thể điều chỉnh, dùng để minh họa
              giá trị kinh doanh của hệ thống, không phải số liệu tài chính chính thức.
            </p>
          </div>
        </div>
      )}

      {/* Tab: Danh sách chờ Standby */}
      {activeTab === "standby" && (
        <div className="mb-8">
          <p className="text-sm text-slate-500 mb-4">
            Đây là những khách đang chờ chỗ ở các khung giờ có nguy cơ bị bỏ hẹn. Khi khách giữ chỗ hủy, dời
            hoặc không đến, dòng của khách chờ sẽ sáng lên để bạn gọi báo và xếp lịch. Thêm khách chờ ở tab
            "Lịch hẹn", tại các thẻ ⚠️ "Khung giờ cần chú ý".
          </p>

          {standbyNotice && (
            <div
              className={`mb-4 rounded-xl border px-4 py-3 text-sm flex justify-between items-start gap-3 ${
                standbyNotice.type === "ok"
                  ? "bg-green-50 border-green-200 text-green-800"
                  : "bg-red-50 border-red-200 text-red-800"
              }`}
            >
              <span>{standbyNotice.text}</span>
              <button onClick={() => setStandbyNotice(null)} className="text-slate-400 hover:text-slate-600">
                ✕
              </button>
            </div>
          )}

          <div className="bg-white rounded-xl shadow border border-slate-100 overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-100 text-left text-slate-600">
                  <th className="p-3">Bệnh nhân</th>
                  <th className="p-3">Bác sĩ</th>
                  <th className="p-3">Khung giờ chờ</th>
                  <th className="p-3">Thêm lúc</th>
                  <th className="p-3"></th>
                </tr>
              </thead>
              <tbody>
                {standbyList.map((s) => {
                  const needsCall = s.status === "waiting" && s.slot_available;
                  return (
                    <tr
                      key={s.standby_id}
                      className={`border-t border-slate-100 ${needsCall ? "bg-amber-50" : "hover:bg-slate-50"}`}
                    >
                      <td className="p-3 text-slate-700">{s.patient_name}</td>
                      <td className="p-3 text-slate-500">{s.doctor_name}</td>
                      <td className="p-3 text-slate-500">
                        <p>{s.slot_time ? new Date(s.slot_time).toLocaleString("vi-VN") : "N/A"}</p>
                        {s.status === "assigned" ? (
                          <p className="text-xs text-green-700 mt-0.5">Đã xếp lịch cho khách</p>
                        ) : s.is_past ? (
                          <p className="text-xs text-slate-400 mt-0.5">Đã qua giờ</p>
                        ) : needsCall ? (
                          <p className="text-xs font-semibold text-amber-700 mt-0.5">
                            🔔 Giờ này đang trống. Gọi báo khách
                          </p>
                        ) : s.status === "notified" && s.slot_available ? (
                          <p className="text-xs text-blue-700 mt-0.5">Đã báo khách. Xếp lịch nếu khách đồng ý</p>
                        ) : (
                          <p className="text-xs text-slate-400 mt-0.5">Chưa có chỗ trống</p>
                        )}
                      </td>
                      <td className="p-3 text-slate-400 text-xs">
                        {new Date(s.added_at).toLocaleString("vi-VN")}
                      </td>
                      <td className="p-3">
                        <div className="flex flex-wrap items-center gap-2">
                          {s.status === "waiting" && s.slot_available && (
                            <button
                              onClick={async () => {
                                await api.post(`/standby/${s.standby_id}/notify`);
                                loadData();
                              }}
                              className="text-xs bg-blue-50 text-blue-700 px-3 py-1 rounded-full hover:bg-blue-100"
                            >
                              📞 Đã báo khách
                            </button>
                          )}
                          {s.status === "notified" && !s.slot_available && !s.is_past && (
                            <span className="text-xs bg-green-50 text-green-700 px-3 py-1 rounded-full">
                              ✅ Đã thông báo
                            </span>
                          )}
                          {s.slot_available && (
                            <button
                              onClick={() => assignStandby(s)}
                              className="text-xs bg-green-600 text-white px-3 py-1 rounded-full hover:bg-green-700"
                            >
                              ✓ Xếp lịch
                            </button>
                          )}
                          {s.status !== "assigned" && (
                            <button
                              onClick={() => removeStandby(s)}
                              className="text-xs text-slate-400 hover:text-red-600"
                            >
                              Gỡ
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {standbyList.length === 0 && (
                  <tr>
                    <td colSpan={5} className="p-6 text-center text-slate-400">
                      Chưa có ai trong danh sách chờ.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab: Lịch sử chat AI */}
      {activeTab === "chats" && (
        <div className="space-y-4 mb-8">
          {chatSessions.length === 0 && (
            <p className="text-slate-400 text-sm">Chưa có phiên hội thoại nào.</p>
          )}
          {chatSessions.map((s) => (
            <div key={s.session_id} className="bg-white rounded-xl shadow border border-slate-100 p-4">
              <div className="flex justify-between items-center mb-2">
                <p className="font-semibold text-slate-800">{s.patient_name}</p>
                <span className="text-xs text-slate-400">
                  {s.trigger_stage} · {new Date(s.started_at).toLocaleString("vi-VN")}
                </span>
              </div>
              <span className="inline-block text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 mb-3">
                {s.status}
              </span>
              <div className="space-y-2">
                {s.messages.map((m, i) => (
                  <div
                    key={i}
                    className={`text-sm p-2 rounded-lg max-w-[80%] ${
                      m.sender === "customer" ? "bg-blue-50 text-blue-900 ml-auto" : "bg-slate-50 text-slate-700"
                    }`}
                  >
                    {m.content}
                  </div>
                ))}
                {s.messages.length === 0 && (
                  <p className="text-xs text-slate-400 italic">Khách chưa phản hồi</p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Tab chính: Lịch hẹn */}
      {activeTab === "appointments" && (
        <>
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-lg font-semibold text-slate-700">Danh sách lịch hẹn</h2>
            <button
              onClick={openNewAppointmentForm}
              className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700"
            >
              ➕ Tạo lịch hẹn mới
            </button>
          </div>

          {readyCount > 0 && (
            <button
              onClick={() => setActiveTab("standby")}
              className="mb-4 w-full text-left bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-800 hover:bg-red-100"
            >
              🔔 Có <span className="font-semibold">{readyCount}</span> khách đang chờ vừa có giờ trống. Bấm để xem
              và gọi báo khách.
            </button>
          )}

          {/* Khung giờ cần chú ý (Overbooking) — Phân trang 4 item/trang */}
          <div className="mb-6">
            <div className="flex justify-between items-center mb-3">
              <p className="text-sm font-semibold text-slate-600">
                ⚠️ Khung giờ cần chú ý ({overbookAlerts.length})
              </p>
              <button
                onClick={scanOverbookAlerts}
                disabled={scanning}
                className="text-xs text-blue-600 hover:underline disabled:opacity-50"
              >
                {scanning ? "Đang quét..." : "🔄 Quét lại"}
              </button>
            </div>

            {overbookAlerts.length === 0 && !scanning && (
              <div className="bg-green-50 border border-green-200 rounded-xl p-4 text-sm text-green-700">
                ✅ Hiện không có khung giờ nào cần nhận thêm lịch chờ.
              </div>
            )}

            <div className="space-y-3">
              {paginatedOverbookAlerts.map((alert) => (
                <div key={alert.slot_id} className="bg-amber-50 border border-amber-200 rounded-xl p-4">
                  <div className="flex justify-between items-start mb-2">
                    <div>
                      <p className="font-semibold text-slate-800">
                        {alert.doctor_name} —{" "}
                        {alert.slot_time && new Date(alert.slot_time).toLocaleString("vi-VN")}
                      </p>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {alert.total_appointments} lịch hẹn · {alert.high_risk_count} rủi ro cao ·
                        kỳ vọng {alert.expected_no_shows} ca không đến
                      </p>
                      {alert.probability_no_show !== null && alert.critical_threshold !== null && (
                        <p className="text-xs text-amber-700 mt-1 font-medium">
                          Xác suất có người bỏ hẹn ước tính {Math.round(alert.probability_no_show * 100)}% —
                          vượt ngưỡng {Math.round(alert.critical_threshold * 100)}% nên hệ thống gợi ý nhận thêm
                        </p>
                      )}
                    </div>
                  </div>
                  {alert.actions.map((a, i) => (
                    <p key={i} className="text-sm text-slate-600">{a}</p>
                  ))}
                  {alert.capacity > 1 && (
                    <p className="text-sm font-medium text-green-700 mt-1">
                      ✓ Đã mở {alert.capacity} suất cho khung giờ này — hãy xếp khách vào suất mới.
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2 mt-3">
                    {alert.capacity <= 1 && (
                      <button
                        onClick={() => acceptOverbook(alert)}
                        className="text-sm bg-amber-600 text-white px-3 py-1.5 rounded-lg hover:bg-amber-700"
                      >
                        🎯 Chấp nhận & mở thêm 1 suất
                      </button>
                    )}
                    <button
                      onClick={() => openStandbyModal(alert)}
                      className="text-sm bg-white border border-amber-300 text-amber-800 px-3 py-1.5 rounded-lg hover:bg-amber-100"
                    >
                      ➕ Thêm khách vào danh sách chờ
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Phân trang Overbooking */}
            {overbookAlerts.length > OVERBOOK_PAGE_SIZE && (
              <div className="flex justify-between items-center mt-3 px-2">
                <p className="text-xs text-slate-500">
                  Hiển thị {(overbookPage - 1) * OVERBOOK_PAGE_SIZE + 1}–
                  {Math.min(overbookPage * OVERBOOK_PAGE_SIZE, overbookAlerts.length)} / {overbookAlerts.length} cảnh báo
                </p>
                <div className="flex gap-2">
                  <button
                    onClick={() => setOverbookPage((prev) => Math.max(prev - 1, 1))}
                    disabled={overbookPage === 1}
                    className="px-2.5 py-1 text-xs rounded border border-amber-300 bg-white text-amber-800 disabled:opacity-40 hover:bg-amber-50"
                  >
                    ← Trước
                  </button>
                  <span className="text-xs text-slate-600 self-center">
                    Trang {overbookPage} / {totalOverbookPages}
                  </span>
                  <button
                    onClick={() => setOverbookPage((prev) => Math.min(prev + 1, totalOverbookPages))}
                    disabled={overbookPage === totalOverbookPages}
                    className="px-2.5 py-1 text-xs rounded border border-amber-300 bg-white text-amber-800 disabled:opacity-40 hover:bg-amber-50"
                  >
                    Sau →
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Tìm kiếm & Bộ lọc */}
          <div className="bg-white rounded-xl shadow border border-slate-100 p-4 mb-4 space-y-3">
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="🔍 Tìm theo tên hoặc số điện thoại bệnh nhân..."
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />

            <div className="flex flex-wrap items-center gap-2">
              {[
                { value: "all", label: "Tất cả ngày" },
                { value: "today", label: "Hôm nay" },
                { value: "tomorrow", label: "Ngày mai" },
              ].map((opt) => (
                <button
                  key={opt.value}
                  onClick={() => {
                    setFilterDate(opt.value);
                    setPage(1);
                  }}
                  className={`px-3 py-1.5 rounded-full text-sm font-medium ${
                    filterDate === opt.value
                      ? "bg-blue-600 text-white"
                      : "bg-white text-slate-600 border border-slate-300 hover:bg-slate-50"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <select
                value={filterStatus}
                onChange={(e) => {
                  setFilterStatus(e.target.value);
                  setPage(1);
                }}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm bg-white"
              >
                <option value="active">Đang chờ khám (đã đặt + đã xác nhận)</option>
                <option value="booked">Chỉ đã đặt</option>
                <option value="confirmed">Chỉ đã xác nhận</option>
                <option value="completed">Đã khám xong</option>
                <option value="cancelled">Đã hủy</option>
                <option value="rescheduled">Yêu cầu dời lịch</option>
                <option value="no_show">Không đến</option>
                <option value="all">Tất cả trạng thái</option>
              </select>

              <select
                value={filterDoctor}
                onChange={(e) => {
                  setFilterDoctor(e.target.value);
                  setPage(1);
                }}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm bg-white"
              >
                <option value="all">Tất cả bác sĩ</option>
                {doctors.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>

              <select
                value={filterRisk}
                onChange={(e) => {
                  setFilterRisk(e.target.value);
                  setPage(1);
                }}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm bg-white"
              >
                <option value="all">Tất cả mức rủi ro</option>
                <option value="high">Cao (≥30%)</option>
                <option value="medium">Trung bình (20-30%)</option>
                <option value="low">Thấp (&lt;20%)</option>
                <option value="none">Chưa tính</option>
              </select>

              {hasActiveFilter && (
                <button onClick={clearFilters} className="text-sm text-blue-600 hover:underline">
                  ✕ Xóa bộ lọc
                </button>
              )}
            </div>
          </div>

          {/* Bảng danh sách lịch hẹn */}
          <div className="bg-white rounded-xl shadow border border-slate-100 overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-100 text-left text-slate-600">
                  <th className="p-3">Bệnh nhân</th>
                  <th className="p-3">Bác sĩ</th>
                  <th className="p-3">Giờ hẹn</th>
                  <th className="p-3">Trạng thái</th>
                  <th className="p-3">Rủi ro no-show</th>
                  <th className="p-3"></th>
                </tr>
              </thead>
              <tbody className={tableLoading ? "opacity-50" : ""}>
                {appointments.map((a) => {
                  const statusInfo = STATUS_LABELS[a.status] ?? {
                    label: a.status,
                    className: "bg-slate-100 text-slate-600",
                  };
                  return (
                    <tr
                      key={a.appointment_id}
                      onClick={() => openDetail(a.appointment_id)}
                      className="border-t border-slate-100 hover:bg-slate-50 cursor-pointer"
                    >
                      <td className="p-3">
                        <p className="text-slate-700">{a.patient_name}</p>
                        <p className="text-xs text-slate-400">{a.patient_phone}</p>
                      </td>
                      <td className="p-3 text-slate-500">{a.doctor_name}</td>
                      <td className="p-3 text-slate-500">
                        <p>{new Date(a.appointment_time).toLocaleString("vi-VN")}</p>
                        {["booked", "confirmed", "rescheduled"].includes(a.status) &&
                          new Date(a.appointment_time).getTime() < Date.now() && (
                            <p className="text-xs text-amber-600 mt-0.5">Đã qua giờ, chưa xử lý</p>
                          )}
                      </td>
                      <td className="p-3">
                        <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${statusInfo.className}`}>
                          {statusInfo.label}
                        </span>
                      </td>
                      <td className="p-3">
                        <span className={`text-white ${getRiskColor(a.risk_score)} px-2.5 py-1 rounded-full text-xs font-semibold`}>
                          {formatRisk(a.risk_score)}
                        </span>
                      </td>
                      <td className="p-3">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              openDetail(a.appointment_id);
                            }}
                            className="text-xs bg-blue-50 text-blue-700 px-3 py-1 rounded-full hover:bg-blue-100"
                          >
                            Chi tiết
                          </button>
                          {["booked", "confirmed", "rescheduled"].includes(a.status) && (
                            <button
                              onClick={async (e) => {
                                e.stopPropagation();
                                await api.post(`/appointments/${a.appointment_id}/complete`);
                                refreshAll();
                              }}
                              className="text-xs bg-slate-100 text-slate-600 px-3 py-1 rounded-full hover:bg-slate-200"
                            >
                              ✓ Hoàn thành
                            </button>
                          )}
                          {["booked", "confirmed", "rescheduled"].includes(a.status) &&
                            new Date(a.appointment_time).getTime() < Date.now() && (
                              <button
                                onClick={(e) => {
                                  e.stopPropagation();
                                  markNoShowFromRow(a);
                                }}
                                className="text-xs bg-amber-50 text-amber-700 px-3 py-1 rounded-full hover:bg-amber-100"
                              >
                                ✗ Không đến
                              </button>
                            )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {appointments.length === 0 && !tableLoading && (
                  <tr>
                    <td colSpan={6} className="p-6 text-center text-slate-400">
                      Không có lịch hẹn nào khớp bộ lọc.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>

            {/* Phân trang Bảng lịch hẹn */}
            <div className="flex flex-wrap justify-between items-center gap-3 p-3 border-t border-slate-100 bg-slate-50">
              <p className="text-sm text-slate-500">
                {totalAppointments === 0
                  ? "Không có kết quả"
                  : `Hiển thị ${firstShown}–${lastShown} trên tổng ${totalAppointments} lịch hẹn`}
              </p>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setPage(page - 1)}
                  disabled={page <= 1}
                  className="px-3 py-1.5 text-sm rounded-lg border border-slate-300 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-40 disabled:hover:bg-white"
                >
                  ← Trước
                </button>
                <span className="text-sm text-slate-600">
                  Trang {page} / {totalPages}
                </span>
                <button
                  onClick={() => setPage(page + 1)}
                  disabled={page >= totalPages}
                  className="px-3 py-1.5 text-sm rounded-lg border border-slate-300 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-40 disabled:hover:bg-white"
                >
                  Sau →
                </button>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}