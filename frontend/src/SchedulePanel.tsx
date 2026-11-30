import { useEffect, useState } from "react";
import api from "./api";

interface DoctorRow {
  doctor_id: number;
  doctor_name: string;
  future_total: number;
  free: number;
  booked: number;
  closed: number;
}

interface GenerateResult {
  dry_run: boolean;
  doctor_name: string;
  new_doctor: boolean;
  created: number;
  skipped_existing: number;
  skipped_past: number;
}

interface BlockResult {
  closed: boolean;
  changed: number;
  skipped_count: number;
  skipped: { appointment_id: number; patient_name: string; appointment_time: string }[];
}

interface DeleteResult {
  dry_run: boolean;
  deleted: number;
  kept_booked_count: number;
  kept_booked: { slot_id: number; slot_time: string }[];
}

interface DaySlot {
  slot_id: number;
  slot_time: string;
  state: "free" | "booked" | "closed" | "past";
  patient_name: string | null;
}

const WEEKDAY_LABELS = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]; // vị trí 0 = Thứ Hai, khớp với backend

const SLOT_STATE: Record<DaySlot["state"], { label: string; className: string }> = {
  free: { label: "Trống", className: "bg-green-50 text-green-700" },
  booked: { label: "Đã có lịch hẹn", className: "bg-blue-50 text-blue-700" },
  closed: { label: "Đã khóa", className: "bg-red-50 text-red-700" },
  past: { label: "Đã qua", className: "bg-slate-100 text-slate-500" },
};

function isoDate(d: Date): string {
  return d.toLocaleDateString("en-CA"); // YYYY-MM-DD theo giờ địa phương
}

function addDays(d: Date, n: number): Date {
  const x = new Date(d);
  x.setDate(x.getDate() + n);
  return x;
}

const inputClass = "border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white";

