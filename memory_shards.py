#!/usr/bin/env python3
"""
Memory Shards - Category-based sharded indexes for scalable search.
Phase C3: Separate indexes per category with lazy loading.
Phase C4: Caching, memory mapping, query optimization.
"""

import numpy as np
import scipy.sparse as sp
import pickle
import time
import os
import math
import re
from pathlib import Path
from collections import Counter, OrderedDict
from sklearn.feature_extraction.text import TfidfVectorizer
from datetime import datetime


class LRUCache:
    """Simple LRU cache for search results."""
    def __init__(self, maxsize=128):
        self.cache = OrderedDict()
        self.maxsize = maxsize
        self.hits = 0
        self.misses = 0

    def get(self, key):
        if key in self.cache:
            self.cache.move_to_end(key)
            self.hits += 1
            return self.cache[key]
        self.misses += 1
        return None

    def put(self, key, value, ttl_seconds=300):
        if key in self.cache:
            self.cache.move_to_end(key)
        self.cache[key] = (value, time.time() + ttl_seconds)
        if len(self.cache) > self.maxsize:
            self.cache.popitem(last=False)

    def get_valid(self, key):
        result = self.get(key)
        if result is None:
            return None
        value, expiry = result
        if time.time() > expiry:
            del self.cache[key]
            return None
        return value

    def invalidate(self, pattern=None):
        if pattern is None:
            self.cache.clear()
        else:
            keys_to_del = [k for k in self.cache if pattern in str(k)]
            for k in keys_to_del:
                del self.cache[k]

    @property
    def hit_rate(self):
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0


