import { useState } from "react";
import api from "./api";

interface Props {
  onClose: () => void;
}

const inputClass = "w-full border border-slate-300 rounded-lg px-3 py-2 text-sm";

export default function ChangePasswordModal({ onClose }: Props) {
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setMessage("");
    if (newPassword !== confirm) {
      setMessage("Mật khẩu mới nhập lại chưa khớp.");
      return;
    }
    setBusy(true);
    try {
      const res = await api.post("/me/change-password", {
        old_password: oldPassword,
        new_password: newPassword,
      });
      if (res.data.error) {
        setMessage(res.data.error);
      } else {
        setDone(true);
        setMessage("✅ Đã đổi mật khẩu. Lần đăng nhập sau hãy dùng mật khẩu mới.");
        setTimeout(onClose, 1500);
      }
    } catch {
      setMessage("Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md p-6">
        <div className="flex justify-between items-start mb-4">
          <h2 className="text-lg font-bold text-slate-800">🔑 Đổi mật khẩu</h2>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600">
            ✕
          </button>
        </div>

        <div className="space-y-3 mb-4">
          <div>
            <label className="block text-sm text-slate-600 mb-1">Mật khẩu hiện tại</label>
            <input
              type="password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              autoComplete="current-password"
              className={inputClass}
            />
          </div>
          <div>
            <label className="block text-sm text-slate-600 mb-1">Mật khẩu mới (ít nhất 6 ký tự)</label>
            <input
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              className={inputClass}
            />
          </div>
          <div>
            <label className="block text-sm text-slate-600 mb-1">Nhập lại mật khẩu mới</label>
            <input
              type="password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              className={inputClass}
            />
          </div>
        </div>

        {message && <p className={`text-sm mb-3 ${done ? "text-green-600" : "text-red-600"}`}>{message}</p>}

        <button
          onClick={submit}
          disabled={busy || done || !oldPassword || !newPassword}
          className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {busy ? "Đang xử lý..." : "Đổi mật khẩu"}
        </button>
      </div>
    </div>
  );
}