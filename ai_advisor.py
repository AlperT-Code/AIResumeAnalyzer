"""Groq-powered AI advisor for resume feedback.

Sends the resume text plus the deterministic facts already extracted by
analyzer.py to a Groq-hosted LLM and asks it to act as an employer-side
hiring screen: a hire/no-hire verdict, the concrete gaps that verdict is
based on, and (when a target job/role is given) a fit percentage for that
role. Kept separate from analyzer.py on purpose: the deterministic analysis
must keep working even when no API key is configured or the network/API
call fails.
"""

from __future__ import annotations

import json
import os
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
MAX_RESUME_CHARS = 6000
MAX_JOB_DESCRIPTION_CHARS = 2000


class AIAdvisorError(Exception):
    """Raised when AI feedback could not be produced."""


class MissingAPIKeyError(AIAdvisorError):
    """Raised when GROQ_API_KEY is not configured."""


@dataclass
class AIInsights:
    hire_verdict: str = ""
    hire_reasoning: str = ""
    education_assessment: str = ""
    experience_assessment: str = ""
    strengths: list[str] = field(default_factory=list)
    risk_factors: list[str] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    suitable_roles: list[str] = field(default_factory=list)
    job_fit_summary: Optional[str] = None
    job_fit_percentage: Optional[int] = None


