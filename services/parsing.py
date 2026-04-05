from __future__ import annotations

import html
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


CHAPTER_HEADING_RE = re.compile(
    r"(?m)^(\u7b2c[0-9\u96f6\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u767e\u5343\u4e07\u4e24\d]+"
    r"[\u7ae0\u56de\u8282\u5377\u90e8\u7bc7].*)$"
)
NAME_RE = re.compile(r"[\u4e00-\u9fff]{2,4}")
STOPWORDS = {
    "\u4ed6\u4eec",
    "\u4f60\u4eec",
    "\u81ea\u5df1",
    "\u4e00\u4e2a",
    "\u65f6\u5019",
    "\u6ca1\u6709",
    "\u4f46\u662f",
    "\u56e0\u4e3a",
    "\u5982\u679c",
    "\u4ec0\u4e48",
    "\u8fd9\u6837",
    "\u4e0d\u662f",
    "\u5c0f\u59d0",
    "\u5c11\u7237",
    "\u7537\u4eba",
    "\u5973\u4eba",
    "\u73b0\u5728",
    "\u7ec8\u4e8e",
    "\u600e\u4e48",
    "\u53ef\u4ee5",
    "\u4e0d\u4f1a",
    "\u4e8b\u60c5",
    "\u58f0\u97f3",
    "\u773c\u795e",
}
GENERIC_NAME_STOPWORDS = {
    "\u7136\u540e",
    "\u7136\u800c",
    "\u8bf4\u5b8c",
    "\u773c\u775b",
    "\u8001\u677f",
    "\u5c06\u519b",
    "\u5e08\u7236",
    "\u795e\u5973",
    "\u53f6\u603b",
    "\u65f6\u5c0f\u59d0",
    "\u5c31\u5728\u8fd9\u65f6",
    "\u6b64\u65f6",
    "\u8fd9\u65f6",
    "\u4e8e\u662f",
}
TRAILING_PARTICLES = {"\u7684"}
ACTION_SUFFIXES = {
    "\u770b",
    "\u8bf4",
    "\u95ee",
    "\u9053",
    "\u60f3",
    "\u7b11",
    "\u54ed",
    "\u53eb",
    "\u558a",
    "\u9a82",
    "\u542c",
    "\u671b",
    "\u76ef",
}
TRAILING_CONTEXT_CHARS = {
    "\u4e00",
    "\u4e86",
    "\u4e5f",
    "\u5c31",
    "\u90fd",
    "\u53c8",
    "\u5f88",
    "\u628a",
    "\u88ab",
    "\u6b63",
    "\u5374",
    "\u6ca1",
    "\u5c06",
    "\u8ba9",
    "\u5411",
    "\u5f80",
    "\u4ece",
    "\u7ed9",
    "\u4fbf",
    "\u8fd8",
    "\u518d",
    "\u624d",
    "\u9762",
}
TITLE_SUFFIXES = {
    "\u603b",
    "\u54e5",
    "\u59d0",
    "\u53d4",
    "\u59e8",
    "\u7237",
    "\u7238",
    "\u5988",
    "\u5c11",
}
ORGANIZATION_SUFFIXES = {
    "\u96c6\u56e2",
    "\u516c\u53f8",
    "\u533b\u9662",
    "\u5b66\u6821",
    "\u9152\u5e97",
}
NON_NAME_SECOND_CHARS = {
    "\u662f",
    "\u5728",
    "\u6709",
    "\u4e86",
    "\u4e0e",
    "\u548c",
    "\u5c06",
    "\u628a",
    "\u88ab",
    "\u4fbf",
    "\u5c31",
    "\u53c8",
    "\u5f88",
    "\u90fd",
    "\u4f46",
    "\u5374",
    "\u8fd8",
    "\u624d",
    "\u518d",
    "\u5411",
    "\u4ece",
    "\u5f80",
    "\u4e0e",
}
SPECIAL_NAME_SUFFIXES = {
    "\u771f\u4eba",
    "\u9053\u957f",
    "\u5927\u5e08",
    "\u6cd5\u5e08",
}
COMPOUND_SURNAMES = {
    "\u6b27\u9633",
    "\u53f8\u9a6c",
    "\u4e0a\u5b98",
    "\u8bf8\u845b",
    "\u53f8\u5f92",
    "\u590f\u4faf",
    "\u5c09\u8fdf",
    "\u516c\u5b59",
    "\u957f\u5b59",
    "\u5b87\u6587",
    "\u8f69\u8f95",
    "\u4e1c\u65b9",
    "\u72ec\u5b64",
    "\u5357\u5bab",
    "\u767e\u91cc",
}
COMMON_SURNAMES = set(
    "\u8d75\u94b1\u5b59\u674e\u5468\u5434\u90d1\u738b\u51af\u9648\u891a\u536b\u848b\u6c88\u97e9\u6768\u6731\u79e6\u5c24\u8bb8"
    "\u4f55\u5415\u65bd\u5f20\u5b54\u66f9\u4e25\u534e\u91d1\u9b4f\u9676\u59dc\u621a\u8c22\u90b9\u55bb\u67cf\u6c34\u7aa6"
    "\u7ae0\u4e91\u82cf\u6f58\u845b\u595a\u8303\u5f6d\u90ce\u9c81\u97e6\u660c\u9a6c\u82d7\u51e4\u82b1\u65b9\u4fde\u4efb"
    "\u8881\u67f3\u9c8d\u53f2\u5510\u8d39\u859b\u96f7\u8d3a\u502a\u6c64\u6ec5\u6bb7\u7f57\u6bd5\u90dd\u90ac\u5b89\u5e38"
    "\u4e50\u4e8e\u65f6\u5085\u76ae\u535e\u9f50\u5eb7\u4f0d\u4f59\u5143\u535c\u987e\u5b5f\u5e73\u9ec4\u548c\u7a46\u8427"
    "\u5c39\u59da\u90b5\u6e5b\u6c6a\u7941\u6bdb\u79b9\u72c4\u7c73\u8d1d\u660e\u81e7\u8ba1\u4f0f\u6210\u6234\u8c08\u5b8b"
    "\u8305\u5e9e\u718a\u7eaa\u8212\u5c48\u9879\u795d\u8463\u6881\u675c\u9611\u84dd\u95f5\u5e2d\u5b63\u9ebb\u5f3a\u8d3e"
    "\u8def\u5a04\u5371\u6c5f\u7ae5\u989c\u90ed\u6885\u76db\u6797\u5201\u949f\u5f90\u90b1\u9a86\u9ad8\u590f\u8521\u7530"
    "\u6a0a\u80e1\u51cc\u970d\u865e\u4e07\u652f\u67ef\u661d\u7ba1\u5362\u83ab\u7ecf\u623f\u88d8\u7f2a\u5e72\u89e3\u5e94"
    "\u5b97\u4e01\u5ba3\u8d32\u9093\u90c1\u5355\u676d\u6d2a\u5305\u8bf8\u5de6\u77f3\u5d14\u5409\u94ae\u9f9a\u7a0b\u5d47"
    "\u90a2\u6ed1\u88f4\u9646\u8363\u7fc1\u8360\u7f8a\u65bc\u60e0\u7504\u9eb4\u5bb6\u5c01\u82ae\u7fa8\u50a8\u9773\u6c72"
    "\u90b4\u7cdc\u677e\u4e95\u6bb5\u5bcc\u5deb\u4e4c\u7126\u5df4\u5f13\u7267\u9697\u5c71\u8c37\u8f66\u4faf\u5b93\u84ec"
    "\u5168\u90c7\u73ed\u4ef0\u79cb\u4ef2\u4f0a\u5bab\u5b81\u4ec7\u683e\u66b4\u7518\u94ad\u5389\u620e\u7956\u6b66\u7b26"
    "\u5218\u666f\u8a79\u675f\u9f99\u53f6\u5e78\u53f8\u97f6\u90dc\u9ece\u84df\u8584\u5370\u5bbf\u767d\u6000\u84b2\u53f0"
    "\u4ece\u9102\u7d22\u54b8\u7c4d\u8d56\u5353\u852c\u5c60\u8499\u6c60\u4e54\u9634\u90c1\u80fd\u82cd\u53cc\u95fb\u83b3"
    "\u515a\u7fdf\u8c2d\u8d21\u52b3\u9022\u59ec\u7533\u6276\u5835\u5189\u5baa\u90e6\u5374\u7489\u6851\u6842\u6fee\u725b"
    "\u5bff\u901a\u8fb9\u6248\u71d5\u51c0\u5c1a\u519c\u6e29\u522b\u5e84\u664f\u67f4\u77bf\u960e\u5145\u6155\u8fde\u8339"
    "\u4e60\u5b93\u827e\u9c7c\u5bb9\u5411\u53e4\u6613\u614e\u6208\u5ed6\u5ebe\u7ec8\u66a8\u5c45\u8861\u6b65\u90fd\u803f"
    "\u6ee1\u5f18\u5305\u56fd\u6587\u5bc7\u5e7f\u7984\u9619\u4e1c\u6bb4\u6c83\u5229"
)


