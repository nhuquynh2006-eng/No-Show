import os
import pandas as pd
from sklearn.model_selection import train_test_split, cross_val_score, StratifiedKFold
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import (
    classification_report, roc_auc_score, confusion_matrix,
    roc_curve, precision_recall_curve, auc, brier_score_loss,
)
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from xgboost import XGBClassifier
import matplotlib.pyplot as plt
import seaborn as sns
import shap
import joblib

from app.ml.feature_engineering import load_and_engineer_features

FEATURES = [
    "lead_time_hours", "hour_of_day", "day_of_week",
    "past_no_show_count", "is_first_visit", "gender_encoded",
    "Age", "SMS_received", "Scholarship", "Hipertension",
    "Diabetes", "Alcoholism", "Handcap",
]


def get_train_test_data():
    """
    Chia train/test DUY NHẤT một chỗ (cùng random_state=42), để train_xgboost(), calibrate_model()
    và bước đo ngưỡng vận hành thật luôn dùng đúng cùng 1 tập X_test — tránh tình trạng X_test
    "chưa từng thấy" ở chỗ này lại vô tình lẫn vào tập train ở chỗ khác.
    """
    df = load_and_engineer_features()
    X = df[FEATURES]
    y = df["target"]
    return train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)


def train_baseline():
    """Model baseline: Logistic Regression, dùng để so sánh đối chứng."""
    X_train, X_test, y_train, y_test = get_train_test_data()

    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    model = LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42)
    model.fit(X_train_scaled, y_train)

    y_pred = model.predict(X_test_scaled)
    y_proba = model.predict_proba(X_test_scaled)[:, 1]

    print("=== BASELINE: Logistic Regression ===")
    print(classification_report(y_test, y_pred, target_names=["Showed", "No-show"]))
    print("AUC-ROC:", round(roc_auc_score(y_test, y_proba), 4))

    return model, scaler


def evaluate_with_cross_validation(model, X, y, model_name="Model"):
    """
    Cross-validation 5-fold: đánh giá model qua 5 lần chia dữ liệu khác nhau
    để chứng minh kết quả ổn định, không phải do may mắn ở 1 cách chia cụ thể.
    """
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(model, X, y, cv=cv, scoring="roc_auc")

    print(f"\n=== Cross-Validation (5-fold) — {model_name} ===")
    print(f"AUC từng fold: {[round(s, 4) for s in scores]}")
    print(f"AUC trung bình: {scores.mean():.4f} (+/- {scores.std():.4f})")

    return scores


def plot_evaluation_charts(model, X_test, y_test, model_name="Model"):
    """Vẽ Confusion Matrix, ROC Curve, Precision-Recall Curve."""
    os.makedirs("app/ml/charts", exist_ok=True)

    y_pred = model.predict(X_test)
    y_proba = model.predict_proba(X_test)[:, 1]

    fig, axes = plt.subplots(1, 3, figsize=(18, 5))

    cm = confusion_matrix(y_test, y_pred)
    sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", ax=axes[0],
                xticklabels=["Showed", "No-show"], yticklabels=["Showed", "No-show"])
    axes[0].set_title(f"Confusion Matrix — {model_name}")
    axes[0].set_xlabel("Dự đoán")
    axes[0].set_ylabel("Thực tế")

    fpr, tpr, _ = roc_curve(y_test, y_proba)
    roc_auc = auc(fpr, tpr)
    axes[1].plot(fpr, tpr, label=f"AUC = {roc_auc:.3f}", color="#2563eb")
    axes[1].plot([0, 1], [0, 1], linestyle="--", color="gray")
    axes[1].set_title(f"ROC Curve — {model_name}")
    axes[1].set_xlabel("False Positive Rate")
    axes[1].set_ylabel("True Positive Rate")
    axes[1].legend()

    precision, recall, _ = precision_recall_curve(y_test, y_proba)
    axes[2].plot(recall, precision, color="#dc2626")
    axes[2].set_title(f"Precision-Recall Curve — {model_name}")
    axes[2].set_xlabel("Recall")
    axes[2].set_ylabel("Precision")

    plt.tight_layout()
    save_path = f"app/ml/charts/{model_name.replace(' ', '_')}_evaluation.png"
    plt.savefig(save_path, dpi=150)
    print(f"✅ Đã lưu biểu đồ tại: {save_path}")
    plt.close()


