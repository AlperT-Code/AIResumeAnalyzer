"""UI string tables for the two languages the app supports (tr/en).

Kept as a plain nested dict (not a class/framework) since this app only ever
needs flat key -> string lookup with optional {placeholder} formatting.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "tr": {
        "window_title": "AI CV Analizcisi",
        "app_title": "AI Resume\nAnalyzer",
        "app_subtitle": "AI destekli CV analiz aracı",
        "upload_button": "📄  CV Yükle",
        "no_file_selected": "Henüz dosya seçilmedi",
        "target_job_label": "Hedef İş İlanı (opsiyonel)",
        "analyze_button": "🚀  Analiz Et",
        "appearance_label": "Görünüm",
        "appearance_light": "Açık",
        "appearance_dark": "Koyu",
        "language_label": "Dil",
        "placeholder_text": (
            "👈  Başlamak için soldan bir CV dosyası seçin\n"
            "ve \"Analiz Et\" butonuna tıklayın."
        ),
        "file_dialog_title": "CV Dosyası Seç",
        "file_filter_supported": "Desteklenen Belgeler",
        "file_filter_images": "Görseller",
        "file_filter_all": "Tüm Dosyalar",
        "info_title": "Bilgi",
        "info_select_file": "Önce bir CV dosyası seçin.",
        "status_reading": "CV okunuyor ve analiz ediliyor...",
        "status_ai_loading": "AI yorumu alınıyor...",
        "status_done": "Tamamlandı",
        "status_done_no_ai": "Tamamlandı (AI yorumu olmadan)",
        "status_error": "Hata",
        "error_title": "CV Analiz Edilemedi",
        "unexpected_error": "Beklenmeyen hata: {error}",
        "ai_unavailable_error": "AI yorumu alınamadı: {error}",
        "ai_card_title": "AI Değerlendirmesi",
        "ai_loading": "Yapay zeka yorumu hazırlanıyor...",
        "verdict_label": "SONUÇ · İŞE ALIM KARARI",
        "job_fit_label": "iş ilanına uygunluk (AI tahmini)",
        "education_header": "🎓 Eğitim Değerlendirmesi",
        "experience_header": "💼 Deneyim Değerlendirmesi",
        "strengths_header": "💪 Güçlü Yönler",
        "risks_header": "⚠️ Risk Faktörleri",
        "roles_header": "🧩 Uygun Olabileceği Pozisyonlar",
        "missing_header": "🕳️Eksik / Belirsiz Bilgiler",
        "reset_button": "🔄  Yeniden Başla",
    },
    "en": {
        "window_title": "AI Resume Analyzer",
        "app_title": "AI Resume\nAnalyzer",
        "app_subtitle": "AI-powered resume analysis tool",
        "upload_button": "📄  Upload Resume",
        "no_file_selected": "No file selected yet",
        "target_job_label": "Target Job Description (optional)",
        "analyze_button": "🚀  Analyze",
        "appearance_label": "Appearance",
        "appearance_light": "Light",
        "appearance_dark": "Dark",
        "language_label": "Language",
        "placeholder_text": (
            "👈  Select a resume file on the left\n"
            "and click \"Analyze\" to get started."
        ),
        "file_dialog_title": "Select Resume File",
        "file_filter_supported": "Supported Documents",
        "file_filter_images": "Images",
        "file_filter_all": "All Files",
        "info_title": "Info",
        "info_select_file": "Please select a resume file first.",
        "status_reading": "Reading and analyzing resume...",
        "status_ai_loading": "Getting AI feedback...",
        "status_done": "Done",
        "status_done_no_ai": "Done (without AI feedback)",
        "status_error": "Error",
        "error_title": "Could Not Analyze Resume",
        "unexpected_error": "Unexpected error: {error}",
        "ai_unavailable_error": "Could not get AI feedback: {error}",
        "ai_card_title": "AI Evaluation",
        "ai_loading": "Preparing AI feedback...",
        "verdict_label": "RESULT · HIRING DECISION",
        "job_fit_label": "job fit (AI estimate)",
        "education_header": "🎓 Education Assessment",
        "experience_header": "💼 Experience Assessment",
        "strengths_header": "💪 Strengths",
        "risks_header": "⚠️ Risk Factors",
        "roles_header": "🧩 Suitable Positions",
        "missing_header": "🕳️Missing / Unclear Information",
        "reset_button": "🔄  Start Over",
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    """Look up `key` in the given language table and format placeholders."""
    text = STRINGS.get(lang, STRINGS["tr"]).get(key, key)
    return text.format(**kwargs) if kwargs else text