export default function SchedulePanel() {
  const today = new Date();

  const [doctors, setDoctors] = useState<DoctorRow[]>([]);
  const [loadError, setLoadError] = useState("");

  // ----- Tạo lịch làm việc -----
  const [docChoice, setDocChoice] = useState<string>(""); // "new" hoặc doctor_id (đặt sau khi tải danh sách bác sĩ)
  const [newName, setNewName] = useState("");
  const [dateFrom, setDateFrom] = useState(isoDate(addDays(today, 1)));
  const [dateTo, setDateTo] = useState(isoDate(addDays(today, 14)));
  const [weekdays, setWeekdays] = useState<boolean[]>([true, true, true, true, true, false, false]);
  const [morningStart, setMorningStart] = useState("08:00");
  const [morningEnd, setMorningEnd] = useState("12:00");
  const [useAfternoon, setUseAfternoon] = useState(true);
  const [afternoonStart, setAfternoonStart] = useState("13:00");
  const [afternoonEnd, setAfternoonEnd] = useState("17:00");
  const [slotMinutes, setSlotMinutes] = useState(60);
  const [genBusy, setGenBusy] = useState(false);
  const [genError, setGenError] = useState("");
  const [genResult, setGenResult] = useState<GenerateResult | null>(null);

  // ----- Khóa / mở giờ -----
  const [blockDoctor, setBlockDoctor] = useState<string>("");
  const [blockFrom, setBlockFrom] = useState(isoDate(addDays(today, 1)));
  const [blockTo, setBlockTo] = useState(isoDate(addDays(today, 1)));
  const [timeFrom, setTimeFrom] = useState("00:00");
  const [timeTo, setTimeTo] = useState("23:59");
  const [blockBusy, setBlockBusy] = useState(false);
  const [blockError, setBlockError] = useState("");
  const [blockResult, setBlockResult] = useState<BlockResult | null>(null);

  // ----- Xóa bớt lịch -----
  const [delDoctor, setDelDoctor] = useState<string>("");
  const [delFrom, setDelFrom] = useState(isoDate(addDays(today, 1)));
  const [delTo, setDelTo] = useState(isoDate(addDays(today, 14)));
  const [delTimeFrom, setDelTimeFrom] = useState("00:00");
  const [delTimeTo, setDelTimeTo] = useState("23:59");
  const [delOnlyFree, setDelOnlyFree] = useState(true);
  const [delBusy, setDelBusy] = useState(false);
  const [delError, setDelError] = useState("");
  const [delResult, setDelResult] = useState<DeleteResult | null>(null);

  // ----- Xem lịch ngày -----
  const [viewDoctor, setViewDoctor] = useState<string>("");
  const [viewDate, setViewDate] = useState(isoDate(addDays(today, 1)));
  const [daySlots, setDaySlots] = useState<DaySlot[] | null>(null);
  const [viewError, setViewError] = useState("");

  const loadDoctors = async () => {
    try {
      const res = await api.get<DoctorRow[]>("/admin/doctors");
      setDoctors(res.data);
      setLoadError("");
      if (res.data.length > 0) {
        const first = String(res.data[0].doctor_id);
        setBlockDoctor((cur) => cur || first);
        setDelDoctor((cur) => cur || first);
        setViewDoctor((cur) => cur || first);
      }
      // Mặc định chọn bác sĩ đầu tiên; nếu chưa có bác sĩ nào thì chọn "Bác sĩ mới"
      setDocChoice((cur) => cur || (res.data.length > 0 ? String(res.data[0].doctor_id) : "new"));
    } catch {
      setLoadError("Không tải được danh sách bác sĩ. Vui lòng thử lại.");
    }
  };

  useEffect(() => {
    loadDoctors();
  }, []);

  const buildPayload = (dryRun: boolean) => {
    const periods = [{ start: morningStart, end: morningEnd }];
    if (useAfternoon) periods.push({ start: afternoonStart, end: afternoonEnd });
    return {
      doctor_id: docChoice === "new" ? null : Number(docChoice),
      new_doctor_name: docChoice === "new" ? newName : null,
      date_from: dateFrom,
      date_to: dateTo,
      weekdays: weekdays.map((on, i) => (on ? i : -1)).filter((i) => i >= 0),
      periods,
      slot_minutes: slotMinutes,
      dry_run: dryRun,
    };
  };

  const runGenerate = async (dryRun: boolean) => {
    setGenBusy(true);
    setGenError("");
    setGenResult(null);
    try {
      const res = await api.post("/admin/schedule/generate", buildPayload(dryRun));
      if (res.data.error) {
        setGenError(res.data.error);
      } else {
        setGenResult(res.data);
        if (!dryRun) {
          await loadDoctors();
          if (res.data.new_doctor) setDocChoice(String(res.data.doctor_id));
        }
      }
    } catch {
      setGenError("Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setGenBusy(false);
    }
  };

  const runBlock = async (closed: boolean) => {
    if (!blockDoctor) return;
    setBlockBusy(true);
    setBlockError("");
    setBlockResult(null);
    try {
      const res = await api.post("/admin/schedule/block", {
        doctor_id: Number(blockDoctor),
        date_from: blockFrom,
        date_to: blockTo,
        time_from: timeFrom,
        time_to: timeTo,
        closed,
      });
      if (res.data.error) setBlockError(res.data.error);
      else {
        setBlockResult(res.data);
        loadDoctors();
      }
    } catch {
      setBlockError("Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setBlockBusy(false);
    }
  };

  const runDelete = async (dryRun: boolean) => {
    if (!delDoctor) return;
    if (!dryRun && !window.confirm("Xóa hẳn các khung giờ này? Không thể hoàn tác.")) return;
    setDelBusy(true);
    setDelError("");
    setDelResult(null);
    try {
      const res = await api.post("/admin/schedule/delete", {
        doctor_id: Number(delDoctor),
        date_from: delFrom,
        date_to: delTo,
        time_from: delTimeFrom,
        time_to: delTimeTo,
        only_free: delOnlyFree,
        dry_run: dryRun,
      });
      if (res.data.error) setDelError(res.data.error);
      else {
        setDelResult(res.data);
        if (!dryRun) loadDoctors();
      }
    } catch {
      setDelError("Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setDelBusy(false);
    }
  };

  const loadDay = async () => {
    if (!viewDoctor) return;
    setViewError("");
    try {
      const res = await api.get("/admin/schedule/day", { params: { doctor_id: Number(viewDoctor), date: viewDate } });
      if (res.data.error) {
        setViewError(res.data.error);
        setDaySlots(null);
      } else {
        setDaySlots(res.data.items);
      }
    } catch {
      setViewError("Không tải được lịch của ngày này.");
    }
  };

  const renameDoctor = async (d: DoctorRow) => {
    const name = window.prompt("Tên mới của bác sĩ:", d.doctor_name);
    if (!name || name.trim() === d.doctor_name) return;
    const res = await api.post(`/admin/doctors/${d.doctor_id}/rename`, { name });
    if (res.data.error) window.alert(res.data.error);
    else loadDoctors();
  };

  const toggleWeekday = (i: number) => setWeekdays((w) => w.map((v, idx) => (idx === i ? !v : v)));

  return (
    <div className="mb-8 space-y-6">
      <p className="text-sm text-slate-500 max-w-3xl">
        Quản lý bác sĩ và khung giờ khám. Tại đây bạn thêm bác sĩ mới, tạo lịch làm việc cho nhiều ngày, và khóa giờ
        khi bác sĩ nghỉ hoặc đi họp. Khung giờ đã khóa sẽ không xuất hiện khi lễ tân hoặc khách chọn giờ.
      </p>

      {loadError && <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{loadError}</p>}

      {/* Danh sách bác sĩ */}
      <div className="bg-white rounded-xl shadow border border-slate-100 overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-100 text-left text-slate-600">
              <th className="p-3">Bác sĩ</th>
              <th className="p-3">Giờ sắp tới</th>
              <th className="p-3">Còn trống</th>
              <th className="p-3">Đã có lịch</th>
              <th className="p-3">Đã khóa</th>
              <th className="p-3"></th>
            </tr>
          </thead>
          <tbody>
            {doctors.map((d) => (
              <tr key={d.doctor_id} className="border-t border-slate-100">
                <td className="p-3 text-slate-800 font-medium">{d.doctor_name}</td>
                <td className="p-3 text-slate-600">{d.future_total}</td>
                <td className="p-3 text-green-700">{d.free}</td>
                <td className="p-3 text-blue-700">{d.booked}</td>
                <td className="p-3 text-red-600">{d.closed}</td>
                <td className="p-3">
                  <button onClick={() => renameDoctor(d)} className="text-xs text-slate-400 hover:text-blue-600">
                    Đổi tên
                  </button>
                </td>
              </tr>
            ))}
            {doctors.length === 0 && (
              <tr>
                <td colSpan={6} className="p-6 text-center text-slate-400">
                  Chưa có bác sĩ nào. Hãy tạo lịch làm việc ở bên dưới để thêm bác sĩ đầu tiên.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Tạo lịch làm việc */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-1">➕ Tạo lịch làm việc / thêm bác sĩ</p>
        <p className="text-xs text-slate-400 mb-4">
          Chọn "Bác sĩ mới" để thêm bác sĩ. Khung giờ đã có sẽ được giữ nguyên, hệ thống chỉ tạo thêm các giờ còn thiếu
          và bỏ qua các giờ đã qua.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <label className="block text-sm text-slate-600 mb-1">Bác sĩ</label>
            <select value={docChoice} onChange={(e) => setDocChoice(e.target.value)} className={`${inputClass} w-full`}>
              <option value="new">➕ Bác sĩ mới</option>
              {doctors.map((d) => (
                <option key={d.doctor_id} value={d.doctor_id}>
                  {d.doctor_name}
                </option>
              ))}
            </select>
          </div>
          {docChoice === "new" && (
            <div>
              <label className="block text-sm text-slate-600 mb-1">Tên bác sĩ mới</label>
              <input
                type="text"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Ví dụ: BS. Phạm Thị Lan"
                className={`${inputClass} w-full`}
              />
            </div>
          )}
          <div>
            <label className="block text-sm text-slate-600 mb-1">Từ ngày</label>
            <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={`${inputClass} w-full`} />
          </div>
          <div>
            <label className="block text-sm text-slate-600 mb-1">Đến ngày</label>
            <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={`${inputClass} w-full`} />
          </div>
        </div>

        <div className="mb-4">
          <label className="block text-sm text-slate-600 mb-1">Các ngày làm việc trong tuần</label>
          <div className="flex flex-wrap gap-2">
            {WEEKDAY_LABELS.map((label, i) => (
              <button
                key={label}
                onClick={() => toggleWeekday(i)}
                className={`w-11 h-10 rounded-lg text-sm font-medium ${
                  weekdays[i] ? "bg-blue-600 text-white" : "bg-white text-slate-500 border border-slate-300"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <label className="block text-sm text-slate-600 mb-1">Ca sáng</label>
            <div className="flex items-center gap-2">
              <input type="time" value={morningStart} onChange={(e) => setMorningStart(e.target.value)} className={inputClass} />
              <span className="text-slate-400">đến</span>
              <input type="time" value={morningEnd} onChange={(e) => setMorningEnd(e.target.value)} className={inputClass} />
            </div>
          </div>
          <div>
            <label className="flex items-center gap-2 text-sm text-slate-600 mb-1">
              <input type="checkbox" checked={useAfternoon} onChange={(e) => setUseAfternoon(e.target.checked)} />
              Ca chiều
            </label>
            <div className={`flex items-center gap-2 ${useAfternoon ? "" : "opacity-40 pointer-events-none"}`}>
              <input type="time" value={afternoonStart} onChange={(e) => setAfternoonStart(e.target.value)} className={inputClass} />
              <span className="text-slate-400">đến</span>
              <input type="time" value={afternoonEnd} onChange={(e) => setAfternoonEnd(e.target.value)} className={inputClass} />
            </div>
          </div>
        </div>

        <div className="mb-4">
          <label className="block text-sm text-slate-600 mb-1">Thời lượng mỗi lượt khám</label>
          <select value={slotMinutes} onChange={(e) => setSlotMinutes(Number(e.target.value))} className={inputClass}>
            <option value={30}>30 phút</option>
            <option value={45}>45 phút</option>
            <option value={60}>60 phút</option>
          </select>
        </div>

        {genError && <p className="text-sm text-red-600 mb-3">{genError}</p>}
        {genResult && (
          <div
            className={`rounded-lg border px-4 py-3 text-sm mb-3 ${
              genResult.dry_run ? "bg-amber-50 border-amber-200 text-amber-900" : "bg-green-50 border-green-200 text-green-800"
            }`}
          >
            {genResult.dry_run ? "Xem trước: " : "✅ Đã tạo: "}
            <span className="font-semibold">{genResult.created}</span> khung giờ mới cho {genResult.doctor_name}
            {genResult.new_doctor && " (bác sĩ mới)"}. Đã có sẵn {genResult.skipped_existing}, bỏ qua {genResult.skipped_past} giờ
            đã qua.
            {genResult.dry_run && genResult.created > 0 && " Bấm \"Tạo lịch\" để thực hiện."}
          </div>
        )}

        <div className="flex gap-3">
          <button
            onClick={() => runGenerate(true)}
            disabled={genBusy}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            Xem trước
          </button>
          <button
            onClick={() => runGenerate(false)}
            disabled={genBusy}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40"
          >
            {genBusy ? "Đang xử lý..." : "Tạo lịch"}
          </button>
        </div>
      </div>

      {/* Khóa / mở giờ */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-1">🔒 Khóa hoặc mở lại khung giờ</p>
        <p className="text-xs text-slate-400 mb-4">
          Dùng khi bác sĩ nghỉ phép, đi họp hoặc đóng cửa. Để khóa cả ngày, giữ nguyên giờ 00:00 đến 23:59. Khung giờ đã
          có khách đặt sẽ không bị khóa, hệ thống sẽ báo danh sách để bạn đổi giờ hoặc hủy các lịch đó trước.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <label className="block text-sm text-slate-600 mb-1">Bác sĩ</label>
            <select value={blockDoctor} onChange={(e) => setBlockDoctor(e.target.value)} className={`${inputClass} w-full`}>
              {doctors.map((d) => (
                <option key={d.doctor_id} value={d.doctor_id}>
                  {d.doctor_name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="block text-sm text-slate-600 mb-1">Từ ngày</label>
              <input type="date" value={blockFrom} onChange={(e) => setBlockFrom(e.target.value)} className={`${inputClass} w-full`} />
            </div>
            <div className="flex-1">
              <label className="block text-sm text-slate-600 mb-1">Đến ngày</label>
              <input type="date" value={blockTo} onChange={(e) => setBlockTo(e.target.value)} className={`${inputClass} w-full`} />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm text-slate-600">Từ giờ</label>
            <input type="time" value={timeFrom} onChange={(e) => setTimeFrom(e.target.value)} className={inputClass} />
            <label className="text-sm text-slate-600">đến</label>
            <input type="time" value={timeTo} onChange={(e) => setTimeTo(e.target.value)} className={inputClass} />
          </div>
        </div>

        {blockError && <p className="text-sm text-red-600 mb-3">{blockError}</p>}
        {blockResult && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm mb-3 text-slate-700">
            <p>
              {blockResult.closed ? "🔒 Đã khóa" : "🔓 Đã mở lại"} <span className="font-semibold">{blockResult.changed}</span>{" "}
              khung giờ.
            </p>
            {blockResult.skipped_count > 0 && (
              <div className="mt-2 text-amber-800">
                <p>
                  {blockResult.skipped_count} khung giờ chưa khóa được vì đã có khách đặt. Hãy đổi giờ hoặc hủy các lịch
                  sau (mở chi tiết lịch ở tab Lịch hẹn), rồi khóa lại:
                </p>
                <ul className="list-disc ml-5 mt-1">
                  {blockResult.skipped.map((s) => (
                    <li key={s.appointment_id}>
                      {s.patient_name} — {new Date(s.appointment_time).toLocaleString("vi-VN")}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="flex gap-3">
          <button
            onClick={() => runBlock(true)}
            disabled={blockBusy || !blockDoctor}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-red-600 text-white hover:bg-red-700 disabled:opacity-40"
          >
            🔒 Khóa
          </button>
          <button
            onClick={() => runBlock(false)}
            disabled={blockBusy || !blockDoctor}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            🔓 Mở lại
          </button>
        </div>
      </div>

      {/* Xóa bớt lịch */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-1">🗑️ Xóa bớt lịch</p>
        <p className="text-xs text-slate-400 mb-4">
          Dùng khi tạo nhầm ca, nhầm ngày cần dọn hẳn đi. Khác với khóa: xóa thì bỏ hẳn khung giờ, không mở lại được.
          Khung giờ đang có khách giữ chỗ sẽ KHÔNG bao giờ bị xóa, để không mất lịch hẹn của khách.
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <label className="block text-sm text-slate-600 mb-1">Bác sĩ</label>
            <select value={delDoctor} onChange={(e) => setDelDoctor(e.target.value)} className={`${inputClass} w-full`}>
              {doctors.map((d) => (
                <option key={d.doctor_id} value={d.doctor_id}>
                  {d.doctor_name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="block text-sm text-slate-600 mb-1">Từ ngày</label>
              <input type="date" value={delFrom} onChange={(e) => setDelFrom(e.target.value)} className={`${inputClass} w-full`} />
            </div>
            <div className="flex-1">
              <label className="block text-sm text-slate-600 mb-1">Đến ngày</label>
              <input type="date" value={delTo} onChange={(e) => setDelTo(e.target.value)} className={`${inputClass} w-full`} />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm text-slate-600">Từ giờ</label>
            <input type="time" value={delTimeFrom} onChange={(e) => setDelTimeFrom(e.target.value)} className={inputClass} />
            <label className="text-sm text-slate-600">đến</label>
            <input type="time" value={delTimeTo} onChange={(e) => setDelTimeTo(e.target.value)} className={inputClass} />
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={delOnlyFree} onChange={(e) => setDelOnlyFree(e.target.checked)} />
            Chỉ xóa giờ còn trống (bỏ qua giờ đang khóa)
          </label>
        </div>

        {delError && <p className="text-sm text-red-600 mb-3">{delError}</p>}
        {delResult && (
          <div
            className={`rounded-lg border px-4 py-3 text-sm mb-3 ${
              delResult.dry_run ? "bg-amber-50 border-amber-200 text-amber-900" : "bg-green-50 border-green-200 text-green-800"
            }`}
          >
            <p>
              {delResult.dry_run ? "Xem trước: sẽ xóa " : "✅ Đã xóa "}
              <span className="font-semibold">{delResult.deleted}</span> khung giờ.
              {delResult.dry_run && delResult.deleted > 0 && " Bấm \"Xóa\" để thực hiện."}
            </p>
            {delResult.kept_booked_count > 0 && (
              <div className="mt-2">
                <p>
                  Giữ lại {delResult.kept_booked_count} khung giờ vì đã có khách đặt (không bị xóa):
                </p>
                <ul className="list-disc ml-5 mt-1">
                  {delResult.kept_booked.map((s) => (
                    <li key={s.slot_id}>{new Date(s.slot_time).toLocaleString("vi-VN")}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="flex gap-3">
          <button
            onClick={() => runDelete(true)}
            disabled={delBusy || !delDoctor}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            Xem trước
          </button>
          <button
            onClick={() => runDelete(false)}
            disabled={delBusy || !delDoctor}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-red-600 text-white hover:bg-red-700 disabled:opacity-40"
          >
            {delBusy ? "Đang xóa..." : "🗑️ Xóa"}
          </button>
        </div>
      </div>

      {/* Xem lịch ngày */}
      <div className="bg-white rounded-xl shadow border border-slate-100 p-5">
        <p className="font-semibold text-slate-800 mb-3">🗓️ Xem lịch một ngày</p>
        <div className="flex flex-wrap items-center gap-3 mb-4">
          <select value={viewDoctor} onChange={(e) => setViewDoctor(e.target.value)} className={inputClass}>
            {doctors.map((d) => (
              <option key={d.doctor_id} value={d.doctor_id}>
                {d.doctor_name}
              </option>
            ))}
          </select>
          <input type="date" value={viewDate} onChange={(e) => setViewDate(e.target.value)} className={inputClass} />
          <button
            onClick={loadDay}
            disabled={!viewDoctor}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40"
          >
            Xem
          </button>
        </div>

        {viewError && <p className="text-sm text-red-600 mb-3">{viewError}</p>}
        {daySlots && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-slate-500 border-b border-slate-100">
                <th className="py-2">Giờ</th>
                <th className="py-2">Tình trạng</th>
                <th className="py-2">Bệnh nhân</th>
              </tr>
            </thead>
            <tbody>
              {daySlots.map((s) => (
                <tr key={s.slot_id} className="border-b border-slate-50">
                  <td className="py-2 text-slate-700">
                    {new Date(s.slot_time).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" })}
                  </td>
                  <td className="py-2">
                    <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${SLOT_STATE[s.state].className}`}>
                      {SLOT_STATE[s.state].label}
                    </span>
                  </td>
                  <td className="py-2 text-slate-600">{s.patient_name ?? ""}</td>
                </tr>
              ))}
              {daySlots.length === 0 && (
                <tr>
                  <td colSpan={3} className="py-4 text-center text-slate-400">
                    Bác sĩ chưa có khung giờ nào trong ngày này.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}