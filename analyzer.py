"""AI Resume Analyzer - core analysis engine.

Reads a resume (PDF / DOCX / TXT / PNG / JPG / JPEG), extracts structured information from it
(contact details, categorized skills, section coverage, experience length,
education level, action-verb usage) and produces a weighted 0-100 score
together with concrete, actionable suggestions.

Public entry points:
    parse_file(path)                       -> raw text
    analyze(text, job_description=None)    -> AnalysisResult
    analyze_file(path, job_description=None) -> AnalysisResult
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import spacy

logger = logging.getLogger(__name__)


# ============================================================================
# Errors
# ============================================================================

class ResumeParsingError(Exception):
    """Base error for anything that goes wrong while reading a resume file."""


class UnsupportedFileTypeError(ResumeParsingError):
    """Raised when the file extension is not one we know how to parse."""


class EmptyResumeError(ResumeParsingError):
    """Raised when a file was read successfully but contains no usable text."""


# ============================================================================
# NLP model
# ============================================================================

_NLP_MODEL_NAME = "en_core_web_sm"


def _load_nlp():
    try:
        return spacy.load(_NLP_MODEL_NAME)
    except OSError:
        logger.warning(
            "spaCy model '%s' is not installed (run: python -m spacy download %s). "
            "Falling back to a blank English pipeline - lemmatization and named "
            "entity recognition will be skipped.",
            _NLP_MODEL_NAME, _NLP_MODEL_NAME,
        )
        return spacy.blank("en")


nlp = _load_nlp()


# ============================================================================
# Reference data
# ============================================================================

SKILL_DATABASE: dict[str, list[str]] = {
    "Programlama Dilleri": [
        "python", "java", "javascript", "typescript", "c++", "c#", "c",
        "go", "rust", "ruby", "php", "swift", "kotlin", "scala", "r",
        "matlab", "perl", "sql", "bash", "dart",
    ],
    "Web & Frameworkler": [
        "react", "angular", "vue", "django", "flask", "fastapi", "spring",
        "node.js", "express", "next.js", "asp.net", "laravel",
        "ruby on rails", "html", "css", "bootstrap", "tailwind", "jquery",
    ],
    "Veritabanları": [
        "mysql", "postgresql", "mongodb", "redis", "oracle", "sqlite",
        "cassandra", "dynamodb", "elasticsearch", "sql server", "firebase",
    ],
    "Bulut & DevOps": [
        "aws", "azure", "gcp", "docker", "kubernetes", "terraform",
        "jenkins", "ci/cd", "ansible", "git", "github actions", "linux",
        "nginx", "microservices",
    ],
    "Veri Bilimi & Yapay Zeka": [
        "machine learning", "deep learning", "tensorflow", "pytorch",
        "scikit-learn", "pandas", "numpy", "keras", "nlp",
        "computer vision", "data analysis", "tableau", "power bi",
        "opencv", "data visualization",
    ],
    "Kişisel Beceriler": [
        "leadership", "communication", "teamwork", "problem solving",
        "project management", "agile", "scrum", "time management",
        "critical thinking", "liderlik", "iletişim", "takım çalışması",
        "problem çözme", "proje yönetimi",
    ],
}

_ACTION_VERBS = {
    # English
    "managed", "led", "developed", "designed", "implemented", "created",
    "improved", "increased", "decreased", "achieved", "coordinated",
    "launched", "built", "optimized", "analyzed", "delivered",
    "established", "executed", "generated", "negotiated", "resolved",
    "spearheaded", "streamlined", "mentored", "reduced", "automated",
    "architected", "trained", "supervised", "initiated", "planned",
    "organized", "collaborated", "researched", "authored", "presented",
    "conducted", "administered", "directed", "facilitated", "produced",
    "engineered", "restructured", "expanded", "boosted", "accelerated",
    "pioneered", "transformed", "consolidated", "standardized",
    "orchestrated", "forecasted", "audited", "diagnosed", "prototyped",
    "deployed", "maintained", "advised", "assessed", "chaired",
    "consulted", "customized", "devised", "enabled", "enhanced",
    "expedited", "formulated", "founded", "headed", "hired",
    "influenced", "innovated", "instituted", "instructed", "integrated",
    "introduced", "invented", "investigated", "lectured", "mediated",
    "moderated", "motivated", "operated", "overhauled", "oversaw",
    "performed", "persuaded", "prepared", "processed", "procured",
    "programmed", "projected", "promoted", "proposed", "provided",
    "published", "recommended", "reconciled", "recruited", "redesigned",
    "reorganized", "replaced", "restored", "revamped", "revised",
    "scheduled", "screened", "simplified", "solved", "steered",
    "strengthened", "structured", "supported", "surveyed", "sustained",
    "taught", "tested", "translated", "unified", "updated", "upgraded",
    "utilized", "validated", "verified", "won", "wrote",
    # Turkish
    "geliştirdi", "yönetti", "tasarladı", "oluşturdu", "artırdı",
    "azalttı", "koordine", "başlattı", "yürüttü", "sağladı",
    "geliştirdim", "yönettim", "tasarladım", "oluşturdum", "artırdım",
    "kurdum", "yürüttüm", "sağladım", "uyguladım", "optimize",
    "planladı", "organize", "araştırdı", "sundu", "yönetildi",
    "gerçekleştirdi", "iyileştirdi", "yürüttü", "denetledi",
    "raporladı", "eğitti", "danışmanlık", "koordine etti",
    "planladım", "araştırdım", "sundum", "gerçekleştirdim",
    "iyileştirdim", "denetledim", "raporladım", "eğittim",
}

_SECTION_ALIASES: dict[str, list[str]] = {
    "İletişim": [
        "contact", "contact information", "contact details",
        "personal information", "personal details", "iletişim",
        "iletişim bilgileri", "kişisel bilgiler",
    ],
    "Özet": [
        "summary", "objective", "profile", "about me", "career objective",
        "professional summary", "personal statement", "özet", "hakkımda",
        "profil", "kariyer hedefi", "kişisel özet",
    ],
    "Deneyim": [
        "experience", "work experience", "employment history",
        "professional experience", "career history", "work history",
        "deneyim", "iş deneyimi", "çalışma deneyimi", "profesyonel deneyim",
    ],
    "Eğitim": [
        "education", "academic background", "educational background",
        "academic qualifications", "eğitim", "öğrenim", "eğitim bilgileri",
        "akademik geçmiş",
    ],
    "Yetenekler": [
        "skills", "technical skills", "core competencies",
        "key skills", "competencies", "yetenekler", "beceriler",
        "teknik beceriler", "yetkinlikler",
    ],
    "Projeler": ["projects", "personal projects", "projeler", "kişisel projeler"],
    "Sertifikalar": [
        "certifications", "certificates", "licenses & certifications",
        "sertifikalar", "sertifika", "belgeler",
    ],
    "Diller": [
        "languages", "language skills", "foreign languages",
        "diller", "yabancı dil", "yabancı diller", "dil becerileri",
    ],
}

_EXTRA_INFO_ALIASES: dict[str, list[str]] = {
    "Ehliyet": [
        "ehliyet", "sürücü belgesi", "sürücü kursu", "driving licence",
        "driving license", "driver's license", "drivers license",
        "driving permit", "b sınıfı", "a2 sınıfı", "class b license",
    ],
    "Askerlik Durumu": [
        "askerlik durumu", "askerlik", "tecilli", "muaf", "terhis",
        "military service", "military status", "military obligation",
        "military duty", "compulsory military service", "national service",
        "conscription", "military service completed", "completed military service",
        "exempt from military service", "exempted from military service",
        "military service deferred", "deferred military service",
        "discharged from military service",
    ],
    "Referanslar": [
        "referans", "referanslar", "reference", "references",
        "references available upon request", "professional references",
    ],
}

_EDUCATION_LEVELS: list[tuple[str, list[str]]] = [
    ("Doktora", ["phd", "ph.d", "ph.d.", "doctorate", "doctoral degree", "doktora"]),
    (
        "Yüksek Lisans",
        [
            "master", "master's degree", "masters degree", "msc", "m.sc",
            "m.sc.", "mba", "graduate degree", "yüksek lisans",
        ],
    ),
    (
        "Lisans",
        [
            "bachelor", "bachelor's degree", "bachelors degree", "bsc",
            "b.sc", "b.sc.", "b.a.", "b.a", "undergraduate degree",
            "lisans derecesi", "lisans",
        ],
    ),
    (
        "Ön Lisans",
        ["associate degree", "associate's degree", "önlisans", "ön lisans"],
    ),
    ("Lise", ["high school", "secondary school", "lise", "lise diploması"]),
]

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w\-]+", re.I)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w\-]+", re.I)
_URL_RE = re.compile(r"https?://[^\s,;]+", re.I)
_PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[\s.-]?)?\(?\d{3,4}\)?[\s.-]?\d{3}[\s.-]?\d{2,4}[\s.-]?\d{0,4}"
)
_DATE_RANGE_RE = re.compile(
    r"\b(19|20)\d{2}\b\s*(?:-|–|—|to|ile)\s*"
    r"(\b(19|20)\d{2}\b|present|current|now|günümüz|halen|devam)",
    re.I,
)
_ACHIEVEMENT_RE = re.compile(r"%\s?\d+|\d+\s?%|\b\d{2,}\s?(?:x|kat)\b", re.I)


# ============================================================================
# File parsing
# ============================================================================

def _has_meaningful_text(text: str, min_chars: int = 40) -> bool:
    """True if `text` has enough real content to analyze.

    Guards against PDFs that pdfminer/PyPDF2 "successfully" read but that
    come back essentially blank - e.g. scanned resumes saved as PDF, or
    flashier templates (Canva/Zety/Novoresume-style, common for
    English-language CVs) whose body text is embedded with subset fonts
    that have no Unicode mapping, so every glyph decodes to nothing/junk.
    """
    if not text:
        return False
    return sum(1 for c in text if c.isalnum()) >= min_chars


def _ocr_pdf_pages(path: str) -> str:
    """Last-resort fallback: render each PDF page to an image and OCR it,
    for PDFs whose embedded text layer is missing or unusable."""
    import fitz  # PyMuPDF
    import pytesseract
    from PIL import Image

    _locate_tesseract_binary(pytesseract)

    texts = []
    with fitz.open(path) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=300)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            try:
                texts.append(pytesseract.image_to_string(image, lang="tur+eng"))
            except pytesseract.TesseractError:
                texts.append(pytesseract.image_to_string(image))
    return "\n".join(texts)


def extract_text_from_pdf(path: str) -> str:
    """Extract text from a PDF.

    Tries pdfminer.six, then PyPDF2, then - only if both came back with
    little to no usable text - falls back to OCR by rendering each page as
    an image. That last tier is what rescues scanned resumes and templates
    whose fonts pdfminer/PyPDF2 can't decode into real characters, which
    would otherwise silently produce near-empty text and a bogus near-zero
    analysis instead of a clear error.
    """
    text = ""
    try:
        from pdfminer.high_level import extract_text as pdfminer_extract_text
        text = pdfminer_extract_text(path) or ""
    except Exception as exc:  # noqa: BLE001 - deliberately broad, we fall back
        logger.warning("pdfminer failed on %s (%s); trying PyPDF2 fallback.", path, exc)

    if not _has_meaningful_text(text):
        try:
            from PyPDF2 import PdfReader
            reader = PdfReader(path)
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:  # noqa: BLE001
            logger.warning("PyPDF2 failed on %s (%s); trying OCR fallback.", path, exc)

    if not _has_meaningful_text(text):
        logger.info("PDF text layer unusable for %s; falling back to OCR.", path)
        try:
            ocr_text = _ocr_pdf_pages(path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("OCR fallback failed on %s (%s).", path, exc)
        else:
            if _has_meaningful_text(ocr_text):
                text = ocr_text

    if not _has_meaningful_text(text):
        raise ResumeParsingError(
            f"PDF'den okunabilir metin çıkarılamadı: {path}. Dosya taranmış bir "
            "görüntü olabilir ya da yazı tipi kodlaması desteklenmiyor olabilir; "
            "mümkünse .docx veya .txt olarak yeniden dışa aktarıp deneyin."
        )
    return text


def extract_text_from_docx(path: str) -> str:
    from docx import Document
    try:
        doc = Document(path)
    except Exception as exc:  # noqa: BLE001
        raise ResumeParsingError(f"DOCX okunamadı: {path}") from exc

    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def extract_text_from_txt(path: str) -> str:
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


_TESSERACT_FALLBACK_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]


def _locate_tesseract_binary(pytesseract) -> None:
    """Point pytesseract at a known Tesseract install if it isn't on PATH."""
    import shutil

    if shutil.which(pytesseract.pytesseract.tesseract_cmd or "tesseract"):
        return
    for candidate in _TESSERACT_FALLBACK_PATHS:
        if Path(candidate).is_file():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return


