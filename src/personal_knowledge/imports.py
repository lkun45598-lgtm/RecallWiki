from pathlib import Path

from pypdf import PdfReader

from .models import SourceBlock, SourceDoc


class TextUnavailableError(ValueError):
    pass


def parse_path(path: Path, project_id: str) -> SourceDoc:
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() == ".pdf":
        blocks = [SourceBlock(locator=f"page:{i}", text=p.extract_text() or "") for i, p in enumerate(PdfReader(path).pages, 1)]
        kind = "pdf"
    elif path.suffix.lower() in {".md", ".txt"}:
        text = path.read_text(encoding="utf-8-sig")
        blocks = [SourceBlock(locator=f"line:{i}", text=line) for i, line in enumerate(text.splitlines(), 1)]
        kind = "text"
    else:
        raise ValueError("首版支持 .md、.txt 和可提取文字的 .pdf")
    if not any(block.text.strip() for block in blocks):
        raise TextUnavailableError("没有可提取文字，需要检查原件或另行 OCR")
    return SourceDoc(project_id=project_id, kind=kind, uri=path.as_uri(), title=path.name, blocks=blocks)
