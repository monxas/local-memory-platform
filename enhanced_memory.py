#!/usr/bin/env python3
"""
Enhanced Memory System v3.1 - Scalable Architecture
- B1: No rebuild-on-search (cron-based rebuilds)
- B2: Self-contained (no memory_tools.py dependency)
- B3: BM25 + TF-IDF hybrid search
- B4: Incremental index updates (hash-based)
- C1: SQLite metadata storage (scales past 3000+ chunks)
- C2: Dimensionality reduction (2500 features, optimized ngrams)
- C3: Sharded indexes per category with lazy loading
- C4: LRU caching, shard eviction, query optimization
"""

import json
import os
import re
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import pickle
import sys
import traceback
import time
import warnings
import math
from collections import Counter

warnings.filterwarnings('ignore', message='Your stop_words may be inconsistent')

# Re-export ProactiveMemory so documented import path works
try:
    from proactive_memory import ProactiveMemory  # optional local extension
except Exception:  # pragma: no cover
    class ProactiveMemory:
        def __init__(self, *args, **kwargs):
            pass


# Bilingual stop words for proper Spanish/English handling
BILINGUAL_STOP_WORDS = [
    # English
    'a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
    'of', 'with', 'by', 'from', 'is', 'are', 'was', 'were', 'be', 'been',
    'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
    'could', 'should', 'may', 'might', 'can', 'shall', 'it', 'its', 'this',
    'that', 'these', 'those', 'i', 'me', 'my', 'we', 'our', 'you', 'your',
    'he', 'him', 'his', 'she', 'her', 'they', 'them', 'their', 'what',
    'which', 'who', 'whom', 'when', 'where', 'why', 'how', 'not', 'no',
    'all', 'each', 'every', 'both', 'few', 'more', 'most', 'other', 'some',
    'such', 'than', 'too', 'very', 'just', 'about', 'above', 'after',
    'before', 'between', 'into', 'through', 'during', 'out', 'up', 'down',
    'if', 'then', 'so', 'because', 'as', 'until', 'while', 'also', 'only',
    # Spanish
    'el', 'la', 'los', 'las', 'un', 'una', 'unos', 'unas', 'y', 'o',
    'pero', 'en', 'de', 'del', 'al', 'con', 'por', 'para', 'es', 'son',
    'fue', 'ser', 'estar', 'hay', 'no', 'si', 'como', 'más', 'ya', 'se',
    'su', 'sus', 'mi', 'mis', 'tu', 'tus', 'nos', 'le', 'les', 'lo',
    'que', 'qué', 'cual', 'quien', 'donde', 'cuando', 'porque', 'sin',
    'sobre', 'entre', 'hasta', 'desde', 'todo', 'toda', 'todos', 'todas',
    'otro', 'otra', 'otros', 'otras', 'este', 'esta', 'estos', 'estas',
    'ese', 'esa', 'esos', 'esas', 'aquí', 'ahí', 'allí', 'muy', 'bien',
    'tiene', 'hacer', 'puede', 'hay', 'ha', 'he', 'hemos', 'han',
    # Accent-stripped variants
    'mas', 'aqui', 'ahi', 'alli',
    # Markdown/formatting noise
    'md', 'https', 'http', 'com', 'html', 'json', 'yaml', 'yml',
]

# Confidence thresholds
CONFIDENCE_HIGH = 0.3
CONFIDENCE_MEDIUM = 0.1

# File category classification with search boost weights (from memory_tools.py)
FILE_CATEGORIES = {
    'infrastructure': {
        'patterns': ['infrastructure', 'network', 'proxmox', 'cluster', 'ip-map'],
        'type': 'infrastructure',
        'boost': 1.3,
    },
    'service': {
        'patterns': ['services', 'media-pipeline', 'monitoring', 'home-assistant', 'backup'],
        'type': 'service_doc',
        'boost': 1.3,
    },
    'troubleshooting': {
        'patterns': ['troubleshooting/', 'runbook', 'fix', 'error'],
        'type': 'troubleshooting',
        'boost': 1.4,
    },
    'scripts': {
        'patterns': ['scripts', 'inventory', 'cron'],
        'type': 'scripts',
        'boost': 1.1,
    },
    'storage': {
        'patterns': ['storage', 'filesystem', 'nfs', 'disk'],
        'type': 'storage',
        'boost': 1.2,
    },
    'daily_notes': {
        'patterns': ['2026-', '2025-', '2027-'],
        'type': 'daily_notes',
        'boost': 0.85,
    },
    'long_term_memory': {
        'patterns': ['MEMORY.md'],
        'type': 'long_term_memory',
        'boost': 1.0,
    },
    'knowledge': {
        'patterns': [],
        'type': 'knowledge_base',
        'boost': 1.0,
    },
}


def score_to_confidence(score):
    """Convert numeric score to confidence tag and response template."""
    if score >= CONFIDENCE_HIGH:
        return 'HIGH', 'Tengo en memoria que'
    elif score >= CONFIDENCE_MEDIUM:
        return 'MEDIUM', 'Si recuerdo bien'
    else:
        return 'LOW', None


def classify_file(filepath):
    """Classify a file into a category with boost weight."""
    path_str = str(filepath).lower()
    for cat_name, cat_info in FILE_CATEGORIES.items():
        for pattern in cat_info['patterns']:
            if pattern.lower() in path_str:
                return cat_name, cat_info['type'], cat_info['boost']
    return 'knowledge', 'knowledge_base', 1.0


def extract_header_context(content, chunk_start_pos):
    """Find the most recent markdown headers before a chunk position."""
    lines_before = content[:chunk_start_pos].split('\n')
    headers = []
    for line in reversed(lines_before):
        line = line.strip()
        if line.startswith('# '):
            headers.insert(0, line[2:])
            break
        elif line.startswith('## '):
            headers.insert(0, line[3:])
        elif line.startswith('### '):
            headers.insert(0, line[4:])
    return ' > '.join(headers[-3:]) if headers else ''


def extract_tags(content):
    """Extract hashtags, IPs, ports, service names from content."""
    tags = set()
    for ip in re.findall(r'192\.168\.\d+\.\d+', content):
        tags.add(ip)
    for port in re.findall(r':(\d{4,5})\b', content):
        tags.add(f'port:{port}')
    for name in re.findall(r'\b(jellyfin|sonarr|radarr|prowlarr|bazarr|plundrio|immich|paperless|grafana|prometheus|loki|dozzle|cloudflared|wireguard|beszel|stash|audiobookshelf|n8n|nginx|redis|postgres)\b', content, re.I):
        tags.add(name.lower())
    for tag in re.findall(r'#(\w+)', content):
        tags.add(tag.lower())
    return list(tags)


def extract_query_entities(text):
    """Extract high-signal operational entities from a query/content."""
    entities = set()
    for ip in re.findall(r'192\.168\.\d+\.\d+', text):
        entities.add(ip.lower())
    for port in re.findall(r'(?::|\bport\s+|\bpuerto\s+)(\d{4,5})\b', text, re.I):
        entities.add(f'port:{port}')
        entities.add(port)
    service_re = r'\b(jellyfin|sonarr|radarr|prowlarr|bazarr|plundrio|immich|paperless|grafana|prometheus|loki|dozzle|cloudflared|cloudflare|wireguard|beszel|stash|audiobookshelf|n8n|nginx|redis|postgres|postgresql|proxmox|homeassistant|home assistant|openclaw|playwright|docker)\b'
    for name in re.findall(service_re, text, re.I):
        entities.add(name.lower().replace(' ', ''))
    for lxc in re.findall(r'\b(?:lxc|ct|vm)\s*(\d{2,4})\b', text, re.I):
        entities.add(f'id:{lxc}')
        entities.add(lxc)
    for script in re.findall(r'\b[\w.-]+\.sh\b|\b[\w.-]+\.py\b', text):
        entities.add(script.lower())
    return entities


