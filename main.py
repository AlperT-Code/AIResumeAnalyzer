"""AI Resume Analyzer - modern masaüstü arayüzü.

CustomTkinter ile modern bir arayüz üzerinden CV dosyası (PDF/DOCX/TXT/PNG/JPG/JPEG) seçilir,
analyzer.py ile deterministik analiz yapılır ve ai_advisor.py aracılığıyla
Groq LLM'den nitel geri bildirim istenir. Ağ/AI çağrısı arka planda bir thread'de
çalışır; böylece arayüz donmaz ve API anahtarı yoksa/başarısız olursa deterministik
sonuçlar yine de gösterilmeye devam eder.
"""

from __future__ import annotations

import threading
import unicodedata
from tkinter import filedialog, messagebox

import customtkinter as ctk

from ai_advisor import AIAdvisorError, AIInsights, MissingAPIKeyError, get_ai_insights
from analyzer import AnalysisResult, ResumeParsingError, analyze, parse_file
from i18n import t

ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")

FONT_FAMILY = "Segoe UI"


def _fix_turkish_key_input(text_widget) -> None:
    """Work around a long-standing Tk/Windows bug where Turkish letters like
    the dotted capital İ get misread as the start of a dead-key sequence,
    silently swallowing the keystroke or combining it with the next one into
    a garbled character. Windows itself already resolves the correct
    character into event.char; inserting that directly and stopping further
    processing bypasses Tk's flawed dead-key detection.
    """
    def _on_key(event):
        if event.char and event.char.isprintable():
            text_widget.insert("insert", event.char)
            return "break"
        return None

    text_widget.bind("<KeyPress>", _on_key)


def _score_color(score: int) -> str:
    if score >= 90:
        return "#16a34a"
    if score >= 75:
        return "#2563eb"
    if score >= 60:
        return "#f59e0b"
    if score >= 40:
        return "#ea580c"
    return "#dc2626"


class Card(ctk.CTkFrame):
    """A rounded content section with a title, used throughout the results panel."""

    def __init__(self, parent, title: str, icon: str = ""):
        super().__init__(parent, corner_radius=14, fg_color=("#f2f4f7", "#1f2229"))
        self.pack(fill="x", padx=4, pady=8)

        header = ctk.CTkLabel(
            self,
            text=f"{icon}  {title}".strip(),
            font=ctk.CTkFont(family=FONT_FAMILY, size=18, weight="bold"),
            anchor="w",
        )
        header.pack(fill="x", padx=18, pady=(16, 6))

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="x", padx=18, pady=(0, 16))


class ResumeAnalyzerApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        # Forces Tcl to treat raw keyboard bytes as UTF-8 instead of the
        # OS's ANSI codepage, which is what garbles Turkish letters like
        # ş/ğ/ü on some Windows setups.
        self.tk.call("encoding", "system", "utf-8")
        self.geometry("1440x980")
        self.minsize(1100, 760)

        self.lang = "tr"
        self._appearance_mode = "Light"
        self.selected_path: str | None = None
        self._last_insights: AIInsights | None = None
        self._last_resume_text: str | None = None
        self._last_job_description: str | None = None
        self._last_result: AnalysisResult | None = None
        self._build_layout()
        self.title(t(self.lang, "window_title"))

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main_panel()

    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkFrame(self, width=340, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nswe")
        sidebar.grid_propagate(False)

        self._app_title_label = ctk.CTkLabel(
            sidebar, wraplength=292, justify="left",
            font=ctk.CTkFont(family=FONT_FAMILY, size=26, weight="bold"),
        )
        self._app_title_label.pack(anchor="w", padx=24, pady=(28, 0))

        self._app_subtitle_label = ctk.CTkLabel(
            sidebar, wraplength=292, justify="left",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            text_color=("#444", "#bbb"),
        )
        self._app_subtitle_label.pack(anchor="w", padx=24, pady=(4, 24))

        self.upload_button = ctk.CTkButton(
            sidebar, height=46,
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            command=self.on_select_file,
        )
        self.upload_button.pack(fill="x", padx=24)

        self.file_label = ctk.CTkLabel(
            sidebar, wraplength=292, justify="left",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            text_color=("#444", "#bbb"),
        )
        self.file_label.pack(anchor="w", padx=24, pady=(8, 20))

        self._target_job_label = ctk.CTkLabel(
            sidebar, wraplength=292, justify="left",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
        )
        self._target_job_label.pack(anchor="w", padx=24)

        self.jd_textbox = ctk.CTkTextbox(
            sidebar, height=140, corner_radius=10,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
        )
        self.jd_textbox.pack(fill="x", padx=24, pady=(6, 20))
        _fix_turkish_key_input(self.jd_textbox)

        self.analyze_button = ctk.CTkButton(
            sidebar, height=48,
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            fg_color="#2563eb", hover_color="#1d4ed8",
            command=self.on_analyze,
        )
        self.analyze_button.pack(fill="x", padx=24)

        self.progress_bar = ctk.CTkProgressBar(sidebar, mode="indeterminate")
        self.status_label = ctk.CTkLabel(
            sidebar, text="", wraplength=292, justify="left",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            text_color=("#444", "#bbb"),
        )
        self.status_label.pack(anchor="w", padx=24, pady=(14, 2))

        # Outline style so it reads as a secondary action next to the solid
        # blue "Analyze" button. Hidden until a result is actually showing.
        self.reset_button = ctk.CTkButton(
            sidebar, height=38,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color="transparent", hover_color=("#e5e7eb", "#2a2e37"),
            border_width=2, border_color=("#2563eb", "#3b82f6"),
            text_color=("#2563eb", "#3b82f6"),
            command=self.on_reset,
        )

        self.appearance_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        self.appearance_frame.pack(fill="x", padx=24, pady=(20, 12))
        self._appearance_label = ctk.CTkLabel(
            self.appearance_frame,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            text_color=("#444", "#bbb"),
        )
        self._appearance_label.pack(anchor="w")
        self.appearance_selector = ctk.CTkSegmentedButton(
            self.appearance_frame, command=self._on_appearance_change,
        )
        self.appearance_selector.pack(fill="x", pady=(4, 0))

        self.language_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        self.language_frame.pack(fill="x", padx=24, pady=(0, 12))
        self._language_label = ctk.CTkLabel(
            self.language_frame,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            text_color=("#444", "#bbb"),
        )
        self._language_label.pack(anchor="w")
        self.language_selector = ctk.CTkSegmentedButton(
            self.language_frame, values=["Türkçe", "English"],
            command=self._on_language_change,
        )
        self.language_selector.set("Türkçe")
        self.language_selector.pack(fill="x", pady=(4, 0))

        self._apply_language()

    def _build_main_panel(self) -> None:
        self.scroll_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll_frame.grid(row=0, column=1, sticky="nswe", padx=20, pady=20)
        self._show_placeholder()

    def _on_appearance_change(self, value: str) -> None:
        self._appearance_mode = "Dark" if value == t(self.lang, "appearance_dark") else "Light"
        ctk.set_appearance_mode(self._appearance_mode)

    def _on_language_change(self, value: str) -> None:
        self.lang = "en" if value == "English" else "tr"
        self._apply_language()
        self.title(t(self.lang, "window_title"))
        if self._last_insights is not None and self._last_result is not None:
            self._reanalyze_ai_in_current_language()
        else:
            self._rerender_main_panel()

    def _apply_language(self) -> None:
        lang = self.lang
        self._app_title_label.configure(text=t(lang, "app_title"))
        self._app_subtitle_label.configure(text=t(lang, "app_subtitle"))
        self.upload_button.configure(text=t(lang, "upload_button"))
        if not self.selected_path:
            self.file_label.configure(text=t(lang, "no_file_selected"))
        self._target_job_label.configure(text=t(lang, "target_job_label"))
        self.analyze_button.configure(text=t(lang, "analyze_button"))
        self.reset_button.configure(text=t(lang, "reset_button"))
        self._appearance_label.configure(text=t(lang, "appearance_label"))
        self.appearance_selector.configure(
            values=[t(lang, "appearance_light"), t(lang, "appearance_dark")]
        )
        self.appearance_selector.set(
            t(lang, "appearance_dark") if self._appearance_mode == "Dark" else t(lang, "appearance_light")
        )
        self._language_label.configure(text=t(lang, "language_label"))

    def _clear_main_panel(self) -> None:
        for widget in self.scroll_frame.winfo_children():
            widget.destroy()

    def _show_placeholder(self) -> None:
        self._last_insights = None
        self._hide_reset_button()
        self._show_input_controls()
        self._show_extra_controls()
        self._clear_main_panel()
        placeholder = ctk.CTkLabel(
            self.scroll_frame,
            text=t(self.lang, "placeholder_text"),
            font=ctk.CTkFont(family=FONT_FAMILY, size=16),
            text_color=("#777", "#888"),
            justify="center",
        )
        placeholder.pack(expand=True, pady=120)

    def _show_reset_button(self) -> None:
        if self.reset_button.winfo_manager() != "pack":
            self.reset_button.pack(fill="x", padx=24, pady=(10, 0), after=self.status_label)

    def _hide_reset_button(self) -> None:
        self.reset_button.pack_forget()

    def _hide_input_controls(self) -> None:
        """Once a result is showing, the upload/job-description/analyze
        controls are no longer needed until the candidate hits reset -
        hiding them keeps the sidebar focused on just the reset button."""
        self.upload_button.pack_forget()
        self.file_label.pack_forget()
        self._target_job_label.pack_forget()
        self.jd_textbox.pack_forget()
        self.analyze_button.pack_forget()

    def _show_input_controls(self) -> None:
        if self.upload_button.winfo_manager() == "pack":
            return
        self.upload_button.pack(fill="x", padx=24, after=self._app_subtitle_label)
        self.file_label.pack(anchor="w", padx=24, pady=(8, 20), after=self.upload_button)
        self._target_job_label.pack(anchor="w", padx=24, after=self.file_label)
        self.jd_textbox.pack(fill="x", padx=24, pady=(6, 20), after=self._target_job_label)
        self.analyze_button.pack(fill="x", padx=24, after=self.jd_textbox)

    def _hide_extra_controls(self) -> None:
        """Once a result is showing, the sidebar is trimmed down to just the
        reset button - the status text and appearance/language selectors are
        hidden until the candidate resets back to the normal input view."""
        self.status_label.pack_forget()
        self.appearance_frame.pack_forget()
        self.language_frame.pack_forget()

    def _show_extra_controls(self) -> None:
        if self.status_label.winfo_manager() == "pack":
            return
        self.status_label.pack(anchor="w", padx=24, pady=(14, 2), after=self.analyze_button)
        self.appearance_frame.pack(fill="x", padx=24, pady=(20, 12), after=self.status_label)
        self.language_frame.pack(fill="x", padx=24, pady=(0, 12), after=self.appearance_frame)

    def _rerender_main_panel(self) -> None:
        """Re-apply the current language to whatever is showing in the main
        panel - the static chrome (card title, section headers) is rebuilt
        in the new language; already-generated AI text itself is left as-is
        since re-translating it would require a fresh API call."""
        if self._last_insights is not None:
            self._clear_main_panel()
            self._ai_card = Card(self.scroll_frame, t(self.lang, "ai_card_title"), "🤖")
            self._render_ai_body(self._ai_card.body, self._last_insights)
        else:
            self._show_placeholder()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def on_select_file(self) -> None:
        path = filedialog.askopenfilename(
            title=t(self.lang, "file_dialog_title"),
            filetypes=[
                (t(self.lang, "file_filter_supported"), "*.pdf *.docx *.doc *.txt *.png *.jpg *.jpeg"),
                (t(self.lang, "file_filter_images"), "*.png *.jpg *.jpeg"),
                (t(self.lang, "file_filter_all"), "*.*"),
            ],
        )
        if not path:
            return
        self.selected_path = path
        self.file_label.configure(text=path)

    def on_reset(self) -> None:
        self.selected_path = None
        self.file_label.configure(text=t(self.lang, "no_file_selected"))
        self.jd_textbox.delete("1.0", "end")
        self._last_resume_text = None
        self._last_job_description = None
        self._last_result = None
        self._set_status("")
        self._show_placeholder()

    def on_analyze(self) -> None:
        if not self.selected_path:
            messagebox.showinfo(t(self.lang, "info_title"), t(self.lang, "info_select_file"))
            return

        job_description = unicodedata.normalize(
            "NFC", self.jd_textbox.get("1.0", "end")
        ).strip()

        self._start_progress()
        self._set_status(t(self.lang, "status_reading"))
        self._clear_main_panel()

        thread = threading.Thread(
            target=self._run_pipeline,
            args=(self.selected_path, job_description, self.lang),
            daemon=True,
        )
        thread.start()

    def _set_status(self, text: str) -> None:
        self.status_label.configure(text=text)

    def _start_progress(self) -> None:
        self.analyze_button.configure(state="disabled")
        self.language_selector.configure(state="disabled")
        self.reset_button.configure(state="disabled")
        # `after=` keeps the bar directly under the status text instead of
        # dropping to the bottom of the sidebar (pack() with no position
        # would otherwise append it below the appearance/language controls,
        # since those are already packed by the time this first runs).
        self.progress_bar.pack(fill="x", padx=24, pady=(4, 0), after=self.status_label)
        self.progress_bar.start()

    # ------------------------------------------------------------------
    # Background pipeline (runs off the UI thread)
    # ------------------------------------------------------------------
    def _run_pipeline(self, path: str, job_description: str, lang: str) -> None:
        try:
            text = parse_file(path)
            result = analyze(text, job_description=job_description or None)
        except ResumeParsingError as exc:
            message = str(exc)
            self.after(0, lambda: self._on_pipeline_error(message))
            return
        except Exception as exc:  # noqa: BLE001 - surface any unexpected failure to the user
            message = t(lang, "unexpected_error", error=exc)
            self.after(0, lambda: self._on_pipeline_error(message))
            return

        self._last_resume_text = text
        self._last_job_description = job_description
        self._last_result = result

        self.after(0, lambda: self._on_deterministic_ready(result))
        self.after(0, lambda: self._set_status(t(lang, "status_ai_loading")))
        self._fetch_and_dispatch_ai(text, result, job_description, lang)

    def _fetch_and_dispatch_ai(
        self, text: str, result: AnalysisResult, job_description: str | None, lang: str
    ) -> None:
        """Call the AI advisor and schedule the matching UI update.

        Shared by the initial analysis pipeline and by a language-switch
        re-fetch, since both just need the same resume text/facts sent
        through in a (possibly different) language.
        """
        try:
            insights = get_ai_insights(
                text, result.to_ai_facts(), job_description=job_description or None, language=lang
            )
        except MissingAPIKeyError as exc:
            message = str(exc)
            self.after(0, lambda: self._on_ai_unavailable(message))
            return
        except AIAdvisorError as exc:
            message = t(lang, "ai_unavailable_error", error=exc)
            self.after(0, lambda: self._on_ai_unavailable(message))
            return

        self.after(0, lambda: self._on_ai_ready(insights))

    def _reanalyze_ai_in_current_language(self) -> None:
        """Re-run just the AI step in the newly selected language, since the
        candidate switched language after already seeing a result."""
        lang = self.lang
        self._start_progress()
        self._set_status(t(lang, "status_ai_loading"))

        self._clear_main_panel()
        self._ai_card = Card(self.scroll_frame, t(lang, "ai_card_title"), "🤖")
        ctk.CTkLabel(
            self._ai_card.body, text=t(lang, "ai_loading"),
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            text_color=("#555", "#aaa"),
        ).pack(anchor="w")

        thread = threading.Thread(
            target=self._fetch_and_dispatch_ai,
            args=(self._last_resume_text, self._last_result, self._last_job_description, lang),
            daemon=True,
        )
        thread.start()

    def _finish_progress(self) -> None:
        self.progress_bar.stop()
        self.progress_bar.pack_forget()
        self.analyze_button.configure(state="normal")
        self.language_selector.configure(state="normal")
        self.reset_button.configure(state="normal")

    def _on_pipeline_error(self, message: str) -> None:
        self._finish_progress()
        self._set_status(t(self.lang, "status_error"))
        self._show_placeholder()
        messagebox.showerror(t(self.lang, "error_title"), message)

    def _on_deterministic_ready(self, result: AnalysisResult) -> None:
        self._clear_main_panel()
        self._ai_card = Card(self.scroll_frame, t(self.lang, "ai_card_title"), "🤖")
        self._ai_loading_label = ctk.CTkLabel(
            self._ai_card.body, text=t(self.lang, "ai_loading"),
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            text_color=("#555", "#aaa"),
        )
        self._ai_loading_label.pack(anchor="w")

    def _on_ai_ready(self, insights: AIInsights) -> None:
        self._finish_progress()
        self._set_status(t(self.lang, "status_done"))
        self._last_insights = insights
        for widget in self._ai_card.body.winfo_children():
            widget.destroy()
        self._render_ai_body(self._ai_card.body, insights)
        self._hide_input_controls()
        self._show_reset_button()
        self._hide_extra_controls()

    def _on_ai_unavailable(self, message: str) -> None:
        self._finish_progress()
        self._set_status(t(self.lang, "status_done_no_ai"))
        for widget in self._ai_card.body.winfo_children():
            widget.destroy()
        ctk.CTkLabel(
            self._ai_card.body,
            text=f"⚠️  {message}",
            wraplength=900, justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            text_color=("#b45309", "#fbbf24"),
        ).pack(anchor="w", fill="x")
        self._hide_input_controls()
        self._show_reset_button()
        self._hide_extra_controls()

    # ------------------------------------------------------------------
    # Rendering helpers - AI insights
    # ------------------------------------------------------------------
    def _render_chip_flow(self, parent, items: list[str], bg: str, fg: str, max_width: int = 860) -> None:
        if not items:
            return
        container = ctk.CTkFrame(parent, fg_color="transparent")
        container.pack(fill="x", anchor="w", pady=(0, 6))

        row = ctk.CTkFrame(container, fg_color="transparent")
        row.pack(fill="x", anchor="w")
        current_width = 0

        for item in items:
            estimated_width = 9 * len(item) + 34
            if current_width + estimated_width > max_width and current_width > 0:
                row = ctk.CTkFrame(container, fg_color="transparent")
                row.pack(fill="x", anchor="w", pady=(4, 0))
                current_width = 0
            ctk.CTkLabel(
                row, text=item, fg_color=bg, text_color=fg, corner_radius=12,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            ).pack(side="left", padx=(0, 6), ipadx=8, ipady=3)
            current_width += estimated_width

    def _render_verdict_banner(self, parent, insights: AIInsights) -> None:
        """The AI's final hire/no-hire call - shown big, bold, and first."""
        if not insights.hire_verdict:
            return
        verdict_lower = insights.hire_verdict.lower()
        if verdict_lower.startswith(("evet", "yes")):
            color = "#16a34a"
            fill = ("#dcfce7", "#0f2e1c")
        elif verdict_lower.startswith(("hayır", "hayir", "no")):
            color = "#dc2626"
            fill = ("#fee2e2", "#3a1414")
        else:
            color = "#d97706"
            fill = ("#fef3c7", "#3a2f0f")

        banner = ctk.CTkFrame(parent, corner_radius=14, fg_color=fill)
        banner.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(
            banner, text=t(self.lang, "verdict_label"), anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=color,
        ).pack(anchor="w", padx=20, pady=(16, 2), fill="x")
        ctk.CTkLabel(
            banner, text=insights.hire_verdict, wraplength=900, justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=28, weight="bold"),
            text_color=color,
        ).pack(anchor="w", padx=20, fill="x")
        if insights.hire_reasoning:
            ctk.CTkLabel(
                banner, text=insights.hire_reasoning, wraplength=900, justify="left", anchor="w",
                font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            ).pack(anchor="w", padx=20, pady=(8, 18), fill="x")
        else:
            ctk.CTkFrame(banner, height=16, fg_color="transparent").pack()

    def _render_job_fit(self, body, insights: AIInsights) -> None:
        """Job-fit percentage + summary - rendered right under the verdict,
        i.e. near the top, whenever a target job description was given."""
        if insights.job_fit_percentage is None and not insights.job_fit_summary:
            return

        if insights.job_fit_percentage is not None:
            pct = insights.job_fit_percentage
            pct_row = ctk.CTkFrame(body, fg_color="transparent")
            pct_row.pack(fill="x", pady=(0, 4))
            ctk.CTkLabel(
                pct_row, text=f"%{pct}",
                font=ctk.CTkFont(family=FONT_FAMILY, size=32, weight="bold"),
                text_color=_score_color(pct),
            ).pack(side="left")
            ctk.CTkLabel(
                pct_row, text=t(self.lang, "job_fit_label"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=14),
                text_color=("#444", "#ccc"),
            ).pack(side="left", padx=(8, 0), pady=(10, 0))
            bar = ctk.CTkProgressBar(body)
            bar.set(pct / 100)
            bar.pack(fill="x", pady=(0, 6))

        if insights.job_fit_summary:
            ctk.CTkLabel(
                body, text=insights.job_fit_summary, wraplength=940, justify="left", anchor="w",
                font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            ).pack(anchor="w", fill="x", pady=(0, 16))

    def _render_ai_body(self, body, insights: AIInsights) -> None:
        self._render_verdict_banner(body, insights)
        self._render_job_fit(body, insights)

        if insights.education_assessment:
            ctk.CTkLabel(
                body, text=t(self.lang, "education_header"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            ).pack(anchor="w", pady=(12, 2))
            ctk.CTkLabel(
                body, text=insights.education_assessment, wraplength=940, justify="left",
                font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            ).pack(anchor="w")

        if insights.experience_assessment:
            ctk.CTkLabel(
                body, text=t(self.lang, "experience_header"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            ).pack(anchor="w", pady=(12, 2))
            ctk.CTkLabel(
                body, text=insights.experience_assessment, wraplength=940, justify="left",
                font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            ).pack(anchor="w")

        self._render_ai_list(body, t(self.lang, "strengths_header"), insights.strengths, "#16a34a")
        self._render_ai_list(body, t(self.lang, "risks_header"), insights.risk_factors, "#dc2626")

        if insights.suitable_roles:
            ctk.CTkLabel(
                body, text=t(self.lang, "roles_header"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            ).pack(anchor="w", pady=(12, 4))
            self._render_chip_flow(body, insights.suitable_roles, "#0891b2", "#ffffff")

        self._render_ai_list(body, t(self.lang, "missing_header"), insights.missing_info, "#ea580c")

    def _render_ai_list(self, parent, title: str, items: list[str], color: str) -> None:
        if not items:
            return
        ctk.CTkLabel(
            parent, text=title, text_color=color,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
        ).pack(anchor="w", pady=(12, 2))
        ctk.CTkLabel(
            parent, text="\n".join(f"• {item}" for item in items),
            justify="left", anchor="w", wraplength=940,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
        ).pack(anchor="w")


if __name__ == "__main__":
    app = ResumeAnalyzerApp()
    app.mainloop()
