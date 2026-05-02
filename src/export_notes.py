"""
Apple Notes를 HTML 파일로 내보내는 모듈.
AppleScript를 통해 Notes 앱에 직접 접근합니다.
"""

import subprocess
import json
import os
import re
import shutil
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent.parent / "output"


def run_applescript(script: str) -> str:
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"AppleScript 오류: {result.stderr.strip()}")
    return result.stdout.strip()


def list_notes() -> list[dict]:
    """Notes 앱에서 모든 노트의 ID와 제목만 가져옵니다 (본문 제외)."""
    script = """
    tell application "Notes"
        set noteList to {}
        set allNotes to every note
        repeat with n in allNotes
            set noteInfo to (id of n) & "|||" & (name of n)
            set end of noteList to noteInfo
        end repeat
        return noteList
    end tell
    """
    raw = run_applescript(script)
    if not raw:
        return []

    notes = []
    for line in raw.split(", "):
        parts = line.split("|||", 1)
        if len(parts) == 2:
            notes.append({
                "id": parts[0].strip(),
                "title": parts[1].strip(),
            })
    return notes


def get_note_body(note_id: str) -> str:
    """특정 노트의 본문(HTML)을 가져옵니다. 노트별로 따로 가져와야 내용 잘림 없음."""
    script = f"""
    tell application "Notes"
        set n to note id "{note_id}"
        return body of n
    end tell
    """
    return run_applescript(script)


def get_note_attachments(note_id: str, note_dir: str) -> list[dict]:
    """첨부파일을 note_dir로 복사하고 로컬 경로 목록을 반환합니다."""
    script = f"""
    tell application "Notes"
        set n to note id "{note_id}"
        set attachCount to count of attachments of n
        set attachList to ""
        repeat with i from 1 to attachCount
            set a to attachment i of n
            set fname to name of a
            set fcontainer to POSIX path of (container of a as alias)
            if attachList is not "" then
                set attachList to attachList & "§§§"
            end if
            set attachList to attachList & fname & "|||" & fcontainer
        end repeat
        return attachList
    end tell
    """
    try:
        raw = run_applescript(script)
        if not raw:
            return []
        note_path = Path(note_dir)
        attachments = []
        for item in raw.strip().split("§§§"):
            parts = item.split("|||", 1)
            if len(parts) != 2:
                continue
            name, container = parts[0].strip(), parts[1].strip()
            src = Path(container) / name
            if not src.exists():
                print(f"    [경고] 첨부파일 원본 없음: {src}")
                continue
            dst = note_path / name
            shutil.copy2(str(src), str(dst))
            attachments.append({"name": name, "local_path": str(dst)})
        return attachments
    except Exception as e:
        print(f"    [경고] 첨부파일 가져오기 실패: {e}")
        return []


def sanitize_filename(name: str) -> str:
    """파일명으로 쓸 수 없는 문자를 제거합니다."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    return name[:100].strip() or "untitled"


def select_notes_interactively(notes: list[dict]) -> list[dict]:
    """터미널에서 번호를 입력해 옮길 노트를 선택합니다."""
    print("\n옮길 노트를 선택하세요:")
    print("  (전체 선택: Enter 또는 'all' 입력)")
    print("  (일부 선택: 번호를 쉼표로 구분해서 입력, 예: 1,3,5)\n")

    for i, note in enumerate(notes, 1):
        print(f"  {i:3d}. {note['title']}")

    print()
    raw = input("선택 > ").strip()

    if not raw or raw.lower() == "all":
        print(f"→ 전체 {len(notes)}개 선택됨")
        return notes

    selected = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(notes):
                selected.append(notes[idx])
            else:
                print(f"  [경고] {part}번은 없는 번호입니다. 건너뜁니다.")
    print(f"→ {len(selected)}개 선택됨")
    return selected


def export_notes(notes: list[dict]) -> list[dict]:
    """
    선택된 노트들을 output/ 디렉토리에 HTML 파일로 내보냅니다.
    반환값: 내보낸 노트 정보 리스트 [{title, html_path, note_dir, attachments}, ...]
    """
    OUTPUT_DIR.mkdir(exist_ok=True)
    exported = []

    for i, note in enumerate(notes, 1):
        safe_title = sanitize_filename(note["title"])
        note_dir = OUTPUT_DIR / f"{i:03d}_{safe_title}"
        note_dir.mkdir(exist_ok=True)

        print(f"  [{i}/{len(notes)}] {note['title']} 내보내는 중...")
        body = get_note_body(note["id"])

        html_path = note_dir / "index.html"
        html_content = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>{note['title']}</title></head>
<body>
{body}
</body>
</html>"""
        html_path.write_text(html_content, encoding="utf-8")

        attachments = get_note_attachments(note["id"], str(note_dir))

        exported.append({
            "title": note["title"],
            "html_path": str(html_path),
            "note_dir": str(note_dir),
            "attachments": attachments,
        })

    index_path = OUTPUT_DIR / "notes_index.json"
    index_path.write_text(json.dumps(exported, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n내보내기 완료. ({len(exported)}개)")
    return exported


if __name__ == "__main__":
    notes = list_notes()
    selected = select_notes_interactively(notes)
    export_notes(selected)