class ShardedBM25:
    """BM25 index for a single shard/category."""
    def __init__(self, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.doc_len = []
        self.avgdl = 0
        self.idf = {}
        self.doc_term_freqs = []
        self.corpus_size = 0

    def _tokenize(self, text):
        from enhanced_memory import BILINGUAL_STOP_WORDS
        tokens = re.findall(r'(?u)\b[a-zA-Z0-9áéíóúñüÁÉÍÓÚÑÜ._-]{2,}\b', text.lower())
        return [t for t in tokens if t not in BILINGUAL_STOP_WORDS]

    def fit(self, documents):
        self.corpus_size = len(documents)
        self.doc_term_freqs = []
        self.doc_len = []
        df = Counter()
        for doc in documents:
            tokens = self._tokenize(doc)
            self.doc_len.append(len(tokens))
            tf = Counter(tokens)
            self.doc_term_freqs.append(tf)
            for term in tf:
                df[term] += 1
        self.avgdl = sum(self.doc_len) / self.corpus_size if self.corpus_size else 1
        for term, freq in df.items():
            self.idf[term] = math.log((self.corpus_size - freq + 0.5) / (freq + 0.5) + 1)

    def score(self, query):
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
                num = freq * (self.k1 + 1)
                den = freq + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                scores[i] += idf * num / den
        return scores


class IndexShard:
    """A single category shard with its own TF-IDF vectorizer + BM25."""

    def __init__(self, category, shard_dir, max_features=2500):
        self.category = category
        self.shard_dir = Path(shard_dir)
        self.shard_dir.mkdir(parents=True, exist_ok=True)
        self.max_features = max_features

        self.vectorizer = None
        self.embeddings = None
        self.bm25 = None
        self.documents = []
        self.doc_indices = []  # Maps shard-local index → global chunk index
        self.boosts = []
        self.loaded = False
        self._load_time = 0

    @property
    def _prefix(self):
        return self.shard_dir / f"shard_{self.category}"

    def build(self, documents, boosts, global_indices):
        """Build shard index from documents."""
        if not documents:
            return

        self.documents = documents
        self.boosts = boosts
        self.doc_indices = global_indices

        # scikit-learn rejects max_df<min_df on tiny shards (common in sample repos).
        max_df = 1.0 if len(documents) < 2 else 0.92
        self.vectorizer = TfidfVectorizer(
            max_features=self.max_features,
            stop_words=None,  # Already handled in enriched docs
            ngram_range=(1, 2),  # Reduced from (1,3) for memory savings
            max_df=max_df,
            min_df=1,
            sublinear_tf=True,
            strip_accents='unicode',
        )

        self.embeddings = self.vectorizer.fit_transform(documents).astype(np.float32)
        if not sp.issparse(self.embeddings):
            self.embeddings = sp.csr_matrix(self.embeddings)

        self.bm25 = ShardedBM25()
        self.bm25.fit(documents)
        self.loaded = True

    def save(self):
        if not self.loaded:
            return
        with open(f"{self._prefix}_vectorizer.pkl", 'wb') as f:
            pickle.dump(self.vectorizer, f)
        sp.save_npz(f"{self._prefix}_embeddings.npz", self.embeddings)
        np.save(f"{self._prefix}_boosts.npy", np.array(self.boosts))
        with open(f"{self._prefix}_meta.pkl", 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                'doc_indices': self.doc_indices,
                'category': self.category,
                'chunk_count': len(self.documents),
                'built_at': datetime.now().isoformat(),
            }, f)

    def load(self):
        """Lazy load shard from disk."""
        if self.loaded:
            return True
        try:
            t0 = time.time()
            with open(f"{self._prefix}_vectorizer.pkl", 'rb') as f:
                self.vectorizer = pickle.load(f)
            self.embeddings = sp.load_npz(f"{self._prefix}_embeddings.npz")
            self.boosts = np.load(f"{self._prefix}_boosts.npy").tolist()
            with open(f"{self._prefix}_meta.pkl", 'rb') as f:
                meta = pickle.load(f)
                self.documents = meta['documents']
                self.doc_indices = meta['doc_indices']
            self.bm25 = ShardedBM25()
            self.bm25.fit(self.documents)
            self.loaded = True
            self._load_time = time.time() - t0
            return True
        except FileNotFoundError:
            return False
        except Exception as e:
            print(f"⚠️ Failed to load shard {self.category}: {e}")
            return False

    def unload(self):
        """Free memory by unloading shard data."""
        self.vectorizer = None
        self.embeddings = None
        self.bm25 = None
        self.documents = []
        self.doc_indices = []
        self.boosts = []
        self.loaded = False

    def search(self, query, topk=5):
        """Search within this shard. Returns list of (global_index, score, tfidf_score, bm25_score)."""
        if not self.loaded:
            if not self.load():
                return []

        from sklearn.metrics.pairwise import cosine_similarity

        query_vec = self.vectorizer.transform([query])
        tfidf_scores = cosine_similarity(query_vec, self.embeddings).flatten()

        bm25_raw = self.bm25.score(query) if self.bm25 else np.zeros_like(tfidf_scores)
        bm25_max = bm25_raw.max()
        bm25_scores = bm25_raw / bm25_max if bm25_max > 0 else bm25_raw

        hybrid = 0.6 * tfidf_scores + 0.4 * bm25_scores
        boosts = np.array(self.boosts)
        boosted = hybrid * boosts

        top_idx = np.argsort(boosted)[::-1][:topk]
        results = []
        for idx in top_idx:
            if boosted[idx] > 0.01:
                global_idx = self.doc_indices[idx] if self.doc_indices else idx
                results.append((global_idx, float(boosted[idx]),
                                float(tfidf_scores[idx]), float(bm25_scores[idx])))
        return results

    @property
    def exists_on_disk(self):
        return Path(f"{self._prefix}_vectorizer.pkl").exists()

    @property
    def memory_bytes(self):
        if not self.loaded or self.embeddings is None:
            return 0
        return (self.embeddings.data.nbytes + self.embeddings.indices.nbytes +
                self.embeddings.indptr.nbytes)


