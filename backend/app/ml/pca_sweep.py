"""
Quét số thành phần PCA (D = 5 .. 13) để xem AUC thay đổi thế nào theo D.

CÁCH CHẠY (từ thư mục backend, đã bật .venv):
    python -m app.ml.pca_sweep                  # 3 mô hình, D = 5..13, không CV (nhanh)
    python -m app.ml.pca_sweep --cv             # thêm AUC cross-validation 5-fold (chậm hơn)
    python -m app.ml.pca_sweep --models XGBoost # chỉ chạy 1 mô hình
    python -m app.ml.pca_sweep --min 5 --max 12

FILE NÀY ĐỘC LẬP: dùng lại build_pipeline() của compare_models.py và đúng cùng tập train/test
(get_train_test_data(), random_state=42). KHÔNG ghi đè model_comparison.csv hay các biểu đồ cũ;
chỉ tạo thêm app/ml/charts/pca_sweep.csv và app/ml/charts/pca_sweep.png.

Mỗi dòng "13 đặc trưng gốc" là mốc đối chứng (không PCA). D = 13 nghĩa là PCA giữ đủ 13 thành
phần (chỉ xoay trục, không bỏ thông tin nào) - dùng để kiểm tra việc "xoay" tự nó có ảnh hưởng không.
"""
import os
import time
import argparse

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from sklearn.base import clone
from sklearn.decomposition import PCA
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.preprocessing import StandardScaler

from app.ml.compare_models import MODEL_NAMES, COLORS, CHART_DIR, build_pipeline
from app.ml.train import FEATURES, get_train_test_data

CSV_PATH = f"{CHART_DIR}/pca_sweep.csv"
PNG_PATH = f"{CHART_DIR}/pca_sweep.png"


def run_one(model_name, use_pca, d, X_train, X_test, y_train, y_test, spw, do_cv):
    pipe = build_pipeline(model_name, use_pca, d, spw)
    t0 = time.perf_counter()
    pipe.fit(X_train, y_train)
    fit_s = time.perf_counter() - t0

    auc_test = roc_auc_score(y_test, pipe.predict_proba(X_test)[:, 1])
    auc_train = roc_auc_score(y_train, pipe.predict_proba(X_train)[:, 1])

    cv_mean = cv_std = np.nan
    if do_cv:
        cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
        scores = cross_val_score(clone(pipe), X_train, y_train, cv=cv, scoring="roc_auc")
        cv_mean, cv_std = scores.mean(), scores.std()
    return auc_test, auc_train, cv_mean, cv_std, fit_s


def main():
    parser = argparse.ArgumentParser(description="Quét số thành phần PCA")
    parser.add_argument("--min", type=int, default=5, help="D nhỏ nhất (mặc định 5)")
    parser.add_argument("--max", type=int, default=len(FEATURES), help="D lớn nhất (mặc định 13)")
    parser.add_argument("--models", nargs="+", default=MODEL_NAMES, choices=MODEL_NAMES,
                        help='ví dụ: --models XGBoost "Random Forest"')
    parser.add_argument("--cv", action="store_true", help="thêm AUC CV 5-fold trên train (chậm hơn)")
    args = parser.parse_args()

    if not 1 <= args.min <= args.max <= len(FEATURES):
        raise SystemExit(f"Cần 1 <= --min <= --max <= {len(FEATURES)}")

    X_train, X_test, y_train, y_test = get_train_test_data()
    spw = (y_train == 0).sum() / (y_train == 1).sum()
    print(f"Train: {len(X_train)} | Test: {len(X_test)} | Quét D = {args.min}..{args.max} | "
          f"Mô hình: {', '.join(args.models)} | CV: {'có' if args.cv else 'không'}")

    # % phương sai giữ lại theo D (PCA fit trên train đã chuẩn hóa)
    Xs = StandardScaler().fit_transform(X_train)
    cum = np.cumsum(PCA(n_components=None, random_state=42).fit(Xs).explained_variance_ratio_) * 100

    rows = []
    for m in args.models:
        print(f"\n=== {m} ===")
        a, a_tr, cvm, cvs, t = run_one(m, False, None, X_train, X_test, y_train, y_test, spw, args.cv)
        rows.append({"Mô hình": m, "Đặc trưng": "13 gốc (đối chứng)", "D": len(FEATURES),
                     "% phương sai giữ": 100.0, "AUC test": a, "AUC train": a_tr,
                     "AUC CV": cvm, "Độ lệch CV": cvs, "Thời gian (giây)": t})
        print(f"  13 gốc (đối chứng): AUC test = {a:.4f}")
        base_auc = a

        for d in range(args.min, args.max + 1):
            a, a_tr, cvm, cvs, t = run_one(m, True, d, X_train, X_test, y_train, y_test, spw, args.cv)
            rows.append({"Mô hình": m, "Đặc trưng": f"PCA {d}", "D": d,
                         "% phương sai giữ": cum[d - 1], "AUC test": a, "AUC train": a_tr,
                         "AUC CV": cvm, "Độ lệch CV": cvs, "Thời gian (giây)": t})
            print(f"  D = {d:>2}: giữ {cum[d - 1]:5.1f}% phương sai | AUC test = {a:.4f} "
                  f"({a - base_auc:+.4f} so với 13 gốc) | AUC train = {a_tr:.4f}")

    res = pd.DataFrame(rows)

    # ---- Bảng tóm tắt gọn: AUC test theo D ----
    pca_rows = res[res["Đặc trưng"] != "13 gốc (đối chứng)"]
    pivot = pca_rows.pivot(index="D", columns="Mô hình", values="AUC test")[args.models]
    pivot.insert(0, "% phương sai", [cum[d - 1] for d in pivot.index])
    base = res[res["Đặc trưng"] == "13 gốc (đối chứng)"].set_index("Mô hình")["AUC test"]
    print("\n" + "=" * 70)
    print("AUC TEST THEO SỐ THÀNH PHẦN D (dòng '13 gốc' bên dưới = không PCA)")
    print("=" * 70)
    print(pivot.round(4).to_string())
    print("13 gốc :  " + "  ".join(f"{m}: {base[m]:.4f}" for m in args.models))

    os.makedirs(CHART_DIR, exist_ok=True)
    res.round(4).to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    print(f"\n✅ Đã lưu bảng kết quả tại: {CSV_PATH}")

    # ---- Biểu đồ ----
    fig, ax = plt.subplots(figsize=(8.5, 5.5))
    for m in args.models:
        sub = pca_rows[pca_rows["Mô hình"] == m].sort_values("D")
        ax.plot(sub["D"], sub["AUC test"], marker="o", color=COLORS[m], label=f"{m} (PCA)")
        ax.axhline(base[m], color=COLORS[m], linestyle="--", alpha=0.6, linewidth=1)
    ax.set_xlabel("Số thành phần PCA (D)")
    ax.set_ylabel("AUC-ROC trên tập test")
    ax.set_title("AUC theo số thành phần PCA\n(đường nét đứt ngang = cùng mô hình với 13 đặc trưng gốc)")
    ax.set_xticks(range(args.min, args.max + 1))
    ax.legend()
    plt.tight_layout()
    plt.savefig(PNG_PATH, dpi=150)
    plt.close()
    print(f"✅ Đã lưu biểu đồ tại: {PNG_PATH}")
    print("\nXONG. Gửi lại cho tôi nội dung in ra ở Terminal + file pca_sweep.csv.")


if __name__ == "__main__":
    main()