def plot_shap_analysis(model, X_test, model_name="Model"):
    """
    SHAP (SHapley Additive exPlanations): giải thích mức độ đóng góp
    của từng feature vào TỪNG dự đoán cụ thể, không chỉ tổng quát
    như feature_importances_ thông thường.

    LƯU Ý: luôn chạy SHAP trên model XGBoost GỐC (chưa hiệu chỉnh), vì shap.TreeExplainer
    cần đọc trực tiếp cấu trúc cây của XGBoost — model đã hiệu chỉnh (CalibratedClassifierCV)
    chỉ là một lớp bọc thống kê bên ngoài, không phải cây quyết định, TreeExplainer sẽ không
    chạy được trên nó.
    """
    os.makedirs("app/ml/charts", exist_ok=True)

    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X_test)

    plt.figure()
    shap.summary_plot(shap_values, X_test, show=False)
    plt.tight_layout()
    save_path = f"app/ml/charts/{model_name.replace(' ', '_')}_shap_summary.png"
    plt.savefig(save_path, dpi=150, bbox_inches="tight")
    print(f"✅ Đã lưu SHAP summary tại: {save_path}")
    plt.close()


def train_xgboost():
    """Model chính: XGBoost, kèm đầy đủ đánh giá (charts, cross-validation, SHAP)."""
    X_train, X_test, y_train, y_test = get_train_test_data()

    scale_pos_weight = (y_train == 0).sum() / (y_train == 1).sum()

    model = XGBClassifier(
        n_estimators=300,
        max_depth=6,
        learning_rate=0.05,
        scale_pos_weight=scale_pos_weight,
        eval_metric="logloss",
        random_state=42,
    )
    model.fit(X_train, y_train)

    y_pred = model.predict(X_test)
    y_proba = model.predict_proba(X_test)[:, 1]

    print("\n=== XGBoost ===")
    print(classification_report(y_test, y_pred, target_names=["Showed", "No-show"]))
    print("AUC-ROC:", round(roc_auc_score(y_test, y_proba), 4))

    importance = pd.Series(model.feature_importances_, index=FEATURES).sort_values(ascending=False)
    print("\nFeature importance:")
    print(importance)

    plot_evaluation_charts(model, X_test, y_test, model_name="XGBoost")
    # QUAN TRỌNG: chỉ chạy cross-validation trên X_train, y_train — KHÔNG dùng toàn bộ dữ liệu.
    # Nếu chạy CV trên toàn bộ (gồm cả X_test), một số fold của CV sẽ vô tình "nhìn thấy" đúng
    # những dòng dữ liệu đã được giữ riêng làm X_test ở trên, khiến AUC test set và AUC CV không
    # còn tách bạch đúng phương pháp (X_test không còn thật sự là "dữ liệu chưa từng thấy").
    evaluate_with_cross_validation(model, X_train, y_train, model_name="XGBoost")
    plot_shap_analysis(model, X_test, model_name="XGBoost")

    return model


def _make_calibrated_classifier(base_estimator, method="isotonic", cv=5):
    """
    CalibratedClassifierCV đổi tên tham số giữa các phiên bản sklearn:
    bản mới (>=1.2) dùng `estimator=`, bản cũ hơn dùng `base_estimator=`.
    Thử `estimator=` trước, nếu môi trường đang cài sklearn cũ hơn thì rơi xuống `base_estimator=`.
    """
    try:
        return CalibratedClassifierCV(estimator=base_estimator, method=method, cv=cv)
    except TypeError:
        return CalibratedClassifierCV(base_estimator=base_estimator, method=method, cv=cv)


