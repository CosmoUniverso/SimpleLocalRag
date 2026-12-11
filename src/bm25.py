import math
from difflib import SequenceMatcher
from collections import Counter


class BM25Index:
    """Small dependency-free BM25 index over already-normalized token lists."""

    def __init__(self, documents, *, k1=1.5, b=0.75):
        # Keep only term frequencies and lengths: copying every token list here
        # doubled the memory used by an already-tokenized in-memory library.
        self.term_freqs = [Counter(doc) for doc in documents]
        self.k1 = float(k1)
        self.b = float(b)
        self.n_docs = len(self.term_freqs)
        self.lengths = [sum(terms.values()) for terms in self.term_freqs]
        self.avgdl = (sum(self.lengths) / self.n_docs) if self.n_docs else 0.0
        self.doc_freq = Counter()
        self.postings = {}
        self._gram_index = None  # built lazily only for approximate queries
        for doc_id, terms in enumerate(self.term_freqs):
            for term in terms:
                self.doc_freq[term] += 1
                self.postings.setdefault(term, set()).add(doc_id)

    def candidate_indices(self, query_tokens):
        """Only documents matching a query term can have a positive BM25 score.

        Avoid an O(all chunks) scan for selective queries on large libraries.
        Sorted IDs preserve the previous deterministic tie-breaking rules.
        """
        matching = set()
        for term in set(query_tokens):
            matching.update(self.postings.get(term, ()))
        return sorted(matching)

    def idf(self, term):
        if not self.n_docs:
            return 0.0
        df = self.doc_freq.get(term, 0)
        return math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))

    def score(self, query_tokens, doc_index):
        if not query_tokens or not self.n_docs:
            return 0.0
        tf = self.term_freqs[doc_index]
        dl = self.lengths[doc_index]
        norm = 1.0 - self.b + self.b * (dl / self.avgdl) if self.avgdl else 1.0
        total = 0.0
        for term in set(query_tokens):
            freq = tf.get(term, 0)
            if not freq:
                continue
            numerator = freq * (self.k1 + 1.0)
            denominator = freq + self.k1 * norm
            total += self.idf(term) * numerator / denominator
        return total

    def matched_terms(self, query_tokens, doc_index):
        return len(set(query_tokens) & set(self.term_freqs[doc_index]))

    @staticmethod
    def _trigrams(token):
        return {token[i:i + 3] for i in range(len(token) - 2)}

    def fuzzy_expansions(self, query_tokens, *, max_oov=8):
        """Recover strong spelling errors without scanning all indexed documents.

        Expansions are never a substitute for semantic search; do not convert
        distant names or common words into unsupported guesses.
        """
        missing = [t for t in dict.fromkeys(query_tokens)
                   if t not in self.doc_freq and 4 <= len(t) <= 30][:max_oov]
        if not missing:
            return []
        if self._gram_index is None:
            grams = {}
            for token in self.doc_freq:
                if not 4 <= len(token) <= 30:
                    continue
                for gram in self._trigrams(token):
                    grams.setdefault(gram, set()).add(token)
            self._gram_index = grams
        expansions = []
        for token in missing:
            support = {}
            for gram in self._trigrams(token):
                for candidate in self._gram_index.get(gram, ()):
                    if abs(len(candidate) - len(token)) <= (1 if len(token) <= 6 else 2):
                        support[candidate] = support.get(candidate, 0) + 1
            # Bounded final comparisons for large vocabularies.
            ranked = sorted(support, key=lambda c: (-support[c], c))[:64]
            best = max((
                (SequenceMatcher(None, token, c).ratio(), c) for c in ranked
            ), default=(0.0, ""))
            if best[0] >= (0.86 if len(token) <= 6 else 0.83):
                expansions.append(best[1])
        return list(dict.fromkeys(expansions))
