"""Lightweight FAISS retrieval using persisted TF-IDF vectors (no model downloads)."""
from __future__ import annotations
import json, logging, os, pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import faiss
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parent
KNOWLEDGE_BASE_DIR = os.path.abspath(os.getenv("KNOWLEDGE_BASE_DIR", str(ROOT / "knowledge_base")))
VECTOR_DB_DIR = os.path.abspath(os.getenv("VECTOR_DB_DIR", str(ROOT / "vector_db")))
INDEX_PATH = str(Path(VECTOR_DB_DIR) / "index.faiss")
DOCS_PATH = str(Path(VECTOR_DB_DIR) / "docs.pkl")
VECTORIZER_PATH = str(Path(VECTOR_DB_DIR) / "vectorizer.pkl")
MANIFEST_PATH = str(Path(VECTOR_DB_DIR) / "rag_manifest.json")
logging.getLogger(__name__).addHandler(logging.NullHandler())

@dataclass
class Document:
    page_content: str
    metadata: dict[str, Any]

_index = None
_docs = None
_vectorizer = None


def extract_text_from_pdf(path: str) -> str:
    try:
        import fitz
        with fitz.open(path) as doc:
            return "\n".join(page.get_text() for page in doc)
    except Exception as exc:
        logging.warning("PDF extraction failed for %s: %s", path, exc)
        return ""


def extract_text_from_docx(path: str) -> str:
    try:
        from docx import Document as DocxDocument
        doc = DocxDocument(path)
        return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
    except Exception as exc:
        logging.warning("DOCX extraction failed for %s: %s", path, exc)
        return ""


def split_text_into_chunks(text: str, source_name: str = "", chunk_size: int = 700, chunk_overlap: int = 150) -> list[Document]:
    words = text.split()
    if not words:
        return []
    chunks, start = [], 0
    while start < len(words):
        end, chunk = start, []
        char_count = 0
        while end < len(words) and char_count + len(words[end]) + (1 if chunk else 0) <= chunk_size:
            char_count += len(words[end]) + (1 if chunk else 0)
            chunk.append(words[end]); end += 1
        if end == start:
            end += 1; chunk = [words[start]]
        chunks.append(Document(" ".join(chunk), {"source": source_name}))
        if end >= len(words):
            break
        overlap_count, total = 0, 0
        for word in reversed(chunk):
            if total + len(word) + 1 > chunk_overlap:
                break
            total += len(word) + 1; overlap_count += 1
        start = max(start + 1, end - overlap_count)
    return chunks


def _manifest() -> dict[str, dict[str, int]]:
    root = Path(KNOWLEDGE_BASE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    result = {}
    for path in sorted(root.iterdir()):
        if path.is_file() and path.suffix.lower() in {".txt", ".pdf", ".docx", ".md"}:
            stat = path.stat()
            result[path.name] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return result


def _load_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if ext == ".pdf":
        return extract_text_from_pdf(str(path))
    if ext == ".docx":
        return extract_text_from_docx(str(path))
    return ""


def build_vector_db(force_rebuild: bool = False) -> None:
    global _index, _docs, _vectorizer
    Path(VECTOR_DB_DIR).mkdir(parents=True, exist_ok=True)
    manifest = _manifest()
    try:
        if (not force_rebuild and os.path.exists(INDEX_PATH) and os.path.exists(DOCS_PATH)
                and os.path.exists(VECTORIZER_PATH) and os.path.exists(MANIFEST_PATH)):
            cached = json.loads(Path(MANIFEST_PATH).read_text(encoding="utf-8"))
            if cached == manifest:
                return
    except (OSError, ValueError):
        pass
    documents = []
    for name in manifest:
        content = _load_text(Path(KNOWLEDGE_BASE_DIR) / name)
        documents.extend(split_text_into_chunks(content, name))
    if not documents:
        _index, _docs, _vectorizer = None, None, None
        for path in (INDEX_PATH, DOCS_PATH, VECTORIZER_PATH, MANIFEST_PATH):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        logging.warning("No readable knowledge-base documents to index")
        return
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), max_features=50000, sublinear_tf=True, dtype=np.float32)
    matrix = vectorizer.fit_transform([d.page_content for d in documents]).toarray().astype("float32")
    faiss.normalize_L2(matrix)
    index = faiss.IndexFlatIP(matrix.shape[1])
    index.add(matrix)
    faiss.write_index(index, INDEX_PATH)
    with open(DOCS_PATH, "wb") as fh:
        pickle.dump(documents, fh, protocol=pickle.HIGHEST_PROTOCOL)
    with open(VECTORIZER_PATH, "wb") as fh:
        pickle.dump(vectorizer, fh, protocol=pickle.HIGHEST_PROTOCOL)
    Path(MANIFEST_PATH).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _index, _docs, _vectorizer = index, documents, vectorizer
    logging.info("Built FAISS TF-IDF index for %d chunks", len(documents))


def retrieve_context(query: str, k: int = 3) -> list[Document]:
    global _index, _docs, _vectorizer
    build_vector_db()
    if not (os.path.exists(INDEX_PATH) and os.path.exists(DOCS_PATH) and os.path.exists(VECTORIZER_PATH)):
        return []
    try:
        if _index is None:
            _index = faiss.read_index(INDEX_PATH)
        if _docs is None:
            with open(DOCS_PATH, "rb") as fh:
                _docs = pickle.load(fh)
        if _vectorizer is None:
            with open(VECTORIZER_PATH, "rb") as fh:
                _vectorizer = pickle.load(fh)
        vector = _vectorizer.transform([query]).toarray().astype("float32")
        faiss.normalize_L2(vector)
        _, ids = _index.search(vector, max(1, min(int(k), len(_docs))))
        return [_docs[i] for i in ids[0] if 0 <= i < len(_docs)]
    except Exception as exc:
        logging.exception("FAISS retrieval failed: %s", exc)
        return []

if __name__ == "__main__":
    build_vector_db(force_rebuild=True)
    print(f"Indexed {len(retrieve_context('database transactions', 3))} sample chunks")
