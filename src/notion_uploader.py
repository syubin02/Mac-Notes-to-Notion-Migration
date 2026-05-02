"""
Notion API를 사용해 노트를 업로드하는 모듈.

파일 업로드 흐름:
  1. POST /v1/file-uploads  → upload_id, upload_url 수령
  2. PUT {upload_url}       → 파일 전송 (multipart/form-data)
  3. 페이지 블록에 file_upload.id 로 첨부

Rate limit: 초당 3 요청 → 요청마다 0.35초 대기
"""

import time
import mimetypes
import json
from pathlib import Path

import requests
from notion_client import Client
from notion_client.errors import APIResponseError

RATE_LIMIT_DELAY = 0.35


def _wait():
    time.sleep(RATE_LIMIT_DELAY)


class NotionUploader:
    def __init__(self, token: str, parent_page_id: str):
        self.client = Client(auth=token)
        self.token = token
        self.parent_page_id = parent_page_id

    def upload_file(self, file_path: str) -> str | None:
        """
        로컬 파일을 Notion에 업로드하고 file_upload ID를 반환합니다.
        실패하면 None을 반환합니다.
        """
        path = Path(file_path)
        if not path.exists():
            print(f"    [경고] 파일 없음: {file_path}")
            return None

        mime_type, _ = mimetypes.guess_type(str(path))
        mime_type = mime_type or "application/octet-stream"

        try:
            # 1단계: 업로드 객체 생성
            _wait()
            create_resp = requests.post(
                "https://api.notion.com/v1/file_uploads",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Notion-Version": "2022-06-28",
                    "Content-Type": "application/json",
                },
                json={
                    "filename": path.name,
                    "content_type": mime_type,
                },
                timeout=30,
            )
            if not create_resp.ok:
                print(f"    [오류] 업로드 초기화 실패: {create_resp.status_code} {create_resp.text[:200]}")
                return None
            upload_id = create_resp.json()["id"]

            # 2단계: 파일 전송 (POST /v1/file_uploads/{id}/send)
            _wait()
            with open(path, "rb") as f:
                upload_resp = requests.post(
                    f"https://api.notion.com/v1/file_uploads/{upload_id}/send",
                    headers={
                        "Authorization": f"Bearer {self.token}",
                        "Notion-Version": "2022-06-28",
                    },
                    files={"file": (path.name, f, mime_type)},
                    timeout=120,
                )
            if not upload_resp.ok:
                print(f"    [오류] 파일 전송 실패: {upload_resp.status_code} {upload_resp.text[:200]}")
                return None

            return upload_id

        except Exception as e:
            print(f"    [오류] 파일 업로드 실패 ({path.name}): {e}")
            return None

    def _resolve_blocks(self, blocks: list[dict]) -> list[dict]:
        """
        __image_placeholder__ 블록을 실제 Notion image 블록으로 교체합니다.
        이미지 업로드 실패 시 해당 블록은 건너뜁니다.
        """
        resolved = []
        for block in blocks:
            if block.get("type") == "__image_placeholder__":
                local_path = block["__image_placeholder__"]["local_path"]
                upload_id = self.upload_file(local_path)
                if upload_id:
                    resolved.append({
                        "object": "block",
                        "type": "image",
                        "image": {
                            "type": "file_upload",
                            "file_upload": {"id": upload_id},
                        },
                    })
                # 업로드 실패 시 해당 블록 건너뜀
            else:
                resolved.append(block)
        return resolved

    @staticmethod
    def _split_rich_text_blocks(blocks: list[dict]) -> list[dict]:
        """
        rich_text가 100개를 초과하는 블록을 여러 paragraph 블록으로 분리합니다.
        Notion API는 블록당 rich_text 최대 100개를 허용합니다.
        """
        MAX_RT = 100
        TEXT_BLOCK_TYPES = {
            "paragraph", "heading_1", "heading_2", "heading_3",
            "bulleted_list_item", "numbered_list_item", "quote",
        }
        result = []
        for block in blocks:
            btype = block.get("type", "")
            if btype in TEXT_BLOCK_TYPES:
                rt = block.get(btype, {}).get("rich_text", [])
                if len(rt) <= MAX_RT:
                    result.append(block)
                else:
                    # 100개씩 잘라서 모두 paragraph로 출력
                    for i in range(0, len(rt), MAX_RT):
                        result.append({
                            "object": "block",
                            "type": "paragraph",
                            "paragraph": {"rich_text": rt[i:i + MAX_RT]},
                        })
            else:
                result.append(block)
        return result

    def create_note_page(
        self,
        title: str,
        blocks: list[dict],
        attachments: list[dict] | None = None,
    ) -> str | None:
        """
        Notion에 새 페이지를 만들고 블록과 첨부파일을 추가합니다.
        생성된 페이지 URL을 반환합니다.
        """
        resolved_blocks = self._resolve_blocks(blocks)
        resolved_blocks = self._split_rich_text_blocks(resolved_blocks)

        # Notion API는 한 번에 최대 100개 블록만 허용
        CHUNK_SIZE = 100
        first_chunk = resolved_blocks[:CHUNK_SIZE]
        rest_chunks = [resolved_blocks[i:i+CHUNK_SIZE] for i in range(CHUNK_SIZE, len(resolved_blocks), CHUNK_SIZE)]

        try:
            _wait()
            page = self.client.pages.create(
                parent={"page_id": self.parent_page_id},
                properties={
                    "title": {
                        "title": [{"type": "text", "text": {"content": title}}]
                    }
                },
                children=first_chunk,
            )
            page_id = page["id"]

            for chunk in rest_chunks:
                _wait()
                self.client.blocks.children.append(
                    block_id=page_id,
                    children=chunk,
                )

            # 첨부파일(zip 등)을 파일 블록으로 추가
            for att in (attachments or []):
                local_path = att.get("local_path", "")
                if not Path(local_path).exists():
                    print(f"    [경고] 첨부파일 없음: {local_path}")
                    continue
                upload_id = self.upload_file(local_path)
                if upload_id:
                    _wait()
                    self.client.blocks.children.append(
                        block_id=page_id,
                        children=[{
                            "object": "block",
                            "type": "file",
                            "file": {
                                "type": "file_upload",
                                "file_upload": {"id": upload_id},
                            },
                        }],
                    )

            page_url = page.get("url", f"https://notion.so/{page_id.replace('-', '')}")
            return page_url

        except APIResponseError as e:
            print(f"    [오류] 페이지 생성 실패 ({title}): {e}")
            return None

    def test_connection(self) -> bool:
        """API 연결 및 페이지 접근 권한을 확인합니다."""
        try:
            _wait()
            self.client.pages.retrieve(page_id=self.parent_page_id)
            print("연결 성공: Notion 페이지에 접근할 수 있습니다.")
            return True
        except APIResponseError as e:
            print(f"연결 실패: {e}")
            print("\n확인 사항:")
            print("  1. .env 파일의 NOTION_TOKEN 이 올바른지 확인하세요.")
            print("  2. Notion 페이지에 Integration이 연결되어 있는지 확인하세요.")
            print("     (페이지 우상단 '...' → '연결' → Integration 이름)")
            return False