def calibrate_model(raw_model, model_name="XGBoost"):
    """
    Hiệu chỉnh xác suất (probability calibration) cho model đã train.

    TẠI SAO CẦN BƯỚC NÀY: XGBoost (và hầu hết mô hình dựa trên cây quyết định) cho ra ĐIỂM SỐ
    XẾP HẠNG tốt — phân biệt được ai rủi ro cao hơn ai — nhưng điểm số đó KHÔNG CHẮC LÀ MỘT XÁC
    SUẤT ĐÚNG NGHĨA. Ví dụ mô hình có thể luôn cho nhóm rủi ro cao nhất điểm ~0.9, dù tỉ lệ
    không đến THẬT của nhóm đó chỉ là 60%. Điều này quan trọng với đồ án vì công thức tối ưu
    overbooking (critical fractile, xem app/ml/overbook_logic.py) dùng risk_score NHƯ MỘT XÁC
    SUẤT THẬT để so với ngưỡng quyết định — risk_score lệch thì quyết định overbook cũng lệch.

    CÁCH LÀM: CalibratedClassifierCV (sklearn) với Isotonic Regression, tự huấn luyện lại theo
    5-fold cross-validation NGAY TRÊN TẬP TRAIN — không đụng đến X_test nên không rò rỉ dữ liệu.
    Đánh giá hiệu quả bằng Brier score (thấp hơn = tốt hơn) và reliability diagram trên X_test,
    tập dữ liệu hoàn toàn "sạch" mà cả model gốc và bộ hiệu chỉnh chưa từng nhìn thấy.

    Trả về: (model ĐÃ HIỆU CHỈNH, X_test, y_test) — model để lưu và dùng thật trong ứng dụng
    (predict_proba của nó chính là risk_score hiển thị trên Dashboard và dùng trong overbook_logic).
    X_test, y_test trả kèm để bước đo ngưỡng vận hành thật (evaluate_at_operating_thresholds)
    dùng lại đúng tập test này, không cần tính lại lần nữa.
    """
    # Giống hệt tập train/test dùng để huấn luyện & đánh giá model gốc ở train_xgboost()
    # (cùng get_train_test_data(), cùng random_state=42) — đảm bảo X_test dưới đây là tập dữ
    # liệu "sạch" y hệt, không lẫn với dữ liệu đã dùng để hiệu chỉnh.
    X_train, X_test, y_train, y_test = get_train_test_data()

    scale_pos_weight = (y_train == 0).sum() / (y_train == 1).sum()
    base_estimator = XGBClassifier(
        n_estimators=300,
        max_depth=6,
        learning_rate=0.05,
        scale_pos_weight=scale_pos_weight,
        eval_metric="logloss",
        random_state=42,
    )  # cùng cấu hình với model gốc; CalibratedClassifierCV sẽ tự fit lại theo 5-fold nội bộ

    calibrated_model = _make_calibrated_classifier(base_estimator, method="isotonic", cv=5)
    calibrated_model.fit(X_train, y_train)

    proba_raw = raw_model.predict_proba(X_test)[:, 1]
    proba_calibrated = calibrated_model.predict_proba(X_test)[:, 1]

    brier_raw = brier_score_loss(y_test, proba_raw)
    brier_calibrated = brier_score_loss(y_test, proba_calibrated)

    print(f"\n=== Hiệu chỉnh xác suất (Calibration) — {model_name} ===")
    print(f"Brier score TRƯỚC khi hiệu chỉnh: {brier_raw:.4f}  (càng thấp càng tốt)")
    print(f"Brier score SAU khi hiệu chỉnh:   {brier_calibrated:.4f}")
    if brier_calibrated < brier_raw:
        improve_pct = (brier_raw - brier_calibrated) / brier_raw * 100
        print(f"-> Cải thiện {improve_pct:.1f}%. risk_score bây giờ phản ánh đúng xác suất thật hơn,")
        print("   nên công thức overbook (critical fractile) đưa ra quyết định đáng tin hơn.")
    else:
        print("-> Không cải thiện so với model gốc trên tập test này.")
        print("   Có thể do dữ liệu ít hoặc model gốc đã khá cân bằng; kiểm tra lại reliability diagram.")

    plot_calibration_curve(y_test, proba_raw, proba_calibrated, model_name=model_name)

    return calibrated_model, X_test, y_test


