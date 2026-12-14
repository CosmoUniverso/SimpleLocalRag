"""Standalone lab transport. Run with python -I -S, never imports src.
Only fixed loopback HTTP endpoints; no redirects, proxies, or downloads.
stdin/stdout are private pipes; diagnostics contain codes, not prompt data.
"""
import http.client
import json
import math
import sys

MAX_BODY = 2 * 1024 * 1024
MAX_TIMEOUT = 1800  # CPU budget ceiling; GPU still uses its validated 180 seconds.
PATHS = {('GET','/health'), ('GET','/props'), ('GET','/v1/models'),
         ('POST','/v1/chat/completions'), ('POST','/apply-template'), ('POST','/tokenize')}

class WireError(Exception):
    pass

def exchange(port, method, path, payload, timeout):
    if type(port) is not int or not 1 <= port <= 65535:
        raise WireError('port_invalid')
    if type(method) is not str or type(path) is not str or (method,path) not in PATHS:
        raise WireError('endpoint_not_allowed')
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0 < timeout <= MAX_TIMEOUT:
        raise WireError('timeout_invalid')
    if (method == 'GET' and payload is not None) or (method == 'POST' and not isinstance(payload,dict)):
        raise WireError('payload_invalid')
    body = None if payload is None else json.dumps(payload,ensure_ascii=False,allow_nan=False).encode('utf-8')
    if body is not None and len(body)>MAX_BODY:
        raise WireError('request_too_large')
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        conn.request(method,path,body=body,headers={'Content-Type':'application/json','Accept':'application/json','Connection':'close'})
        res = conn.getresponse()
        if res.status != 200: raise WireError('http_'+str(res.status))
        raw = res.read(MAX_BODY+1)
        if len(raw)>MAX_BODY: raise WireError('response_too_large')
        return raw
    except TimeoutError: raise WireError('timeout') from None
    except PermissionError: raise WireError('transport_permission_denied') from None
    except (OSError,http.client.HTTPException): raise WireError('transport_error') from None
    finally: conn.close()

def main():
    try:
        raw = sys.stdin.buffer.read(MAX_BODY+4097)
        if len(raw)>MAX_BODY+4096: raise WireError('request_too_large')
        req = json.loads(raw.decode('utf-8'))
        if not isinstance(req,dict) or set(req)!={'port','method','path','payload','timeout'}:
            raise WireError('request_shape')
        result=exchange(**req)
        sys.stdout.buffer.write(result)
        return 0
    except WireError as exc:
        sys.stderr.write(str(exc)); return 2
    except Exception:
        sys.stderr.write('bridge_internal_error'); return 3

if __name__=='__main__': raise SystemExit(main())