def recency_score_from_meta(meta):
    """Return [0,1] recency score from metadata timestamp or dated filename."""
    ts = meta.get('timestamp') if isinstance(meta, dict) else None
    dt = None
    if ts:
        try:
            dt = datetime.fromisoformat(str(ts).replace('Z', '+00:00')).replace(tzinfo=None)
        except Exception:
            dt = None
    if dt is None:
        m = re.search(r'(20\d{2}-\d{2}-\d{2})', str(meta.get('file', '')) if isinstance(meta, dict) else '')
        if m:
            try:
                dt = datetime.fromisoformat(m.group(1))
            except Exception:
                dt = None
    if dt is None:
        return 0.0
    days = max((datetime.now() - dt).total_seconds() / 86400, 0)
    if days <= 1:
        return 1.0
    if days <= 7:
        return 0.75
    if days <= 30:
        return 0.45
    if days <= 180:
        return 0.20
    return 0.05


def criticality_score(content):
    text = content.lower()
    if '[critical]' in text or '#critical' in text or 'crítico' in text or 'critical' in text:
        return 1.0
    if '[high]' in text or '#high' in text or 'alta' in text:
        return 0.75
    if 'lesson' in text or 'lección' in text or 'root cause' in text or 'blocker' in text:
        return 0.45
    if 'warning' in text or 'warn' in text or 'riesgo' in text:
        return 0.35
    return 0.0


def source_trust_score(meta):
    category = meta.get('category', '') if isinstance(meta, dict) else ''
    file_path = meta.get('file', '') if isinstance(meta, dict) else ''
    if file_path == 'MEMORY.md' or category == 'long_term_memory':
        return 1.0
    if category in {'infrastructure', 'service', 'troubleshooting'}:
        return 0.85
    if category == 'scripts':
        return 0.70
    if category == 'daily_notes':
        return 0.45
    return 0.55


def role_score(content):
    text = content.lower()
    if 'mon pidió' in text or 'mon dijo' in text or 'decisión' in text or 'decision' in text:
        return 1.0
    if 'lessons learned' in text or 'lección' in text or 'current status' in text:
        return 0.65
    return 0.0


def deprecation_penalty(content, deprecation_patterns=None):
    """Return (penalty_multiplier, matched_pattern) for soft-forgotten content."""
    if not deprecation_patterns:
        return 1.0, None

    text = content.lower()
    # Deprecation notes themselves are allowed to surface as corrections.
    if '#deprecation' in text or 'memory deprecation' in text or 'deprecated pattern' in text:
        return 1.0, None

    for pattern in deprecation_patterns:
        pattern = (pattern or '').strip()
        if len(pattern) >= 4 and pattern.lower() in text:
            return 0.20, pattern
    return 1.0, None


def explainable_rank(query, meta, content, tfidf_score, bm25_score, base_score, deprecation_patterns=None):
    """ADR-005 ranking v2: blend relevance with recency, criticality, source trust and entities."""
    query_entities = extract_query_entities(query)
    content_entities = set(meta.get('tags', []) if isinstance(meta, dict) else []) | extract_query_entities(content)
    entity_overlap = query_entities & content_entities
    entity_score = min(len(entity_overlap) / max(len(query_entities), 1), 1.0) if query_entities else 0.0

    recency = recency_score_from_meta(meta)
    criticality = criticality_score(content)
    trust = source_trust_score(meta)
    role = role_score(content)
    semantic = max(float(tfidf_score), float(base_score) * 0.6)
    exact = float(bm25_score)

    penalty, deprecated_pattern = deprecation_penalty(content, deprecation_patterns)

    final = (
        0.50 * semantic +
        0.25 * exact +
        0.10 * entity_score +
        0.05 * recency +
        0.04 * criticality +
        0.03 * trust +
        0.03 * role
    ) * penalty

    why = []
    if tfidf_score >= 0.15:
        why.append(f"semantic:{tfidf_score:.2f}")
    if bm25_score >= 0.25:
        why.append(f"exact:{bm25_score:.2f}")
    if entity_overlap:
        why.append("entities:" + ','.join(sorted(entity_overlap)[:4]))
    if recency >= 0.75:
        why.append("recent")
    if criticality >= 0.75:
        why.append("critical/high")
    elif criticality > 0:
        why.append("lesson/warning")
    if trust >= 0.85:
        why.append("trusted-source")
    if role >= 0.65:
        why.append("decision/lesson")
    if deprecated_pattern:
        why.append(f"deprecated:{deprecated_pattern[:40]}")

    return float(final), {
        'semantic': float(semantic),
        'exact': float(exact),
        'recency': float(recency),
        'criticality': float(criticality),
        'source_trust': float(trust),
        'entity_match': float(entity_score),
        'role': float(role),
        'deprecation_penalty': float(penalty),
    }, why


# ─── BM25 Implementation (B3) ───────────────────────────────────────────

