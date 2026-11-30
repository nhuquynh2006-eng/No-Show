"""
So sánh 3 mô hình × 2 bộ đặc trưng (13 đặc trưng gốc  vs  PCA 10 thành phần).

    Logistic Regression | Random Forest | XGBoost
    x
    13 đặc trưng gốc    | PCA 10 thành phần

CÁCH CHẠY (từ thư mục backend, đã bật .venv):
    python -m app.ml.compare_models
    python -m app.ml.compare_models --no-cv        # bỏ cross-validation cho chạy nhanh hơn
    python -m app.ml.compare_models --components 8 # thử số thành phần PCA khác

FILE NÀY ĐỘC LẬP: KHÔNG ghi đè model_v1.pkl / model_v1_raw.pkl, KHÔNG đụng đến train.py,
nên ứng dụng đang chạy không bị ảnh hưởng. Chỉ tạo thêm biểu đồ + file CSV trong app/ml/charts/.

NGUYÊN TẮC CÔNG BẰNG:
- Dùng đúng get_train_test_data() của train.py (80/20, stratify, random_state=42):
  cùng tập test với kết quả cũ (AUC XGBoost 0,7431), số mới so sánh trực tiếp được.
- Cross-validation CHỈ chạy trên tập train (giống train.py).
- PCA nằm TRONG Pipeline (StandardScaler -> PCA -> mô hình), nên khi CV / hiệu chỉnh,
  PCA chỉ được fit trên phần train của từng fold, không nhìn thấy dữ liệu test.
- Brier / Log-loss đo trên bản ĐÃ HIỆU CHỈNH isotonic (cv=5, học trên train) cho cả 6 tổ hợp,
  để so sánh công bằng độ chính xác của GIÁ TRỊ xác suất.
"""
import os
import time
import argparse

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")  # chỉ lưu ảnh ra file, không mở cửa sổ
import matplotlib.pyplot as plt

from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.decomposition import PCA
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    roc_auc_score, roc_curve, brier_score_loss, log_loss,
    precision_score, recall_score, f1_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from app.ml.train import FEATURES, get_train_test_data

CHART_DIR = "app/ml/charts"
CSV_PATH = f"{CHART_DIR}/model_comparison.csv"

MODEL_NAMES = ["Logistic Regression", "Random Forest", "XGBoost"]

# Siêu tham số: chọn theo giá trị thường dùng, CHƯA tinh chỉnh có hệ thống (giống train.py).
RF_PARAMS = dict(
    n_estimators=300,
    max_depth=12,            # giới hạn độ sâu + lá tối thiểu để RF không "học thuộc" dữ liệu train
    min_samples_leaf=20,
    max_features="sqrt",
    class_weight="balanced_subsample",
    n_jobs=-1,
    random_state=42,
)
XGB_PARAMS = dict(
    n_estimators=300,
    max_depth=6,
    learning_rate=0.05,
    eval_metric="logloss",
    random_state=42,
)
COLORS = {"Logistic Regression": "#6b7280", "Random Forest": "#16a34a", "XGBoost": "#2563eb"}


def _make_calibrated(estimator, method="isotonic", cv=5):
    """sklearn >= 1.2 dùng `estimator=`, bản cũ dùng `base_estimator=` (giống train.py)."""
    try:
        return CalibratedClassifierCV(estimator=estimator, method=method, cv=cv)
    except TypeError:
        return CalibratedClassifierCV(base_estimator=estimator, method=method, cv=cv)


def build_pipeline(model_name, use_pca, n_components, scale_pos_weight):
    """
    - Logistic Regression: luôn có StandardScaler (nhạy thang đo).
    - Random Forest / XGBoost: bản 13 đặc trưng KHÔNG chuẩn hóa (cây không nhạy thang đo).
    - Bản PCA: luôn StandardScaler -> PCA (PCA nhạy thang đo nên bắt buộc chuẩn hóa trước).
    """
    steps = []
    if model_name == "Logistic Regression" or use_pca:
        steps.append(("scaler", StandardScaler()))
    if use_pca:
        steps.append(("pca", PCA(n_components=n_components, random_state=42)))

    if model_name == "Logistic Regression":
        est = LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42)
    elif model_name == "Random Forest":
        est = RandomForestClassifier(**RF_PARAMS)
    else:
        est = XGBClassifier(scale_pos_weight=scale_pos_weight, **XGB_PARAMS)

    steps.append(("model", est))
    return Pipeline(steps)


