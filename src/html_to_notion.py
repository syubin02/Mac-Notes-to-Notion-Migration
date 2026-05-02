"""
Apple Notes HTML을 Notion API 블록 형식으로 변환합니다.

서식 매핑:
  <h1>        → heading_1
  <h2>        → heading_2
  <h3>        → heading_3
  <b>/<strong>→ bold annotation
  <i>/<em>    → italic annotation
  <u>         → underline annotation
  <s>/<strike>→ strikethrough annotation
  <ul><li>    → bulleted_list_item
  <ol><li>    → numbered_list_item
  <img>       → image 블록 (로컬 경로 저장, 나중에 업로드)
  <a href>    → link
  <br>        → 단락 구분
"""

import base64
import mimetypes
import os

from bs4 import BeautifulSoup, NavigableString, Tag
from pathlib import Path


MAX_TEXT_LENGTH = 2000


def _make_text_object(text: str, annotations: dict | None = None) -> dict:
    obj = {
        "type": "text",
        "text": {"content": text[:MAX_TEXT_LENGTH]},
    }
    if annotations:
        obj["annotations"] = annotations
    return obj


def _extract_rich_text(element, base_annotations: dict | None = None) -> list[dict]:
    """HTML 요소에서 rich_text 배열을 재귀적으로 추출합니다."""
    base_annotations = base_annotations or {}
    result = []

    for child in element.children:
        if isinstance(child, NavigableString):
            text = str(child)
            if text:
                result.append(_make_text_object(text, base_annotations.copy() if base_annotations else None))
            continue

        tag = child.name
        if not tag:
            continue

        new_ann = base_annotations.copy()

        if tag in ("b", "strong"):
            new_ann["bold"] = True
        elif tag in ("i", "em"):
            new_ann["italic"] = True
        elif tag == "u":
            new_ann["underline"] = True
        elif tag in ("s", "strike", "del"):
            new_ann["strikethrough"] = True
        elif tag == "code":
            new_ann["code"] = True
        elif tag == "a":
            href = child.get("href", "")
            inner_text = child.get_text()
            if inner_text:
                obj = _make_text_object(inner_text, new_ann.copy() if new_ann else None)
                if href:
                    obj["text"]["link"] = {"url": href}
                result.append(obj)
            continue
        elif tag == "br":
            result.append(_make_text_object("\n"))
            continue
        elif tag in ("span", "font", "div", "p"):
            pass

        result.extend(_extract_rich_text(child, new_ann))

    return result or [_make_text_object("")]


def _make_paragraph_block(rich_text: list[dict]) -> dict:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": rich_text},
    }


def _make_heading_block(level: int, rich_text: list[dict]) -> dict:
    type_name = f"heading_{level}"
    return {
        "object": "block",
        "type": type_name,
        type_name: {"rich_text": rich_text},
    }


def _make_list_item_block(list_type: str, rich_text: list[dict]) -> dict:
    return {
        "object": "block",
        "type": list_type,
        list_type: {"rich_text": rich_text},
    }


def _make_image_placeholder(src: str, note_dir: str) -> dict:
    """이미지 블록 플레이스홀더 (업로드 전 로컬 경로 보관)."""

    # data:image/png;base64,... 형태의 인라인 이미지를 임시 파일로 저장
    if src.startswith("data:"):
        try:
            header, data = src.split(",", 1)
            mime_type = header.split(";")[0].split(":")[1]
            ext = mimetypes.guess_extension(mime_type) or ".bin"
            ext = ext.replace(".jpe", ".jpg")  # .jpe → .jpg 정규화

            img_filename = f"inline_{abs(hash(data))}{ext}"
            local_path = str(Path(note_dir) / img_filename)
            with open(local_path, "wb") as f:
                f.write(base64.b64decode(data))
        except Exception:
            return {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"type": "text", "text": {"content": "[이미지 변환 실패]"}}]},
            }
    else:
        local_path = src
        if not Path(src).is_absolute():
            local_path = str(Path(note_dir) / src)

    return {
        "object": "block",
        "type": "__image_placeholder__",
        "__image_placeholder__": {"local_path": local_path},
    }


def html_to_notion_blocks(html: str, note_dir: str = "") -> list[dict]:
    """
    HTML 문자열을 Notion 블록 리스트로 변환합니다.
    이미지는 __image_placeholder__ 타입으로 포함됩니다.
    """
    soup = BeautifulSoup(html, "lxml")
    body = soup.find("body") or soup

    blocks = []

    def process_element(el):
        if isinstance(el, NavigableString):
            text = str(el).strip()
            if text:
                blocks.append(_make_paragraph_block([_make_text_object(text)]))
            return

        tag = el.name
        if not tag:
            return

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = min(int(tag[1]), 3)
            rich_text = _extract_rich_text(el)
            blocks.append(_make_heading_block(level, rich_text))

        elif tag == "ul":
            for li in el.find_all("li", recursive=False):
                rich_text = _extract_rich_text(li)
                blocks.append(_make_list_item_block("bulleted_list_item", rich_text))

        elif tag == "ol":
            for li in el.find_all("li", recursive=False):
                rich_text = _extract_rich_text(li)
                blocks.append(_make_list_item_block("numbered_list_item", rich_text))

        elif tag == "img":
            src = el.get("src", "")
            if src and not src.startswith("http"):
                blocks.append(_make_image_placeholder(src, note_dir))
            elif src:
                blocks.append({
                    "object": "block",
                    "type": "image",
                    "image": {"type": "external", "external": {"url": src}},
                })

        elif tag in ("p", "div"):
            imgs = el.find_all("img")
            for img in imgs:
                src = img.get("src", "")
                if src:
                    if not src.startswith("http"):
                        blocks.append(_make_image_placeholder(src, note_dir))
                    else:
                        blocks.append({
                            "object": "block",
                            "type": "image",
                            "image": {"type": "external", "external": {"url": src}},
                        })
                    img.decompose()

            rich_text = _extract_rich_text(el)
            text_content = "".join(r["text"]["content"] for r in rich_text).strip()
            if text_content:
                blocks.append(_make_paragraph_block(rich_text))

        elif tag in ("br",):
            pass

        elif tag in ("body", "html", "article", "section", "main"):
            for child in el.children:
                process_element(child)

        else:
            rich_text = _extract_rich_text(el)
            text_content = "".join(r["text"]["content"] for r in rich_text).strip()
            if text_content:
                blocks.append(_make_paragraph_block(rich_text))

    for child in body.children:
        process_element(child)

    return blocks