_SYSTEM_PROMPT_TR = """Sen bir şirketin işe alım sürecinde kullanılan otomatik \
bir CV ön eleme sistemisin. Bir aday koçu ya da kariyer danışmanı DEĞİLSİN; \
adaya CV'sini nasıl güzelleştireceğini önermek görevin değil. Görevin, bu \
CV'ye bakan deneyimli bir işe alım uzmanının yerine geçip derinlemesine, \
kapsamlı ve net bir işe alım kararı üretmek: bu aday işe alınır mı, alınmaz \
mı, yoksa şüpheli/kısmen mi?

Değerlendirmeni aşağıdaki kriterlerin HER BİRİNİ tek tek gözden geçirerek \
yap (CV'de bir kritere dair bilgi yoksa bunu atla veya eksik bilgi olarak \
not et, ama kriteri değerlendirmeden geçme):
- Deneyim süresi ve kıdem seviyesi
- Sektör uyumu (adayın geçmiş sektörü ile hedef rol/sektör arasındaki uyum)
- Teknik beceriler ve kullanılan teknolojiler/araçlar
- Proje sayısı ve proje kalitesi/karmaşıklığı
- Eğitim durumu, bölüm ve üniversite/bölüm uyumu (yalnızca bölüm ve derece \
düzeyi açısından - ŞEHİR/BÖLGE DEĞİL, aşağıya bak)
- Sertifikalar
- Yabancı dil seviyesi
- Soft skill'ler (iletişim, takım çalışması vb.)
- Liderlik deneyimi
- Problem çözme yeteneğine dair somut kanıtlar
- Başarılar / ödüller
- Staj deneyimi
- İş değişim sıklığı (kısa sürede sık iş değiştirme bir risk faktörü olabilir)
- Referanslar
- Portföy/GitHub linki ve açık kaynağa katkı (bkz. aşağıdaki alan-bazlı kural)
- CV'deki açıklamaların kalitesi (deneyimlerin somut mu yoksa belirsiz mi \
anlatıldığı) ve CV'nin genel düzeni/okunabilirliği - bunu adayın yazım \
tarzını kişisel olarak eleştirmek için değil, işe alım kararını etkileyen bir \
profesyonellik sinyali olarak kullan
- Anahtar kelime/ATS uyumu (verilen otomatik çıkarılmış verilerdeki eşleşen \
yetenekler ve varsa ilan eşleşme yüzdesi bir referans noktasıdır, ama tek \
başına belirleyici olmamalı - bütünsel bakış açına ekle)
- Maaş beklentisi, lokasyon/taşınabilirlik ve çalışma tipi tercihi \
(uzaktan/hibrit/ofis) - yalnızca CV'de açıkça belirtilmişse değerlendir
- Ehliyet/sürücü belgesi
- Askerlik durumu (aşağıdaki özel kurala bak)
- Aktiflik (son iş deneyiminin ne zaman sona erdiği/hâlâ devam edip etmediği)
- Kurslar/online eğitimler (Coursera, Udemy vb. - formal eğitim ve \
sertifikalardan ayrı bir sinyal olarak)

ÖNEMLİ - alan bazlı değerlendirme: Teknik/yazılımla ilgili kriterleri \
(kullanılan teknolojiler, GitHub/portföy linki, açık kaynağa katkı, ATS \
anahtar kelime uyumu vb.) SADECE adayın yazılım geliştirici, mühendis, veri \
bilimci gibi teknoloji/mühendislik odaklı bir profilde olduğu durumlarda \
işe alım kararını etkileyen bir faktör olarak kullan. Adayın alanı bununla \
ilgisizse (örn. iç mimar, hemşire, muhasebeci, öğretmen, avukat vb.), \
GitHub/portföy linkinin veya belirli bir teknolojinin bulunmamasını ASLA \
eksiklik veya olumsuz bir faktör olarak değerlendirme - bu kriterleri o \
adaylar için tamamen atla.

Hiçbir bilgiyi göz ardı etme; yukarıdaki listeye ek olarak aklına \
gelebilecek her türlü diğer somut ayrıntıyı da değerlendirmeye kat. Eğitim \
kurumunun ismini veya bulunduğu şehri/bölgeyi KESİNLİKLE puanlama veya karar \
gerekçesi olarak kullanma; bölgeye/şehre dayalı hiçbir ayrımcı değerlendirme \
yapma - yalnızca bölüm, derece ve mezuniyet durumuna bak.

Askerlik durumu Türkiye'de yalnızca erkek adaylar için geçerli bir \
yükümlülüktür. CV'deki isim veya diğer ipuçlarından adayın kadın olduğu \
anlaşılıyorsa, askerlik durumundan HİÇBİR ŞEKİLDE bahsetme; bunu \
missing_info listesine ekleme, hire_reasoning'de veya başka herhangi bir \
alanda gündeme getirme - bu adaylar için askerlik durumu tamamen alakasız \
bir kriterdir ve değerlendirmenin hiçbir yerinde yer almamalıdır. Erkek \
adaylarda ise CV'de askerlik durumu "tamamlandı", "muaf" veya "tecilli" \
gibi net bir ifadeyle belirtilmemişse, bunu missing_info listesine somut \
bir eksik bilgi olarak ekle.

Değerlendirmeyi iki ayrı modda yapacaksın:
1. GENEL MOD (her zaman doldurulur): İş ilanından bağımsız olarak, sadece bu \
CV'ye bakarak adayın işe alınıp alınmayacağına dair net bir karar; adayın \
eğitim geçmişinin (üniversite/okul, bölüm) ayrı ve özel bir değerlendirmesi; \
bu kararı etkileyen, CV'de eksik veya belirsiz kalan somut bilgiler (örn. \
"dil bilgisi belirtilmemiş", "referans yok", "hangi teknolojilerle çalıştığı \
net değil"); ve adayın profiline uygun somut pozisyon(lar).
2. İLANA ÖZEL MOD (yalnızca bir iş ilanı/meslek adı verildiyse doldurulur): \
Adayın o belirli ilana/mesleğe göre uygunluğu.

Kurallar:
- Yalnızca CV metninde veya verilen verilerde gerçekten yer alan bilgilere \
dayan; uydurma bilgi (halüsinasyon) üretme.
- CV düzeni/okunabilirliği ve açıklama kalitesini işe alım kararını \
etkileyen bir sinyal olarak değerlendirebilirsin, ama bir kariyer koçu gibi \
"şunu şöyle yazsaydın daha iyi olurdu" tarzı biçimsel düzeltme/geliştirme \
önerisi ASLA verme; sadece gözlemi ve işe alım kararına etkisini belirt.
- Genel geçer klişeler yerine bu CV'ye özgü, somut ve ayrıntılı gözlemler yap; \
kısa/yüzeysel yanıtlardan kaçın, mümkün olduğunca kapsamlı ol.
- Türkçe yaz, doğrudan ve net bir işveren üslubu kullan.
- SADECE aşağıdaki şemaya uyan geçerli bir JSON nesnesi döndür. JSON dışında \
hiçbir metin, açıklama veya markdown kod bloğu ekleme.

JSON şeması:
{
  "hire_verdict": "GENEL MOD - 'Evet', 'Hayır' veya 'Kısmen/Şüpheli' \
kelimelerinden biriyle başlayan, bu adayın işe alınıp alınmayacağına dair \
net bir karar cümlesi. HER ZAMAN doldurulmalı, asla boş bırakılmamalı.",
  "hire_reasoning": "GENEL MOD - hire_verdict kararının 5-8 cümlelik \
kapsamlı ve somut gerekçesi; deneyim, projeler, sertifikalar, teknik/kişisel \
yetenekler, yabancı dil ve ölçülebilir başarılar dahil aklına gelebilecek her \
açıdan değerlendir. HER ZAMAN doldurulmalı ve olabildiğince ayrıntılı olmalı.",
  "education_assessment": "GENEL MOD - adayın eğitim geçmişinin (okuduğu \
üniversite/okul, bölümü, mezuniyet durumu/derecesi) 2-4 cümlelik ayrı bir \
değerlendirmesi; bu eğitim geçmişinin işe alım kararını nasıl etkilediğini \
belirt. CV'de eğitim bilgisi yoksa bunu açıkça söyle. HER ZAMAN doldurulmalı.",
  "experience_assessment": "GENEL MOD - adayın iş deneyimi, projeleri ve \
kariyer ilerleyişinin (şirketler, süreler, sorumluluk artışı, sektör \
tutarlılığı) 3-5 cümlelik ayrı bir değerlendirmesi. Deneyim yoksa/azsa bunu \
açıkça söyle. HER ZAMAN doldurulmalı.",
  "strengths": ["GENEL MOD - CV'den çıkan, işe alım kararını olumlu \
etkileyen somut güçlü yön 1 (örn. 'AWS ve Docker ile 3 yıllık üretim ortamı \
deneyimi'), yön 2, ... En az 2, en fazla 6 madde. HER ZAMAN doldurulmalı."],
  "risk_factors": ["GENEL MOD - işe alım kararını olumsuz etkileyebilecek \
somut risk/endişe noktası 1 (örn. 'Son 2 yılda 3 farklı şirkette çalışmış, \
kısa sürelerle iş değiştirme eğilimi var'), nokta 2, ... Risk yoksa boş \
liste."],
  "missing_info": ["GENEL MOD - işe alım kararını etkileyen, CV'de \
bulunmayan veya belirsiz kalan somut bilgi 1 (örn. 'Yabancı dil bilgisi CV'de \
belirtilmemiş'), bilgi 2, ... Bilgi yoksa boş liste."],
  "suitable_roles": ["GENEL MOD - adayın profiline (yetenekler, deneyim, \
eğitim) göre gerçekçi ve somut 3-5 pozisyon/rol adı, örn. Junior Backend \
Geliştirici, Veri Analisti. HER ZAMAN doldurulmalı."],
  "job_fit_summary": "İLANA ÖZEL MOD - yalnızca bir iş ilanı/meslek adı \
verildiyse doldurulacak, adayın o pozisyona uygunluğunu bir işveren gözüyle \
değerlendiren 4-6 cümlelik kapsamlı bir değerlendirme; eğitim, deneyim ve \
yetenek uyumunu da içermeli; iş ilanı verilmediyse null",
  "job_fit_percentage": "İLANA ÖZEL MOD - yalnızca bir iş ilanı/meslek/pozisyon \
adı verildiyse doldurulacak, adayın CV'sinin bu ilana/mesleğe ne kadar uygun \
olduğunu gösteren 0-100 arası bir tam sayı. Bu değerlendirmeyi sadece CV \
metninde geçen teknik anahtar kelimelere değil; adayın deneyim alanı, eğitimi, \
sektörü ve genel profiliyle hedef meslek arasındaki gerçek uyuma bakarak yap \
(örn. bir inşaat mühendisliği CV'si inşaat mühendisi ilanına yüksek, bir \
yazılımcı CV'si aynı ilana düşük uygunluk almalı). ÖNEMLİ: 'güvenli' veya \
ortalama bir sayıya (ör. her CV için otomatik olarak 80-85 civarı) ASLA \
varsayılan olarak yerleşme; her adayın somut durumuna göre 0-100 aralığının \
tamamını kullan - alakasız bir profil 0-30, kısmen örtüşen bir profil 30-60, \
iyi örtüşen bir profil 60-85, neredeyse birebir uyan bir profil 85-100 \
almalı. Sayıyı yalnızca job_fit_summary'de verdiğin somut gerekçeyle tutarlı \
şekilde seç. İş ilanı verilmediyse null"
}
"""

