"""
Mac Notes → Notion 마이그레이터

사용법:
  1. .env 파일에 NOTION_TOKEN, NOTION_PAGE_ID 설정
  2. python main.py          → 노트 목록 보여주고 선택 후 마이그레이션
  3. python main.py --all    → 전체 노트 선택 없이 바로 마이그레이션
"""

import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from export_notes import list_notes, select_notes_interactively, export_notes
from html_to_notion import html_to_notion_blocks
from notion_uploader import NotionUploader, load_config

OUTPUT_DIR = Path(__file__).parent / "output"


def upload_notes(uploader: NotionUploader, exported: list[dict]):
    print(f"\n[3/3] Notion에 업로드 중... (총 {len(exported)}개)")
    print("  (노트당 약 1-3초 소요됩니다)\n")

    success_count = 0
    fail_count = 0
    results = []

    for i, note in enumerate(exported, 1):
        title = note["title"]
        html_path = Path(note["html_path"])

        print(f"  [{i}/{len(exported)}] {title}")

        if not html_path.exists():
            print(f"    HTML 파일 없음, 건너뜁니다.")
            fail_count += 1
            results.append({"title": title, "status": "failed", "reason": "HTML 파일 없음"})
            continue

        html = html_path.read_text(encoding="utf-8")
        blocks = html_to_notion_blocks(html, note["note_dir"])
        url = uploader.create_note_page(title, blocks, note.get("attachments"))

        if url:
            print(f"    ✓ {url}")
            success_count += 1
            results.append({"title": title, "status": "success", "url": url})
        else:
            fail_count += 1
            results.append({"title": title, "status": "failed", "reason": "업로드 오류"})

    result_path = OUTPUT_DIR / "migration_result.json"
    result_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 50)
    print("마이그레이션 완료")
    print(f"  성공: {success_count}개")
    if fail_count:
        print(f"  실패: {fail_count}개  ← migration_result.json 에서 확인하세요")
    print("=" * 50)


def run_migration(select: bool = True):
    print("=" * 50)
    print("Mac Notes → Notion 마이그레이터")
    print("=" * 50)

    try:
        token, page_id = load_config()
    except (FileNotFoundError, ValueError) as e:
        print(f"\n설정 오류: {e}")
        sys.exit(1)

    uploader = NotionUploader(token=token, parent_page_id=page_id)

    print("\n[1/3] Notion 연결 확인 중...")
    if not uploader.test_connection():
        sys.exit(1)

    print("\n[2/3] Apple Notes 목록 가져오는 중...")
    all_notes = list_notes()
    if not all_notes:
        print("노트가 없습니다.")
        sys.exit(0)

    # 이전에 output/ 캐시가 있으면 지우고 새로 내보내기
    index_path = OUTPUT_DIR / "notes_index.json"
    if index_path.exists():
        index_path.unlink()

    selected = all_notes if not select else select_notes_interactively(all_notes)
    if not selected:
        print("선택된 노트가 없습니다.")
        sys.exit(0)

    exported = export_notes(selected)
    upload_notes(uploader, exported)


if __name__ == "__main__":
    run_migration(select="--all" not in sys.argv)