def evaluate_one(model_name, use_pca, n_components, X_train, X_test, y_train, y_test,
                 scale_pos_weight, do_cv, threshold):
    variant = f"PCA {n_components}" if use_pca else "13 đặc trưng"
    tag = f"{model_name} | {variant}"
    print(f"\n>>> Đang chạy: {tag}")

    pipe = build_pipeline(model_name, use_pca, n_components, scale_pos_weight)

    # 1) Huấn luyện + AUC trên test / train
    t0 = time.perf_counter()
    pipe.fit(X_train, y_train)
    fit_seconds = time.perf_counter() - t0

    proba_test_raw = pipe.predict_proba(X_test)[:, 1]
    proba_train_raw = pipe.predict_proba(X_train)[:, 1]
    auc_test = roc_auc_score(y_test, proba_test_raw)
    auc_train = roc_auc_score(y_train, proba_train_raw)
    fpr, tpr, _ = roc_curve(y_test, proba_test_raw)

    # 2) Cross-validation 5-fold CHỈ trên tập train
    cv_mean = cv_std = np.nan
    if do_cv:
        cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
        scores = cross_val_score(clone(pipe), X_train, y_train, cv=cv, scoring="roc_auc")
        cv_mean, cv_std = scores.mean(), scores.std()

    # 3) Hiệu chỉnh isotonic (học trên train) -> Brier / Log-loss / chỉ số tại ngưỡng vận hành
    calibrated = _make_calibrated(clone(pipe), method="isotonic", cv=5)
    calibrated.fit(X_train, y_train)
    proba_cal = calibrated.predict_proba(X_test)[:, 1]
    proba_cal_clipped = np.clip(proba_cal, 1e-6, 1 - 1e-6)  # isotonic có thể ra đúng 0 hoặc 1

    flagged = proba_cal >= threshold
    y_pred = flagged.astype(int)

    row = {
        "Mô hình": model_name,
        "Đặc trưng": variant,
        "AUC test": auc_test,
        "AUC train": auc_train,
        "Chênh lệch train-test": auc_train - auc_test,
        "AUC CV 5-fold (train)": cv_mean,
        "Độ lệch CV": cv_std,
        "Brier (hiệu chỉnh)": brier_score_loss(y_test, proba_cal),
        "Log-loss (hiệu chỉnh)": log_loss(y_test, proba_cal_clipped),
        f"Precision @{threshold:.2f}": precision_score(y_test, y_pred, zero_division=0),
        f"Recall @{threshold:.2f}": recall_score(y_test, y_pred, zero_division=0),
        f"F1 @{threshold:.2f}": f1_score(y_test, y_pred, zero_division=0),
        f"% lịch bị gắn cờ @{threshold:.2f}": flagged.mean() * 100,
        "Thời gian huấn luyện (giây)": fit_seconds,
    }
    print(f"    AUC test = {auc_test:.4f} | AUC train = {auc_train:.4f} | "
          f"Brier = {row['Brier (hiệu chỉnh)']:.4f} | fit = {fit_seconds:.1f}s")
    return row, (tag, model_name, use_pca, fpr, tpr, auc_test)


def pca_report(X_train, n_components):
    """Phương sai PCA giữ lại + thành phần chính được tạo từ những cột nào."""
    scaler = StandardScaler().fit(X_train)
    Xs = scaler.transform(X_train)
    pca_full = PCA(n_components=None, random_state=42).fit(Xs)
    ratio = pca_full.explained_variance_ratio_
    cum = np.cumsum(ratio)

    print("\n" + "=" * 70)
    print(f"PCA: giữ {n_components}/{len(FEATURES)} thành phần -> giữ lại {cum[n_components - 1] * 100:.2f}% phương sai")
    print(f"     (bỏ đi {100 - cum[n_components - 1] * 100:.2f}% phương sai)")
    print("Phương sai từng thành phần (%):")
    print("  " + " | ".join(f"PC{i + 1}:{r * 100:.1f}" for i, r in enumerate(ratio)))
    print("Phương sai tích lũy (%):")
    print("  " + " | ".join(f"PC{i + 1}:{c * 100:.1f}" for i, c in enumerate(cum)))

    print("\nBa thành phần đầu được tạo chủ yếu từ các cột nào (hệ số |loading| lớn nhất):")
    for k in range(3):
        load = pd.Series(pca_full.components_[k], index=FEATURES)
        top = load.reindex(load.abs().sort_values(ascending=False).index).head(3)
        print(f"  PC{k + 1}: " + ", ".join(f"{n} ({v:+.2f})" for n, v in top.items()))
    print("  -> Mỗi thành phần là tổ hợp trộn của nhiều cột, nên SHAP / feature importance")
    print("     theo TÊN CỘT không còn ý nghĩa trực tiếp sau khi dùng PCA.")

    os.makedirs(CHART_DIR, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 5))
    x = np.arange(1, len(ratio) + 1)
    ax.bar(x, ratio * 100, color="#93c5fd", label="Từng thành phần")
    ax.plot(x, cum * 100, marker="o", color="#dc2626", label="Tích lũy")
    ax.axvline(n_components + 0.5, linestyle="--", color="gray")
    ax.text(n_components + 0.6, 5, f"giữ {n_components} TP\n= {cum[n_components - 1] * 100:.1f}%", fontsize=9)
    ax.set_xlabel("Thành phần chính (PC)")
    ax.set_ylabel("% phương sai giải thích")
    ax.set_title("PCA — phương sai giải thích theo số thành phần")
    ax.set_xticks(x)
    ax.legend(loc="center right")
    plt.tight_layout()
    path = f"{CHART_DIR}/compare_pca_variance.png"
    plt.savefig(path, dpi=150)
    plt.close()
    print(f"✅ Đã lưu biểu đồ phương sai PCA tại: {path}")
    return cum[n_components - 1]


