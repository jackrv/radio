"""Вибірка телефону без SQLite-залежностей у процесі ефіру."""
import json
from pathlib import Path
import subprocess
import sys


def reader(root, db_path=None):
    def selection(query):
        try:
            done = subprocess.run([sys.executable, '-m', 'server.selection_query'],
                                  input=json.dumps({'root': str(root), 'db': db_path and str(db_path), 'query': query}),
                                  capture_output=True, text=True, timeout=30,
                                  cwd=Path(__file__).resolve().parents[1])
        except subprocess.TimeoutExpired:
            raise OSError('Архів не відповідає') from None
        if done.returncode == 2:
            raise ValueError(json.loads(done.stdout)['error'])
        if done.returncode:
            raise FileNotFoundError('Архів недоступний')
        return json.loads(done.stdout)
    return selection
