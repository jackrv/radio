"""Ізольоване readonly читання архіву для ефірного сервера."""
import json
import sys
from server.selection_reader import read


if __name__ == '__main__':
    data = json.load(sys.stdin)
    try:
        result = read(data['root'], data['query'], data.get('db'))
    except ValueError as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
    except Exception:
        raise SystemExit(3)
    print(json.dumps(result, ensure_ascii=False))