def plot_roc(curves):
    fig, ax = plt.subplots(figsize=(7.5, 6.5))
    for tag, model_name, use_pca, fpr, tpr, a in curves:
        ax.plot(fpr, tpr, color=COLORS[model_name], linestyle="--" if use_pca else "-",
                label=f"{tag}  (AUC = {a:.3f})")
    ax.plot([0, 1], [0, 1], linestyle=":", color="black", label="Đoán mò (0,5)")
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title("ROC — 3 mô hình × (13 đặc trưng | PCA)\nnét liền = 13 đặc trưng, nét đứt = PCA")
    ax.legend(fontsize=8, loc="lower right")
    plt.tight_layout()
    path = f"{CHART_DIR}/compare_roc.png"
    plt.savefig(path, dpi=150)
    plt.close()
    print(f"✅ Đã lưu ROC chồng nhau tại: {path}")


def plot_bars(results, threshold):
    metrics = [
        ("AUC test", "AUC-ROC (test) — CAO hơn = tốt hơn"),
        ("Brier (hiệu chỉnh)", "Brier Score — THẤP hơn = tốt hơn"),
        (f"F1 @{threshold:.2f}", f"F1 tại ngưỡng {threshold:.2f} — CAO hơn = tốt hơn"),
    ]
    variants = list(results["Đặc trưng"].unique())
    fig, axes = plt.subplots(1, 3, figsize=(16, 5))
    width = 0.38
    x = np.arange(len(MODEL_NAMES))
    for ax, (col, title) in zip(axes, metrics):
        for i, variant in enumerate(variants):
            vals = []
            for m in MODEL_NAMES:
                sel = results[(results["Mô hình"] == m) & (results["Đặc trưng"] == variant)]
                vals.append(sel[col].iloc[0])
            bars = ax.bar(x + (i - 0.5) * width, vals, width, label=variant,
                          color="#2563eb" if i == 0 else "#f59e0b")
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.3f}", ha="center", va="bottom", fontsize=8)
        ax.set_xticks(x)
        ax.set_xticklabels(["Logistic\nRegression", "Random\nForest", "XGBoost"])
        ax.set_title(title, fontsize=10)
        lo = results[col].min()
        hi = results[col].max()
        pad = (hi - lo) * 0.5 + 0.01
        ax.set_ylim(max(0, lo - pad), hi + pad)  # cắt trục để thấy rõ khác biệt nhỏ (xem số trên cột)
        ax.legend(fontsize=8)
    plt.suptitle("So sánh 3 mô hình: 13 đặc trưng gốc vs PCA", fontsize=12)
    plt.tight_layout()
    path = f"{CHART_DIR}/compare_bars.png"
    plt.savefig(path, dpi=150)
    plt.close()
    print(f"✅ Đã lưu biểu đồ cột so sánh tại: {path}")