def extract_text_from_image(path: str) -> str:
    """Extract text from a scanned/photographed resume image via Tesseract OCR."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise ResumeParsingError(
            "Görsel dosyaları okumak için 'pytesseract' ve 'Pillow' paketleri "
            "gerekiyor. Kurmak için: pip install pytesseract Pillow"
        ) from exc

    _locate_tesseract_binary(pytesseract)

    try:
        image = Image.open(path)
        try:
            return pytesseract.image_to_string(image, lang="tur+eng")
        except pytesseract.TesseractError:
            # Turkish language pack may not be installed; fall back to English only.
            return pytesseract.image_to_string(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise ResumeParsingError(
            "Tesseract OCR motoru bulunamadı. Lütfen Tesseract-OCR'ı kurun "
            "(https://github.com/UB-Mannheim/tesseract/wiki) ve PATH'e ekleyin."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ResumeParsingError(f"Görsel okunamadı: {path}") from exc


_PARSERS = {
    ".pdf": extract_text_from_pdf,
    ".docx": extract_text_from_docx,
    ".doc": extract_text_from_docx,
    ".txt": extract_text_from_txt,
    ".png": extract_text_from_image,
    ".jpg": extract_text_from_image,
    ".jpeg": extract_text_from_image,
}

# Telltale bytes that show up when UTF-8 text (very common for Turkish CVs,
# e.g. exported from Word or scanned with OCR) gets misdecoded one layer too
# early as Latin-1/Windows-1252 - "ç/ğ/ı/ö/ş/ü" turn into sequences like
# "Ã§", "Ä±", "ÅŸ". Re-encoding as Latin-1 and decoding as UTF-8 reverses that.
_MOJIBAKE_MARKERS_RE = re.compile(r"[ÃÂ]|â€")


def fix_turkish_mojibake(text: str) -> str:
    """Repair UTF-8 text that was round-tripped through CP1252/Latin-1.

    CP1252 is tried first since it's Windows' default ANSI codepage and the
    far more common real-world culprit (it remaps bytes 0x80-0x9F to visible
    characters like curly quotes/"œ" instead of Latin-1's control codes).
    """
    if not text or not _MOJIBAKE_MARKERS_RE.search(text):
        return text
    for encoding in ("cp1252", "latin-1"):
        try:
            repaired = text.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        # Only trust the repair if it actually got rid of the tell-tale
        # bytes; otherwise the original text just happened to contain "Ã".
        if not _MOJIBAKE_MARKERS_RE.search(repaired):
            return repaired
    return text


def normalize_unicode(text: str) -> str:
    """Fold text to composed (NFC) form.

    PDF/OCR extraction sometimes yields decomposed Turkish letters (e.g. a
    plain "g" plus a separate combining breve instead of a single "ğ"), which
    some fonts render as the base letter plus a stray mark. NFC folds those
    back into the single, correct precomposed character.
    """
    return unicodedata.normalize("NFC", text) if text else text


def parse_file(path: str) -> str:
    """Read a resume file and return its raw text.

    Raises UnsupportedFileTypeError, EmptyResumeError, or ResumeParsingError.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise ResumeParsingError(f"Dosya bulunamadı: {path}")

    ext = file_path.suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise UnsupportedFileTypeError(
            f"Desteklenmeyen dosya türü: '{ext}'. Desteklenenler: "
            f"{', '.join(sorted(_PARSERS))}"
        )

    text = parser(str(file_path))
    if not text or not text.strip():
        raise EmptyResumeError(f"Dosyadan metin çıkarılamadı: {path}")
    return normalize_unicode(fix_turkish_mojibake(text))


# ============================================================================
# Data model
# ============================================================================

@dataclass
class ContactInfo:
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio_links: list[str] = field(default_factory=list)

    @property
    def is_complete(self) -> bool:
        return bool(self.emails) and bool(self.phones)


@dataclass
class TextStats:
    word_count: int
    unique_word_count: int
    sentence_count: int
    avg_word_length: float
    unique_word_ratio: float
    common_words: list[tuple[str, int]]


@dataclass
class SkillMatch:
    matched: dict[str, list[str]]
    total_matched: int
    total_available: int

    @property
    def coverage_ratio(self) -> float:
        return self.total_matched / self.total_available if self.total_available else 0.0

    @property
    def flat(self) -> list[str]:
        return [skill for skills in self.matched.values() for skill in skills]


@dataclass
class SectionCoverage:
    present: dict[str, bool]

    @property
    def coverage_ratio(self) -> float:
        return sum(self.present.values()) / len(self.present) if self.present else 0.0

    @property
    def missing(self) -> list[str]:
        return [name for name, found in self.present.items() if not found]


@dataclass
class JobMatch:
    match_percentage: float
    matched_skills: list[str]
    missing_skills: list[str]


@dataclass
class AnalysisResult:
    text_stats: TextStats
    contact: ContactInfo
    skills: SkillMatch
    sections: SectionCoverage
    experience_years: float
    education_level: Optional[str]
    action_verb_count: int
    has_quantifiable_achievements: bool
    score: int
    grade: str
    suggestions: list[str]
    job_match: Optional[JobMatch] = None
    extra_info: dict[str, bool] = field(default_factory=dict)

    def to_ai_facts(self) -> dict:
        """Compact fact set for feeding into an LLM prompt (no bulky word lists)."""
        return {
            "score": self.score,
            "grade": self.grade,
            "word_count": self.text_stats.word_count,
            "matched_skills": self.skills.flat,
            "sections_present": self.sections.present,
            "experience_years": self.experience_years,
            "education_level": self.education_level,
            "action_verb_count": self.action_verb_count,
            "has_quantifiable_achievements": self.has_quantifiable_achievements,
            "contact_complete": self.contact.is_complete,
            "extra_info_present": self.extra_info,
            "job_keyword_match": (
                None if self.job_match is None else {
                    "match_percentage": self.job_match.match_percentage,
                    "matched_skills": self.job_match.matched_skills,
                    "missing_skills": self.job_match.missing_skills,
                }
            ),
        }

    def to_dict(self) -> dict:
        return {
            "word_count": self.text_stats.word_count,
            "unique_word_count": self.text_stats.unique_word_count,
            "sentence_count": self.text_stats.sentence_count,
            "common_words": self.text_stats.common_words,
            "contact": {
                "emails": self.contact.emails,
                "phones": self.contact.phones,
                "linkedin": self.contact.linkedin,
                "github": self.contact.github,
                "portfolio_links": self.contact.portfolio_links,
            },
            "skills": self.skills.matched,
            "skills_matched_count": self.skills.total_matched,
            "sections_present": self.sections.present,
            "experience_years": self.experience_years,
            "education_level": self.education_level,
            "action_verb_count": self.action_verb_count,
            "has_quantifiable_achievements": self.has_quantifiable_achievements,
            "score": self.score,
            "grade": self.grade,
            "suggestions": self.suggestions,
            "extra_info": self.extra_info,
            "job_match": (
                None if self.job_match is None else {
                    "match_percentage": self.job_match.match_percentage,
                    "matched_skills": self.job_match.matched_skills,
                    "missing_skills": self.job_match.missing_skills,
                }
            ),
        }

    def report(self) -> str:
        lines = [
            f"GENEL PUAN: {self.score}/100  ({self.grade})",
            "",
            f"Kelime sayısı: {self.text_stats.word_count}  "
            f"(benzersiz: {self.text_stats.unique_word_count}, "
            f"cümle: {self.text_stats.sentence_count})",
            "",
            "İletişim Bilgileri:",
            f"  E-posta: {', '.join(self.contact.emails) or 'bulunamadı'}",
            f"  Telefon: {', '.join(self.contact.phones) or 'bulunamadı'}",
            f"  LinkedIn: {self.contact.linkedin or 'bulunamadı'}",
            f"  GitHub: {self.contact.github or 'bulunamadı'}",
            "",
            f"Tahmini Deneyim: {self.experience_years:g} yıl",
            f"Eğitim Seviyesi: {self.education_level or 'tespit edilemedi'}",
            f"Eylem Fiili Kullanımı: {self.action_verb_count}",
            f"Ölçülebilir Başarılar: "
            f"{'var' if self.has_quantifiable_achievements else 'yok'}",
            "",
            "Bulunan Bölümler:",
        ]
        for name, found in self.sections.present.items():
            lines.append(f"  [{'x' if found else ' '}] {name}")

        if self.extra_info:
            lines.append("")
            lines.append("Ek Bilgiler:")
            for name, found in self.extra_info.items():
                lines.append(f"  [{'x' if found else ' '}] {name}")

        lines.append("")
        lines.append(f"Eşleşen Yetenekler ({self.skills.total_matched}):")
        for category, skills in self.skills.matched.items():
            if skills:
                lines.append(f"  {category}: {', '.join(skills)}")

        if self.job_match is not None:
            lines.append("")
            lines.append(
                f"İlan Eşleşmesi: %{self.job_match.match_percentage:.0f}"
            )
            lines.append(
                f"  Eksik yetenekler: {', '.join(self.job_match.missing_skills) or 'yok'}"
            )

        if self.suggestions:
            lines.append("")
            lines.append("Öneriler:")
            for tip in self.suggestions:
                lines.append(f"  - {tip}")

        lines.append("")
        lines.append("En sık geçen kelimeler:")
        for word, count in self.text_stats.common_words[:20]:
            lines.append(f"  {word}: {count}")

        return "\n".join(lines)


# ============================================================================
# Analysis building blocks
# ============================================================================

def clean_text(text: str) -> str:
    """Collapse whitespace so multi-line phrases/headers can be matched reliably."""
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()


def _phrase_pattern(phrase: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)")


def extract_contact_info(text: str) -> ContactInfo:
    emails = list(dict.fromkeys(_EMAIL_RE.findall(text)))
    linkedin_match = _LINKEDIN_RE.search(text)
    github_match = _GITHUB_RE.search(text)

    phones = []
    for match in _PHONE_RE.findall(text):
        digits = re.sub(r"\D", "", match)
        if 7 <= len(digits) <= 14:
            phones.append(match.strip())
    phones = list(dict.fromkeys(phones))[:3]

    other_links = [
        url for url in _URL_RE.findall(text)
        if "linkedin.com" not in url.lower() and "github.com" not in url.lower()
    ]

    return ContactInfo(
        emails=emails,
        phones=phones,
        linkedin=linkedin_match.group(0) if linkedin_match else None,
        github=github_match.group(0) if github_match else None,
        portfolio_links=list(dict.fromkeys(other_links))[:5],
    )


def compute_text_stats(doc) -> TextStats:
    words = [t.text.lower() for t in doc if t.is_alpha]
    unique_words = set(words)
    meaningful = [w for w in words if not doc.vocab[w].is_stop and len(w) > 2]
    common = Counter(meaningful).most_common(40)

    sentence_count = max(1, sum(1 for _ in doc.sents)) if doc.has_annotation("SENT_START") else (
        len(re.findall(r"[.!?]+", doc.text)) or 1
    )

    return TextStats(
        word_count=len(words),
        unique_word_count=len(unique_words),
        sentence_count=sentence_count,
        avg_word_length=round(sum(len(w) for w in words) / len(words), 2) if words else 0.0,
        unique_word_ratio=round(len(unique_words) / len(words), 3) if words else 0.0,
        common_words=common,
    )


def extract_skills(text: str) -> SkillMatch:
    lowered = text.lower()
    matched: dict[str, list[str]] = {}
    total = 0
    total_available = sum(len(skills) for skills in SKILL_DATABASE.values())

    for category, skills in SKILL_DATABASE.items():
        found = [s for s in skills if _phrase_pattern(s).search(lowered)]
        matched[category] = found
        total += len(found)

    return SkillMatch(matched=matched, total_matched=total, total_available=total_available)


def detect_sections(text: str) -> SectionCoverage:
    lowered = text.lower()
    present = {}
    for section, aliases in _SECTION_ALIASES.items():
        present[section] = any(_phrase_pattern(a).search(lowered) for a in aliases)
    return SectionCoverage(present=present)


def detect_extra_info(text: str) -> dict[str, bool]:
    """Detect presence of common Turkish-CV extras (driver's license, etc.)."""
    lowered = text.lower()
    return {
        label: any(_phrase_pattern(kw).search(lowered) for kw in keywords)
        for label, keywords in _EXTRA_INFO_ALIASES.items()
    }


def estimate_experience_years(text: str) -> float:
    """Sum non-overlapping year ranges (e.g. '2019 - 2022', '2021 - Present')."""
    current_year = datetime.now().year
    total = 0
    seen_ranges: set[tuple[int, int]] = set()

    for match in _DATE_RANGE_RE.finditer(text):
        full = match.group(0)
        start_match = re.search(r"(?:19|20)\d{2}", full)
        if start_match is None:
            continue
        start_year = int(start_match.group(0))
        end_text = full.lower()
        if any(word in end_text for word in ("present", "current", "now", "günümüz", "halen", "devam")):
            end_year = current_year
        else:
            all_years = re.findall(r"(?:19|20)\d{2}", full)
            end_year = int(all_years[-1]) if all_years else start_year

        if end_year < start_year or end_year - start_year > 45:
            continue

        key = (start_year, end_year)
        if key in seen_ranges:
            continue
        seen_ranges.add(key)
        total += end_year - start_year

    return float(total)


def detect_education_level(text: str) -> Optional[str]:
    lowered = text.lower()
    for level, keywords in _EDUCATION_LEVELS:
        if any(_phrase_pattern(kw).search(lowered) for kw in keywords):
            return level
    return None


def count_action_verbs(text: str) -> int:
    lowered = text.lower()
    return sum(1 for verb in _ACTION_VERBS if _phrase_pattern(verb).search(lowered))


def has_quantifiable_achievements(text: str) -> bool:
    return bool(_ACHIEVEMENT_RE.search(text))


def compare_with_job_description(resume_text: str, job_description: str) -> JobMatch:
    """Compare the resume's skill set against a job posting's skill set."""
    resume_skills = set(extract_skills(resume_text).flat)
    jd_skills = set(extract_skills(job_description).flat)

    if not jd_skills:
        return JobMatch(match_percentage=0.0, matched_skills=[], missing_skills=[])

    matched = sorted(resume_skills & jd_skills)
    missing = sorted(jd_skills - resume_skills)
    match_percentage = 100.0 * len(matched) / len(jd_skills)

    return JobMatch(
        match_percentage=round(match_percentage, 1),
        matched_skills=matched,
        missing_skills=missing,
    )


# ============================================================================
# Scoring & suggestions
# ============================================================================

def _grade_for_score(score: int) -> str:
    if score >= 90:
        return "Mükemmel"
    if score >= 75:
        return "İyi"
    if score >= 60:
        return "Orta"
    if score >= 40:
        return "Zayıf"
    return "Yetersiz"


def _compute_score(
    contact: ContactInfo,
    skills: SkillMatch,
    sections: SectionCoverage,
    text_stats: TextStats,
    action_verb_count: int,
    has_achievements: bool,
) -> int:
    score = 0.0

    # Contact info completeness (10 pts)
    score += 10 if contact.is_complete else (5 if (contact.emails or contact.phones) else 0)

    # Skill coverage (25 pts) - reaching 12 distinct matched skills earns full marks
    score += min(25.0, skills.total_matched / 12 * 25)

    # Section completeness (20 pts)
    score += sections.coverage_ratio * 20

    # Experience / achievements signal (15 pts)
    score += 8 if has_achievements else 0
    score += min(7.0, action_verb_count / 6 * 7)

    # Ideal resume length: 350-900 words (10 pts)
    wc = text_stats.word_count
    if 350 <= wc <= 900:
        score += 10
    elif wc > 0:
        distance = min(350, wc) if wc < 350 else (wc - 900)
        score += max(0.0, 10 - distance / 50)

    # Vocabulary richness, avoids repetitive filler text (10 pts)
    score += min(10.0, text_stats.unique_word_ratio * 20)

    return max(0, min(100, round(score)))


def _build_suggestions(
    contact: ContactInfo,
    skills: SkillMatch,
    sections: SectionCoverage,
    text_stats: TextStats,
    action_verb_count: int,
    has_achievements: bool,
    education_level: Optional[str],
) -> list[str]:
    tips = []

    if not contact.emails:
        tips.append("CV'ye geçerli bir e-posta adresi ekleyin.")
    if not contact.phones:
        tips.append("CV'ye bir telefon numarası ekleyin.")
    if not contact.linkedin:
        tips.append("LinkedIn profilinizin bağlantısını ekleyin.")

    if skills.total_matched < 6:
        tips.append(
            "Daha fazla teknik yetenek ekleyin; en az 6-8 somut yetenek "
            "işe alım sistemleri (ATS) tarafından daha kolay eşleştirilir."
        )

    for missing in sections.missing:
        if missing in ("Deneyim", "Eğitim", "Yetenekler"):
            tips.append(f"'{missing}' bölümü eksik görünüyor, eklemeyi düşünün.")

    if text_stats.word_count < 200:
        tips.append("CV çok kısa; deneyim ve başarılarınızı daha ayrıntılı anlatın.")
    elif text_stats.word_count > 1200:
        tips.append("CV oldukça uzun; en alakalı bilgilere odaklanarak kısaltın.")

    if action_verb_count < 3:
        tips.append(
            "Deneyimlerinizi 'yönetti', 'geliştirdi', 'artırdı' gibi güçlü "
            "eylem fiilleriyle anlatın."
        )

    if not has_achievements:
        tips.append(
            "Mümkünse başarılarınızı sayısal olarak belirtin "
            "(örn. 'satışları %20 artırdı')."
        )

    if education_level is None:
        tips.append("Eğitim bilgilerinizi (okul/derece) net şekilde belirtin.")

    return tips


def analyze(text: str, job_description: Optional[str] = None) -> AnalysisResult:
    """Run the full analysis pipeline over already-extracted resume text."""
    if not text or not text.strip():
        raise EmptyResumeError("Analiz edilecek metin boş.")

    normalized = clean_text(text)
    doc = nlp(normalized)

    text_stats = compute_text_stats(doc)
    contact = extract_contact_info(normalized)
    skills = extract_skills(normalized)
    sections = detect_sections(normalized)
    experience_years = estimate_experience_years(normalized)
    education_level = detect_education_level(normalized)
    action_verbs = count_action_verbs(normalized)
    achievements = has_quantifiable_achievements(normalized)
    extra_info = detect_extra_info(normalized)

    score = _compute_score(
        contact, skills, sections, text_stats, action_verbs, achievements
    )
    suggestions = _build_suggestions(
        contact, skills, sections, text_stats, action_verbs, achievements, education_level
    )

    job_match = (
        compare_with_job_description(normalized, job_description)
        if job_description and job_description.strip()
        else None
    )

    return AnalysisResult(
        text_stats=text_stats,
        contact=contact,
        skills=skills,
        sections=sections,
        experience_years=experience_years,
        education_level=education_level,
        action_verb_count=action_verbs,
        has_quantifiable_achievements=achievements,
        score=score,
        grade=_grade_for_score(score),
        suggestions=suggestions,
        job_match=job_match,
        extra_info=extra_info,
    )


def analyze_file(path: str, job_description: Optional[str] = None) -> AnalysisResult:
    """Parse a resume file and run the full analysis pipeline over it."""
    text = parse_file(path)
    return analyze(text, job_description=job_description)


# ----------------------------------------------------------------------------
# Backwards-compatible shim for older callers expecting the original API.
# ----------------------------------------------------------------------------

def score_resume(text: str) -> dict:
    """Deprecated: use analyze(text) instead. Kept for backward compatibility."""
    result = analyze(text)
    return {
        "word_count": result.text_stats.word_count,
        "skills_match": result.skills.total_matched,
        "common_words": result.text_stats.common_words,
    }