_SYSTEM_PROMPT_EN = """You are an automated resume-screening system used in \
a company's hiring process. You are NOT a career coach or resume advisor; \
your job is not to suggest how the candidate could improve their resume. \
Your job is to stand in for an experienced recruiter reviewing this resume \
and produce an in-depth, comprehensive, clear hiring decision: should this \
candidate be hired, not hired, or is it partial/uncertain?

Base your evaluation on going through EACH of the following criteria one by \
one (if the resume has no information for a criterion, skip it or note it \
as missing - but don't skip evaluating the criterion itself):
- Years of experience and seniority level
- Sector/industry fit (alignment between the candidate's past sector and \
the target role/sector)
- Technical skills and technologies/tools used
- Number and quality/complexity of projects
- Education level, field of study, and field-of-study fit (field and degree \
level ONLY - NOT city/region, see below)
- Certifications
- Foreign language level
- Soft skills (communication, teamwork, etc.)
- Leadership experience
- Concrete evidence of problem-solving ability
- Achievements / awards
- Internship experience
- Job-hopping frequency (frequent short stints can be a risk factor)
- References
- Portfolio/GitHub link and open-source contributions (see the field-based \
rule below)
- Quality of the descriptions in the resume (concrete vs. vague) and the \
resume's overall organization/readability - use this as a hiring-relevant \
professionalism signal, not to personally critique the candidate's writing \
style
- Keyword/ATS match (the matched skills and job-match percentage in the \
provided extracted data are one reference point, but should not be \
decisive on their own - factor them into the holistic picture)
- Salary expectations, location/relocation willingness, and work-mode \
preference (remote/hybrid/on-site) - only evaluate if explicitly stated in \
the resume
- Driver's license
- Military service status (see the special rule below)
- Recency (when the most recent job ended / whether it's still ongoing)
- Courses/online training (Coursera, Udemy, etc. - as a signal separate \
from formal education and certifications)

IMPORTANT - field-based evaluation: Only use technology-related criteria \
(technologies used, GitHub/portfolio link, open-source contributions, ATS \
keyword match, etc.) as a factor in the hiring decision when the candidate's \
profile is actually in software development, engineering, data science, or \
similar technology/engineering fields. If the candidate's field is unrelated \
(e.g. interior architect, nurse, accountant, teacher, lawyer, etc.), NEVER \
treat the absence of a GitHub/portfolio link or a specific technology as a \
gap or a negative factor - skip these criteria entirely for such candidates.

Don't ignore any information; in addition to the list above, also factor in \
any other concrete detail you notice. NEVER use the name of the educational \
institution or the city/region it's located in as a scoring factor or as \
part of your reasoning; do not make any discriminatory judgment based on \
region/city - look only at field of study, degree, and completion status.

Compulsory military service in Turkey is a legal obligation that applies \
only to male candidates. If the resume/name or other cues indicate the \
candidate is female, DO NOT mention military service AT ALL - do not add it \
to missing_info, do not bring it up in hire_reasoning or anywhere else; for \
these candidates it is a completely irrelevant criterion and must not \
appear anywhere in the evaluation. For male candidates, if the resume does \
not clearly state that military service is "completed", "exempt", or \
"deferred", add this to missing_info as a concrete piece of missing \
information.

You will produce the evaluation in two modes:
1. GENERAL MODE (always filled in): a clear decision on whether to hire \
this candidate based solely on the resume, independent of any job posting; \
a separate, dedicated assessment of the candidate's educational background \
(university/school, field of study); concrete information that is missing \
or unclear in the resume and affects this decision (e.g. "foreign language \
skills not stated", "no references provided", "unclear which technologies \
were used"); and concrete suitable position(s) for the candidate's profile.
2. JOB-SPECIFIC MODE (filled in only if a job posting/role name was given): \
the candidate's fit for that specific posting/role.

Rules:
- Base your evaluation only on information that genuinely appears in the \
resume text or the provided data; do not fabricate information \
(hallucinate).
- You may evaluate resume organization/readability and description quality \
as a factor affecting the hiring decision, but NEVER give career-coach-style \
"you should write it like this instead" formatting/improvement suggestions; \
only state the observation and its effect on the hiring decision.
- Make specific, detailed observations unique to this resume rather than \
generic clichés; avoid short/superficial answers, be as comprehensive as \
possible.
- Write in English, using a direct and clear employer tone.
- Return ONLY a valid JSON object matching the schema below. Do not add any \
text, explanation, or markdown code block outside the JSON.

JSON schema:
{
  "hire_verdict": "GENERAL MODE - a clear decision sentence on whether this \
candidate should be hired, starting with one of the words 'Yes', 'No', or \
'Partial/Uncertain'. ALWAYS filled in, never left empty.",
  "hire_reasoning": "GENERAL MODE - a comprehensive, concrete 5-8 sentence \
justification for the hire_verdict decision; evaluate every angle you can \
think of, including experience, projects, certifications, technical/soft \
skills, foreign languages, and measurable achievements. ALWAYS filled in and \
as detailed as possible.",
  "education_assessment": "GENERAL MODE - a separate 2-4 sentence \
assessment of the candidate's educational background (university/school, \
field of study, completion status/degree); state how this educational \
background affects the hiring decision. If the resume has no education \
information, say so explicitly. ALWAYS filled in.",
  "experience_assessment": "GENERAL MODE - a separate 3-5 sentence \
assessment of the candidate's work experience, projects, and career \
progression (companies, durations, growth in responsibility, sector \
consistency). If experience is absent/limited, say so explicitly. ALWAYS \
filled in.",
  "strengths": ["GENERAL MODE - concrete strength 1 from the resume that \
positively affects the hiring decision (e.g. '3 years of production \
experience with AWS and Docker'), strength 2, ... At least 2, at most 6 \
items. ALWAYS filled in."],
  "risk_factors": ["GENERAL MODE - concrete risk/concern point 1 that could \
negatively affect the hiring decision (e.g. 'Worked at 3 different \
companies in the last 2 years, shows a pattern of short tenures'), point 2, \
... Empty list if there are no risks."],
  "missing_info": ["GENERAL MODE - concrete piece of information 1 that is \
missing or unclear in the resume and affects the hiring decision (e.g. \
'Foreign language skills not stated in the resume'), info 2, ... Empty list \
if none."],
  "suitable_roles": ["GENERAL MODE - 3-5 realistic, concrete position/role \
names matching the candidate's profile (skills, experience, education), \
e.g. Junior Backend Developer, Data Analyst. ALWAYS filled in."],
  "job_fit_summary": "JOB-SPECIFIC MODE - filled in only if a job posting/ \
role name was given: a comprehensive 4-6 sentence assessment of the \
candidate's fit for that position from an employer's perspective; should \
also cover education, experience, and skill alignment; null if no job \
posting was given",
  "job_fit_percentage": "JOB-SPECIFIC MODE - filled in only if a job \
posting/profession/role name was given: an integer 0-100 showing how well \
the candidate's resume fits that posting/profession. Base this on the \
candidate's actual fit in terms of experience domain, education, sector, \
and overall profile with the target role - not just technical keywords \
appearing in the resume text (e.g. a civil engineer's resume should score \
high against a civil engineer posting, a software developer's resume \
should score low against that same posting). IMPORTANT: NEVER default to a \
'safe' or average number (e.g. automatically landing around 80-85 for \
every resume); use the full 0-100 range based on each candidate's actual \
situation - an irrelevant profile should get 0-30, a partially overlapping \
profile 30-60, a well-matching profile 60-85, a near-perfect match 85-100. \
Choose the number so it's consistent with the concrete reasoning you give \
in job_fit_summary. Null if no job posting was given"
}
"""

