"""Frozen console helper for the explicit local RC; no core imports."""
import json
import sys
from lab.loopback_transport_0278 import exchange, WireError, MAX_BODY


def main():
    try:
        raw=sys.stdin.buffer.read(MAX_BODY+4097)
        if len(raw)>MAX_BODY+4096:raise WireError('request_too_large')
        request=json.loads(raw.decode('utf-8'))
        if not isinstance(request,dict) or set(request)!={'port','method','path','payload','timeout'}:
            raise WireError('request_shape')
        if request['port']!=8099:raise WireError('port_invalid')
        sys.stdout.buffer.write(exchange(**request));return 0
    except WireError as exc:
        sys.stderr.write(str(exc));return 2
    except Exception:
        sys.stderr.write('bridge_internal_error');return 3

if __name__=='__main__':raise SystemExit(main())
