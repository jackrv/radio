"""Телефонна вибірка: тимчасовий архів, чинний еталон і той самий Tailscale-контроль."""
import json
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from server.mobile_selection import reader
from shared.recordings import RecordingStore
from shared.radio_stream import _handler_for


@pytest.fixture
def archive(tmp_path):
    store = RecordingStore(tmp_path / 'records')
    with store.connect() as db:
        for i in range(105):
            db.execute('INSERT INTO recordings(id,created,status,bytes,data) VALUES (?,?,?,?,?)',
                       (f'{i:032x}', 100+i, 'ready', 0, json.dumps({'raw_text': 'Клен 12'})))
        for i, label, reference, text in [(200, 'speech', 'Сосна 12', 'Клен 12'),
                                         (201, 'speech', '', 'Клен 12'),
                                         (202, 'noise', None, 'Клен 12'),
                                         (203, 'noise', None, 'Клен 12'),
                                         (204, 'room', None, 'Клен 12'),
                                         (205, None, None, 'Кленок 12')]:
            db.execute('INSERT INTO recordings(id,created,status,bytes,data,label,reference) VALUES (?,?,?,?,?,?,?)',
                       (f'{i:032x}', 100+i, 'ready', 0, json.dumps({'raw_text': text}), label, reference))
    return store


def query(**changes):
    values = dict(terms='клен', since=0, until=1000)
    values.update(changes)
    return {key: [str(value)] for key, value in values.items()}


def test_search_paginates_whole_archive_and_uses_reference(archive):
    get = reader(archive.root)
    a = get(query())
    b = get(query(offset=50))
    assert a['total'] == b['total'] == 105
    assert len(a['items']) == len(b['items']) == 50
    assert a['items'][0]['created'] == 204
    assert not ({row['id'] for row in a['items']} & {row['id'] for row in b['items']})
    assert 'ids' not in a
    corrected = get({'terms': ['СОСНА'], 'since': ['0'], 'until': ['1000']})
    assert corrected['total'] == 1 and corrected['items'][0]['text'] == 'Сосна 12'


@pytest.mark.parametrize('changes', [dict(since='nan'), dict(until='inf'), dict(since=1000),
                                     dict(offset=-1), dict(limit=101), dict(terms=''),
                                     dict(terms='x'*3031), dict(terms=';'.join(f'фраза {i}' for i in range(31))),
                                     dict(terms='x'*101)])
def test_bad_filters_rejected(archive, changes):
    q = query()
    q.update({k: [str(v)] for k, v in changes.items()})
    with pytest.raises(ValueError):
        reader(archive.root)(q)


def test_missing_archive_is_not_created(tmp_path):
    root = tmp_path / 'missing'
    with pytest.raises(FileNotFoundError):
        reader(root)(query())
    assert not root.exists()


def test_period_is_half_open_and_multiple_terms_use_or(archive):
    q = query()
    q.update(terms=['Клен;Сосна'], since=['100'], until=['101'])
    result = reader(archive.root)(q)
    assert result['total'] == 1 and result['items'][0]['created'] == 100


def test_http_uses_owner_authorization_and_validates_filters(archive):
    stream = SimpleNamespace(authorized=lambda ip: False, listener_allowed=lambda ip: False,
                             peers=SimpleNamespace(can_transmit=lambda ip: False),
                             selection=reader(archive.root))
    server = ThreadingHTTPServer(('127.0.0.1', 0), _handler_for(stream))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{server.server_port}/selection?'
    params = dict(terms='клен', since=0, until=1000, api=1)
    try:
        with pytest.raises(HTTPError) as denied:
            urlopen(url+urlencode(params), timeout=5)
        assert denied.value.code == 403
        stream.authorized = lambda ip: True
        with urlopen(url+urlencode(params), timeout=5) as response:
            assert response.headers['Cache-Control'] == 'no-store'
            assert json.load(response)['total'] == 105
        params['until'] = -1
        with pytest.raises(HTTPError) as invalid:
            urlopen(url+urlencode(params), timeout=5)
        assert invalid.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_summary_lines_and_radio_signals(tmp_path):
    from shared.mention_selection import summary_line
    assert summary_line('ГРІМ 0 11, я Явір 7, КЛЕН 13 13, СОСНА 15, КЛЕН 13 13, прийом', ['Сосна', 'Клен']) == 'КЛЕН 13 13, СОСНА 15'
    assert summary_line('ГРІМ 0 11, я Явір 7, сосна', ['Сосна']) == 'Сосна'
    assert summary_line('Вишня 68, прийнято', ['вишня 68']) == 'Вишня 68'
    assert summary_line('Сигнал', [], 'alert') == 'Сигнал'
    store = RecordingStore(tmp_path / 'records')
    with store.connect() as db:
        for i, text, signal in [(1, 'КЛЕН 13 13, прийом', None), (2, 'Сигнал', 'alert'), (3, 'Дуб 5', None)]:
            data = {'raw_text': text, **({'radio_signal': signal} if signal else {})}
            db.execute('INSERT INTO recordings(id,created,status,bytes,data,label) VALUES (?,?,?,?,?,?)',
                       (f'{i:032x}', 100+i, 'ready', 0, json.dumps(data), 'speech'))
    result = reader(store.root)(query())
    assert [(row['line'], row['mentions']) for row in result['items']] == [('Сигнал', []), ('КЛЕН 13 13', ['клен'])]


def test_terms_come_from_panel_settings(archive, tmp_path):
    from shared.runtime_settings import validate, write_runtime_settings
    db_path = tmp_path / 'hub.sqlite3'
    get = reader(archive.root, db_path)
    with pytest.raises(ValueError, match='панель'):
        get(query())   # бази ще немає — типово порожньо, телефонні фрази не беруться
    write_runtime_settings(db_path, {'SELECTION_TERMS': 'Сосна;  Сосна'}, 0)
    assert validate({'SELECTION_TERMS': 'Сосна;  Клен'}) == {'SELECTION_TERMS': 'Сосна, Клен'}
    result = get(query(terms='клен'))
    assert result['terms'] == ['Сосна'] and result['total'] == 1
    with pytest.raises(ValueError):
        validate({'SELECTION_TERMS': ', '.join(f'фраза {i}' for i in range(31))})