@dataclass(frozen=True)
class ParsedChapter:
    title: str
    content: str
    start_char: int
    end_char: int


def read_source_text(file_path: str | Path) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return _read_text_file(path)
    if suffix == ".docx":
        return _read_docx_text(path)
    if suffix == ".pdf":
        return _read_pdf_text(path)
    raise ValueError(f"Unsupported file type: {suffix}")


def normalize_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    normalized = re.sub(r"[ \t]{2,}", " ", normalized)
    return normalized.strip()


def split_into_chapters(text: str) -> list[ParsedChapter]:
    normalized = normalize_text(text)
    matches = list(CHAPTER_HEADING_RE.finditer(normalized))
    if not matches:
        return [
            ParsedChapter(
                title="Chapter 1",
                content=normalized,
                start_char=0,
                end_char=len(normalized),
            )
        ]

    chapters: list[ParsedChapter] = []
    for index, match in enumerate(matches):
        start = match.start()
        body_start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(normalized)
        title = match.group(1).strip()
        content = normalized[body_start:end].strip()
        if not content:
            content = title
        chapters.append(
            ParsedChapter(
                title=title,
                content=content,
                start_char=start,
                end_char=end,
            )
        )
    return chapters


def summarize_text(text: str, max_chars: int = 120) -> str:
    cleaned = normalize_text(text).replace("\n", " ")
    if len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[:max_chars].rstrip()}..."


