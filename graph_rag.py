"""Document-driven hybrid GraphRAG with automatic local and Neo4j sync."""
from __future__ import annotations
import hashlib
import json
import logging
import os
import re
import tempfile
from collections import deque
from pathlib import Path
from typing import Any
from rag import KNOWLEDGE_BASE_DIR, retrieve_context

LOGGER = logging.getLogger("InterviewTrainer.GraphRAG")
ROOT = Path(__file__).resolve().parent
GRAPH_PATH = Path(os.getenv("GRAPH_PATH", str(ROOT / "vector_db" / "knowledge_graph.json")))
CONCEPTS = {
 "skill": ["Python", "SQL", "FAISS", "RAG", "Machine Learning", "Deep Learning", "NLP", "Docker", "Kubernetes", "AWS", "Git", "RESTful APIs", "System Design", "Algorithms", "Data Structures", "Communication", "Statistics", "MLOps", "PostgreSQL", "MongoDB", "Redis", "TensorFlow", "PyTorch", "HuggingFace", "LangChain", "Java", "JavaScript", "Flask", "Linux", "Cloud Computing", "Data Analysis"],
 "role": ["AI Engineer", "Machine Learning Engineer", "Software Engineer", "Backend Developer", "Data Scientist", "Data Analyst", "DevOps Engineer", "Cloud Engineer", "Frontend Developer"],
 "technology": ["Neo4j", "IBM Granite", "IBM watsonx.ai", "FAISS", "PostgreSQL", "MongoDB", "Redis", "TensorFlow", "PyTorch", "HuggingFace", "LangChain", "Docker", "Kubernetes", "AWS", "Flask"],
 "topic": ["Interview Readiness", "ATS", "Behavioural Interview", "Coding Interview", "System Design", "DBMS", "Operating Systems", "Aptitude", "Resume Writing", "Data Interpretation", "Time and Work", "Probability"],
 "company": ["IBM", "Google", "Amazon", "Microsoft", "TCS", "Infosys", "Wipro", "Accenture", "Cognizant", "Capgemini"],
}
ROLE_REQUIREMENTS = {
 "AI Engineer": ["Python", "RAG", "NLP", "Deep Learning", "PyTorch", "FAISS"],
 "Machine Learning Engineer": ["Python", "Machine Learning", "Deep Learning", "PyTorch", "Docker", "MLOps"],
 "Software Engineer": ["Python", "Algorithms", "Data Structures", "SQL", "Git", "System Design"],
 "Backend Developer": ["Python", "SQL", "RESTful APIs", "Docker", "PostgreSQL"],
 "Data Scientist": ["Python", "SQL", "Machine Learning", "Statistics", "NLP"],
 "DevOps Engineer": ["Docker", "Kubernetes", "AWS", "Git"],
}
_RELATION_PATTERNS = [
 ("requires", re.compile(r"\b(?:requires?|must have|need(?:s)?|essential for|depends on)\b", re.I)),
 ("uses", re.compile(r"\b(?:uses?|used by|using|built with|powered by|integrates? with)\b", re.I)),
 ("covers", re.compile(r"\b(?:covers?|includes?|addresses?|teaches?|explains?)\b", re.I)),
 ("improves", re.compile(r"\b(?:improves?|enhances?|strengthens?|increases?)\b", re.I)),
 ("supports", re.compile(r"\b(?:supports?|enables?|helps?|facilitates?)\b", re.I)),
]
_STOP = {"The", "This", "That", "These", "Those", "When", "Where", "What", "Which", "There", "They", "Each", "For", "From", "After", "Before", "However", "Finally", "First", "Second", "Then", "In", "On", "A", "An", "If", "All", "Some", "No"}
_NEO4J_SYNC_KEY: str | None = None


def _catalog() -> dict[str, str]:
    return {name: kind for kind, items in CONCEPTS.items() for name in items}


def _files() -> list[Path]:
    directory = Path(KNOWLEDGE_BASE_DIR)
    if not directory.is_absolute():
        directory = ROOT / directory
    if not directory.exists():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in {".txt", ".md", ".pdf", ".docx"})


def _read(path: Path) -> str:
    if path.suffix.lower() in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    try:
        if path.suffix.lower() == ".pdf":
            from rag import extract_text_from_pdf
            return extract_text_from_pdf(str(path))
        if path.suffix.lower() == ".docx":
            from rag import extract_text_from_docx
            return extract_text_from_docx(str(path))
    except Exception as exc:
        LOGGER.warning("Could not extract %s for graph: %s", path.name, exc)
    return ""