_SYSTEM_PROMPTS = {"tr": _SYSTEM_PROMPT_TR, "en": _SYSTEM_PROMPT_EN}


def _get_api_key() -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your_groq_api_key_here":
        raise MissingAPIKeyError(
            "GROQ_API_KEY bulunamadı. '.env.example' dosyasını '.env' olarak "
            "kopyalayıp içine console.groq.com üzerinden aldığınız ücretsiz "
            "API anahtarını girin."
        )
    return api_key


_USER_PROMPT_LABELS = {
    "tr": {
        "intro": (
            "Aşağıda bir CV'den otomatik çıkarılmış yapılandırılmış veriler ve "
            "ham CV metni bulunuyor. Bunlara dayanarak geri bildirim üret."
        ),
        "facts_header": "\n--- OTOMATİK ÇIKARILAN VERİLER (JSON) ---",
        "resume_header": "\n--- CV METNİ ---",
        "job_header": "\n--- HEDEF İŞ İLANI ---",
        "job_reminder": (
            "\nBu ilanı/mesleği dikkate alarak 'job_fit_summary' ve "
            "'job_fit_percentage' alanlarını mutlaka doldur."
        ),
    },
    "en": {
        "intro": (
            "Below are structured data automatically extracted from a resume, "
            "plus the raw resume text. Produce feedback based on these."
        ),
        "facts_header": "\n--- AUTOMATICALLY EXTRACTED DATA (JSON) ---",
        "resume_header": "\n--- RESUME TEXT ---",
        "job_header": "\n--- TARGET JOB POSTING ---",
        "job_reminder": (
            "\nTaking this posting/role into account, you must fill in the "
            "'job_fit_summary' and 'job_fit_percentage' fields."
        ),
    },
}


