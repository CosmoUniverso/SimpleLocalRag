"""0242: bounded original-chunk evidence groups, not an entailment model."""
from collections import defaultdict
from heapq import nsmallest
from src.bm25 import BM25Index
from src.audit_retrieval import chunk_heading, heading_lines, content_terms
from src.adaptive_search import numeric_anchors
from src.streaming_process import GenerationCancelled
import re


def _check(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled()


class EvidenceLinks:
    """Only explicit headings, contiguous indexed positions, same source/page.

    Reset on ambiguous structure, missing positions and page boundaries. No
    invented headings, path labels, or inferred cross-document associations.
    """
    def __init__(self, chunks, *, cancel_event=None):
        groups = defaultdict(list)
        self.parts = {c['id']: c for c in chunks}
        self.parents = {}
        self.neighbors = defaultdict(list)
        self.children = defaultdict(list)
        self._section_index = None
        for c in chunks:
            _check(cancel_event)
            groups[(c['source_file'], c.get('page_number'))].append(c)
        for parts in groups.values():
            ordered = sorted(parts, key=lambda c: (c.get('chunk_index') or 0, c['id']))
            counts = defaultdict(int)
            for c in ordered:
                counts[c.get('chunk_index')] += 1
            parent = previous = None
            for c in ordered:
                _check(cancel_event)
                idx = c.get('chunk_index')
                if type(idx) is not int or idx < 1 or counts[idx] != 1:
                    parent = previous = None
                    continue
                if previous is None or idx != previous['chunk_index'] + 1:
                    parent = previous = None
                headings = heading_lines(c['text'])
                marker = chunk_heading(c['text'])
                if headings:
                    parent = c['id'] if marker and len(headings) == 1 else None
                    previous = c if parent is not None else None
                    continue
                if parent is not None:
                    self.parents[c['id']] = parent
                    self.children[parent].append(c['id'])
                    if previous is not None and self.parents.get(previous['id']) == parent:
                        self.neighbors[c['id']].append(previous['id'])
                        self.neighbors[previous['id']].append(c['id'])
                previous = c

    def section_candidates(self, query, normalize, *, allowed_ids=None,
                           term_lookup=None, cancel_event=None):
        """Independent heading lookup, followed by bounded local passage search."""
        _check(cancel_event)
        if numeric_anchors(query) or re.search(r'["«»“”]', query):
            return []
        terms = content_terms(query, normalize)
        if len(terms) < 2:
            return []
        if self._section_index is None:
            ids = sorted(self.children)
            tokens = []
            generic = set(normalize('capitolo sezione appendice chapter section'))
            for pid in ids:
                _check(cancel_event)
                heading = chunk_heading(self.parts[pid]['text']) or ''
                tokens.append([t for t in normalize(heading)
                               if t not in generic and not any(c.isdigit() for c in t)])
            index = BM25Index(tokens)
            _check(cancel_event)
            self._section_index = (ids, index)
        ids, index = self._section_index
        valid = lambda cid: allowed_ids is None or cid in allowed_ids

        def headings():
            for i in index.candidate_indices(terms):
                _check(cancel_event)
                pid = ids[i]
                overlap = terms & index.term_freqs[i].keys()
                if not valid(pid) or not overlap or not terms - overlap:
                    continue
                if len(self.children[pid]) > 256:
                    continue
                yield (-len(overlap), -index.score(terms, i), pid, i)

        # Skip ambiguous ties at the cutoff instead of selecting by ID.
        ranked = nsmallest(13, headings())
        if len(ranked) > 12:
            boundary = ranked[12][:2]
            ranked = [r for r in ranked[:12] if r[:2] < boundary]
        lookup = term_lookup or (lambda h: set(normalize(h['text'])))
        result = []
        for _, _, pid, i in ranked:
            _check(cancel_event)
            head = terms & index.term_freqs[i].keys()
            def passages():
                for cid in self.children[pid]:
                    _check(cancel_event)
                    if not valid(cid):
                        continue
                    raw = self.parts[cid]
                    fact = terms & set(lookup(raw))
                    if not (head - fact and fact - head):
                        continue
                    if len(head | fact) / len(terms) < .6:
                        continue
                    yield (-len(head | fact), -len(fact - head), cid)
            for _, _, cid in nsmallest(2, passages()):
                result.append(self.parts[cid])
        return result

    def pack(self, query, baseline, candidates, normalize, *, limit, allowed_ids=None,
             max_bytes=12000, cancel_event=None, section_candidates=()):
        """At most 30 global + 24 local seeds; one pair per heading; optional nearby sibling.

        Require complementary original query terms in heading and passage;
        candidates without a pair never displace baseline. Return untouched
        baseline if no group fits. Byte budget counts raw original texts only;
        the prompt builder separately enforces serialized group atomicity.
        """
        _check(cancel_event)
        if limit < 2 or not baseline or numeric_anchors(query) or re.search(r'["«»“”]', query):
            return baseline
        terms = content_terms(query, normalize)
        if len(terms) < 2:
            return baseline
        ranked = list({h['id']: h for h in candidates[:30]}.values())
        seen = {h['id'] for h in ranked}
        for h in section_candidates[:24]:
            if h['id'] not in seen:
                ranked.append(h)
                seen.add(h['id'])
        valid = lambda cid: cid in self.parts and (allowed_ids is None or cid in allowed_ids)
        pairs = []
        for rank, hit in enumerate(ranked):
            _check(cancel_event)
            cid = hit['id']; pid = self.parents.get(cid)
            if not valid(cid) or not valid(pid):
                continue
            original = self.parts[cid]; parent = self.parts[pid]
            # Never trust a modified candidate's text or inherit its scores.
            if hit['text'] != original['text']:
                continue
            head_terms = terms & set(normalize(chunk_heading(parent['text']) or ''))
            fact_terms = terms & set(normalize(original['text']))
            if not (head_terms - fact_terms) or not (fact_terms - head_terms):
                continue
            coverage = head_terms | fact_terms
            if len(coverage) / len(terms) < .6:
                continue
            pairs.append((-len(coverage), rank, pid, cid, coverage))
        pairs.sort(key=lambda p: p[:4])
        result = []; used = set(); remaining = max_bytes
        def original_hit(cid, group, role):
            # Rank hints are not confidence. Use original text/metadata only.
            raw = self.parts[cid]
            return dict(raw, score=0., semantic_score=0., semantic_score_source='',
                        lexical_overlap=len(terms & set(normalize(raw['text']))),
                        retrieval_kind='evidenza collegata (0242)',
                        evidence_bundle=group, evidence_role=role)
        for _, _, pid, cid, coverage in pairs:
            _check(cancel_event)
            if pid in used or cid in used or len(result)+2 > limit:
                continue
            group = f'G{len(result)+1}'
            pair = [original_hit(pid, group, 'heading'), original_hit(cid, group, 'passage')]
            cost = sum(len(h['text'].encode('utf-8')) for h in pair)
            if cost > remaining:
                continue
            result.extend(pair); used.update((pid,cid)); remaining -= cost
        if not result:
            return baseline
        # Optional sibling only when a ranked original adjacent passage adds
        # missing query terms. Do not separate already selected pairs.
        if len(result) < limit:
            ranked_ids = {h['id'] for h in ranked}
            for i in range(len(result)-1, -1, -1):
                _check(cancel_event)
                seed = result[i]
                if seed['evidence_role'] != 'passage':
                    continue
                covered = terms & set(normalize(result[i-1]['text']+'\n'+seed['text']))
                for cid in self.neighbors.get(seed['id'], ()):
                    if cid in used or cid not in ranked_ids or not valid(cid):
                        continue
                    raw = self.parts[cid]
                    if not ((terms-covered) & set(normalize(raw['text']))):
                        continue
                    cost = len(raw['text'].encode('utf-8'))
                    if cost <= remaining:
                        result.insert(i+1, original_hit(cid, seed['evidence_bundle'], 'sibling'))
                        used.add(cid); remaining -= cost
                        break
                if len(result) >= limit:
                    break
        for hit in baseline:
            _check(cancel_event)
            if len(result) >= limit:
                break
            if hit['id'] not in used and valid(hit['id']):
                cost = len(hit['text'].encode('utf-8'))
                if cost <= remaining:
                    result.append(hit); used.add(hit['id']); remaining -= cost
        return result