def _fingerprint(files: list[Path]) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def _extract_entities(text: str, catalog: dict[str, str]) -> dict[str, str]:
    found: dict[str, str] = {}
    lower = text.casefold()
    for name, kind in catalog.items():
        pattern = r"(?<![\w])" + re.escape(name) + r"(?![\w])"
        if re.search(pattern, text, re.I):
            found[name] = kind
    # Also identify previously uncatalogued named entities (multi-word names and
    # uppercase acronyms) from source text; stopwords and sentence starters excluded.
    for match in re.finditer(r"\b(?:[A-Z][A-Za-z0-9+#.-]*)(?:\s+[A-Z][A-Za-z0-9+#.-]*){1,3}\b|\b[A-Z]{2,8}\b", text):
        name = re.sub(r"\s+", " ", match.group(0)).strip(" .,:;()[]{}")
        if not name or name.split()[0] in _STOP or name.casefold() in {n.casefold() for n in found}:
            continue
        if len(name) > 45 or name.casefold() in {"html", "json", "https", "github"}:
            continue
        # Do not create dozens of incidental phrase variants from titles.
        found.setdefault(name, "entity")
    return found


def _build() -> dict[str, Any]:
    files = _files()
    catalog = _catalog()
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    generated_from = []
    for path in files:
        source = path.name
        text = _read(path)
        if not text.strip():
            continue
        generated_from.append(source)
        entities = _extract_entities(text, catalog)
        for name, kind in entities.items():
            node = nodes.setdefault(name, {"name": name, "label": name, "type": kind, "sources": []})
            if source not in node["sources"]:
                node["sources"].append(source)
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            present = [name for name in entities if re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", sentence, re.I)]
            if len(present) < 2:
                continue
            relation = next((label for label, pattern in _RELATION_PATTERNS if pattern.search(sentence)), "co-mentioned")
            # A directed edge for every pair of entities in one evidence sentence.
            for i, left in enumerate(present):
                for right in present[i + 1:]:
                    edge = {"source": left, "target": right, "relation": relation, "source_file": source, "evidence": sentence[:500]}
                    edges[(left, right, relation, source)] = edge
        # The fixed role map supplements, rather than substitutes for, extraction.
    for role, required in ROLE_REQUIREMENTS.items():
        nodes.setdefault(role, {"name": role, "label": role, "type": "role", "sources": []})
        for skill in required:
            nodes.setdefault(skill, {"name": skill, "label": skill, "type": catalog.get(skill, "skill"), "sources": []})
            edge = {"source": role, "target": skill, "relation": "requires", "source_file": "curated-role-map", "evidence": "Curated role requirement."}
            edges[(role, skill, "requires", "curated-role-map")] = edge
    return {"nodes": nodes, "edges": list(edges.values()), "generated_from": generated_from,
            "source_fingerprints": _fingerprint(files), "backend": "local"}


def _neo4j_configured() -> bool:
    enabled = os.getenv("GRAPH_BACKEND", "neo4j").lower() != "local"
    return enabled and all(os.getenv(k) for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"))


def sync_neo4j(graph: dict[str, Any]) -> bool:
    """Idempotently replace only nodes/edges managed by this application's graph."""
    if not _neo4j_configured():
        return False
    driver = None
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]))
        driver.verify_connectivity()
        nodes = [{"name": n["name"], "kind": n.get("type", "entity"), "sources": n.get("sources", [])} for n in graph["nodes"].values()]
        edges = []
        for e in graph["edges"]:
            key = hashlib.sha256("|".join((e["source"], e["target"], e["relation"], e.get("source_file", ""))).encode()).hexdigest()
            edges.append({"key": key, "source": e["source"], "target": e["target"], "relation": e["relation"], "source_file": e.get("source_file", ""), "evidence": e.get("evidence", "")})
        with driver.session() as db:
            db.execute_write(lambda tx: tx.run("MATCH ()-[r:RELATES_TO {managed_by:'interviewtrainer'}]->() DELETE r").consume())
            db.execute_write(lambda tx: tx.run("MATCH (n:InterviewEntity {managed_by:'interviewtrainer'}) DETACH DELETE n").consume())
            db.execute_write(lambda tx: tx.run("UNWIND $rows AS row MERGE (n:InterviewEntity {name:row.name}) SET n.kind=row.kind, n.sources=row.sources, n.managed_by='interviewtrainer'", rows=nodes).consume())
            db.execute_write(lambda tx: tx.run("UNWIND $rows AS row MATCH (a:InterviewEntity {name:row.source, managed_by:'interviewtrainer'}) MATCH (b:InterviewEntity {name:row.target, managed_by:'interviewtrainer'}) MERGE (a)-[r:RELATES_TO {key:row.key}]->(b) SET r.kind=row.relation, r.source_file=row.source_file, r.evidence=row.evidence, r.managed_by='interviewtrainer'", rows=edges).consume())
        return True
    except Exception as exc:
        LOGGER.warning("Neo4j graph synchronization failed; local graph remains active: %s", exc)
        return False
    finally:
        if driver is not None:
            driver.close()