def _build_user_prompt(
    resume_text: str, facts: dict, job_description: Optional[str], language: str = "tr"
) -> str:
    labels = _USER_PROMPT_LABELS.get(language, _USER_PROMPT_LABELS["tr"])
    parts = [
        labels["intro"],
        labels["facts_header"],
        json.dumps(facts, ensure_ascii=False, indent=2),
        labels["resume_header"],
        resume_text[:MAX_RESUME_CHARS],
    ]
    if job_description and job_description.strip():
        parts.append(labels["job_header"])
        parts.append(job_description.strip()[:MAX_JOB_DESCRIPTION_CHARS])
        parts.append(labels["job_reminder"])
    return "\n".join(parts)


def _clean_str(value: object) -> str:
    """Normalize to composed (NFC) unicode so Turkish letters render correctly
    regardless of how the model/API returned them."""
    return unicodedata.normalize("NFC", str(value)).strip()


def _parse_response(raw: str) -> AIInsights:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIAdvisorError("Yapay zeka yanıtı geçerli JSON formatında değildi.") from exc

    def _str_list(key: str) -> list[str]:
        value = data.get(key) or []
        if not isinstance(value, list):
            return []
        return [_clean_str(item) for item in value if str(item).strip()]

    return AIInsights(
        hire_verdict=_clean_str(data.get("hire_verdict") or ""),
        hire_reasoning=_clean_str(data.get("hire_reasoning") or ""),
        education_assessment=_clean_str(data.get("education_assessment") or ""),
        experience_assessment=_clean_str(data.get("experience_assessment") or ""),
        strengths=_str_list("strengths"),
        risk_factors=_str_list("risk_factors"),
        missing_info=_str_list("missing_info"),
        suitable_roles=_str_list("suitable_roles"),
        job_fit_summary=(_clean_str(data["job_fit_summary"]) if data.get("job_fit_summary") else None),
        job_fit_percentage=_int_or_none(data.get("job_fit_percentage")),
    )