class BM25:
    """Okapi BM25 scoring for keyword-based search."""

    def __init__(self, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.doc_len = []
        self.avgdl = 0
        self.doc_freqs = []  # term -> doc count
        self.idf = {}
        self.doc_term_freqs = []  # per-doc term frequencies
        self.corpus_size = 0
        self.vocabulary = set()

    def _tokenize(self, text):
        """Simple tokenizer matching TF-IDF token pattern."""
        tokens = re.findall(r'(?u)\b[a-zA-Z0-9áéíóúñüÁÉÍÓÚÑÜ._-]{2,}\b', text.lower())
        return [t for t in tokens if t not in BILINGUAL_STOP_WORDS]

    def fit(self, documents):
        """Build BM25 index from documents."""
        self.corpus_size = len(documents)
        self.doc_term_freqs = []
        self.doc_len = []
        df = Counter()  # document frequency per term

        for doc in documents:
            tokens = self._tokenize(doc)
            self.doc_len.append(len(tokens))
            tf = Counter(tokens)
            self.doc_term_freqs.append(tf)
            # Count unique terms per doc for DF
            for term in tf:
                df[term] += 1
            self.vocabulary.update(tf.keys())

        self.avgdl = sum(self.doc_len) / self.corpus_size if self.corpus_size else 1

        # Compute IDF for all terms
        for term, freq in df.items():
            self.idf[term] = math.log((self.corpus_size - freq + 0.5) / (freq + 0.5) + 1)

    def score(self, query):
        """Score all documents against a query. Returns numpy array of scores."""
        query_tokens = self._tokenize(query)
        scores = np.zeros(self.corpus_size)

        for token in query_tokens:
            if token not in self.idf:
                continue
            idf = self.idf[token]
            for i, tf in enumerate(self.doc_term_freqs):
                if token not in tf:
                    continue
                freq = tf[token]
                dl = self.doc_len[i]
                numerator = freq * (self.k1 + 1)
                denominator = freq + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                scores[i] += idf * numerator / denominator

        return scores


# ─── Main Memory System ─────────────────────────────────────────────────

class SmartMemory:
    def __init__(self, workspace=None):
        workspace = workspace or os.environ.get("VERA_MEMORY_WORKSPACE") or os.getcwd()
        self.workspace = Path(workspace)
        self.vector_db = self.workspace / "vector_memory"
        self.vector_db.mkdir(exist_ok=True)
        self.log_file = self.vector_db / "rebuild.log"
        self.hash_registry_file = self.vector_db / "file_hashes.json"

        self.vectorizer = TfidfVectorizer(
            max_features=2500,
            stop_words=BILINGUAL_STOP_WORDS,
            ngram_range=(1, 2),
            max_df=0.92,
            min_df=1,
            sublinear_tf=True,
            strip_accents='unicode',
        )

        self.embeddings = None
        self.documents = []
        self.metadata = []
        self.boosts = []
        self.bm25 = None
        self.fitted = False
        self.last_rebuild = 0

        # C1: SQLite metadata DB
        self.db = None
        try:
            from memory_db import MemoryDB
            self.db = MemoryDB()
        except Exception:
            pass

        # C3: Sharded indexes
        self.shard_mgr = None
        try:
            from memory_shards import ShardManager
            self.shard_mgr = ShardManager()
        except Exception:
            pass

        # C4: Search cache
        self._search_cache = {}
        self._cache_ttl = 120  # seconds

        # Load index if available
        self._load_index()

    def _log(self, message, level="INFO"):
        """Robust logging."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] {level}: {message}\n"
        try:
            with open(self.log_file, 'a') as f:
                f.write(log_entry)
        except:
            pass
        if level in ["ERROR", "WARNING"]:
            print(f"🚨 {message}", file=sys.stderr)
        elif level == "INFO" and os.environ.get("MEMORY_VERBOSE"):
            print(f"ℹ️ {message}", file=sys.stderr)

    def _load_index(self):
        """Load vector index from disk."""
        try:
            import scipy.sparse as sp

            has_embeddings = (self.vector_db / "embeddings.npz").exists()
            has_vectorizer = (self.vector_db / "vectorizer.pkl").exists()
            has_metadata = (self.vector_db / "metadata.json").exists()

            if not (has_embeddings and has_vectorizer and has_metadata):
                return False

            with open(self.vector_db / "vectorizer.pkl", 'rb') as f:
                self.vectorizer = pickle.load(f)

            self.embeddings = sp.load_npz(self.vector_db / "embeddings.npz")

            boosts_path = self.vector_db / "boosts.npy"
            if boosts_path.exists():
                self.boosts = np.load(boosts_path).tolist()
            else:
                self.boosts = [1.0] * self.embeddings.shape[0]

            with open(self.vector_db / "metadata.json", 'r') as f:
                data = json.load(f)
                self.documents = data['documents']
                self.metadata = data['metadata']
                self.last_rebuild = data.get('last_rebuild', 0)
                if not self.last_rebuild and 'last_updated' in data:
                    try:
                        self.last_rebuild = datetime.fromisoformat(data['last_updated']).timestamp()
                    except (ValueError, TypeError):
                        pass

            self.fitted = True

            # Build BM25 index from loaded documents (B3)
            self._build_bm25()

            return True

        except Exception as e:
            self._log(f"Failed to load index: {e}", "ERROR")
            return False

    def _build_bm25(self):
        """Build BM25 index from current documents."""
        if self.documents:
            self.bm25 = BM25()
            self.bm25.fit(self.documents)

    def _clear_rebuild_alert(self):
        flag_file = Path("/tmp/memory-rebuild-failed.txt")
        if flag_file.exists():
            flag_file.unlink()

    def _create_rebuild_alert(self, error_msg):
        flag_file = Path("/tmp/memory-rebuild-failed.txt")
        alert_content = {
            "timestamp": datetime.now().isoformat(),
            "error": error_msg,
            "last_successful_rebuild": self.last_rebuild,
            "age_hours": (time.time() - self.last_rebuild) / 3600 if self.last_rebuild > 0 else 99999
        }
        with open(flag_file, 'w') as f:
            f.write(json.dumps(alert_content, indent=2))

    # ─── File Scanning & Chunking (consolidated from memory_tools.py) ────

    def _scan_files(self):
        """Scan all indexable files in workspace."""
        files = []
        mem = self.workspace / "MEMORY.md"
        if mem.exists():
            files.append(mem)

        memory_dir = self.workspace / "memory"
        if memory_dir.exists():
            for md_file in sorted(memory_dir.glob("*.md")):
                files.append(md_file)
            for subdir in ['infrastructure', 'services', 'troubleshooting']:
                sub_path = memory_dir / subdir
                if sub_path.exists():
                    for md_file in sorted(sub_path.glob("*.md")):
                        files.append(md_file)

        tools = self.workspace / "TOOLS.md"
        if tools.exists():
            files.append(tools)

        return files

    def _chunk_text(self, content, chunk_size=500, overlap=120):
        """Context-preserving chunking."""
        paragraphs = [p.strip() for p in content.split('\n\n') if p.strip()]
        chunks = []
        chunk_positions = []
        current_chunk = []
        current_size = 0
        current_pos = 0

        for paragraph in paragraphs:
            para_size = len(paragraph)
            if current_size + para_size > chunk_size and current_chunk:
                chunk_text = '\n\n'.join(current_chunk)
                if len(chunk_text.strip()) > 40:
                    chunks.append(chunk_text)
                    chunk_positions.append(current_pos)
                if overlap > 0 and current_chunk:
                    last = current_chunk[-1]
                    current_chunk = [last, paragraph]
                    current_size = len(last) + para_size
                else:
                    current_chunk = [paragraph]
                    current_size = para_size
            else:
                if not current_chunk:
                    current_pos = content.find(paragraph)
                current_chunk.append(paragraph)
                current_size += para_size

        if current_chunk:
            chunk_text = '\n\n'.join(current_chunk)
            if len(chunk_text.strip()) > 40:
                chunks.append(chunk_text)
                chunk_positions.append(current_pos)

        return chunks, chunk_positions

    # ─── Hash-based Change Detection (B4) ────────────────────────────────

    def _compute_file_hash(self, filepath):
        """Compute MD5 hash of file contents."""
        h = hashlib.md5()
        with open(filepath, 'rb') as f:
            h.update(f.read())
        return h.hexdigest()

    def _load_hash_registry(self):
        """Load stored file hashes."""
        if self.hash_registry_file.exists():
            try:
                with open(self.hash_registry_file, 'r') as f:
                    return json.load(f)
            except:
                pass
        return {}

    def _save_hash_registry(self, registry):
        """Save file hashes to disk."""
        with open(self.hash_registry_file, 'w') as f:
            json.dump(registry, f, indent=2)

    def _detect_changes(self):
        """Detect which files have changed since last rebuild. Returns (changed, deleted, unchanged)."""
        old_hashes = self._load_hash_registry()
        current_files = self._scan_files()
        new_hashes = {}
        changed = []
        unchanged = []

        for fp in current_files:
            try:
                key = str(fp.relative_to(self.workspace))
            except ValueError:
                key = str(fp)
            h = self._compute_file_hash(fp)
            new_hashes[key] = h
            if old_hashes.get(key) != h:
                changed.append(fp)
            else:
                unchanged.append(fp)

        deleted = [k for k in old_hashes if k not in new_hashes]
        return changed, deleted, unchanged, new_hashes

    # ─── Rebuild (B1: moved to explicit call, B2: self-contained, B4: incremental) ──

    def rebuild_index(self, incremental=True):
        """Rebuild vector index. If incremental=True, only re-process changed files."""
        start = time.time()
        self._clear_rebuild_alert()

        if incremental and self.fitted:
            changed, deleted, unchanged, new_hashes = self._detect_changes()
            if not changed and not deleted:
                elapsed = time.time() - start
                self._log("No changes detected, skipping rebuild")
                if self.db:
                    try:
                        self.db.log_rebuild('incremental', 0, 0, len(self.documents), elapsed, success=True)
                    except Exception as e:
                        self._log(f"Rebuild history warning: {e}", "WARNING")
                print("✅ No changes detected, index is current.")
                return True
            self._log(f"Incremental rebuild: {len(changed)} changed, {len(deleted)} deleted, {len(unchanged)} unchanged")
            print(f"🔄 Incremental rebuild: {len(changed)} changed, {len(deleted)} deleted files...")
        else:
            changed = self._scan_files()
            deleted = []
            new_hashes = {}
            for fp in changed:
                try:
                    key = str(fp.relative_to(self.workspace))
                except ValueError:
                    key = str(fp)
                new_hashes[key] = self._compute_file_hash(fp)
            print(f"🔄 Full rebuild: {len(changed)} files...")

        try:
            # For incremental: keep chunks from unchanged files
            if incremental and self.fitted and self.metadata:
                changed_keys = set()
                for fp in changed:
                    try:
                        changed_keys.add(str(fp.relative_to(self.workspace)))
                    except ValueError:
                        changed_keys.add(str(fp))
                for d in deleted:
                    changed_keys.add(d)

                # Keep existing chunks from unchanged files
                kept_docs = []
                kept_meta = []
                kept_boosts = []
                for doc, meta, boost in zip(self.documents, self.metadata, self.boosts):
                    if meta['file'] not in changed_keys:
                        kept_docs.append(doc)
                        kept_meta.append(meta)
                        kept_boosts.append(boost)
                self._log(f"Keeping {len(kept_docs)} chunks from unchanged files")
            else:
                kept_docs = []
                kept_meta = []
                kept_boosts = []

            # Process changed files
            new_docs = []
            new_meta = []
            new_boosts = []

            for filepath in changed:
                try:
                    content = filepath.read_text(encoding='utf-8', errors='ignore')
                    if len(content.strip()) < 50:
                        continue

                    try:
                        rel_path = filepath.relative_to(self.workspace)
                    except ValueError:
                        rel_path = filepath.name

                    cat_name, file_type, boost = classify_file(rel_path)
                    chunks, positions = self._chunk_text(content)

                    for i, (chunk, pos) in enumerate(zip(chunks, positions)):
                        header_ctx = extract_header_context(content, pos)
                        tags = extract_tags(chunk)

                        enriched = f"[{file_type}] [{rel_path}]"
                        if header_ctx:
                            enriched += f" [{header_ctx}]"
                        enriched += f"\n{chunk}"

                        new_docs.append(enriched)
                        new_boosts.append(boost)
                        new_meta.append({
                            'file': str(rel_path),
                            'chunk_id': i,
                            'category': cat_name,
                            'type': file_type,
                            'boost': boost,
                            'header_context': header_ctx,
                            'tags': tags,
                            'timestamp': datetime.now().isoformat(),
                            'char_count': len(chunk),
                            'preview': chunk[:250].replace('\n', ' '),
                        })
                except Exception as e:
                    self._log(f"Error processing {filepath}: {e}", "WARNING")

            # Merge
            all_docs = kept_docs + new_docs
            all_meta = kept_meta + new_meta
            all_boosts = kept_boosts + new_boosts

            if not all_docs:
                self._log("No documents found!", "ERROR")
                return False

            # Re-fit vectorizer on all documents (must re-fit for consistent feature space)
            import scipy.sparse as sp
            self.embeddings = self.vectorizer.fit_transform(all_docs).astype(np.float32)
            if not sp.issparse(self.embeddings):
                self.embeddings = sp.csr_matrix(self.embeddings)

            self.documents = all_docs
            self.metadata = all_meta
            self.boosts = all_boosts
            self.fitted = True
            self.last_rebuild = time.time()

            # Build BM25 index (B3)
            self._build_bm25()

            # C1: Populate SQLite metadata
            if self.db:
                try:
                    self._sync_to_sqlite(all_meta, new_hashes, incremental, changed, deleted)
                except Exception as e:
                    self._log(f"SQLite sync warning: {e}", "WARNING")

            # C3: Build sharded indexes
            if self.shard_mgr:
                try:
                    cats = self.shard_mgr.build_all(all_docs, all_meta, all_boosts)
                    self._log(f"Built {len(cats)} category shards: {cats}")
                except Exception as e:
                    self._log(f"Shard build warning: {e}", "WARNING")

            # Save everything
            self._save_index()
            self._save_hash_registry(new_hashes)

            elapsed = time.time() - start
            n_files = len(set(m['file'] for m in all_meta))
            if self.db:
                try:
                    rebuild_type = 'incremental' if incremental else 'full'
                    self.db.log_rebuild(rebuild_type, len(changed), len(deleted), len(all_docs), elapsed, success=True)
                except Exception as e:
                    self._log(f"Rebuild history warning: {e}", "WARNING")
            print(f"✅ Index rebuilt in {elapsed:.1f}s: {len(all_docs)} chunks from {n_files} files")
            self._log(f"Rebuild completed: {len(all_docs)} chunks, {n_files} files, {elapsed:.1f}s")
            return True

        except Exception as e:
            elapsed = time.time() - start
            error_msg = f"Rebuild failed: {e}"
            self._log(error_msg, "ERROR")
            self._log(traceback.format_exc(), "ERROR")
            if self.db:
                try:
                    rebuild_type = 'incremental' if incremental else 'full'
                    self.db.log_rebuild(rebuild_type, len(changed) if 'changed' in locals() else 0, len(deleted) if 'deleted' in locals() else 0, len(self.documents), elapsed, success=False, error=error_msg)
                except Exception as history_error:
                    self._log(f"Rebuild history failure warning: {history_error}", "WARNING")
            self._create_rebuild_alert(error_msg)
            print(f"❌ {error_msg}")
            return False

    def _sync_to_sqlite(self, all_meta, new_hashes, incremental, changed, deleted):
        """C1: Sync chunk metadata to SQLite database."""
        if not self.db:
            return
        # Delete removed files
        if deleted:
            for fp in deleted:
                self.db.delete_file(fp)

        # Group meta by file
        files_chunks = {}
        for meta in all_meta:
            fp = meta['file']
            if fp not in files_chunks:
                files_chunks[fp] = []
            files_chunks[fp].append(meta)

        for fp, chunks in files_chunks.items():
            cat = chunks[0].get('category', 'knowledge')
            ft = chunks[0].get('type', 'knowledge_base')
            boost = chunks[0].get('boost', 1.0)
            h = new_hashes.get(fp, '')
            self.db.upsert_file(fp, h, cat, ft, boost, 0, len(chunks))
            self.db.insert_chunks(fp, chunks)

        self.db.update_category_stats()

    def _save_index(self):
        """Save vector index to disk."""
        import scipy.sparse as sp

        with open(self.vector_db / "vectorizer.pkl", 'wb') as f:
            pickle.dump(self.vectorizer, f)

        sparse = self.embeddings if sp.issparse(self.embeddings) else sp.csr_matrix(self.embeddings)
        sp.save_npz(self.vector_db / "embeddings.npz", sparse.astype(np.float32))
        np.save(self.vector_db / "boosts.npy", np.array(self.boosts))

        # Clean up legacy dense file
        legacy = self.vector_db / "embeddings.npy"
        if legacy.exists():
            legacy.unlink()

        with open(self.vector_db / "metadata.json", 'w') as f:
            json.dump({
                'documents': self.documents,
                'metadata': self.metadata,
                'last_updated': datetime.now().isoformat(),
                'last_rebuild': self.last_rebuild,
                'version': '3.0',
                'total_chunks': len(self.documents),
                'total_files': len(set(m['file'] for m in self.metadata)),
            }, f, indent=2)

    def search(self, query, topk=5, min_similarity=0.02, categories=None):
        """B1+B3+C3: Fast search - hybrid BM25+TF-IDF, optional shard targeting."""
        search_start = time.time()
        if not self.fitted:
            self._log("Index not loaded, attempting load...", "WARNING")
            if not self._load_index():
                self._log("No index available. Run 'python enhanced_memory.py rebuild'", "ERROR")
                return []

        # C3: Try sharded search when targeting specific categories
        if categories and self.shard_mgr and self.shard_mgr.available_categories:
            try:
                shard_results = self.shard_mgr.search(query, categories=categories, topk=topk, min_score=min_similarity)
                results = []
                for sr in shard_results:
                    idx = sr['global_index']
                    if idx < len(self.metadata):
                        meta = self.metadata[idx]
                        doc = self.documents[idx]
                        content_lines = doc.split('\n', 1)
                        content = content_lines[1] if len(content_lines) > 1 else doc
                        results.append({
                            'score': sr['score'],
                            'tfidf_score': sr['tfidf_score'],
                            'bm25_score': sr['bm25_score'],
                            'file': meta['file'],
                            'path': f"{meta['file']}#{meta['chunk_id']}",
                            'category': meta.get('category', 'unknown'),
                            'header_context': meta.get('header_context', ''),
                            'tags': meta.get('tags', []),
                            'lines': f"chunk_{meta['chunk_id']}",
                            'content': content[:300] + "..." if len(content) > 300 else content
                        })
                if self.db:
                    try:
                        latency = (time.time() - search_start) * 1000
                        top = results[0] if results else {}
                        conf, _ = score_to_confidence(top.get('score', 0) if top else 0)
                        self.db.log_search(query, 'vector_shard', len(results), top.get('score', 0), latency, conf if results else None, top.get('path'))
                    except Exception as telemetry_error:
                        self._log(f"Search telemetry warning: {telemetry_error}", "WARNING")
                return results
            except Exception as e:
                self._log(f"Shard search fallback to monolithic: {e}", "WARNING")

        try:
            # TF-IDF cosine similarity
            query_vec = self.vectorizer.transform([query])
            tfidf_scores = cosine_similarity(query_vec, self.embeddings).flatten()

            # BM25 scores (B3)
            if self.bm25:
                bm25_raw = self.bm25.score(query)
                # Normalize BM25 to [0,1] range
                bm25_max = bm25_raw.max()
                bm25_scores = bm25_raw / bm25_max if bm25_max > 0 else bm25_raw
            else:
                bm25_scores = np.zeros_like(tfidf_scores)

            # Hybrid baseline. Final ordering uses ADR-005 ranking v2 below.
            hybrid_scores = 0.6 * tfidf_scores + 0.4 * bm25_scores

            # Apply category boosts
            boosts = np.array(self.boosts) if self.boosts else np.ones(len(hybrid_scores))
            boosted_scores = hybrid_scores * boosts

            # ADR-005 ranking v2: score a wider candidate pool with explainable factors.
            candidate_count = min(max(topk * 8, 25), len(boosted_scores))
            candidate_indices = np.argsort(boosted_scores)[::-1][:candidate_count]
            deprecation_patterns = []
            if self.db:
                try:
                    deprecation_patterns = self.db.get_deprecation_patterns()
                except Exception as e:
                    self._log(f"Deprecation pattern warning: {e}", "WARNING")
            ranked_candidates = []
            for idx in candidate_indices:
                meta = self.metadata[idx]
                doc = self.documents[idx]
                content_lines = doc.split('\n', 1)
                content = content_lines[1] if len(content_lines) > 1 else doc
                final_score, score_parts, why = explainable_rank(
                    query, meta, content, tfidf_scores[idx], bm25_scores[idx], boosted_scores[idx], deprecation_patterns
                )
                ranked_candidates.append((final_score, idx, score_parts, why))

            ranked_candidates.sort(key=lambda item: item[0], reverse=True)

            results = []
            for score, idx, score_parts, why in ranked_candidates[:topk]:
                if score >= min_similarity:
                    meta = self.metadata[idx]
                    # Strip enrichment prefix
                    doc = self.documents[idx]
                    content_lines = doc.split('\n', 1)
                    content = content_lines[1] if len(content_lines) > 1 else doc

                    results.append({
                        'score': float(score),
                        'tfidf_score': float(tfidf_scores[idx]),
                        'bm25_score': float(bm25_scores[idx]),
                        'legacy_score': float(boosted_scores[idx]),
                        'score_parts': score_parts,
                        'why': why,
                        'file': meta['file'],
                        'path': f"{meta['file']}#{meta['chunk_id']}",
                        'category': meta.get('category', 'unknown'),
                        'header_context': meta.get('header_context', ''),
                        'tags': meta.get('tags', []),
                        'lines': f"chunk_{meta['chunk_id']}",
                        'content': content[:300] + "..." if len(content) > 300 else content
                    })

            if self.db:
                try:
                    latency = (time.time() - search_start) * 1000
                    top = results[0] if results else {}
                    conf, _ = score_to_confidence(top.get('score', 0) if top else 0)
                    self.db.log_search(query, 'vector', len(results), top.get('score', 0), latency, conf if results else None, top.get('path'))
                except Exception as telemetry_error:
                    self._log(f"Search telemetry warning: {telemetry_error}", "WARNING")
            return results

        except Exception as e:
            self._log(f"Search failed: {e}", "ERROR")
            if self.db:
                try:
                    latency = (time.time() - search_start) * 1000
                    self.db.log_search(query, 'vector_error', 0, 0, latency, None, None)
                except Exception:
                    pass
            return []

    def status(self):
        """Get detailed system status."""
        health = self._health_check()
        print(f"🧠 Enhanced Memory System v3.0 Status")
        print(f"📊 Health: {'✅ Healthy' if health['healthy'] else '⚠️ Needs Attention'}")
        print(f"📚 Documents: {health['document_count']} chunks indexed")
        print(f"⏰ Last Rebuild: {datetime.fromtimestamp(self.last_rebuild).isoformat() if self.last_rebuild > 0 else 'never'}")
        print(f"📅 Age: {health['age_hours']:.1f} hours")
        print(f"🔍 BM25: {'✅ Active' if self.bm25 else '❌ Not loaded'}")

        # Show incremental status
        if self.hash_registry_file.exists():
            hashes = self._load_hash_registry()
            print(f"📋 Hash registry: {len(hashes)} files tracked")

        if health['issues']:
            print(f"⚠️ Issues:")
            for issue in health['issues']:
                print(f"   • {issue}")

        if Path("/tmp/memory-rebuild-failed.txt").exists():
            print(f"🚨 Alert flag active")

        # C1: SQLite stats
        if self.db:
            try:
                stats = self.db.get_stats()
                print(f"💾 SQLite DB: {stats['db_size_kb']:.1f}KB, {stats['total_chunks']} chunks")
                if stats['categories']:
                    cats = ', '.join(f"{k}:{v}" for k, v in sorted(stats['categories'].items(), key=lambda x: -x[1]))
                    print(f"📂 Categories: {cats}")
            except Exception:
                print(f"💾 SQLite: not initialized")

        # C3: Shard stats
        if self.shard_mgr:
            try:
                ss = self.shard_mgr.stats()
                print(f"🔀 Shards: {ss['shards_on_disk']} on disk, {ss['shards_loaded']} loaded ({ss['memory_mb']:.1f}MB)")
                if ss['cache_size'] > 0:
                    print(f"💨 Cache: {ss['cache_size']} entries, {ss['cache_hit_rate']:.0%} hit rate")
            except Exception:
                print(f"🔀 Shards: not initialized")

        # Check for pending changes
        if self.fitted:
            changed, deleted, _, _ = self._detect_changes()
            if changed or deleted:
                print(f"📝 Pending changes: {len(changed)} modified, {len(deleted)} deleted")
            else:
                print(f"✅ Index is current (no pending changes)")

        return health

    def force_rebuild(self):
        """Force full rebuild."""
        self._log("Force rebuild requested")
        return self.rebuild_index(incremental=False)

    def _health_check(self):
        """Health check of memory system."""
        issues = []
        needs_attention = False

        if self.last_rebuild > 0:
            age_hours = (time.time() - self.last_rebuild) / 3600
            if age_hours > 24:
                issues.append(f"Index is {age_hours:.1f}h old (>24h)")
                needs_attention = True
        else:
            age_hours = 99999

        if not self.fitted:
            issues.append("Index not fitted")
            needs_attention = True
        elif len(self.documents) == 0:
            issues.append("Index is empty")
            needs_attention = True

        has_embeddings = (self.vector_db / "embeddings.npz").exists()
        missing = []
        if not has_embeddings: missing.append("embeddings.npz")
        if not (self.vector_db / "vectorizer.pkl").exists(): missing.append("vectorizer.pkl")
        if not (self.vector_db / "metadata.json").exists(): missing.append("metadata.json")
        if missing:
            issues.append(f"Missing: {missing}")
            needs_attention = True

        return {
            'healthy': not needs_attention,
            'needs_attention': needs_attention,
            'issues': issues,
            'age_hours': age_hours,
            'document_count': len(self.documents) if self.fitted else 0
        }

    def log_detailed_experience(self, event_description, technical_details=None, commands_used=None, lessons_learned=None, tags=None):
        """Auto-logging function for detailed experiences."""
        today = datetime.now().strftime("%Y-%m-%d")
        timestamp = datetime.now().strftime("%H:%M")
        memory_file = self.workspace / "memory" / f"{today}.md"
        (self.workspace / "memory").mkdir(exist_ok=True)

        content = f"## [{timestamp}] {event_description}"
        if tags:
            content += f" #{' #'.join(tags)}"
        content += "\n\n"
        if technical_details:
            content += f"### Technical Details\n{technical_details}\n\n"
        if commands_used:
            content += f"### Commands Used\n```bash\n{commands_used}\n```\n\n"
        if lessons_learned:
            content += f"### Lessons Learned\n{lessons_learned}\n\n"
        content += "---\n\n"

        with open(memory_file, 'a') as f:
            f.write(content)

        self._log(f"Experience logged to {memory_file}")
        return str(memory_file)


# ─── Global Instance ────────────────────────────────────────────────────

_smart_memory = SmartMemory()


def memory_search(query, max_results=5):
    """Enhanced memory search function - drop-in replacement."""
    results = _smart_memory.search(query, topk=max_results, min_similarity=0.02)
    return [{
        'score': r['score'],
        'path': r['path'],
        'lines': r['lines'],
        'content': r['content'],
        'category': r.get('category'),
        'tfidf_score': r.get('tfidf_score'),
        'bm25_score': r.get('bm25_score'),
        'legacy_score': r.get('legacy_score'),
        'score_parts': r.get('score_parts', {}),
        'why': r.get('why', [])
    } for r in results]


def log_experience(description, details=None, commands=None, lessons=None, tags=None):
    """Easy logging function."""
    return _smart_memory.log_detailed_experience(description, details, commands, lessons, tags)


def remember_item(content, item_type='fact', confidence='HIGH', tags=None):
    """Durably remember a fact/lesson/rule in daily notes and lifecycle DB."""
    tag_list = tags or ['remembered']
    path = _smart_memory.log_detailed_experience(
        f"Remembered {item_type}",
        technical_details=content,
        tags=tag_list + [item_type]
    )
    item_id = None
    if _smart_memory.db:
        item_id = _smart_memory.db.record_memory_item(item_type, content, source=path, confidence=confidence, tags=tag_list)
    return path, item_id


def soft_forget(pattern, reason):
    """Soft-forget by recording a deprecation instead of destructive deletion."""
    today = datetime.now().strftime("%Y-%m-%d")
    memory_file = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory" / f"{today}.md"
    memory_file.parent.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%H:%M")
    content = (
        f"## [{timestamp}] Memory deprecation #deprecation #forget\n\n"
        f"### Pattern\n{pattern}\n\n"
        f"### Reason\n{reason}\n\n"
        f"### Policy\nSoft-forget only: do not delete history; prefer newer deprecation note when answering.\n\n---\n\n"
    )
    with open(memory_file, 'a') as f:
        f.write(content)
    affected = 0
    if _smart_memory.db:
        affected = _smart_memory.db.deprecate_memory_items(pattern, reason)
    return str(memory_file), affected


def distill_daily_memory(date_str=None):
    """Create a compact daily distillation artifact from raw daily notes."""
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    source = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory" / f"{date_str}.md"
    if not source.exists():
        return None, f"No daily memory found for {date_str}"
    text = source.read_text()
    sections = [s.strip() for s in text.split('\n## ') if s.strip()]
    selected = []
    for section in sections:
        lower = section.lower()
        if any(k in lower for k in ['decision', 'decisión', 'lesson', 'lección', 'blocker', 'adr-', 'implemented', 'critical', 'crítico', 'status']):
            title = section.split('\n', 1)[0].strip('# ')
            snippet = re.sub(r'\s+', ' ', section[:500]).strip()
            selected.append((title, snippet))
    out_dir = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory" / "distilled"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{date_str}-distilled.md"
    lines = [f"# Distilled Memory — {date_str}", "", f"Source: `{source}`", "", "## Key Durable Items", ""]
    if selected:
        for title, snippet in selected[:25]:
            lines.append(f"- **{title}** — {snippet[:350]}")
    else:
        lines.append("- No high-signal durable items detected automatically.")
    lines.append("")
    out.write_text('\n'.join(lines))
    if _smart_memory.db:
        _smart_memory.db.record_memory_item('distillation', f"Daily distillation for {date_str}: {len(selected)} items", source=str(out), confidence='MEDIUM', tags=['distillation'])
    return str(out), f"{len(selected)} items"


# ─── AUTO-LOGGING HOOKS ─────────────────────────────────────────────────

class AutoLogger:
    """Detects technical work patterns and auto-logs experiences."""

    TECHNICAL_PATTERNS = {
        'ssh_session': {
            'triggers': [r'ssh\s+\S+', r'pct\s+exec\s+\d+'],
            'tags': ['ssh', 'infrastructure'],
        },
        'debugging': {
            'triggers': [r'journalctl', r'docker\s+logs', r'systemctl\s+(status|restart)',
                         r'tail\s+-f', r'grep\s+.*log', r'strace', r'tcpdump'],
            'tags': ['debugging', 'troubleshooting'],
        },
        'config_change': {
            'triggers': [r'(nano|vim|cat\s*>|tee)\s+.*(\.conf|\.yml|\.yaml|\.env|\.toml|\.ini)',
                         r'docker\s+compose\s+(up|down|restart)',
                         r'systemctl\s+(enable|disable|reload)',
                         r'sed\s+-i', r'echo\s+.*>>'],
            'tags': ['config', 'change'],
        },
        'installation': {
            'triggers': [r'apt\s+(install|upgrade|dist-upgrade)',
                         r'pip\s+install', r'npm\s+install',
                         r'docker\s+pull', r'docker\s+compose\s+up\s+-d',
                         r'curl\s+.*\|\s*(bash|sh)', r'wget\s+.*&&'],
            'tags': ['installation', 'setup'],
        },
        'network': {
            'triggers': [r'iptables', r'ufw\s+(allow|deny|enable)',
                         r'cloudflared', r'certbot', r'nginx\s+-t',
                         r'tunnel-sync'],
            'tags': ['network', 'security'],
        },
    }

    def __init__(self, workspace=None):
        workspace = workspace or os.environ.get("VERA_MEMORY_WORKSPACE") or os.getcwd()
        self.workspace = Path(workspace)
        self.session_actions = []
        self._last_log_time = 0
        self._min_log_interval = 30

    def detect_pattern(self, command_text):
        if not command_text:
            return None
        for pattern_name, info in self.TECHNICAL_PATTERNS.items():
            for regex in info['triggers']:
                if re.search(regex, command_text, re.IGNORECASE):
                    return pattern_name, info['tags']
        return None

    def track_action(self, action_type, command="", output="", exit_code=0, target_host="local"):
        entry = {
            'timestamp': datetime.now().isoformat(),
            'action_type': action_type,
            'command': command,
            'output_snippet': (output or '')[-500:],
            'exit_code': exit_code,
            'target_host': target_host,
            'pattern': None,
            'tags': [],
        }
        detection = self.detect_pattern(command)
        if detection:
            entry['pattern'], entry['tags'] = detection
        self.session_actions.append(entry)
        return entry

    def should_auto_log(self):
        if not self.session_actions:
            return False
        now = time.time()
        if now - self._last_log_time < self._min_log_interval:
            return False
        return any(a.get('pattern') for a in self.session_actions)

    def detect_and_log(self, action_type="exec", command="", output="", exit_code=0, target_host="local"):
        self.track_action(action_type, command, output, exit_code, target_host)
        if not self.should_auto_log():
            return None
        return self.flush_log()

    def flush_log(self):
        if not self.session_actions:
            return None
        technical = [a for a in self.session_actions if a.get('pattern')]
        if not technical:
            self.session_actions.clear()
            return None

        by_pattern = {}
        for a in technical:
            by_pattern.setdefault(a['pattern'], []).append(a)

        description = f"Auto-logged: {', '.join(by_pattern.keys())}"
        commands_list = [a['command'] for a in technical if a['command']]
        hosts = set(a['target_host'] for a in technical)
        all_tags = set(tag for a in technical for tag in a.get('tags', []))

        details = f"Hosts: {', '.join(hosts)}\nActions: {len(technical)} technical commands"
        commands_str = "\n".join(commands_list[:15])
        errors = [a for a in technical if a['exit_code'] != 0]
        successes = [a for a in technical if a['exit_code'] == 0 and a == technical[-1]]
        lessons = f"Encountered {len(errors)} error(s), resolved successfully." if errors and successes else None

        all_tags.add('auto-logged')
        result = log_experience(description=description, details=details, commands=commands_str, lessons=lessons, tags=list(all_tags))
        self._last_log_time = time.time()
        self.session_actions.clear()
        return result

    def summarize_session(self, session_description=None):
        if not self.session_actions:
            return None
        total = len(self.session_actions)
        technical = [a for a in self.session_actions if a.get('pattern')]
        errors = [a for a in self.session_actions if a.get('exit_code', 0) != 0]
        hosts = list(set(a['target_host'] for a in self.session_actions))
        patterns = list(set(a['pattern'] for a in technical if a.get('pattern')))

        summary_desc = session_description or f"Session summary: {', '.join(patterns) if patterns else 'general work'}"
        details = f"Total actions: {total} ({len(technical)} technical)\nPatterns: {', '.join(patterns) or 'none'}\nHosts: {', '.join(hosts)}\nErrors: {len(errors)}"
        all_commands = [a['command'] for a in self.session_actions if a.get('command')]
        commands_str = "\n".join(all_commands[:20])
        lessons = f"Had {len(errors)} failed command(s). Issues were resolved." if errors and len(errors) < total else None
        tags = list(set(tag for a in technical for tag in a.get('tags', []))) + ['session-summary', 'auto-logged']

        result = log_experience(description=summary_desc, details=details, commands=commands_str, lessons=lessons, tags=tags)
        self.session_actions.clear()
        self._last_log_time = time.time()
        return result

    def detect_session_end(self, last_message=""):
        if not self.session_actions:
            return False
        end_signals = [
            r'\b(listo|done|fixed|resuelto|solucionado|funciona|works)\b',
            r'\b(perfecto|genial|great|nice|ya está)\b',
            r'\b(gracias|thanks|thx)\b',
        ]
        if last_message:
            for pattern in end_signals:
                if re.search(pattern, last_message, re.IGNORECASE):
                    technical = [a for a in self.session_actions if a.get('pattern')]
                    if len(technical) >= 2:
                        return True
        return False


auto_logger = AutoLogger()


def memory_unified_search(query, max_results=5):
    """Unified search across all memory sources with confidence scoring."""
    import subprocess

    all_results = []

    # Source 1: Vector + BM25 hybrid search
    vector_results = _smart_memory.search(query, topk=max_results, min_similarity=0.02)
    for r in vector_results:
        conf, prefix = score_to_confidence(r['score'])
        all_results.append({
            'source': 'vector',
            'score': r['score'],
            'content': r['content'],
            'path': r.get('path', ''),
            'confidence': conf,
            'confidence_tag': f'[{conf}]',
            'response_prefix': prefix
        })

    # Source 2: Telegram chat history
    try:
        chat_script = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "scripts" / "vera-chat-history.sh"
        if chat_script.exists():
            result = subprocess.run(
                ["bash", str(chat_script), query],
                capture_output=True, text=True, timeout=5, cwd=os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())
            )
            if result.stdout.strip():
                lines = result.stdout.strip().split('\n')
                for line in lines[:3]:
                    if len(line.strip()) > 20:
                        base_score = 0.15
                        query_words = [w for w in query.lower().split() if w not in BILINGUAL_STOP_WORDS]
                        matches = sum(1 for w in query_words if w in line.lower())
                        boosted_score = min(base_score + (matches * 0.05), 0.35)
                        conf, prefix = score_to_confidence(boosted_score)
                        all_results.append({
                            'source': 'telegram', 'score': boosted_score,
                            'content': line.strip()[:300], 'path': 'telegram_history',
                            'confidence': conf, 'confidence_tag': f'[{conf}]',
                            'response_prefix': prefix
                        })
    except Exception:
        pass

    # Source 3: Daily memory files
    try:
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        for date_str in [today, yesterday]:
            daily_file = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory" / f"{date_str}.md"
            if daily_file.exists():
                content = daily_file.read_text()
                query_lower = query.lower()
                query_words = [w for w in query_lower.split() if w not in BILINGUAL_STOP_WORDS]
                for section in content.split('## '):
                    if not section.strip():
                        continue
                    section_lower = section.lower()
                    matches = sum(1 for w in query_words if w in section_lower)
                    if matches > 0:
                        score = min(0.1 + (matches * 0.08), 0.4)
                        if date_str == today:
                            score = min(score + 0.05, 0.45)
                        conf, prefix = score_to_confidence(score)
                        all_results.append({
                            'source': 'daily_notes', 'score': score,
                            'content': section[:300].strip(), 'path': f'memory/{date_str}.md',
                            'confidence': conf, 'confidence_tag': f'[{conf}]',
                            'response_prefix': prefix
                        })
    except Exception:
        pass

    all_results.sort(key=lambda x: x['score'], reverse=True)

    seen = set()
    unique_results = []
    for r in all_results:
        key = r['content'][:80]
        if key not in seen:
            seen.add(key)
            unique_results.append(r)

    final = unique_results[:max_results]

    if final:
        best = final[0]
        overall_conf = best['confidence']
        summary = {
            'overall_confidence': overall_conf,
            'overall_tag': f'[{overall_conf}]',
            'suggested_action': {'HIGH': 'use_directly', 'MEDIUM': 'use_tentatively', 'LOW': 'ask_user'}.get(overall_conf, 'ask_user'),
            'result_count': len(final),
            'best_score': best['score']
        }
        for r in final:
            r['_summary'] = summary

    return final


def should_auto_search(message_text):
    """Determine if a message should trigger automatic memory search."""
    if not message_text or len(message_text.strip()) < 3:
        return False, ""

    triggers_file = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory-triggers.json"
    if not triggers_file.exists():
        return False, ""

    try:
        triggers = json.load(open(triggers_file))
    except Exception:
        return False, ""

    text_lower = message_text.lower().strip()

    for pattern in triggers.get('never_search', []):
        if text_lower == pattern or text_lower.startswith(pattern + ' ') and len(text_lower) < 20:
            return False, ""

    words = [w for w in text_lower.split() if len(w) > 1]
    substantive_words = [w for w in words if w not in BILINGUAL_STOP_WORDS]
    if len(substantive_words) < 1:
        return False, ""

    matched = False

    for kw in triggers.get('service_keywords', []):
        if len(kw) <= 3:
            if re.search(r'\b' + re.escape(kw) + r'\b', text_lower):
                matched = True
                break
        elif kw in text_lower:
            matched = True
            break

    if not matched:
        for pattern in triggers.get('intent_patterns_es', []) + triggers.get('intent_patterns_en', []):
            if pattern in text_lower:
                matched = True
                break

    if not matched:
        for pattern in triggers.get('infrastructure_patterns', []):
            try:
                if re.search(pattern, text_lower):
                    matched = True
                    break
            except re.error:
                continue

    if not matched:
        for pattern in triggers.get('error_patterns', []):
            if pattern in text_lower and len(substantive_words) >= 2:
                matched = True
                break

    if not matched:
        for pattern in triggers.get('container_patterns', []):
            try:
                if re.search(pattern, text_lower):
                    matched = True
                    break
            except re.error:
                continue

    if not matched:
        for pattern in triggers.get('command_patterns', []):
            if pattern in text_lower:
                matched = True
                break

    if matched:
        return True, message_text.strip()

    return False, ""


# ─── CLI Interface ──────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("🧠 Enhanced Memory System v3.0 - Performance Optimized")
        print("Usage: python enhanced_memory.py <command> [args...]")
        print("Commands:")
        print("  search 'query'           - Fast hybrid search (BM25+TF-IDF)")
        print("  log 'desc' [details]     - Log detailed experience")
        print("  status                   - System status + pending changes")
        print("  rebuild                  - Incremental rebuild (only changed files)")
        print("  rebuild --full           - Full rebuild (all files)")
        print("  health                   - Quick health check")
        print("  benchmark                - Run search benchmark")
        print("  migrate-db               - Migrate metadata.json → SQLite")
        print("  telemetry                - Show search telemetry")
        print("  doctor                   - Run deeper diagnostics")
        print("  golden-test              - Run golden query suite")
        print("  backup                   - Backup memory DB/index/scripts")
        print("  remember <text>          - Store durable fact/lesson/rule")
        print("  forget <pattern> <why>   - Soft-deprecate memory pattern")
        print("  distill [YYYY-MM-DD]     - Create daily distilled memory")
        print("  search-shard 'query' cat - Search specific category shard")
        exit(1)

    command = sys.argv[1]

    if command == "search":
        if len(sys.argv) < 3:
            print("❌ Provide search query")
            exit(1)
        t0 = time.time()
        results = memory_search(sys.argv[2])
        elapsed = (time.time() - t0) * 1000
        print(f"🔍 Found {len(results)} results in {elapsed:.0f}ms:")
        for i, result in enumerate(results, 1):
            conf, prefix = score_to_confidence(result['score'])
            print(f"\n{i}. [{conf}] {result['path']} (score: {result['score']:.3f})")
            if result.get('why'):
                print(f"   🧭 why: {', '.join(result['why'])}")
            if result.get('score_parts'):
                parts = result['score_parts']
                print("   📊 parts: " + ", ".join(f"{k}={v:.2f}" for k, v in parts.items()))
            if prefix:
                print(f"   💬 \"{prefix}...\"")
            print(f"   {result['content']}")

    elif command == "log":
        if len(sys.argv) < 3:
            print("❌ Provide description")
            exit(1)
        description = sys.argv[2]
        details = sys.argv[3] if len(sys.argv) > 3 else None
        commands = sys.argv[4] if len(sys.argv) > 4 else None
        lessons = sys.argv[5] if len(sys.argv) > 5 else None
        tags = sys.argv[6].split(',') if len(sys.argv) > 6 else None
        file_path = log_experience(description, details, commands, lessons, tags)
        print(f"✅ Experience logged to {file_path}")

    elif command == "status":
        _smart_memory.status()

    elif command == "health":
        health = _smart_memory._health_check()
        print(f"🏥 Health: {'✅ Healthy' if health['healthy'] else '⚠️ Issues'}")
        if health['issues']:
            for issue in health['issues']:
                print(f"   • {issue}")
        print(f"📊 Documents: {health['document_count']}, Age: {health['age_hours']:.1f}h")

    elif command == "rebuild":
        full = "--full" in sys.argv
        if full:
            print("🔄 Full rebuild...")
            success = _smart_memory.force_rebuild()
        else:
            print("🔄 Incremental rebuild...")
            success = _smart_memory.rebuild_index(incremental=True)
        if not success:
            print("❌ Rebuild failed")
            exit(1)

    elif command == "benchmark":
        queries = [
            ('jellyfin port IP address', 'infrastructure'),
            ('NFS mount media server', 'storage'),
            ('cloudflare tunnel 502 error', 'troubleshooting'),
            ('docker compose stacks media', 'scripts'),
            ('proxmox cluster nodes', 'infrastructure'),
            ('sonarr radarr API key', 'service'),
        ]
        times = []
        for query, expected in queries:
            t0 = time.time()
            results = _smart_memory.search(query, topk=3)
            elapsed = (time.time() - t0) * 1000
            times.append(elapsed)
            cat = results[0]['category'] if results else 'none'
            score = results[0]['score'] if results else 0
            ok = "✅" if cat == expected else "❌"
            print(f"{ok} {query:40s} → {cat:15s} ({score:.3f}) {elapsed:.1f}ms")
        print(f"\nAvg search: {np.mean(times):.1f}ms")

    elif command == "migrate-db":
        if _smart_memory.db:
            ok, msg = _smart_memory.db.migrate_from_json(_smart_memory.vector_db / "metadata.json")
            print(f"{'✅' if ok else '❌'} {msg}")
        else:
            print("❌ SQLite not available")

    elif command == "telemetry":
        if not _smart_memory.db:
            print("❌ SQLite not available")
            exit(1)
        stats = _smart_memory.db.get_search_stats(limit=10)
        zero_rate = (stats['zero_results'] / stats['total'] * 100) if stats['total'] else 0
        print("📈 Search Telemetry")
        print(f"   total={stats['total']} zero_results={stats['zero_results']} ({zero_rate:.1f}%) avg_latency={stats['avg_latency_ms']:.1f}ms")
        for row in stats['recent']:
            print(f"   {row['timestamp']} [{row['source']}] n={row['result_count']} top={row['top_score']:.3f} {row['latency_ms']:.1f}ms :: {row['query'][:80]}")

    elif command == "doctor":
        health = _smart_memory.status()
        failed_flag = Path("/tmp/memory-rebuild-failed.txt")
        ok = health['healthy'] and not failed_flag.exists()
        if _smart_memory.db:
            stats = _smart_memory.db.get_stats()
            search = stats.get('search', {})
            zero_rate = (search.get('zero_results', 0) / search.get('total', 1) * 100) if search.get('total') else 0
            print(f"📈 Search telemetry: {search.get('total', 0)} queries, zero-rate {zero_rate:.1f}%, avg {search.get('avg_latency_ms', 0):.1f}ms")
            last = stats.get('last_rebuild')
            if last:
                print(f"🔄 Last rebuild: success={bool(last['success'])} chunks={last['chunks_total']} duration={last['duration_seconds']:.1f}s")
                if not last['success']:
                    ok = False
        print(f"\n{'✅ Doctor OK' if ok else '⚠️ Doctor found issues'}")
        if not ok:
            exit(1)

    elif command == "golden-test":
        import subprocess
        result = subprocess.run([sys.executable, str(Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "scripts" / "memory-golden-test.py")], cwd=os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd()))
        exit(result.returncode)

    elif command == "backup":
        backup_dir = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "backups" / f"memory-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        backup_dir.mkdir(parents=True, exist_ok=True)
        paths = [
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "enhanced_memory.py",
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory_db.py",
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory_shards.py",
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "memory-cli.sh",
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "vector_memory",
            Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "data/telegram-history.db",
        ]
        import shutil
        copied = 0
        for src in paths:
            if not src.exists():
                continue
            dst = backup_dir / src.name
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
            copied += 1
        print(f"✅ Backup created: {backup_dir} ({copied} items)")

    elif command == "remember":
        if len(sys.argv) < 3:
            print("❌ Usage: remember <text> [type] [confidence]")
            exit(1)
        content = sys.argv[2]
        item_type = sys.argv[3] if len(sys.argv) > 3 else 'fact'
        confidence = sys.argv[4] if len(sys.argv) > 4 else 'HIGH'
        path, item_id = remember_item(content, item_type=item_type, confidence=confidence)
        print(f"✅ Remembered in {path}" + (f" (item_id={item_id})" if item_id else ""))

    elif command == "forget":
        if len(sys.argv) < 4:
            print("❌ Usage: forget <pattern> <reason>")
            exit(1)
        path, affected = soft_forget(sys.argv[2], sys.argv[3])
        print(f"✅ Soft-forget recorded in {path}; deprecated_items={affected}")

    elif command == "distill":
        date_arg = sys.argv[2] if len(sys.argv) > 2 else None
        path, msg = distill_daily_memory(date_arg)
        if path:
            print(f"✅ Distilled: {path} ({msg})")
        else:
            print(f"❌ {msg}")
            exit(1)

    elif command == "search-shard":
        if len(sys.argv) < 4:
            print("❌ Usage: search-shard 'query' category")
            exit(1)
        query = sys.argv[2]
        cat = sys.argv[3]
        t0 = time.time()
        results = _smart_memory.search(query, topk=5, categories=[cat])
        elapsed = (time.time() - t0) * 1000
        print(f"🔍 Shard [{cat}] - {len(results)} results in {elapsed:.0f}ms:")
        for i, r in enumerate(results, 1):
            conf, prefix = score_to_confidence(r['score'])
            print(f"\n{i}. [{conf}] {r['path']} (score: {r['score']:.3f})")
            print(f"   {r['content']}")

    else:
        print(f"❌ Unknown command: {command}")
        exit(1)