def build_knowledge_graph(force: bool = False) -> dict[str, Any]:
    global _NEO4J_SYNC_KEY
    files = _files()
    fingerprints = _fingerprint(files)
    graph = None
    if not force and GRAPH_PATH.exists():
        try:
            cached = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
            if cached.get("source_fingerprints") == fingerprints:
                graph = cached
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    if graph is None:
        graph = _build()
        GRAPH_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix="graph-", suffix=".json", dir=GRAPH_PATH.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(graph, fh, ensure_ascii=False, indent=2)
            os.replace(temp_path, GRAPH_PATH)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    if _neo4j_configured():
        sync_key = hashlib.sha256(json.dumps(graph.get("source_fingerprints", {}), sort_keys=True).encode()).hexdigest()
        if _NEO4J_SYNC_KEY != sync_key:
            if sync_neo4j(graph):
                _NEO4J_SYNC_KEY = sync_key
            else:
                graph["backend"] = "local-fallback"
        if _NEO4J_SYNC_KEY == sync_key:
            graph["backend"] = "neo4j"
    return graph


def _neo4j_query(query: str, hops: int) -> dict[str, Any] | None:
    if not _neo4j_configured():
        return None
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]))
        with driver.session() as db:
            rows = list(db.run("MATCH p=(seed:InterviewEntity {managed_by:'interviewtrainer'})-[:RELATES_TO*1..4]-(node:InterviewEntity) WHERE toLower(seed.name) CONTAINS toLower($query) RETURN seed.name AS seed,node.name AS node,[r IN relationships(p) | r.kind] AS rels,node.sources AS sources LIMIT 60", query=query))
        driver.close()
        nodes, edges, sources = {}, [], set()
        for row in rows:
            for name in (row["seed"], row["node"]):
                if name:
                    nodes[name] = {"name": name, "label": name, "type": "entity", "sources": row.get("sources") or []}
            if row["seed"] and row["node"]:
                edges.append({"source": row["seed"], "target": row["node"], "relation": " > ".join(row["rels"] or []), "source_file": ", ".join(row.get("sources") or [])})
            sources.update(row.get("sources") or [])
        return {"nodes": list(nodes.values()), "relationships": edges, "sources": sorted(sources), "backend": "neo4j"}
    except Exception as exc:
        LOGGER.warning("Neo4j query unavailable; using local graph: %s", exc)
        return None


def graph_retrieve(query: str, hops: int = 2, limit: int = 20) -> dict[str, Any]:
    graph = build_knowledge_graph()
    neo = _neo4j_query(query, max(1, min(int(hops), 4)))
    if neo and neo["nodes"]:
        return neo
    q = query.casefold()
    seeds = [name for name in graph["nodes"] if name.casefold() in q]
    if not seeds:
        tokens = set(re.findall(r"[a-z][a-z0-9+#.-]+", q))
        seeds = [name for name in graph["nodes"] if any(token in name.casefold().split() for token in tokens)]
    if not seeds:
        return {"nodes": [], "relationships": [], "sources": [], "backend": graph.get("backend", "local")}
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for edge in graph["edges"]:
        adjacency.setdefault(edge["source"], []).append((edge["target"], edge))
        adjacency.setdefault(edge["target"], []).append((edge["source"], edge))
    visited = set(seeds)
    queue = deque((seed, 0) for seed in seeds)
    relationships = []
    while queue and len(visited) < limit:
        node, depth = queue.popleft()
        if depth >= max(0, min(int(hops), 4)):
            continue
        for other, edge in adjacency.get(node, []):
            relationships.append(edge)
            if other not in visited:
                visited.add(other)
                queue.append((other, depth + 1))
    nodes = [dict(graph["nodes"][name]) for name in visited]
    sources = sorted({src for n in nodes for src in n.get("sources", [])} | {e.get("source_file", "") for e in relationships if e.get("source_file")})
    return {"nodes": nodes, "relationships": relationships[:limit*2], "sources": sources, "backend": graph.get("backend", "local")}


def hybrid_retrieve(query: str, vector_k: int = 4, hops: int = 2) -> dict[str, Any]:
    try:
        docs = retrieve_context(query, k=vector_k)
    except Exception as exc:
        LOGGER.warning("Vector retrieval unavailable: %s", exc)
        docs = []
    graph = graph_retrieve(query, hops=hops)
    vector = [{"text": d.page_content, "source": d.metadata.get("source", "knowledge_base")} for d in docs]
    sources = sorted({d["source"] for d in vector} | set(graph.get("sources", [])))
    return {"vector": vector, "graph": graph,
        "graph_context": [f"{e['source']} --{e['relation']}--> {e['target']} (source: {e.get('source_file','graph')})" for e in graph.get("relationships", [])],
        "sources": sources, "retrieval_backend": graph.get("backend", "local")}


def graph_to_cytoscape(graph_data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {"nodes": [{"data": {"id": n["name"], "label": n["label"], "type": n.get("type", "entity")}} for n in graph_data.get("nodes", [])],
        "edges": [{"data": {"id": f"e{i}", "source": e["source"], "target": e["target"], "label": e["relation"]}} for i, e in enumerate(graph_data.get("relationships", []))]}