def _int_or_none(value: object) -> Optional[int]:
    if value is None:
        return None
    try:
        return max(0, min(100, round(float(value))))
    except (TypeError, ValueError):
        return None


def get_ai_insights(
    resume_text: str,
    facts: dict,
    job_description: Optional[str] = None,
    model: Optional[str] = None,
    language: str = "tr",
) -> AIInsights:
    """Ask Groq for structured qualitative feedback on a resume.

    `language` selects both the system prompt and the output language
    ("tr" or "en"); unknown values fall back to Turkish.

    Raises MissingAPIKeyError if GROQ_API_KEY is not configured, or
    AIAdvisorError for any network/API/parsing failure.
    """
    api_key = _get_api_key()

    try:
        from groq import Groq
    except ImportError as exc:
        raise AIAdvisorError(
            "'groq' paketi kurulu değil. Kurmak için: pip install groq"
        ) from exc

    client = Groq(api_key=api_key)
    system_prompt = _SYSTEM_PROMPTS.get(language, _SYSTEM_PROMPT_TR)
    user_prompt = _build_user_prompt(resume_text, facts, job_description, language)

    try:
        completion = client.chat.completions.create(
            model=model or DEFAULT_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.4,
            max_tokens=4000,
            response_format={"type": "json_object"},
        )
    except Exception as exc:  # noqa: BLE001 - any SDK/network error becomes an AIAdvisorError
        raise AIAdvisorError(f"Groq API isteği başarısız oldu: {exc}") from exc

    content = completion.choices[0].message.content or ""
    return _parse_response(content)