def evaluate_at_operating_thresholds(calibrated_model, X_test, y_test, model_name="XGBoost (đã hiệu chỉnh)"):
    """
    Đo precision/recall/F1/confusion matrix của model ĐÃ HIỆU CHỈNH, tại đúng các ngưỡng
    THẬT SỰ được dùng trong ứng dụng — khác với bảng classification_report ở train_xgboost()
    (đo model GỐC, ở ngưỡng mặc định 0.5 của sklearn, không phải model app đang chạy thật).

    Ứng dụng phân loại rủi ro thành 3 mức bằng 2 ngưỡng cố định (xem app/main.py, risk_level):
        risk_score < 0.3          -> "thấp"    (low)
        0.3 <= risk_score < 0.6   -> "trung bình" (medium)
        risk_score >= 0.6         -> "cao"     (high — dùng để gợi ý overbook / nhắc lịch gấp)
    Nên đo hiệu năng đúng tại 0.3 và 0.6, không chỉ dựa vào ngưỡng 0.5 mặc định.
    """
    proba = calibrated_model.predict_proba(X_test)[:, 1]

    print(f"\n=== Precision/Recall của model ĐÃ HIỆU CHỈNH tại các ngưỡng THẬT app đang dùng — {model_name} ===")
    print("(So sánh với bảng classification_report ở phần XGBoost phía trên: đó là model GỐC, ngưỡng 0.5)")

    for t in (0.3, 0.5, 0.6):
        y_pred = (proba >= t).astype(int)
        report = classification_report(
            y_test, y_pred, target_names=["Showed", "No-show"],
            output_dict=True, zero_division=0,
        )
        cm = confusion_matrix(y_test, y_pred)
        tag = " (mốc app dùng)" if t in (0.3, 0.6) else " (mốc mặc định, để so sánh)"
        print(f"\n-- Ngưỡng {t}{tag} --")
        print(
            f"Precision (No-show): {report['No-show']['precision']:.3f}  |  "
            f"Recall (No-show): {report['No-show']['recall']:.3f}  |  "
            f"F1: {report['No-show']['f1-score']:.3f}"
        )
        print(f"Confusion matrix [[TN, FP], [FN, TP]]:\n{cm}")


def suggest_risk_thresholds(calibrated_model, X_test, y_test, model_name="XGBoost (đã hiệu chỉnh)"):
    """
    Sau khi hiệu chỉnh, điểm số trung thực hơn nhưng cũng THẤP HƠN nhiều so với model gốc (model
    gốc "phóng đại" điểm). Ngưỡng cố định 0.3/0.6 chọn theo cảm tính từ thời model gốc rất có thể
    không còn hợp lý — quét nhiều mức để CHỌN LẠI ngưỡng dựa trên dữ liệu thật, không đoán bừa.

    Đọc bảng in ra: chọn ngưỡng "cao" là mức mà recall không quá thấp (nếu recall gần 0 thì gần
    như không ai được gắn cờ, tính năng vô dụng) và tỉ lệ bị gắn cờ không quá cao (nếu gần 100%
    thì gắn cờ ai cũng như nhau, không còn phân biệt được). Thường nên nhắm recall khoảng 0.4-0.6
    cho ngưỡng "cao" (bắt được nhiều ca bỏ hẹn thật, nhưng không gắn cờ toàn bộ danh sách).
    """
    proba = calibrated_model.predict_proba(X_test)[:, 1]
    y_arr = y_test.to_numpy() if hasattr(y_test, "to_numpy") else y_test

    print(f"\n=== Quét ngưỡng để CHỌN LẠI mốc phân loại rủi ro — {model_name} ===")
    print(f"{'Ngưỡng':>8} | {'% bị gắn cờ':>12} | {'Recall':>8} | {'Precision':>10}")
    print("-" * 48)
    for t in [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7, 0.8]:
        flagged = proba >= t
        pct_flagged = flagged.mean() * 100
        tp = int(((flagged == 1) & (y_arr == 1)).sum())
        fp = int(((flagged == 1) & (y_arr == 0)).sum())
        fn = int(((flagged == 0) & (y_arr == 1)).sum())
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        print(f"{t:>8.2f} | {pct_flagged:>11.1f}% | {recall:>8.3f} | {precision:>10.3f}")

    print(
        "\nGợi ý cách đọc: cột 'Recall' là % ca bỏ hẹn thật được bắt đúng ở ngưỡng đó — càng cao"
        "\ncàng ít bị bỏ sót. Cột '% bị gắn cờ' là % TỔNG SỐ lịch hẹn rơi vào mức 'cao' — càng cao"
        "\ncàng nhiều việc cho lễ tân, nhưng độ chính xác (Precision) thường giảm theo."
    )