def print_summary(results, n_components, threshold):
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)

    print("\n" + "=" * 70)
    print("BẢNG TỔNG HỢP (sắp theo AUC test giảm dần)")
    print("=" * 70)
    show = results.sort_values("AUC test", ascending=False).round(4)
    print(show.to_string(index=False))

    print("\n" + "=" * 70)
    print(f"ẢNH HƯỞNG CỦA PCA {n_components} so với 13 đặc trưng gốc (cùng mô hình)")
    print("=" * 70)
    print(f"{'Mô hình':<22}{'ΔAUC test':>12}{'ΔBrier':>12}{'ΔLog-loss':>12}{'ΔF1':>10}{'Δ thời gian (s)':>18}")
    f1_col = f"F1 @{threshold:.2f}"
    for m in MODEL_NAMES:
        base = results[(results["Mô hình"] == m) & (results["Đặc trưng"] == "13 đặc trưng")].iloc[0]
        pca = results[(results["Mô hình"] == m) & (results["Đặc trưng"] == f"PCA {n_components}")].iloc[0]
        print(f"{m:<22}"
              f"{pca['AUC test'] - base['AUC test']:>+12.4f}"
              f"{pca['Brier (hiệu chỉnh)'] - base['Brier (hiệu chỉnh)']:>+12.4f}"
              f"{pca['Log-loss (hiệu chỉnh)'] - base['Log-loss (hiệu chỉnh)']:>+12.4f}"
              f"{pca[f1_col] - base[f1_col]:>+10.4f}"
              f"{pca['Thời gian huấn luyện (giây)'] - base['Thời gian huấn luyện (giây)']:>+18.1f}")
    print("Cách đọc: ΔAUC > 0 hoặc ΔBrier < 0 nghĩa là PCA TỐT HƠN; ngược lại là PCA kém hơn.")

    best = results.sort_values("AUC test", ascending=False).iloc[0]
    print(f"\n-> Tổ hợp AUC test cao nhất: {best['Mô hình']} | {best['Đặc trưng']} (AUC = {best['AUC test']:.4f})")
    best_b = results.sort_values("Brier (hiệu chỉnh)").iloc[0]
    print(f"-> Tổ hợp Brier thấp nhất:   {best_b['Mô hình']} | {best_b['Đặc trưng']} (Brier = {best_b['Brier (hiệu chỉnh)']:.4f})")
    print("\nLƯU Ý: nếu hai tổ hợp chênh nhau rất ít (cỡ vài phần nghìn AUC, gần bằng độ lệch CV),")
    print("không nên kết luận bên nào 'hơn' - chỉ nên nói là tương đương.")


def main():
    parser = argparse.ArgumentParser(description="So sánh 3 mô hình x (13 đặc trưng | PCA)")
    parser.add_argument("--components", type=int, default=10, help="số thành phần PCA (mặc định 10)")
    parser.add_argument("--threshold", type=float, default=0.30, help="ngưỡng vận hành (mặc định 0,30)")
    parser.add_argument("--no-cv", action="store_true", help="bỏ cross-validation để chạy nhanh hơn")
    args = parser.parse_args()

    if not 1 <= args.components < len(FEATURES):
        raise SystemExit(f"--components phải từ 1 đến {len(FEATURES) - 1}")

    X_train, X_test, y_train, y_test = get_train_test_data()
    scale_pos_weight = (y_train == 0).sum() / (y_train == 1).sum()
    print(f"Train: {len(X_train)} dòng | Test: {len(X_test)} dòng | "
          f"Tỉ lệ bỏ hẹn train: {y_train.mean() * 100:.2f}% | test: {y_test.mean() * 100:.2f}%")
    print("Chạy 6 tổ hợp (mỗi tổ hợp gồm: huấn luyện, CV 5-fold, hiệu chỉnh isotonic 5-fold).")
    print("Random Forest có thể mất vài phút mỗi tổ hợp - bình thường.")

    os.makedirs(CHART_DIR, exist_ok=True)

    rows, curves = [], []
    for use_pca in (False, True):
        for m in MODEL_NAMES:
            row, curve = evaluate_one(
                m, use_pca, args.components, X_train, X_test, y_train, y_test,
                scale_pos_weight, do_cv=not args.no_cv, threshold=args.threshold,
            )
            rows.append(row)
            curves.append(curve)

    results = pd.DataFrame(rows)

    pca_report(X_train, args.components)
    print_summary(results, args.components, args.threshold)

    results.round(4).to_csv(CSV_PATH, index=False, encoding="utf-8-sig")  # utf-8-sig để Excel đọc đúng tiếng Việt
    print(f"\n✅ Đã lưu bảng kết quả tại: {CSV_PATH}")
    plot_roc(curves)
    plot_bars(results, args.threshold)
    print("\nXONG. Gửi lại cho tôi toàn bộ nội dung in ra ở Terminal + file model_comparison.csv.")


if __name__ == "__main__":
    main()