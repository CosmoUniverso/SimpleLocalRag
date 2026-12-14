"""Explicit candidate activation; no silent change of default or local settings.
The profile is shared by the GUI and pilot, not dependent on tools in frozen EXE.
"""
import os

CANDIDATE_FLAGS = (
    'SLR_AUDIT_0224', 'SLR_EVIDENCE_SUPPORT_0249', 'SLR_TEMPORAL_EVIDENCE_0250',
    'SLR_VERIFIED_GATE_0251', 'SLR_EVIDENCE_RESERVE_0254', 'SLR_LEXICAL_WORK_0258',
    'SLR_FACET_RECOVERY_0259', 'SLR_HYBRID_GENERATION_0266',
    'SLR_RELEASE_GENERATION_0267', 'SLR_CONSOLIDATED_GENERATION_0268',
    'SLR_RETRY_GENERATION_0269', 'SLR_TEMPORAL_RETRY_0270', 'SLR_COMPACT_SEMANTIC_0263',
)
# Existing experiment switches that must not leak into an explicit profile.
_EXPERIMENT_PREFIXES = ('SLR_AUDIT_', 'SLR_CONTEXTUAL_', 'SLR_EVIDENCE_',
    'SLR_SECTION_RECOVERY_', 'SLR_FACT_ENTITY_', 'SLR_DOC2QUERY_', 'SLR_DOCQUERY_GUARD_',
    'SLR_LEXICAL_WORK_', 'SLR_FACET_RECOVERY_', 'SLR_CONDITIONAL_FACETS_',
    'SLR_VERIFIED_GATE_', 'SLR_TEMPORAL_EVIDENCE_', 'SLR_COMPACT_JUDGES_',
    'SLR_SEMANTIC_JUDGES_', 'SLR_COMPACT_SEMANTIC_', 'SLR_HYBRID_GENERATION_',
    'SLR_RELEASE_GENERATION_', 'SLR_CONSOLIDATED_GENERATION_', 'SLR_RETRY_GENERATION_',
    'SLR_TEMPORAL_RETRY_', 'SLR_PRECOMPUTE_', 'SLR_SCALE_', 'SLR_QUERY_ROLES_', 'SLR_LEGACY_EVIDENCE_', 'SLR_SCOPED_SELECTOR_', 'SLR_FIELD_GATE_')
_EXPERIMENT_KEYS = frozenset(('SLR_UNIFIED_RETRIEVAL','SLR_NUMPY_EXACT','SLR_STRUCTURED_CHUNKING','SLR_LEGACY_PARSER_0275','SLR_RC_RETRIEVAL_0286','SLR_RC_GENERATION_0287','SLR_RC_API_0287','SLR_RAG_QUALITY_001','SLR_RAG_QUALITY_002','SLR_RAG_QUALITY_003','SLR_RAG_GENERATION_004','SLR_RAG_QUALITY_005','SLR_RAG_QUALITY_006','SLR_RAG_QUALITY_007'))


def experimental_key(key):
    return key in _EXPERIMENT_KEYS or key.startswith(_EXPERIMENT_PREFIXES)


def activate(profile, environ=None):
    if profile not in ('candidate', 'legacy', 'legacy_parser_fixed', 'release_retrieval_0286', 'release_rc_0287', 'rag_quality_001', 'rag_quality_002', 'rag_quality_003', 'rag_quality_004', 'rag_quality_004_concise', 'rag_quality_005', 'rag_quality_006','rag_quality_007'):
        raise ValueError('Unknown explicit profile')
    env = os.environ if environ is None else environ
    for key in list(env):
        if experimental_key(key):
            del env[key]
    if profile == 'candidate':
        env.update({key: '1' for key in (*CANDIDATE_FLAGS, 'SLR_NUMPY_EXACT', 'SLR_STRUCTURED_CHUNKING')})
    if profile == 'legacy_parser_fixed':
        env['SLR_LEGACY_PARSER_0275'] = '1'
    if profile in ('release_retrieval_0286', 'release_rc_0287', 'rag_quality_001', 'rag_quality_002', 'rag_quality_003', 'rag_quality_004', 'rag_quality_004_concise', 'rag_quality_005', 'rag_quality_006','rag_quality_007'):
        env.update({'SLR_RC_RETRIEVAL_0286':'1','SLR_STRUCTURED_CHUNKING':'1','SLR_NUMPY_EXACT':'1'})
    if profile in ('release_rc_0287', 'rag_quality_001', 'rag_quality_002', 'rag_quality_003', 'rag_quality_004', 'rag_quality_004_concise', 'rag_quality_005', 'rag_quality_006','rag_quality_007'):
        env.update({'SLR_RC_GENERATION_0287':'1','SLR_RC_API_0287':'1'})
    if profile in ('rag_quality_003', 'rag_quality_004', 'rag_quality_004_concise', 'rag_quality_005', 'rag_quality_006','rag_quality_007'):
        env['SLR_RAG_QUALITY_003'] = '1'
    if profile in ('rag_quality_004', 'rag_quality_004_concise'):
        env['SLR_RAG_GENERATION_004'] = 'evidence_first' if profile == 'rag_quality_004' else 'concise'
    if profile in ('rag_quality_005','rag_quality_006','rag_quality_007'):
        env['SLR_RAG_QUALITY_005'] = '1'
        env['SLR_RAG_GENERATION_004'] = 'concise_scoped'
    if profile in ('rag_quality_006','rag_quality_007'):
        env['SLR_RAG_QUALITY_006'] = '1'
    if profile == 'rag_quality_007':
        env['SLR_RAG_QUALITY_007'] = '1'
    if profile == 'rag_quality_002':
        env['SLR_RAG_QUALITY_002'] = '1'
    if profile == 'rag_quality_001':
        env['SLR_RAG_QUALITY_001'] = '1'
    # Historical profiles remain unchanged; explicit RC uses owned local API only.
    return profile


def consume_args(argv, environ=None):
    args = list(argv)
    profiles = {'--candidate-0270': 'candidate', '--legacy-0270': 'legacy',
                '--legacy-parser-fixed-0275': 'legacy_parser_fixed', '--release-retrieval-0286': 'release_retrieval_0286', '--release-rc-0287':'release_rc_0287', '--rag-quality-001':'rag_quality_001', '--rag-quality-002':'rag_quality_002', '--rag-quality-003':'rag_quality_003', '--rag-quality-004':'rag_quality_004', '--rag-quality-004-concise':'rag_quality_004_concise', '--rag-quality-005':'rag_quality_005','--rag-quality-006':'rag_quality_006','--rag-quality-007':'rag_quality_007'}
    selected = [a for a in args[1:] if a in profiles]
    if len(selected) > 1:
        raise ValueError('Select exactly one explicit profile')
    if selected:
        profile = activate(profiles[selected[0]], environ)
        args.remove(selected[0])
        return args, profile
    return args, None