def plot_calibration_curve(y_test, proba_raw, proba_calibrated, model_name="Model"):
    """
    Reliability diagram: chia các dự đoán thành 10 nhóm theo xác suất dự đoán, so sánh xác suất
    dự đoán trung bình với tỉ lệ KHÔNG ĐẾN THẬT trong mỗi nhóm. Đường nét đứt là "hiệu chỉnh hoàn
    hảo" — model tốt sẽ có đường của mình nằm sát đường đó; càng lệch xa nghĩa là model càng
    "quá tự tin" (điểm cao hơn xác suất thật) hoặc "thiếu tự tin" (điểm thấp hơn xác suất thật).
    """
    os.makedirs("app/ml/charts", exist_ok=True)

    frac_raw, mean_raw = calibration_curve(y_test, proba_raw, n_bins=10, strategy="quantile")
    frac_cal, mean_cal = calibration_curve(y_test, proba_calibrated, n_bins=10, strategy="quantile")

    plt.figure(figsize=(6, 6))
    plt.plot([0, 1], [0, 1], linestyle="--", color="gray", label="Hiệu chỉnh hoàn hảo")
    plt.plot(mean_raw, frac_raw, marker="o", color="#dc2626", label="Trước hiệu chỉnh (XGBoost gốc)")
    plt.plot(mean_cal, frac_cal, marker="o", color="#16a34a", label="Sau hiệu chỉnh (Isotonic)")
    plt.xlabel("Xác suất dự đoán trung bình")
    plt.ylabel("Tỉ lệ không đến THẬT trong nhóm")
    plt.title(f"Reliability Diagram — {model_name}")
    plt.legend()
    plt.tight_layout()
    save_path = f"app/ml/charts/{model_name.replace(' ', '_')}_calibration.png"
    plt.savefig(save_path, dpi=150)
    print(f"✅ Đã lưu reliability diagram tại: {save_path}")
    plt.close()


def save_model(model, calibrated_model=None, scaler=None, version="v1"):
    """
    Nếu có calibrated_model: lưu NÓ vào model_{version}.pkl — đây chính là file mà backend
    (app/main.py) tải lên để tính risk_score cho toàn bộ ứng dụng, nên ứng dụng sẽ tự động dùng
    xác suất đã hiệu chỉnh mà KHÔNG cần sửa gì ở app/main.py.
    Model GỐC (chưa hiệu chỉnh) vẫn được lưu riêng ở model_{version}_raw.pkl để tái sử dụng cho
    feature importance / SHAP nếu cần chạy lại mà không muốn train lại từ đầu.
    """
    os.makedirs("app/ml/saved_models", exist_ok=True)

    if calibrated_model is not None:
        joblib.dump(calibrated_model, f"app/ml/saved_models/model_{version}.pkl")
        joblib.dump(model, f"app/ml/saved_models/model_{version}_raw.pkl")
        print(f"✅ Đã lưu model ĐÃ HIỆU CHỈNH (bản app dùng thật) tại model_{version}.pkl")
        print(f"✅ Đã lưu model GỐC (dùng cho feature importance / SHAP) tại model_{version}_raw.pkl")
    else:
        joblib.dump(model, f"app/ml/saved_models/model_{version}.pkl")
        print(f"✅ Đã lưu model version {version}")

    if scaler:
        joblib.dump(scaler, f"app/ml/saved_models/scaler_{version}.pkl")


if __name__ == "__main__":
    train_baseline()
    xgb_model = train_xgboost()
    calibrated_xgb_model, X_test, y_test = calibrate_model(xgb_model, model_name="XGBoost")
    evaluate_at_operating_thresholds(calibrated_xgb_model, X_test, y_test, model_name="XGBoost (đã hiệu chỉnh)")
    suggest_risk_thresholds(calibrated_xgb_model, X_test, y_test, model_name="XGBoost (đã hiệu chỉnh)")
    save_model(xgb_model, calibrated_model=calibrated_xgb_model, version="v1")