def detect_genres(text: str) -> list[str]:
    keyword_map = {
        "\u603b\u88c1": "\u8c6a\u95e8\u603b\u88c1",
        "\u66ff\u5ac1": "\u66ff\u5ac1",
        "\u590d\u4ec7": "\u590d\u4ec7",
        "\u79bb\u5a5a": "\u8ffd\u59bb\u706b\u846c\u573a",
        "\u5951\u7ea6": "\u5148\u5a5a\u540e\u7231",
        "\u8eab\u4efd": "\u771f\u5047\u8eab\u4efd",
        "\u6389\u9a6c": "\u6389\u9a6c",
        "\u9006\u88ad": "\u9006\u88ad",
        "\u8c6a\u95e8": "\u8c6a\u95e8\u6069\u6028",
    }
    results = [genre for keyword, genre in keyword_map.items() if keyword in text]
    return results or ["\u90fd\u5e02\u60c5\u611f", "\u5f3a\u51b2\u7a81\u77ed\u5267"]


def extract_character_candidates(text: str, top_k: int = 6) -> list[str]:
    counter: Counter[str] = Counter()
    for token in NAME_RE.findall(text):
        normalized = normalize_character_candidate(token)
        if normalized is None:
            continue
        counter[normalized] += 1

    selected: list[str] = []
    for name, _ in counter.most_common():
        if any(_is_redundant_name(name, kept) for kept in selected):
            continue
        selected.append(name)
        if len(selected) >= top_k:
            break
    return selected or ["\u5973\u4e3b", "\u7537\u4e3b"]


def normalize_character_candidate(token: str) -> str | None:
    candidate = token.strip()
    if not candidate or len(candidate) < 2:
        return None

    while candidate and candidate[-1] in TRAILING_PARTICLES:
        candidate = candidate[:-1]

    if len(candidate) >= 3 and candidate[-1] in ACTION_SUFFIXES:
        candidate = candidate[:-1]
    while len(candidate) >= 3 and candidate[-1] in TRAILING_CONTEXT_CHARS:
        candidate = candidate[:-1]

    if len(candidate) < 2 or len(candidate) > 4:
        return None
    if candidate in STOPWORDS or candidate in GENERIC_NAME_STOPWORDS:
        return None
    if any(candidate.endswith(suffix) for suffix in ORGANIZATION_SUFFIXES):
        return None
    if "\u7b2c" in candidate or candidate.startswith(("\u8fd9", "\u90a3", "\u6b64")):
        return None
    if len(candidate) == 2 and candidate[1] in TITLE_SUFFIXES:
        return None
    if not _looks_like_character_name(candidate):
        return None
    return candidate


def _looks_like_character_name(candidate: str) -> bool:
    if len(candidate) == 2 and candidate[0] == candidate[1]:
        return True
    if len(candidate) == 2 and candidate[1] in NON_NAME_SECOND_CHARS:
        return False
    if candidate[:2] in COMPOUND_SURNAMES:
        return len(candidate) >= 3
    if any(candidate.endswith(suffix) for suffix in SPECIAL_NAME_SUFFIXES):
        return True
    return candidate[0] in COMMON_SURNAMES


def _is_redundant_name(candidate: str, existing: str) -> bool:
    if candidate == existing:
        return True
    if candidate in existing or existing in candidate:
        return True
    if len(candidate) == len(existing) and candidate[0] == existing[0]:
        diff_count = sum(1 for left, right in zip(candidate, existing, strict=False) if left != right)
        if diff_count <= 1:
            return True
    return False


def _read_text_file(path: Path) -> str:
    encodings = ["utf-8", "utf-8-sig", "gb18030", "utf-16"]
    for encoding in encodings:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def _read_docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        raw_xml = archive.read("word/document.xml").decode("utf-8")
    raw_xml = raw_xml.replace("</w:p>", "\n")
    text = re.sub(r"<[^>]+>", "", raw_xml)
    return html.unescape(text)


def _read_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Parsing PDF requires the pypdf package.") from exc

    reader = PdfReader(str(path))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    if not text.strip():
        raise ValueError(f"No extractable text found in PDF: {path}")
    return text
