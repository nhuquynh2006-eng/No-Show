import { useEffect, useState } from "react";
import api from "./api";

interface UserRow {
  user_id: number;
  username: string;
  role: string;
  role_label: string;
  is_active: boolean;
  created_at: string | null;
}

type Modal = { type: "add" } | { type: "reset"; user: UserRow } | null;

const inputClass = "w-full border border-slate-300 rounded-lg px-3 py-2 text-sm";

export default function UsersPanel() {
  const [users, setUsers] = useState<UserRow[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [modal, setModal] = useState<Modal>(null);

  // form dùng chung cho cửa sổ thêm / đặt lại mật khẩu
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("receptionist");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);

  const me = localStorage.getItem("username");

  const load = async () => {
    try {
      const res = await api.get<UserRow[]>("/admin/users");
      setUsers(res.data);
      setError("");
    } catch (e: any) {
      setError(
        e?.response?.status === 403
          ? "Chỉ chủ phòng khám mới quản lý được tài khoản."
          : "Không tải được danh sách tài khoản."
      );
    }
  };

  useEffect(() => {
    load();
  }, []);

  const openModal = (m: Modal) => {
    setModal(m);
    setUsername("");
    setPassword("");
    setRole("receptionist");
    setFormError("");
  };

  const submit = async () => {
    if (!modal) return;
    setBusy(true);
    setFormError("");
    try {
      const res =
        modal.type === "add"
          ? await api.post("/admin/users", { username, password, role })
          : await api.post(`/admin/users/${modal.user.user_id}/reset-password`, { new_password: password });

      if (res.data.error) {
        setFormError(res.data.error);
      } else {
        setNotice(res.data.message);
        setModal(null);
        load();
      }
    } catch {
      setFormError("Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setBusy(false);
    }
  };

  const toggleActive = async (u: UserRow) => {
    const verb = u.is_active ? "KHÓA" : "mở lại";
    if (!window.confirm(`${verb} tài khoản ${u.username}?`)) return;
    const res = await api.post(`/admin/users/${u.user_id}/set-active`, { active: !u.is_active });
    if (res.data.error) window.alert(res.data.error);
    else {
      setNotice(res.data.message);
      load();
    }
  };

  if (error) {
    return <p className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 mb-8">{error}</p>;
  }

  return (
    <div className="mb-8">
      {modal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md p-6">
            <div className="flex justify-between items-start mb-4">
              <h2 className="text-lg font-bold text-slate-800">
                {modal.type === "add" ? "➕ Thêm tài khoản" : `🔑 Đặt lại mật khẩu cho ${modal.user.username}`}
              </h2>
              <button onClick={() => setModal(null)} className="text-slate-400 hover:text-slate-600">
                ✕
              </button>
            </div>

            {modal.type === "add" && (
              <>
                <div className="mb-3">
                  <label className="block text-sm text-slate-600 mb-1">Tên đăng nhập</label>
                  <input
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="Ví dụ: letan2"
                    className={inputClass}
                  />
                  <p className="text-xs text-slate-400 mt-1">Chữ không dấu, số, dấu chấm hoặc gạch dưới. Từ 3 ký tự.</p>
                </div>
                <div className="mb-3">
                  <label className="block text-sm text-slate-600 mb-1">Vai trò</label>
                  <select value={role} onChange={(e) => setRole(e.target.value)} className={inputClass}>
                    <option value="receptionist">Lễ tân</option>
                    <option value="admin">Chủ phòng khám (xem được báo cáo, quản lý lịch và tài khoản)</option>
                  </select>
                </div>
              </>
            )}

            <div className="mb-4">
              <label className="block text-sm text-slate-600 mb-1">
                {modal.type === "add" ? "Mật khẩu" : "Mật khẩu mới"}
              </label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                className={inputClass}
              />
              <p className="text-xs text-slate-400 mt-1">Ít nhất 6 ký tự.</p>
            </div>

            {formError && <p className="text-sm text-red-600 mb-3">{formError}</p>}

            <button
              onClick={submit}
              disabled={busy}
              className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50"
            >
              {busy ? "Đang xử lý..." : modal.type === "add" ? "Tạo tài khoản" : "Đặt lại mật khẩu"}
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <p className="text-sm text-slate-500 max-w-2xl">
          Quản lý nhân viên được đăng nhập vào hệ thống. Khi nhân viên nghỉ việc, hãy khóa tài khoản thay vì xóa: tài
          khoản bị khóa không đăng nhập được, còn dữ liệu cũ vẫn được giữ.
        </p>
        <button
          onClick={() => openModal({ type: "add" })}
          className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700"
        >
          ➕ Thêm tài khoản
        </button>
      </div>

      {notice && (
        <div className="mb-4 rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800 flex justify-between gap-3">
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
              <th className="p-3">Tên đăng nhập</th>
              <th className="p-3">Vai trò</th>
              <th className="p-3">Trạng thái</th>
              <th className="p-3">Tạo lúc</th>
              <th className="p-3"></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.user_id} className="border-t border-slate-100">
                <td className="p-3 text-slate-800 font-medium">
                  {u.username}
                  {u.username === me && <span className="ml-2 text-xs text-slate-400">(bạn)</span>}
                </td>
                <td className="p-3 text-slate-600">{u.role_label}</td>
                <td className="p-3">
                  <span
                    className={`text-xs px-2.5 py-1 rounded-full font-medium ${
                      u.is_active ? "bg-green-50 text-green-700" : "bg-red-50 text-red-700"
                    }`}
                  >
                    {u.is_active ? "Đang hoạt động" : "Đã khóa"}
                  </span>
                </td>
                <td className="p-3 text-slate-400 text-xs">
                  {u.created_at ? new Date(u.created_at).toLocaleDateString("vi-VN") : ""}
                </td>
                <td className="p-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      onClick={() => openModal({ type: "reset", user: u })}
                      className="text-xs text-blue-600 hover:underline"
                    >
                      Đặt lại mật khẩu
                    </button>
                    {u.username !== me && (
                      <button
                        onClick={() => toggleActive(u)}
                        className={`text-xs hover:underline ${u.is_active ? "text-red-600" : "text-green-700"}`}
                      >
                        {u.is_active ? "Khóa" : "Mở lại"}
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {users.length === 0 && (
              <tr>
                <td colSpan={5} className="p-6 text-center text-slate-400">
                  Chưa có tài khoản nào.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}