CONFIG_PATH = Path.home() / ".notesnotion"


def save_config(token: str, page_id: str) -> None:
    """설정을 ~/.notesnotion에 저장합니다."""
    CONFIG_PATH.write_text(
        json.dumps({"token": token, "page_id": page_id}, ensure_ascii=False),
        encoding="utf-8",
    )


def load_config() -> tuple[str, str]:
    """설정을 불러옵니다. ~/.notesnotion → .env 순서로 확인합니다."""
    # 1순위: GUI에서 저장한 설정
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            token = data.get("token", "")
            page_id = data.get("page_id", "")
            if token and page_id:
                return token, page_id
        except Exception:
            pass

    # 2순위: .env 파일 (레거시)
    from dotenv import load_dotenv
    import os

    env_path = Path(__file__).parent.parent / ".env"
    if not env_path.exists():
        raise FileNotFoundError(
            "설정이 없습니다. 앱의 ⚙ 버튼을 눌러 Notion 토큰과 페이지 ID를 입력해 주세요."
        )
    load_dotenv(env_path)

    token = os.getenv("NOTION_TOKEN", "")
    page_id = os.getenv("NOTION_PAGE_ID", "")

    if not token or token == "ntn_여기에_토큰_붙여넣기":
        raise ValueError("NOTION_TOKEN이 설정되지 않았습니다. ⚙ 버튼에서 설정해 주세요.")
    if not page_id or page_id == "여기에_페이지ID_붙여넣기":
        raise ValueError("NOTION_PAGE_ID가 설정되지 않았습니다. ⚙ 버튼에서 설정해 주세요.")

    return token, page_id


if __name__ == "__main__":
    import sys

    token, page_id = load_config()
    uploader = NotionUploader(token=token, parent_page_id=page_id)

    if "--test" in sys.argv:
        print("=== 연결 테스트 ===")
        ok = uploader.test_connection()
        if not ok:
            sys.exit(1)

        index_path = Path(__file__).parent.parent / "output" / "notes_index.json"
        if not index_path.exists():
            print("\nnotes_index.json 이 없습니다. 먼저 export_notes.py 를 실행하세요.")
            sys.exit(1)

        notes = json.loads(index_path.read_text(encoding="utf-8"))
        if not notes:
            print("내보낸 노트가 없습니다.")
            sys.exit(0)

        from html_to_notion import html_to_notion_blocks
        note = notes[0]
        print(f"\n테스트 업로드: '{note['title']}'")
        html = Path(note["html_path"]).read_text(encoding="utf-8")
        blocks = html_to_notion_blocks(html, note["note_dir"])
        url = uploader.create_note_page(note["title"], blocks)
        if url:
            print(f"성공! Notion 페이지: {url}")
        else:
            print("실패. 위 오류 메시지를 확인하세요.")
