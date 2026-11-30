import { useEffect, useState } from "react";
import api from "./api";

interface ReminderRow {
  appointment_id: number;
  patient_name: string;
  phone: string;
  doctor_name: string;
  appointment_time: string;
  risk_score: number | null;
  state: "not_sent" | "waiting_reply" | "confirmed" | "reschedule_requested";
  magic_link: string | null;
  message: string | null;
}

type DateKey = "today" | "tomorrow";

const STATE_INFO: Record<ReminderRow["state"], { label: string; className: string }> = {
  not_sent: { label: "Chưa tạo link", className: "bg-slate-100 text-slate-600" },
  waiting_reply: { label: "Chờ khách phản hồi", className: "bg-amber-100 text-amber-800" },
  confirmed: { label: "Khách đã xác nhận", className: "bg-green-100 text-green-800" },
  reschedule_requested: { label: "Khách xin đổi giờ", className: "bg-blue-100 text-blue-800" },
};

// Ngưỡng phân loại rủi ro — PHẢI khớp với RISK_MEDIUM_THRESHOLD/RISK_HIGH_THRESHOLD ở backend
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

export default function RemindersPanel() {
  const [dateKey, setDateKey] = useState<DateKey>("tomorrow");
  const [rows, setRows] = useState<ReminderRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [riskFirst, setRiskFirst] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.get("/reminders", { params: { date: dateKey } });
      if (res.data.error) {
        setNotice(res.data.error);
        setRows([]);
      } else {
        setRows(res.data.items);
      }
    } catch {
      setNotice("Không tải được danh sách. Vui lòng thử lại.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setNotice("");
    load();
  }, [dateKey]);

  const notSent = rows.filter((r) => r.state === "not_sent");
  const withMessage = rows.filter((r) => r.message);
  const sorted = riskFirst
    ? [...rows].sort((a, b) => (b.risk_score ?? -1) - (a.risk_score ?? -1))
    : rows;

  const count = (state: ReminderRow["state"]) => rows.filter((r) => r.state === state).length;

  const createLinks = async () => {
    setCreating(true);
    setNotice("");
    try {
      const res = await api.post("/reminders/create", {
        appointment_ids: notSent.map((r) => r.appointment_id),
      });
      setNotice(`Đã tạo ${res.data.created} link nhắc lịch. Bấm "Sao chép tin nhắn" ở từng dòng rồi gửi cho khách.`);
      await load();
    } catch {
      setNotice("Không tạo được link. Vui lòng thử lại.");
    } finally {
      setCreating(false);
    }
  };

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((k) => (k === key ? null : k)), 1800);
    } catch {
      setNotice("Trình duyệt không cho sao chép tự động. Bạn hãy bôi đen tin nhắn và sao chép thủ công.");
    }
  };

  const copyAll = () => {
    const text = withMessage.map((r) => `${r.phone}, ${r.patient_name}\n${r.message}`).join("\n\n");
    copyText("all", text);
  };

  return (
    <div className="mb-8">
      <p className="text-sm text-slate-500 mb-4">
        Tạo link nhắc lịch cho tất cả khách của một ngày, sao chép tin nhắn có sẵn và gửi qua Zalo hoặc SMS. Khách bấm
        link để xác nhận, đổi giờ hoặc hủy, và kết quả hiện ngay ở cột trạng thái. Khách chưa phản hồi thì lễ tân
        gọi điện.
      </p>

      <div className="flex flex-wrap items-center gap-2 mb-4">
        {(
          [
            { key: "today", label: "Hôm nay" },
            { key: "tomorrow", label: "Ngày mai" },
          ] as { key: DateKey; label: string }[]
        ).map((opt) => (
          <button
            key={opt.key}
            onClick={() => setDateKey(opt.key)}
            className={`px-3 py-1.5 rounded-full text-sm font-medium ${
              dateKey === opt.key
                ? "bg-blue-600 text-white"
                : "bg-white text-slate-600 border border-slate-300 hover:bg-slate-50"
            }`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* Tóm tắt tình trạng */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
        {(Object.keys(STATE_INFO) as ReminderRow["state"][]).map((state) => (
          <div key={state} className="bg-white rounded-xl shadow border border-slate-100 p-4">
            <p className="text-xs text-slate-500">{STATE_INFO[state].label}</p>
            <p className="text-2xl font-bold text-slate-800 mt-1">{count(state)}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3 mb-4">
        <button
          onClick={createLinks}
          disabled={creating || notSent.length === 0}
          className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-40"
        >
          {creating ? "Đang tạo..." : `📨 Tạo link cho ${notSent.length} lịch chưa có`}
        </button>
        <button
          onClick={copyAll}
          disabled={withMessage.length === 0}
          className="bg-white border border-slate-300 text-slate-700 px-4 py-2 rounded-lg text-sm font-medium hover:bg-slate-50 disabled:opacity-40"
        >
          {copiedKey === "all" ? "✓ Đã sao chép" : "📋 Sao chép tất cả tin nhắn"}
        </button>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={riskFirst} onChange={(e) => setRiskFirst(e.target.checked)} />
          Khách rủi ro cao lên đầu
        </label>
      </div>

      {notice && (
        <div className="mb-4 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-800 flex justify-between gap-3">
          <span>{notice}</span>
          <button onClick={() => setNotice("")} className="text-slate-400 hover:text-slate-600">
            ✕
          </button>
        </div>
      )}

      <div className="bg-white rounded-xl shadow border border-slate-100 overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-100 text-left text-slate-600">
              <th className="p-3">Giờ hẹn</th>
              <th className="p-3">Bệnh nhân</th>
              <th className="p-3">Bác sĩ</th>
              <th className="p-3">Rủi ro</th>
              <th className="p-3">Tình trạng nhắc</th>
              <th className="p-3"></th>
            </tr>
          </thead>
          <tbody className={loading ? "opacity-50" : ""}>
            {sorted.map((r) => (
              <tr key={r.appointment_id} className="border-t border-slate-100 hover:bg-slate-50">
                <td className="p-3 text-slate-700 whitespace-nowrap">
                  {new Date(r.appointment_time).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" })}
                </td>
                <td className="p-3">
                  <p className="text-slate-700">{r.patient_name}</p>
                  <p className="text-xs text-slate-400">{r.phone}</p>
                </td>
                <td className="p-3 text-slate-500">{r.doctor_name}</td>
                <td className="p-3">
                  <span className={`text-white ${getRiskColor(r.risk_score)} px-2.5 py-1 rounded-full text-xs font-semibold`}>
                    {formatRisk(r.risk_score)}
                  </span>
                </td>
                <td className="p-3">
                  <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${STATE_INFO[r.state].className}`}>
                    {STATE_INFO[r.state].label}
                  </span>
                </td>
                <td className="p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    {r.message && (
                      <button
                        onClick={() => copyText(String(r.appointment_id), r.message as string)}
                        className="text-xs bg-blue-50 text-blue-700 px-3 py-1 rounded-full hover:bg-blue-100"
                      >
                        {copiedKey === String(r.appointment_id) ? "✓ Đã sao chép" : "📋 Sao chép tin nhắn"}
                      </button>
                    )}
                    {r.magic_link && (
                      <a
                        href={r.magic_link}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs text-slate-400 hover:text-blue-600"
                      >
                        Xem trang khách
                      </a>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {!loading && rows.length === 0 && (
              <tr>
                <td colSpan={6} className="p-6 text-center text-slate-400">
                  Không có lịch hẹn nào chờ khám vào ngày này.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}