class ShardManager:
    """Manages category-based sharded indexes with lazy loading and caching."""

    # Category → max shard TF-IDF features (tuned per category size)
    SHARD_FEATURES = {
        'daily_notes': 2000,    # Large category, needs more features
        'knowledge': 2500,      # Diverse content
        'infrastructure': 1500, # Technical, focused vocabulary
        'service': 1500,
        'troubleshooting': 1500,
        'scripts': 1000,
        'storage': 1000,
        'long_term_memory': 1000,
    }
    DEFAULT_FEATURES = 1500

    def __init__(self, shard_dir=None, max_loaded=4):
        if shard_dir is None:
            shard_dir = Path(os.environ.get("VERA_MEMORY_WORKSPACE", os.getcwd())) / "vector_memory" / "shards"
        self.shard_dir = Path(shard_dir)
        self.shard_dir.mkdir(parents=True, exist_ok=True)
        self.shards = {}  # category → IndexShard
        self.max_loaded = max_loaded  # Max simultaneously loaded shards
        self.cache = LRUCache(maxsize=256)
        self._load_order = []  # Track load order for eviction

    def get_shard(self, category):
        if category not in self.shards:
            features = self.SHARD_FEATURES.get(category, self.DEFAULT_FEATURES)
            self.shards[category] = IndexShard(category, self.shard_dir, max_features=features)
        return self.shards[category]

    def _ensure_loaded(self, category):
        shard = self.get_shard(category)
        if shard.loaded:
            return shard

        # Evict least-recently-used shard if at capacity
        loaded = [c for c in self._load_order if self.shards.get(c, None) and self.shards[c].loaded]
        while len(loaded) >= self.max_loaded:
            evict = loaded.pop(0)
            self.shards[evict].unload()
            self._load_order.remove(evict)

        if shard.load():
            self._load_order.append(category)
        return shard

    def build_all(self, documents, metadata, boosts):
        """Build sharded indexes from flat document/metadata lists."""
        # Group by category
        by_category = {}
        for i, (doc, meta, boost) in enumerate(zip(documents, metadata, boosts)):
            cat = meta.get('category', 'knowledge')
            if cat not in by_category:
                by_category[cat] = {'docs': [], 'boosts': [], 'indices': []}
            by_category[cat]['docs'].append(doc)
            by_category[cat]['boosts'].append(boost)
            by_category[cat]['indices'].append(i)

        for cat, data in by_category.items():
            shard = self.get_shard(cat)
            shard.build(data['docs'], data['boosts'], data['indices'])
            shard.save()

        self.cache.invalidate()
        return list(by_category.keys())

    def search(self, query, categories=None, topk=5, min_score=0.02):
        """Search across shards. If categories specified, only search those."""
        # Check cache
        cache_key = f"{query}:{','.join(sorted(categories)) if categories else 'all'}:{topk}"
        cached = self.cache.get_valid(cache_key)
        if cached is not None:
            return cached

        if categories is None:
            categories = self.available_categories

        all_results = []
        for cat in categories:
            shard = self._ensure_loaded(cat)
            if not shard.loaded:
                continue
            results = shard.search(query, topk=topk)
            for global_idx, score, tfidf, bm25 in results:
                if score >= min_score:
                    all_results.append({
                        'global_index': global_idx,
                        'score': score,
                        'tfidf_score': tfidf,
                        'bm25_score': bm25,
                        'category': cat,
                    })

        all_results.sort(key=lambda x: x['score'], reverse=True)
        final = all_results[:topk]
        self.cache.put(cache_key, final, ttl_seconds=120)
        return final

    @property
    def available_categories(self):
        """List categories with existing shard files."""
        cats = set()
        for f in self.shard_dir.glob("shard_*_vectorizer.pkl"):
            cat = f.stem.replace("shard_", "").replace("_vectorizer", "")
            cats.add(cat)
        return list(cats)

    def stats(self):
        loaded = [c for c in self.shards if self.shards[c].loaded]
        on_disk = self.available_categories
        mem = sum(self.shards[c].memory_bytes for c in loaded)
        return {
            'shards_on_disk': len(on_disk),
            'shards_loaded': len(loaded),
            'loaded_categories': loaded,
            'available_categories': on_disk,
            'memory_bytes': mem,
            'memory_mb': mem / (1024 * 1024),
            'cache_hit_rate': self.cache.hit_rate,
            'cache_size': len(self.cache.cache),
        }
