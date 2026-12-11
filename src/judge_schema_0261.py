"""Opt-in JSON decoding for bounded evidence judges, never a proof of support.
Schemas contain only fixed field names and counts, never document text.
"""
import json


class JudgeSchemaUnavailable(RuntimeError):
    pass


class DuplicateJSONKey(ValueError):
    pass


class NonFiniteJSON(ValueError):
    pass


def schema_for(stage, units=None):
    def obj(properties):
        return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
    string = {'type':'string'}
    boolean = {'type':'boolean'}
    proof = obj({'ref':string,'citazione':string})
    proofs = {'type':'array','items':proof,'maxItems':12}
    if stage == 'proposal' and units is None:
        return obj({'supportato':boolean,'risposta':string,'prove':proofs})
    if stage == 'claims' and type(units) is int and 1 <= units <= 12:
        entry = obj({'id':{'type':'integer'},'supportato':boolean,'prove':proofs})
        return obj({'unita':{'type':'array','items':entry,'minItems':units,'maxItems':units}})
    raise ValueError('Invalid judge schema stage/count')


def schema_command(command, request, caps):
    if request is None:
        return list(command)
    if not caps or caps.status != 'ok' or not caps.offline or not caps.json_schema:
        raise JudgeSchemaUnavailable('Pinned CLI does not advertise JSON schema decoding')
    if any(arg in command for arg in ('--json-schema','-j','--json-schema-file','-jf','--grammar','--grammar-file')):
        raise ValueError('Conflicting structured generation options')
    stage, units = request
    return list(command) + ['--json-schema',json.dumps(schema_for(stage,units),separators=(',',':'))]


def strict_json(raw):
    def unique(pairs):
        out = {}
        for k,v in pairs:
            if k in out:
                raise DuplicateJSONKey('duplicate key')
            out[k] = v
        return out
    def reject_constant(_):
        raise NonFiniteJSON('nonfinite JSON')
    return json.loads(raw,object_pairs_hook=unique,parse_constant=reject_constant)


def parse_error_code(exc):
    if isinstance(exc,DuplicateJSONKey):return 'duplicate_key'
    if isinstance(exc,NonFiniteJSON):return 'nonfinite_number'
    if isinstance(exc,json.JSONDecodeError):return 'json_syntax'
    return 'json_parse'
