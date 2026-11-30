import { useEffect, useState } from "react";
import api from "./api";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from "recharts";

interface GroupStat {
  key: string;
  label: string;
  count: number;
  no_shows: number;
  actual_rate: number | null;
  predicted_rate: number | null;
}

interface Report {
  days: number;
  total_outcomes: number;
  attended: number;
  no_shows: number;
  actual_rate: number | null;
  predicted_rate: number | null;
  missing_score: number;
  groups: GroupStat[];
  high_vs_low_ratio: number | null;
  cancelled: number;
  standby_assigned: number;
  standby_waiting: number;
  overbook_suggested: number;
  overbook_accepted: number;
  overbook_acceptance_rate: number | null;
  overbook_avg_expected_no_shows: number | null;
  overbook_avg_actual_no_shows: number | null;
  overbook_accepted_closed: number;
  overbook_paid_off: number;
  top_no_show_patients: { full_name: string; phone: string; no_show_count: number }[];
}

const MIN_OUTCOMES = 20; // ít hơn số này thì chưa đủ để kết luận

function formatVND(n: number): string {
  return n.toLocaleString("vi-VN") + "đ";
}

function pct(v: number | null): string {
  return v === null ? "—" : `${v}%`;
}

export default function ReportPanel() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Report | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revenuePerVisit, setRevenuePerVisit] = useState(300000);

  useEffect(() => {
    setLoading(true);
    setError("");
    api
      .get<Report>("/reports/overview", { params: { days } })
      .then((res) => setData(res.data))
      .catch((e) => {
        setData(null);
        setError(
          e?.response?.status === 403
            ? "Chỉ chủ phòng khám mới xem được báo cáo này."
            : "Không tải được báo cáo. Vui lòng thử lại."
        );
      })
      .finally(() => setLoading(false));
  }, [days]);

  if (error) {
    return <p className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 mb-8">{error}</p>;
  }
  if (!data) {
    return <p className="text-sm text-slate-400 mb-8">{loading ? "Đang tải báo cáo..." : ""}</p>;
  }

  const enoughData = data.total_outcomes >= MIN_OUTCOMES;
  const chartData = data.groups.map((g) => ({
    name: g.label,
    "Mô hình dự đoán": g.predicted_rate ?? 0,
    "Thực tế": g.actual_rate ?? 0,
  }));
  const recoveredRevenue = data.overbook_paid_off * revenuePerVisit;
  const paidOffRate =
    data.overbook_accepted_closed > 0
      ? Math.round((data.overbook_paid_off / data.overbook_accepted_closed) * 100)
      : null;

  let insight = "";
  if (!enoughData) {
    insight = `Mới có ${data.total_outcomes} lịch đã có kết quả, chưa đủ để kết luận (cần ít nhất khoảng ${MIN_OUTCOMES}). Hãy đánh dấu "Hoàn thành" hoặc "Không đến" cho các lịch đã qua giờ ở tab Lịch hẹn.`;
  } else if (data.high_vs_low_ratio !== null) {
    insight = `Nhóm khách được mô hình chấm rủi ro cao bỏ hẹn thực tế gấp ${data.high_vs_low_ratio} lần nhóm rủi ro thấp. Điều này cho thấy mô hình phân biệt được khách dễ bỏ hẹn.`;
  } else {
    insight = "Chưa đủ dữ liệu ở nhóm rủi ro thấp hoặc cao để so sánh hai nhóm.";
  }

  return (
    <div className="mb-8 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-500 max-w-2xl">
          So sánh dự đoán của mô hình với kết quả thực tế của các lịch đã qua giờ, để biết hệ thống có đáng tin
          và đã giúp phòng khám được bao nhiêu.
        </p>
        <div className="flex gap-2">
          {[7, 30, 90].map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              className={`px-3 py-1.5 rounded-full text-sm font-medium ${
                days === d ? "bg-blue-600 text-white" : "bg-white text-slate-600 border border-slate-300 hover:bg-slate-50"
              }`}
            >
              {d} ngày
            </button>
          ))}
        </div>
      </div>

      {/* Thẻ số liệu */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
          <p className="text-sm text-slate-500">Lịch đã có kết quả</p>
          <p className="text-3xl font-bold text-slate-800 mt-1">{data.total_outcomes}</p>
          <p className="text-xs text-slate-400 mt-1">
            {data.attended} đến khám · {data.no_shows} không đến
          </p>
        </div>
        <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
          <p className="text-sm text-slate-500">Tỉ lệ không đến thực tế</p>
          <p className="text-3xl font-bold text-red-600 mt-1">{pct(data.actual_rate)}</p>
        </div>
        <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
          <p className="text-sm text-slate-500">Mô hình dự đoán trung bình</p>
          <p className="text-3xl font-bold text-blue-600 mt-1">{pct(data.predicted_rate)}</p>
          {data.missing_score > 0 && (
            <p className="text-xs text-slate-400 mt-1">{data.missing_score} lịch chưa có điểm rủi ro, không tính</p>
          )}
        </div>
        <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
          <p className="text-sm text-slate-500">Lịch bị hủy</p>
          <p className="text-3xl font-bold text-slate-800 mt-1">{data.cancelled}</p>
          <p className="text-xs text-slate-400 mt-1">Giờ được trả lại để người khác đặt</p>
        </div>
      </div>

      {/* Biểu đồ dự đoán vs thực tế */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-1">Dự đoán và thực tế theo nhóm rủi ro</p>
        <p
          className={`text-sm mb-4 ${enoughData ? "text-slate-600" : "text-amber-700"}`}
        >
          {insight}
        </p>
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey="name" fontSize={12} />
            <YAxis fontSize={12} unit="%" />
            <Tooltip formatter={(v: any) => `${v}%`} />
            <Legend />
            <Bar dataKey="Mô hình dự đoán" fill="#93c5fd" radius={[6, 6, 0, 0]} />
            <Bar dataKey="Thực tế" fill="#dc2626" radius={[6, 6, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>

        <table className="w-full text-sm mt-4">
          <thead>
            <tr className="text-left text-slate-500 border-b border-slate-100">
              <th className="py-2">Nhóm rủi ro</th>
              <th className="py-2">Số lịch</th>
              <th className="py-2">Không đến</th>
              <th className="py-2">Dự đoán</th>
              <th className="py-2">Thực tế</th>
            </tr>
          </thead>
          <tbody>
            {data.groups.map((g) => (
              <tr key={g.key} className="border-b border-slate-50">
                <td className="py-2 text-slate-700">{g.label}</td>
                <td className="py-2 text-slate-600">{g.count}</td>
                <td className="py-2 text-slate-600">{g.no_shows}</td>
                <td className="py-2 text-slate-600">{pct(g.predicted_rate)}</td>
                <td className="py-2 text-slate-600">{pct(g.actual_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Hiệu quả gợi ý overbook */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-1">Hiệu quả của gợi ý overbook</p>
        <p className="text-xs text-slate-400 mb-4">
          Đo từ lúc mô hình gợi ý ("🎯 Chấp nhận & mở thêm 1 suất") đến khi biết kết quả thật.
          "Cứu được" chỉ tính khi khung giờ đó THẬT SỰ có người bỏ hẹn — không tính các lần dồn
          khách mà khách gốc vẫn đến.
        </p>

        {/* Phễu: gợi ý -> chấp nhận -> đã có kết quả -> cứu được thật */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
          <div className="bg-slate-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Mô hình gợi ý</p>
            <p className="text-2xl font-bold text-slate-800">{data.overbook_suggested}</p>
          </div>
          <div className="bg-slate-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Lễ tân chấp nhận</p>
            <p className="text-2xl font-bold text-blue-700">{data.overbook_accepted}</p>
            <p className="text-xs text-slate-400 mt-0.5">
              {data.overbook_acceptance_rate !== null ? `${data.overbook_acceptance_rate}% số lần gợi ý` : "—"}
            </p>
          </div>
          <div className="bg-slate-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Đã có kết quả thật</p>
            <p className="text-2xl font-bold text-slate-800">{data.overbook_accepted_closed}</p>
            <p className="text-xs text-slate-400 mt-0.5">trong số đã chấp nhận</p>
          </div>
          <div className="bg-green-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Cứu được thật (có người bỏ hẹn)</p>
            <p className="text-2xl font-bold text-green-700">{data.overbook_paid_off}</p>
            <p className="text-xs text-slate-400 mt-0.5">
              {paidOffRate !== null ? `${paidOffRate}% số lần đã có kết quả` : "—"}
            </p>
          </div>
        </div>

        {data.overbook_avg_expected_no_shows !== null && data.overbook_avg_actual_no_shows !== null && (
          <p className="text-sm text-slate-600 mb-4">
            Trung bình mỗi lần gợi ý, mô hình dự đoán <span className="font-semibold">{data.overbook_avg_expected_no_shows}</span>{" "}
            ca không đến; thực tế trung bình <span className="font-semibold">{data.overbook_avg_actual_no_shows}</span> ca —
            càng gần nhau nghĩa là ước tính của mô hình càng đáng tin.
          </p>
        )}

        <div className="bg-green-50 rounded-lg p-4 mb-3">
          <p className="text-xs text-slate-500">Doanh thu cứu được (đã kiểm chứng bằng dữ liệu thật)</p>
          <p className="text-2xl font-bold text-green-700">{formatVND(recoveredRevenue)}</p>
        </div>
        <label className="text-sm text-slate-600 flex items-center gap-2">
          Doanh thu mỗi lượt khám (đ):
          <input
            type="number"
            value={revenuePerVisit}
            onChange={(e) => setRevenuePerVisit(Number(e.target.value))}
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm w-40"
          />
        </label>
        <p className="text-xs text-slate-400 mt-3">
          Số lần "cứu được" lấy trực tiếp từ log overbook (bảng overbook_logs) — chỉ hệ thống tự
          tính, không phải giả định. Riêng mức giá mỗi lượt khám do bạn nhập vì hệ thống chưa có
          tính năng ghi hóa đơn/doanh thu.
        </p>
      </div>

      {/* Danh sách chờ nói chung (bao gồm cả trường hợp chờ slot trống do hủy/dời, không chỉ overbook) */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-3">Danh sách chờ (tổng quan)</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="bg-slate-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Đã xếp được lịch (mọi lý do: overbook, hủy, dời...)</p>
            <p className="text-2xl font-bold text-slate-800">{data.standby_assigned}</p>
          </div>
          <div className="bg-slate-50 rounded-lg p-4">
            <p className="text-xs text-slate-500">Đang chờ</p>
            <p className="text-2xl font-bold text-slate-800">{data.standby_waiting}</p>
          </div>
        </div>
        <p className="text-xs text-slate-400 mt-3">
          Số này rộng hơn ô "Cứu được thật" ở trên vì gồm cả các lần khách được xếp vào chỗ trống
          do người khác hủy/dời lịch (không liên quan đến gợi ý overbook của mô hình).
        </p>
      </div>

      {/* Khách hay bỏ hẹn */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-3">Khách hay bỏ hẹn nhất</p>
        {data.top_no_show_patients.length === 0 ? (
          <p className="text-sm text-slate-400">Chưa có khách nào bị đánh dấu không đến.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-slate-500 border-b border-slate-100">
                <th className="py-2">Bệnh nhân</th>
                <th className="py-2">Số điện thoại</th>
                <th className="py-2">Số lần không đến</th>
              </tr>
            </thead>
            <tbody>
              {data.top_no_show_patients.map((p, i) => (
                <tr key={i} className="border-b border-slate-50">
                  <td className="py-2 text-slate-700">{p.full_name}</td>
                  <td className="py-2 text-slate-500">{p.phone}</td>
                  <td className="py-2 text-slate-600">{p.no_show_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}