"""
Mac Notes → Notion 마이그레이터 GUI
실행: python3 gui.py
"""

import sys
import threading
import shutil
from pathlib import Path

import customtkinter as ctk
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).parent / "src"))

from export_notes import list_notes, export_notes
from html_to_notion import html_to_notion_blocks
from notion_uploader import NotionUploader, load_config, save_config


# ── 테마 ─────────────────────────────────────────────────
ctk.set_appearance_mode("light")
ctk.set_default_color_theme("green")

BG        = "#F7F7F5"
CARD      = "#FFFFFF"
TEXT_PRI  = "#1A1A1A"
TEXT_SEC  = "#8A8A8A"
BORDER    = "#E8E8E4"
ACCENT    = "#1A1A1A"
BTN_FG    = "#FFFFFF"
TAG_BG    = "#F0F0EC"


class NoteRow(ctk.CTkFrame):
    """노트 한 줄 — 체크박스 + 제목."""

    def __init__(self, master, title: str, **kwargs):
        super().__init__(master, fg_color=CARD, corner_radius=8, **kwargs)
        self.configure(border_width=1, border_color=BORDER)

        self.var = ctk.BooleanVar(value=False)
        self.var.trace_add("write", lambda *_: master.master.master.master._update_count())

        self.cb = ctk.CTkCheckBox(
            self,
            text=title or "(제목 없음)",
            variable=self.var,
            font=ctk.CTkFont("SF Pro Text", 13),
            text_color=TEXT_PRI,
            fg_color=ACCENT,
            hover_color="#444444",
            border_color=BORDER,
            checkmark_color=BTN_FG,
            corner_radius=4,
        )
        self.cb.pack(side="left", padx=14, pady=10)


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("Notes → Notion")
        self.geometry("480x680")
        self.resizable(False, False)

        self._notes: list[dict] = []
        self._rows: list[NoteRow] = []

        self._build_ui()
        self.after(200, self._load_notes)

    # ── UI 구성 ──────────────────────────────────────────

    def _build_ui(self):
        # ── 헤더
        header = ctk.CTkFrame(self, fg_color=BG)
        header.pack(fill="x", padx=28, pady=(28, 0))

        title_row = ctk.CTkFrame(header, fg_color=BG)
        title_row.pack(fill="x")

        ctk.CTkLabel(
            title_row,
            text="Notes  →  Notion",
            font=ctk.CTkFont("SF Pro Display", 26, "bold"),
            text_color=TEXT_PRI,
        ).pack(side="left", anchor="w")

        ctk.CTkButton(
            title_row, text="⚙", width=32, height=32,
            font=ctk.CTkFont("SF Pro Text", 16),
            fg_color=TAG_BG, text_color=TEXT_SEC,
            hover_color=BORDER, corner_radius=8,
            command=self._open_settings,
        ).pack(side="right", anchor="e")

        ctk.CTkLabel(
            header,
            text="옮길 노트를 선택하고 시작하세요",
            font=ctk.CTkFont("SF Pro Text", 13),
            text_color=TEXT_SEC,
        ).pack(anchor="w", pady=(2, 0))

        # ── 전체 선택 / 해제 + 카운트
        ctrl = ctk.CTkFrame(self, fg_color=BG)
        ctrl.pack(fill="x", padx=28, pady=(18, 6))

        ctk.CTkButton(
            ctrl, text="전체 선택", width=76, height=28,
            font=ctk.CTkFont("SF Pro Text", 12),
            fg_color=TAG_BG, text_color=TEXT_PRI,
            hover_color=BORDER, corner_radius=6,
            command=self._select_all,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            ctrl, text="전체 해제", width=76, height=28,
            font=ctk.CTkFont("SF Pro Text", 12),
            fg_color=TAG_BG, text_color=TEXT_PRI,
            hover_color=BORDER, corner_radius=6,
            command=self._deselect_all,
        ).pack(side="left")

        self._count_label = ctk.CTkLabel(
            ctrl, text="",
            font=ctk.CTkFont("SF Pro Text", 12),
            text_color=TEXT_SEC,
        )
        self._count_label.pack(side="right")

        # ── 노트 목록 (스크롤)
        self._scroll = ctk.CTkScrollableFrame(
            self, fg_color=BG, scrollbar_button_color=BORDER,
            scrollbar_button_hover_color="#CCCCCC",
        )
        self._scroll.pack(fill="both", expand=True, padx=28, pady=(0, 8))

        self._placeholder = ctk.CTkLabel(
            self._scroll, text="노트 목록 불러오는 중...",
            font=ctk.CTkFont("SF Pro Text", 13),
            text_color=TEXT_SEC,
        )
        self._placeholder.pack(pady=40)

        # ── 진행 로그
        self._log_frame = ctk.CTkFrame(self, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER)
        self._log_frame.pack(fill="x", padx=28, pady=(0, 8))

        self._log_box = ctk.CTkTextbox(
            self._log_frame, height=90,
            font=ctk.CTkFont("Menlo", 11),
            fg_color=CARD, text_color=TEXT_SEC,
            border_width=0, state="disabled",
        )
        self._log_box.pack(fill="x", padx=4, pady=4)

        # ── 진행률 바
        self._progress = ctk.CTkProgressBar(self, fg_color=BORDER, progress_color=ACCENT, height=4)
        self._progress.set(0)
        self._progress.pack(fill="x", padx=28, pady=(0, 6))

        # ── 시작 버튼
        self._start_btn = ctk.CTkButton(
            self,
            text="Notion으로 옮기기",
            font=ctk.CTkFont("SF Pro Text", 14, "bold"),
            height=48,
            fg_color=ACCENT,
            hover_color="#333333",
            text_color=BTN_FG,
            corner_radius=10,
            command=self._start_migration,
            state="disabled",
        )
        self._start_btn.pack(fill="x", padx=28, pady=(0, 24))

    # ── 설정 모달 ─────────────────────────────────────────

    def _open_settings(self):
        win = ctk.CTkToplevel(self)
        win.title("Notion 연결 설정")
        win.geometry("420x320")
        win.resizable(False, False)
        win.grab_set()

        # 현재 저장된 값 불러오기
        try:
            token, page_id = load_config()
        except Exception:
            token, page_id = "", ""

        ctk.CTkLabel(win, text="Notion 연결 설정",
                     font=ctk.CTkFont("SF Pro Display", 18, "bold"),
                     text_color=TEXT_PRI).pack(anchor="w", padx=24, pady=(24, 0))
        ctk.CTkLabel(win, text="설정값은 ~/.notesnotion 에 저장됩니다.",
                     font=ctk.CTkFont("SF Pro Text", 12),
                     text_color=TEXT_SEC).pack(anchor="w", padx=24, pady=(2, 16))

        ctk.CTkLabel(win, text="Notion Integration Token (ntn_...)",
                     font=ctk.CTkFont("SF Pro Text", 12), text_color=TEXT_PRI).pack(anchor="w", padx=24)
        token_var = ctk.StringVar(value=token)
        token_entry = ctk.CTkEntry(win, textvariable=token_var, width=370, height=36,
                                   font=ctk.CTkFont("Menlo", 12), show="•")
        token_entry.pack(padx=24, pady=(4, 12))

        ctk.CTkLabel(win, text="Notion 페이지 ID (URL 마지막 32자리)",
                     font=ctk.CTkFont("SF Pro Text", 12), text_color=TEXT_PRI).pack(anchor="w", padx=24)
        page_var = ctk.StringVar(value=page_id)
        page_entry = ctk.CTkEntry(win, textvariable=page_var, width=370, height=36,
                                  font=ctk.CTkFont("Menlo", 12))
        page_entry.pack(padx=24, pady=(4, 20))

        def _save():
            t = token_var.get().strip()
            p = page_var.get().strip().replace("-", "")
            if not t or not p:
                return
            save_config(t, p)
            win.destroy()
            self._log_write("설정이 저장되었습니다.\n")

        ctk.CTkButton(win, text="저장", height=40,
                      font=ctk.CTkFont("SF Pro Text", 14, "bold"),
                      fg_color=ACCENT, hover_color="#333333",
                      text_color=BTN_FG, corner_radius=10,
                      command=_save).pack(fill="x", padx=24)

    # ── 노트 목록 불러오기 ────────────────────────────────

    def _load_notes(self):
        def fetch():
            try:
                notes = list_notes()
                self.after(0, lambda: self._populate_list(notes))
            except Exception as e:
                self.after(0, lambda: self._log_write(f"오류: {e}\n"))

        threading.Thread(target=fetch, daemon=True).start()

    def _populate_list(self, notes: list[dict]):
        self._notes = notes
        self._rows = []
        self._placeholder.destroy()

        for note in notes:
            row = NoteRow(self._scroll, note["title"])
            row.pack(fill="x", pady=3)
            self._rows.append(row)

        self._log_write(f"총 {len(notes)}개 노트를 찾았습니다.\n")
        self._start_btn.configure(state="normal")
        self._update_count()

    def _update_count(self):
        n = sum(r.var.get() for r in self._rows)
        self._count_label.configure(text=f"{n}개 선택됨" if n else "")

    def _select_all(self):
        for r in self._rows:
            r.var.set(True)

    def _deselect_all(self):
        for r in self._rows:
            r.var.set(False)

    # ── 마이그레이션 실행 ─────────────────────────────────

    def _start_migration(self):
        selected = [n for n, r in zip(self._notes, self._rows) if r.var.get()]
        if not selected:
            messagebox.showwarning("선택 필요", "옮길 노트를 하나 이상 선택해 주세요.")
            return

        self._start_btn.configure(state="disabled")
        self._progress.set(0)
        self._log_write(f"\n{len(selected)}개 마이그레이션 시작합니다...\n")

        threading.Thread(target=self._migrate_thread, args=(selected,), daemon=True).start()

    def _migrate_thread(self, selected: list[dict]):
        def log(text):
            self.after(0, lambda t=text: self._log_write(t))

        try:
            token, page_id = load_config()
        except (FileNotFoundError, ValueError) as e:
            log(f"설정 오류: {e}\n")
            self.after(0, lambda: self._start_btn.configure(state="normal"))
            return

        uploader = NotionUploader(token=token, parent_page_id=page_id)

        log("Notion 연결 확인 중...\n")
        if not uploader.test_connection():
            log("연결 실패. .env 파일과 Integration 연결을 확인하세요.\n")
            self.after(0, lambda: self._start_btn.configure(state="normal"))
            return
        log("연결 성공!\n")

        try:
            output_dir = Path(__file__).parent / "output"
            if output_dir.exists():
                shutil.rmtree(output_dir)

            log("Notes에서 내보내는 중...\n")
            exported = export_notes(selected)
        except Exception as e:
            log(f"Notes 내보내기 실패: {e}\n")
            self.after(0, lambda: self._start_btn.configure(state="normal"))
            return

        total = len(exported)
        success = 0

        for i, note in enumerate(exported, 1):
            title = note["title"]
            log(f"[{i}/{total}] {title}\n")

            try:
                html_path = Path(note["html_path"])
                if not html_path.exists():
                    log(f"  ✗ HTML 파일 없음\n")
                    self.after(0, lambda v=i/total: self._progress.set(v))
                    continue

                html = html_path.read_text(encoding="utf-8")
                blocks = html_to_notion_blocks(html, note["note_dir"])
                attachments = note.get("attachments") or []
                if attachments:
                    log(f"  첨부파일 {len(attachments)}개: {', '.join(a['name'] for a in attachments)}\n")
                url = uploader.create_note_page(title, blocks, attachments)

                if url:
                    success += 1
                    log(f"  ✓ 완료\n")
                else:
                    log(f"  ✗ 페이지 생성 실패\n")

            except Exception as e:
                log(f"  ✗ 오류: {e}\n")

            self.after(0, lambda v=i/total: self._progress.set(v))

        log(f"\n완료! {success}/{total}개 성공\nNotion에서 확인해 보세요.\n")
        self.after(0, lambda: self._start_btn.configure(state="normal"))

    # ── 유틸 ─────────────────────────────────────────────

    def _log_write(self, text: str):
        self._log_box.configure(state="normal")
        self._log_box.insert("end", text)
        self._log_box.see("end")
        self._log_box.configure(state="disabled")


def _set_dock_icon():
    try:
        from AppKit import NSApplication, NSImage
        icon_path = str(Path(__file__).parent / "마이그레이션앱아이콘.png")
        if not Path(icon_path).exists():
            icon_path = str(Path(__file__).parent / "아이콘_최종.png")
        if Path(icon_path).exists():
            ns_app = NSApplication.sharedApplication()
            ns_icon = NSImage.alloc().initWithContentsOfFile_(icon_path)
            ns_app.setApplicationIconImage_(ns_icon)
    except Exception:
        pass


if __name__ == "__main__":
    app = App()
    app.after(200, _set_dock_icon)
    app.mainloop()
