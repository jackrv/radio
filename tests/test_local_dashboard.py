import io
import os
import json
import wave
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from server.api.local_dashboard import create_dashboard
from server.management.users import list_users
from tests.test_miniapp_management import setup
from tests.test_web_api import auth_header
from tests.audio_helpers import segment, pcm
from shared.paths import place

ORIGIN="http://127.0.0.1:8766"
KEY="x"*43


def wav(samples=None):
    output=io.BytesIO()
    with wave.open(output,"wb") as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000)
        audio.writeframes(pcm(segment() if samples is None else samples))
    return output.getvalue()


@pytest.fixture(autouse=True)
def no_background_spawn(monkeypatch):
    from shared import panel_jobs
    monkeypatch.setattr(panel_jobs, "_launch", lambda root: None)


def finish_job(client, path, response):
    from shared import panel_jobs
    assert response.status_code == 202
    job = response.json()
    panel_jobs.work(panel_jobs.directory(path))
    completed = client.get("/api/jobs/" + job["id"]).json()
    assert completed["status"] == "done", completed.get("error")
    return completed["result"]


@pytest.fixture
def local(setup,tmp_path):
    _,path=setup
    app=create_dashboard(path,KEY,diagnostics_path=tmp_path/"diagnostics.json",recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client:
        assert client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN}).status_code==204
        yield client,path,tmp_path


def test_tailscale_accounts_link_to_existing_user_without_changing_access(local, monkeypatch):
    from shared import radio_stream

    client, path, _ = local
    source = {"BackendState": "Running", "User": {"9007199254740999": {
        "LoginName": "listener@example.invalid", "DisplayName": "Синтетичний слухач",
    }}}
    monkeypatch.setattr(radio_stream, "_tailscale_status", lambda: source)
    route = "/api/users/tailscale"
    link = route + "/9007199254740999"
    origin = {"Origin": ORIGIN}
    payload = {"user_id": "1001", "expected_version": None}
    original = list_users(path, 1001)

    assert client.get(route).json() == {"available": True, "items": [{
        "tailscale_id": "9007199254740999", "login": "listener@example.invalid", "name": "Синтетичний слухач",
        "visible": True, "user_id": None, "version": None,
        "owner": False, "listen": False, "listen_version": None, "archived": False,
    }]}
    assert client.put(link, json=payload).status_code == 403
    assert client.put(link, headers=origin, json={**payload, "user_id": "999999"}).status_code == 422
    assert client.put(route + "/899", headers=origin, json=payload).status_code == 409
    assert client.put(link, headers=origin, json=payload).status_code == 200
    assert client.put(link, headers=origin, json=payload).status_code == 409
    assert list_users(path, 1001) == original

    source.clear()
    current = client.get(route).json()
    assert current["available"] is False
    identity = current["items"][0]
    assert identity["visible"] is False and identity["user_id"] == "1001"
    assert client.put(link, headers=origin, json={"user_id": None, "expected_version": identity["version"]}).status_code == 200
    assert client.get(route).json() == {"available": False, "items": []}


def test_android_tagged_identity_does_not_duplicate_telegram_user(local, monkeypatch):
    from shared import radio_stream
    from shared.radio_access import TAG

    client, _, _ = local
    status = {"BackendState": "Running", "Self": {"UserID": 1}, "User": {
        "1": {"LoginName": "owner@example.invalid"},
        "2": {"LoginName": "synthetic-android@example.invalid"},
        "3": {"LoginName": "listener@example.invalid"},
    }, "Peer": {
        "android": {"UserID": 2, "Tags": [TAG]},
        "listener": {"UserID": 3},
    }}
    monkeypatch.setattr(radio_stream, "_tailscale_status", lambda: status)
    assert {p["tailscale_id"] for p in client.get("/api/users/tailscale").json()["items"]} == {"1", "3"}


def test_tailscale_listener_grant_changes_running_peer_permissions(local, monkeypatch):
    from shared import radio_stream
    from shared.user_store import read_tailscale_listener_overrides

    client, path, _ = local
    login = "listener@example.invalid"
    status = {"BackendState": "Running", "Self": {"UserID": 1},
              "User": {"1": {"LoginName": "owner@example.invalid"}, "9": {"LoginName": login}},
              "Peer": {"synthetic": {"UserID": 9, "TailscaleIPs": ["100.64.0.4"], "InNetworkMap": True}}}
    monkeypatch.setattr(radio_stream, "_tailscale_status", lambda: status)
    peers = radio_stream.TailnetPeers(lambda: status,
                                     listener_snapshot_fn=lambda: (read_tailscale_listener_overrides(path), ()))
    peers.LISTENER_TTL_S = 0
    route = "/api/users/tailscale/9/listen"
    origin = {"Origin": ORIGIN}
    payload = {"enabled": True, "expected_version": None}
    assert not peers.is_listener("100.64.0.4")
    assert client.put(route, json=payload).status_code == 403
    assert client.put("/api/users/tailscale/1/listen", headers=origin, json=payload).status_code == 422
    grant = client.put(route, headers=origin, json=payload)
    assert grant.status_code == 200
    assert peers.is_listener("100.64.0.4") and not peers.is_owner("100.64.0.4")
    assert client.put(route, headers=origin, json=payload).status_code == 409

    peers.listener_logins = {login}
    monkeypatch.setenv("RADIO_STREAM_LISTENER_LOGINS", login)
    status["BackendState"] = "Stopped"
    items = client.get("/api/users/tailscale").json()["items"]
    assert items[0]["listen"] and items[0]["user_id"] is None
    assert client.put(route, headers=origin, json={
        "enabled": False, "expected_version": grant.json()["listen_version"],
    }).status_code == 200
    assert not peers.is_listener("100.64.0.4")
    assert not client.get("/api/users/tailscale").json()["items"][0]["listen"]


def test_archive_revokes_linked_access_and_preserves_user(local, monkeypatch):
    from server.access_requests import register_request
    from server.management import users
    from shared import android_enrollment
    from shared.user_store import create_user, read_tailscale_listener_overrides

    client, db, _ = local
    admin, user = 1001, 90210
    create_user(db, admin, user)
    monkeypatch.setattr(users, "_tailnet_profiles", lambda: {
        "9": ("listener@example.invalid", "Слухач", False),
    })
    origin = {"Origin": ORIGIN}
    linked_url = "/api/users/tailscale/9"
    assert client.put(linked_url, headers=origin, json={"user_id": str(user), "expected_version": None}).status_code == 200
    grant = client.put(linked_url + "/listen", headers=origin, json={"enabled": True, "expected_version": None})
    assert grant.status_code == 200
    code = android_enrollment.issue(db, user)
    assert android_enrollment.claim(db, code) and android_enrollment.bind(db, code, "android-test")
    row = next(r for r in list_users(db, admin)["items"] if r["user_id"] == str(user))
    url = f"/api/users/{user}/archive"
    payload = {"archived": True, "expected_version": row["version"]}
    assert client.put(url, json=payload).status_code == 403
    assert client.put(url, headers=origin, json=payload).status_code == 200
    assert client.put(url, headers=origin, json=payload).status_code == 409
    assert not any(r["user_id"] == str(user) for r in client.get("/api/users").json()["items"])
    archived, = client.get("/api/users?archived=true").json()["items"]
    assert (archived["user_id"], archived["enabled"], archived["android_connected"]) == (str(user), False, True)
    assert register_request(db, {"id": user}) == ("rejected", None)
    assert android_enrollment.active_nodes(db) == set()
    assert read_tailscale_listener_overrides(db)["9"] is False
    profile, = client.get("/api/users/tailscale").json()["items"]
    assert profile["user_id"] == str(user) and not profile["listen"]
    assert client.put(linked_url + "/listen", headers=origin, json={
        "enabled": True, "expected_version": profile["listen_version"],
    }).status_code == 409
    admin_row = next(r for r in list_users(db, admin)["items"] if r["user_id"] == str(admin))
    assert client.put(f"/api/users/{admin}/archive", headers=origin, json={
        "archived": True, "expected_version": admin_row["version"],
    }).status_code == 422
    assert client.put(url, headers=origin, json={
        "archived": False, "expected_version": archived["version"],
    }).status_code == 200
    restored = next(r for r in client.get("/api/users").json()["items"] if r["user_id"] == str(user))
    assert not restored["enabled"]


def test_unlinked_tailscale_archive_revokes_legacy_grant(local, monkeypatch):
    from server.management import users
    from shared.user_store import read_tailscale_listener_overrides

    client, db, _ = local
    login = "listener@example.invalid"
    profiles = {"9": (login, "Слухач", False), "1": ("owner@example.invalid", "Власник", True)}
    monkeypatch.setattr(users, "_tailnet_profiles", lambda: profiles or None)
    monkeypatch.setenv("RADIO_STREAM_LISTENER_LOGINS", login)
    origin = {"Origin": ORIGIN}
    base = "/api/users/tailscale"
    route = base + "/9/archive"
    payload = {"archived": True, "expected_version": None}
    assert client.put(route, json=payload).status_code == 403
    assert client.put(base + "/1/archive", headers=origin, json=payload).status_code == 422
    linked = client.put(base + "/9", headers=origin, json={"user_id": "2002", "expected_version": None})
    assert linked.status_code == 200
    assert client.put(route, headers=origin, json=payload).status_code == 409
    items = client.get(base).json()["items"]
    profile = next(p for p in items if p["tailscale_id"] == "9")
    assert profile["listen"] and not profile["archived"]
    assert client.put(base + "/9", headers=origin, json={
        "user_id": None, "expected_version": profile["version"],
    }).status_code == 200
    assert client.put(route, headers=origin, json=payload).status_code == 200
    assert read_tailscale_listener_overrides(db)["9"] is False
    profile = next(p for p in client.get(base).json()["items"] if p["tailscale_id"] == "9")
    assert profile["archived"] and not profile["listen"]
    assert client.put(base + "/9/listen", headers=origin, json={
        "enabled": True, "expected_version": profile["listen_version"],
    }).status_code == 409
    assert client.put(base + "/9", headers=origin, json={
        "user_id": "2002", "expected_version": None,
    }).status_code == 409
    profiles.clear()
    assert client.put(route, headers=origin, json={
        "archived": False, "expected_version": profile["listen_version"],
    }).status_code == 200
    restored, = client.get(base).json()["items"]
    assert not restored["archived"] and not restored["listen"]
    assert client.put(route, headers=origin, json={
        "archived": True, "expected_version": restored["listen_version"],
    }).status_code == 200


def test_local_auth_host_origin_and_remote_are_enforced(setup,tmp_path):
    _,path=setup
    app=create_dashboard(path,KEY,)
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client:
        assert client.get("/api/summary").status_code==401
        assert client.get("/preview/admin/api/phrases").status_code==401
        assert client.post("/session",json={"token":KEY},headers={"Origin":"https://attacker.example"}).status_code==403
        assert client.post("/session",json={"token":"wrong"},headers={"Origin":ORIGIN}).status_code==403
        result=client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        assert result.status_code==204
        assert "HttpOnly" in result.headers["set-cookie"] and "SameSite=strict" in result.headers["set-cookie"]
        assert client.get("/api/summary",headers={"Host":"attacker.example"}).status_code==403
        assert client.put("/api/settings",json={},headers={"Origin":"https://attacker.example"}).status_code==403
    with TestClient(app,base_url=ORIGIN,client=("192.0.2.1",12)) as remote:
        assert remote.get("/").status_code==403



def test_panel_is_served_from_root_and_old_address_redirects(setup,tmp_path):
    _,path=setup
    app=create_dashboard(path,KEY)
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client:
        home=client.get("/")
        assert home.status_code==200 and 'src="/js/main.js"' in home.text and "/next/" not in home.text
        script=client.get("/js/main.js")
        assert script.status_code==200 and script.headers["content-type"].startswith("text/javascript"), "код — до входу"
        assert client.get("/css/base.css").headers["content-type"].startswith("text/css")
        old=client.get("/next?view=users",follow_redirects=False)
        assert old.status_code==308 and old.headers["location"]=="/?view=users"
        for bad in ("/js/../index.html","/js/%2e%2e/%2e%2e/config.py","/docs/panel.md","/js/missing.js","/admin.js"):
            assert client.get(bad).status_code in (401,404), bad
        assert client.get("/api/summary").status_code==401, "дані — лише після входу"

@pytest.mark.parametrize("role",["viewer","editor","admin"])
def test_preview_uses_actual_role_permissions_and_all_writes_are_blocked(local,role):
    client,path,_=local
    prefix="/preview/"+role
    result=client.get(prefix+"/")
    assert result.status_code==200
    assert f'content="{prefix}"' in result.text
    assert "telegram.org/js" not in result.text
    assert client.get(prefix+"/api/me?selected=admin").json()["role"]==role
    assert client.get(prefix+"/api/status").status_code==200
    assert client.get(prefix+"/api/phrases").status_code==(403 if role=="viewer" else 200)
    assert client.get(prefix+"/api/users").status_code==404, "керування користувачами — лише в панелі"
    before=list_users(path,1001)
    assert client.put(prefix+"/api/notifications/mode",json={"mode":"off"},headers={"Origin":ORIGIN}).status_code==403
    assert list_users(path,1001)==before




def test_diagnostics_whitelist_and_no_cache(local):
    client,_,tmp=local
    (tmp/"diagnostics.json").write_text(json.dumps({"schema":1,"updated_at":100,"token":"secret","text":"private", "counters":{"asr.calls":4},"gauges":{"text":"private"}}))
    result=client.get("/api/diagnostics")
    assert result.status_code==200
    assert "secret" not in result.text and "private" not in result.text
    assert result.json()["counters"]["asr.calls"]==4
    assert result.headers["cache-control"]=="no-store"
    assert "frame-ancestors 'self'" in result.headers["content-security-policy"]


def test_local_settings_preserve_validation_and_conflicts(local):
    client,_,_=local
    data=client.get("/api/summary").json()["settings"]
    payload={"values":data["values"],"expected_revision":data["revision"]}
    assert client.put("/api/settings",json=payload,headers={"Origin":ORIGIN}).status_code==200
    assert client.put("/api/settings",json=payload,headers={"Origin":ORIGIN}).status_code==409
    payload["values"]["VAD_LEVEL"]=99
    assert client.put("/api/settings",json=payload,headers={"Origin":ORIGIN}).status_code==422




def test_session_survives_dashboard_restart_with_same_key(setup,tmp_path):
    _,path=setup
    first=create_dashboard(path,KEY,)
    with TestClient(first,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        cookie=client.cookies.get("radio345_local_admin")
        assert "Max-Age=2592000" in client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN}).headers["set-cookie"]
    restarted=create_dashboard(path,KEY,)
    with TestClient(restarted,base_url=ORIGIN,client=("127.0.0.1",1),cookies={"radio345_local_admin":cookie}) as client:
        assert client.get("/api/overview").status_code==200, "закладка працює після перезапуску панелі"
    other=create_dashboard(path,"y"*43,)
    with TestClient(other,base_url=ORIGIN,client=("127.0.0.1",1),cookies={"radio345_local_admin":cookie}) as client:
        assert client.get("/api/overview").status_code==401, "новий ключ анулює старі сесії"


def test_overview_has_everything_for_home_page(local):
    client,path,_=local
    from shared.event_store import save_event
    save_event("дуб","","","","Дуб 700",path)
    data=client.get("/api/overview").json()
    assert data["overview"]["events"]==1
    assert sum(data["events_by_hour"]["counts"])==1 and len(data["events_by_hour"]["counts"])==24
    assert {u["role"] for u in data["users"]}>={"admin","editor","viewer"}
    assert all(set(u)>={"user_id","role","enabled","name","mode"} for u in data["users"])
    assert data["backups"]==[] and "telegram_sync" in data and "diagnostics" in data


def test_manual_backup_from_dashboard(setup,tmp_path):
    _,path=setup
    app=create_dashboard(path,KEY,backup_dir=tmp_path/"backups")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        assert client.post("/api/backups").status_code==403, "запис без Origin заборонено"
        result=finish_job(client, path, client.post("/api/backups",headers={"Origin":ORIGIN}))
        assert result["name"].startswith("events-auto-")
        assert client.get("/api/backups").json()["items"][0]["name"]==result["name"]


def test_events_by_hour_buckets(tmp_path):
    import sqlite3
    from server.api.panel.common import events_by_hour
    from shared.event_store import init_db
    db=tmp_path/"e.db"; init_db(db)
    now=1_800_001_800  # 30 хв після початку години
    with sqlite3.connect(db) as conn:
        for offset in (0, 60, 3600*5, 3600*30):
            conn.execute("INSERT INTO radio_events (ts,text) VALUES (datetime(?, 'unixepoch'),'x')",(now-offset,))
    series=events_by_hour(db,now=now)
    assert series["counts"][-1]==2 and series["counts"][-6]==1 and sum(series["counts"])==3






def test_current_archive_views_refresh_without_rewriting_samples(setup, tmp_path):
    _, path = setup
    from shared.recordings import RecordingStore
    store = RecordingStore(tmp_path/'recordings')
    ids = [store.save(pcm(segment()), 16000, {'status':'ready', 'fix_id':f'db:{i+1}'}) for i in range(4)]
    store.review(ids[0], 'текст', 'speech', 0)
    app = create_dashboard(path, KEY, recordings_dir=store.root)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1',1)) as client:
        client.post('/session', json={'token':KEY}, headers={'Origin':ORIGIN})
        page = client.get('/api/recordings?view=radio').json()
        assert {i['id'] for i in page['items']} == set(ids[1:])
        assert page['views']['radio'] == 3 and page['views']['reviewed'] == 1
        new = store.save(pcm(segment()), 16000, {'status':'ready', 'fix_id':'db:9'})
        assert client.get('/api/recordings?view=radio').json()['total'] == 4
        store.review(new, 'нова фраза', 'speech', 0)
        assert {i['id'] for i in client.get('/api/recordings?view=reviewed').json()['items']} == {ids[0], new}



def test_callsign_suggestions_and_roles_for_two_callsigns(local):
    client,path,_=local
    import sqlite3
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM dictionary_entries WHERE dictionary_type='callsigns'")
        db.executemany("INSERT INTO dictionary_entries (dictionary_type,line_number,raw_line) VALUES ('callsigns',?,?)",
                       [(1,"вишня: 210 300"),(2,"клен: 300"),(3,"дуб")])
    body={"text":"Вишня 210, Вишня 210, я Клен 300, дуб, прийом"}
    assert client.post("/api/recordings/suggest-roles",json=body).status_code==403
    result=client.post("/api/recordings/suggest-roles",json=body,headers={"Origin":ORIGIN}).json()
    assert result["callsigns"]==["вишня 210","клен 300","дуб"], "без повторів"
    assert result["roles"]=={"recipient":"вишня 210","sender":"клен 300"}, "«я Х» — Х відправник, скільки б позивних не було"
    assert client.post("/api/recordings/suggest-roles",json={"text":"шум"},headers={"Origin":ORIGIN}).json()=={"callsigns":[],"roles":None}
    two=lambda text: client.post("/api/recordings/suggest-roles",json={"text":text},headers={"Origin":ORIGIN}).json()["roles"]
    assert two("Вишня 210, я Клен 300, прийом")=={"recipient":"вишня 210","sender":"клен 300"}
    assert two("Вишня 210, Клен 300, прийнято")=={"recipient":"вишня 210","sender":"клен 300"}
    assert two("Вишня 210, прийнято / Клен 300, прийнято") is None, "кілька передач — ролі не підставляються"
    assert two("Вишня 210, прийнято | Клен 300, прийнято") is None, "старий роздільник теж"
    assert two("Вишня 210, посилку отримав")=={"recipient":None,"sender":"вишня 210"}, "сам говорить, що отримав"
    assert two("Вишня 210, прийнято, прийом")=={"recipient":"вишня 210","sender":None}, "відповідають Вишні"
    assert two("Вишня 210, на звʼязку") is None, "інший зворот — оператор вирішує сам"
    assert two("Вишня 210, 47 83, прийом")=={"recipient":None,"sender":"вишня 210"}, "сам називає код доби"
    assert two("Вишня 210, 47 83")=={"recipient":None,"sender":"вишня 210"}, "і без «прийом»"
    ptt=client.post("/api/recordings/suggest-roles",json={"text":"Вишня 210","signal":"ptt"},headers={"Origin":ORIGIN}).json()["roles"]
    assert ptt=={"recipient":None,"sender":"вишня 210"}, "тангента — власна передача: позивний — «від»"
    assert two("Вишня 210, Вишня 210, 47 83, прийом") is None, "двічі названий — виклик, не вгадуємо"
    assert two("Вишня, 47 83, прийом") is None, "без номера позивний не певний"
    assert two("я Клен 300, 48 62, прийом")=={"recipient":None,"sender":"клен 300"}, "лише «я Х» — тільки «Від»"
    assert two("Вишня 210, дуб, я Клен 300, прийом")=={"recipient":None,"sender":"клен 300"}, "кілька адресатів — «Кому» не вгадуємо"
    assert two("Вишня 210, прийнято / я Клен 300") is None, "кілька передач — ролі не підставляються"



def test_review_accepts_room_label_and_multiple_messages(local):
    client,path,tmp=local
    from shared.recordings import RecordingStore
    store=RecordingStore(tmp/"recordings")
    record=store.save(pcm(segment()),16000,{"status":"ready","final_text":"текст"})
    url=f"/api/recordings/{record}/review"
    bad=client.put(url,json={"reference":"щось","label":"room","expected_revision":0},headers={"Origin":ORIGIN})
    assert bad.status_code==422
    ok=client.put(url,json={"reference":"Вишня 210 прийом Клен 300","label":"speech","expected_revision":0,
                            "multiple_messages":True},headers={"Origin":ORIGIN})
    assert ok.status_code==200 and ok.json()["multiple_messages"]==1
    room=client.put(url,json={"reference":"","label":"room","expected_revision":1},headers={"Origin":ORIGIN})
    assert room.json()["label"]=="room" and room.json()["multiple_messages"] is None


def test_callsign_alias_candidates_read_archive_without_writing(local):
    client,path,tmp=local
    import sqlite3
    from shared.recordings import RecordingStore
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM dictionary_entries WHERE dictionary_type='callsigns'")
        db.executemany("INSERT INTO dictionary_entries (dictionary_type,line_number,raw_line) VALUES ('callsigns',?,?)",
                       [(1,"вишня: 210"),(2,"клен: 300")])
    store=RecordingStore(tmp/"recordings")
    one=store.save(pcm(segment()),16000,{"status":"ready","raw_text":"гуща 210, прийом"})
    noise=store.save(pcm(segment()),16000,{"status":"ready","raw_text":"гуща 210"})
    store.review(one,"Вишня 210, прийом","speech",0)
    store.review(noise,"","noise",0)
    before=client.get("/api/text-lists").json()["revision"]
    data=client.get("/api/text-lists/callsign-alias-candidates").json()
    assert data["records"]==1 and [(c["heard"],c["callsign"],c["count"]) for c in data["items"]]==[("гуща","вишня",1)]
    assert client.get("/api/text-lists").json()["revision"]==before


def test_archive_search_by_id_event_number_and_text(setup, tmp_path):
    _,path=setup
    from shared.recordings import RecordingStore
    store=RecordingStore(tmp_path/"recordings")
    a=store.save(pcm(segment()),16000,{"status":"ready","raw_text":"Берега 56, приєм","fix_id":"db:82"})
    b=store.save(pcm(segment()),16000,{"status":"ready","raw_text":"шум"})
    c=store.save(pcm(segment()),16000,{"status":"vad_short","raw_text":""})
    store.review(b,"Вишня 13, 42 42, прийом","speech",0)
    app=create_dashboard(path,KEY,recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        found=lambda q: {i["id"] for i in client.get("/api/recordings",params={"q":q,"view":"speech"}).json()["items"]}
        assert found(f"{a[:8]}, {c[:8]}")=={a,c}, "кілька ID; пошук ігнорує групу й стан перевірки"
        assert found("№82")=={a} and found("#82")=={a}
        assert found("ВИШНЯ 13")=={b} and found("берега")=={a}, "текст — без урахування регістру, і еталон, і Whisper"
        assert found("4242")==set() and found("42 42")=={b}
        assert found("нема такого")==set()
        assert client.get("/api/recordings",params={"q":"x"*201}).status_code==422


def test_text_check_endpoint_returns_hints_without_writing(local):
    import sqlite3
    client,path,_=local
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM dictionary_entries")
        db.execute("INSERT INTO dictionary_entries (dictionary_type,line_number,raw_line) VALUES ('callsigns',1,'береза: 31 56')")
    body=client.post("/api/text-check",json={"text":"Береза 99, 4242, с півночі"},headers={"Origin":ORIGIN}).json()
    assert body["formatted"]=="Береза 99, 42 42, з півночі"
    assert [i["kind"] for i in body["issues"]]==["format","format","info"]
    assert client.post("/api/text-check",json={"text":"x"*5001},headers={"Origin":ORIGIN}).status_code==422
    assert client.post("/api/text-check",json={"text":"x"}).status_code==403, "без Origin — відмова"


def test_dictionaries_are_edited_from_the_panel_with_miniapp_rules(local):
    client,path,_=local
    h={"Origin":ORIGIN}
    data=client.get("/api/dictionaries").json()
    assert set(data)=={"callsigns","commands","telegram"}
    entries=[{"raw_line":"береза: 31 56","enabled":True},{"raw_line":"вишня","enabled":False}]
    saved=client.put("/api/dictionaries/callsigns",json={"entries":entries,"expected_version":data["callsigns"]["version"]},headers=h)
    assert saved.status_code==200 and saved.json()["entries"]==entries
    import sqlite3
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT raw_line, enabled FROM dictionary_entries WHERE dictionary_type='callsigns' ORDER BY line_number").fetchall()==[("береза: 31 56",1),("вишня",0)]
    stale={"entries":entries,"expected_version":data["callsigns"]["version"]}
    assert client.put("/api/dictionaries/callsigns",json=stale,headers=h).status_code==409, "застаріла версія"
    version=saved.json()["version"]
    bad=client.put("/api/dictionaries/callsigns",json={"entries":[{"raw_line":"береза мала: 5","enabled":True}],"expected_version":version},headers=h)
    assert bad.status_code==422 and "одним словом" in bad.json()["detail"]
    empty=client.put("/api/dictionaries/callsigns",json={"entries":[{"raw_line":"вишня","enabled":False}],"expected_version":version},headers=h)
    assert empty.status_code==422, "приймач не лишається без позивних"
    assert client.put("/api/dictionaries/other",json={"entries":[],"expected_version":version},headers=h).status_code==404
    assert client.put("/api/dictionaries/callsigns",json={"entries":entries,"expected_version":version}).status_code==403


def test_archive_listing_carries_text_check_of_references(setup, tmp_path):
    _,path=setup
    from shared.recordings import RecordingStore
    store=RecordingStore(tmp_path/"recordings")
    remark=store.save(pcm(segment()),16000,{"status":"ready"})
    clean=store.save(pcm(segment()),16000,{"status":"ready"})
    pending=store.save(pcm(segment()),16000,{"status":"ready"})
    store.review(remark,"Вишня, 4242, с півночі","speech",0)
    store.review(clean,"Вишня, 42 42, з півночі","speech",0)
    app=create_dashboard(path,KEY,recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        items={i["id"]:i for i in client.get("/api/recordings").json()["items"]}
    assert items[remark]["text_check"]["formatted"]=="Вишня, 42 42, з півночі"
    clean_issues=items[clean]["text_check"]["issues"]
    assert [i.get("dictionary_entry") for i in clean_issues]==["вишня"], "лише пропозиція додати новий позивний (далі — код)"
    assert items[clean]["text_check"]["formatted"] is None
    assert "text_check" not in items[pending]


def test_archive_speech_and_radio_groups(setup, tmp_path):
    _,path=setup
    import sqlite3
    from shared.recordings import RecordingStore
    store=RecordingStore(tmp_path/"recordings")
    def rec(status, duration, **data):
        rid=store.save(pcm(segment()),16000,{"status":status,**data})
        with sqlite3.connect(tmp_path/"recordings"/"index.sqlite3") as db:
            db.execute("UPDATE recordings SET data=json_set(data,'$.signal.duration_s',?) WHERE id=?",(duration,rid))
        return rid
    room=rec("ready",4.0,raw_text="розмова в кімнаті")
    radio=rec("ready",3.5,raw_text="Береза 56, прийом",predicted_recipient="береза 56")
    event=rec("ready",3.0,raw_text="злива 42 42",fix_id="db:7")
    loop=rec("empty_text",9.0,raw_text="")
    short=rec("ready",1.5,raw_text="Ага")
    rec("blacklist",3.0,raw_text="Дякую за перегляд!")
    rec("vad_short",0.3)
    app=create_dashboard(path,KEY,recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        page=lambda group: client.get("/api/recordings",params={"view":group}).json()
        assert {i["id"] for i in page("speech")["items"]}=={room,loop}, "інше мовлення не дублює ефір"
        assert {i["id"] for i in page("radio")["items"]}=={radio,event}, "позивний або подія"
        views=page("speech")["views"]
        assert (views["speech"],views["radio"])==(2,2)
        assert short not in {i["id"] for i in page("speech")["items"]}


def test_archive_views_split_archive_and_period_limits(setup, tmp_path):
    _,path=setup
    import sqlite3, time
    from shared.recordings import RecordingStore
    store=RecordingStore(tmp_path/"recordings")
    def rec(status, duration, age_h=0, **data):
        rid=store.save(pcm(segment()),16000,{"status":status,**data})
        with sqlite3.connect(tmp_path/"recordings"/"index.sqlite3") as db:
            db.execute("UPDATE recordings SET created=?, data=json_set(data,'$.signal.duration_s',?) WHERE id=?",
                       (time.time()-age_h*3600, duration, rid))
        return rid
    radio=rec("ready",3.0,predicted_recipient="береза 56")
    old_radio=rec("ready",3.0,age_h=48,fix_id="db:7")
    room=rec("ready",4.0,raw_text="розмова")
    noise=rec("vad_short",0.4)
    done=rec("ready",3.0,predicted_sender="клен 15")
    store.review(done,"Клен 15, прийом","speech",0)
    app=create_dashboard(path,KEY,recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        ids=lambda **p: [i["id"] for i in client.get("/api/recordings",params=p).json()["items"]]
        assert ids(view="radio")==[radio,old_radio], "нерозмічений ефір, нові першими"
        assert ids(view="speech")==[room] and ids(view="filtered")==[noise]
        assert ids(view="reviewed")==[done] and set(ids(view="all"))=={radio,old_radio,room,noise,done}
        day=time.time()-24*3600
        assert ids(view="radio",since=day)==[radio], "період"
        counts=client.get("/api/recordings",params={"view":"radio","since":day}).json()["views"]
        assert (counts["radio"],counts["speech"],counts["filtered"],counts["reviewed"],counts["all"])==(1,1,1,1,4)
        assert client.get("/api/recordings",params={"view":"nope"}).status_code==422


def test_reference_from_panel_updates_linked_event_and_telegram(setup, tmp_path):
    _,path=setup
    import sqlite3
    from shared.event_store import save_event
    from shared.recordings import RecordingStore
    from shared.telegram_sync import remember_delivery
    heard="Берега 56, прийом"
    event=save_event("береза 56","","","",heard,path,raw_text=heard)
    fix=f"db:{event}"
    remember_delivery(path,fix,{"message_id":5,"chat":{"id":1001},"voice":{"file_id":"x"}},"voice")
    store=RecordingStore(tmp_path/"recordings")
    linked=store.save(pcm(segment()),16000,{"status":"ready","fix_id":fix})
    lonely=store.save(pcm(segment()),16000,{"status":"ready"})
    app=create_dashboard(path,KEY,recordings_dir=tmp_path/"recordings")
    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",1)) as client:
        client.post("/session",json={"token":KEY},headers={"Origin":ORIGIN})
        review=lambda rid,text,label="speech",rev=0: client.put(f"/api/recordings/{rid}/review",
            json={"reference":text,"label":label,"expected_revision":rev},headers={"Origin":ORIGIN}).json()
        assert review(linked,"Береза 56, прийнято, прийом")["event_sync"]=="updated"
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT text, raw_text FROM radio_events WHERE id=?",(event,)).fetchone()==("Береза 56, прийнято, прийом",heard)
            assert db.execute("SELECT revision FROM correction_sources WHERE fix_id=?",(fix,)).fetchone()[0]>=1, "підпис у Telegram стоїть у черзі"
        assert review(linked,"Береза 56, прийнято, прийом",rev=1)["event_sync"]=="same"
        assert review(lonely,"Береза 56")["event_sync"] is None, "без події нічого не змінюється"
        assert review(linked,"","room",rev=2)["event_sync"] is None, "шум не переписує подію"


def test_learning_queue_shows_why_rules_wait_and_allows_approval(local):
    client,path,_=local
    h={"Origin":ORIGIN}
    import sqlite3
    from shared.word_store import init_word_db
    init_word_db(path)
    with sqlite3.connect(path) as db:
        db.executemany("INSERT INTO word_corrections (original, corrected, confirmations, status) VALUES (?,?,?,?)",
                       [("прием","прийом",2,"active"),("прайом","прийом",1,"pending")])
        db.execute("INSERT INTO word_correction_votes (source_id, original, corrected) VALUES ('db:7','прием','прийом')")
    data=client.get("/api/learning").json()
    by={item["original"]:item for item in data["items"]}
    assert by["прием"]["state"]=="needs_approval" and by["прием"]["sources"]==["db:7"]
    assert by["прайом"]["state"]=="needs_confirmation"
    assert data["counts"]=={"needs_approval":1,"needs_confirmation":1} and data["min_confirmations"]==2
    rule=by["прием"]
    url=f"/api/learning/{rule['id']}/approval"
    assert client.put(url,json={"approved":True,"expected_version":rule["version"]}).status_code==403, "без Origin"
    assert client.put(url,json={"approved":True,"expected_version":rule["version"]},headers=h).status_code==200
    assert {i["original"]:i["state"] for i in client.get("/api/learning").json()["items"]}["прием"]=="applies"
    assert client.put(url,json={"approved":False,"expected_version":rule["version"]},headers=h).status_code==409, "застаріла версія"
    fresh={i["original"]:i for i in client.get("/api/learning").json()["items"]}["прием"]
    assert client.put(f"/api/learning/{fresh['id']}",json={"disabled":True,"expected_version":fresh["version"]},headers=h).status_code==200
    assert {i["original"]:i["state"] for i in client.get("/api/learning").json()["items"]}["прием"]=="disabled"
    assert client.put("/api/learning/999/approval",json={"approved":True,"expected_version":"0"*64},headers=h).status_code==404


def test_service_buttons_work_only_under_r345(setup, tmp_path, monkeypatch):
    from shared import r345_control
    _, path = setup
    root = tmp_path / "launcher"
    folder = place(root, ".radio345-launcher")
    folder.mkdir(parents=True)
    app = create_dashboard(path, KEY, diagnostics_path=tmp_path / "d.json",
                           recordings_dir=tmp_path / "recordings", launcher_root=root)
    h = {"Origin": ORIGIN}
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 12345)) as client:
        assert client.post("/session", json={"token": KEY}, headers=h).status_code == 204
        assert client.get("/api/launcher").json() == {"mode": "none", "profile": None, "stopped": []}
        assert client.post("/api/launcher/restart", headers=h).status_code == 409
        assert client.post("/api/launcher/kill", headers=h).status_code == 422
        monkeypatch.setenv("INVOCATION_ID", "x")
        assert client.get("/api/launcher").json()["mode"] == "systemd"
        running = {"pid": 1, "profile": "mac-dev", "processes": {"node": {"alive": True}, "panel": {"alive": False}}}
        monkeypatch.setattr(r345_control.Control, "read", lambda self: running)
        stopped = []
        monkeypatch.setattr(r345_control.os, "kill", lambda pid, sig: stopped.append(pid))
        assert client.get("/api/launcher").json() == {"mode": "r345", "profile": "mac-dev", "stopped": ["panel"]}
        assert client.post("/api/launcher/restart").status_code == 403, "без Origin панелі"
        assert client.post("/api/launcher/restart", headers=h).json() == {"sent": "restart"}
        assert sorted(f.name for f in folder.glob("r345-restart-*")) == ["r345-restart-node", "r345-restart-panel"]
        assert client.post("/api/launcher/stop", headers=h).json() == {"sent": "stop"} and stopped == [1]


def test_panel_is_read_only_when_home_is_elsewhere(local, monkeypatch):
    from shared import home_marker
    client, path, _ = local
    h = {"Origin": ORIGIN}
    other = "pi" if home_marker.this_device() == "mac" else "mac"
    home_marker.write(path.parent, other, 1)
    denied = client.put("/api/receiver-pause", json={"minutes": 5}, headers=h)
    assert denied.status_code == 409 and "іншому пристрої" in denied.json()["detail"]
    assert client.get("/api/receiver-pause").status_code == 200
    assert client.post("/api/launcher/kill", headers=h).status_code == 422, "керування службами доступне"
    home_marker.write(path.parent, home_marker.this_device(), 2)
    assert client.put("/api/receiver-pause", json={"minutes": 5}, headers=h).status_code != 409
    assert home_marker.foreign(path.parent) is None


def test_attention_lists_what_waits_for_the_operator(local):
    client, path, _ = local
    import sqlite3
    from shared import daily_codes
    from shared.word_store import init_word_db
    data = client.get("/api/attention").json()
    assert data["codes_missing"] is True and data["codes_day"] == daily_codes.local_day()
    assert data["approvals"] == 0 and data["telegram_failed"] == 0 and data["unlabeled_radio_24h"] == 0
    daily_codes.write(path, data["codes_day"], "48 62")
    init_word_db(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO word_corrections (original, corrected, confirmations, status) VALUES ('прием','прийом',2,'active')")
    data = client.get("/api/attention").json()
    assert data["codes_missing"] is False and data["approvals"] == 1
    assert data["approval_examples"] == ["«прием» → «прийом»"], "видно, яка саме заміна чекає дозволу"


def test_lists_and_dictionaries_are_checked_while_typing_without_saving(local):
    client, path, _ = local
    h = {"Origin": ORIGIN}
    revision = client.get("/api/text-lists").json()["revision"]
    bad = client.put("/api/text-lists/short_garbage/check", headers=h,
                     json={"entries": [{"raw_line": "вишня 12", "enabled": True}]}).json()
    assert bad["errors"], "число в короткому шумі — помилка ще до збереження"
    ok = client.put("/api/text-lists/short_garbage/check", headers=h,
                    json={"entries": [{"raw_line": "пау пау", "enabled": True}]}).json()
    assert ok == {"errors": [], "warnings": []}
    assert client.get("/api/text-lists").json()["revision"] == revision, "перевірка нічого не записує"
    assert client.put("/api/text-lists/other/check", headers=h, json={"entries": []}).status_code == 404
    wrong = client.put("/api/dictionaries/callsigns/check", headers=h,
                       json={"entries": [{"raw_line": "береза мала: 5", "enabled": True}]}).json()
    assert wrong["errors"] and "одним словом" in wrong["errors"][0]
    assert client.put("/api/dictionaries/callsigns/check", headers=h,
                      json={"entries": [{"raw_line": "береза: 5", "enabled": True}]}).json()["errors"] == []
    assert client.get("/api/text-lists/noise-candidates").json() == {"items": [], "records": 0}




def test_live_feed_quality_experiments_and_pause_for_the_panel(setup, tmp_path):
    _, path = setup
    import json as _json
    from shared.recordings import RecordingStore
    store = RecordingStore(tmp_path/'recordings')
    heard = store.save(pcm(segment()), 16000, {'status': 'ready', 'raw_text': 'Вишня 12, прийом', 'final_text': 'Вишня 12, прийом', 'fix_id': 'db:3'})
    store.save(pcm(segment()), 16000, {'status': 'low_rms'})   # тихий після показаного — лише підраховується
    store.review(heard, 'Вишня 12, прийом', 'speech', 0)
    runs = tmp_path/'experiments'
    run = runs/'20261117T120000Z_test-run'
    run.mkdir(parents=True)
    (run/'params.json').write_text(_json.dumps({'variant': 'whisper', 'prompt': 'receiver', 'records': 1}))
    (run/'results.jsonl').write_text(_json.dumps({'id': 'x', 'label': 'speech', 'reference': 'а', 'hypothesis': 'а',
        'score': {'word_errors': 0, 'reference_words': 1, 'char_errors': 0, 'reference_chars': 1, 'reference_has_digits': False}}) + '\n')
    (run/'metrics.json').write_text(_json.dumps({'summary': {'wer': 0.0, 'records': 1}}))
    app = create_dashboard(path, KEY, recordings_dir=store.root, experiments_dir=runs)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1)) as client:
        client.post('/session', json={'token': KEY}, headers={'Origin': ORIGIN})
        feed = client.get('/api/live').json()
        assert [i['id'] for i in feed['items']] == [heard] and feed['skipped_quiet'] == 1
        assert feed['items'][0]['fix_id'] == 'db:3' and feed['items'][0]['reference'] == 'Вишня 12, прийом'
        assert feed['items'][0]['text'] == 'Вишня 12, прийом' and isinstance(feed['items'][0]['spans'], list)   # стрічка показує еталон
        days = client.get('/api/quality').json()['days']
        assert len(days) == 1 and days[0]['records'] == 1 and days[0]['wer_final'] == 0 and days[0]['numbers'] == 1
        listed = client.get('/api/experiments').json()['items']
        assert listed[0]['label'] == 'test-run' and listed[0]['complete'] and listed[0]['summary']['wer'] == 0.0
        same = client.get('/api/experiments/compare', params={'a': run.name, 'b': run.name}).json()
        assert same['common'] == 1 and same['a']['wer'] == same['b']['wer'] == 0
        assert client.get('/api/experiments/compare', params={'a': '../x', 'b': run.name}).status_code == 422
        pause = client.get('/api/receiver-pause').json()
        assert pause['pause_requested'] is False
        on = client.put('/api/receiver-pause', json={'minutes': 15, 'expected_revision': pause['revision']}, headers={'Origin': ORIGIN}).json()
        assert on['pause_requested'] is True and on['remaining_seconds'] > 0
        assert client.put('/api/receiver-pause', json={'minutes': 0, 'expected_revision': pause['revision']}, headers={'Origin': ORIGIN}).status_code == 409
        assert client.put('/api/receiver-pause', json={'minutes': 0, 'expected_revision': on['revision']}, headers={'Origin': ORIGIN}).json()['pause_requested'] is False




def test_editor_quick_add_preserves_dictionary_rows_and_checks_version(local):
    client, _, _ = local
    headers = {'Origin': ORIGIN}
    current = client.get('/api/dictionaries').json()['callsigns']
    seeded = client.put('/api/dictionaries/callsigns', headers=headers, json={
        'entries': current['entries'] + [{'raw_line':'береза: 56', 'enabled':True}],
        'expected_version': current['version'],
    })
    assert seeded.status_code == 200
    hint = client.post('/api/text-check', headers=headers, json={'text':'Береза 57, прийом'}).json()
    entry = next(i['dictionary_entry'] for i in hint['issues'] if 'dictionary_entry' in i)
    current = client.get('/api/dictionaries').json()['callsigns']
    added = client.put('/api/dictionaries/callsigns', headers=headers, json={
        'entries': current['entries'] + [{'raw_line':entry, 'enabled':True}],
        'expected_version': current['version'],
    })
    assert added.status_code == 200
    assert added.json()['entries'][:-1] == current['entries']
    assert added.json()['entries'][-1] == {'raw_line':'береза: 57', 'enabled':True}


def test_editor_quick_add_conflict_keeps_concurrent_dictionary_change(local):
    client, _, _ = local
    headers = {'Origin': ORIGIN}
    old = client.get('/api/dictionaries').json()['callsigns']
    new = client.put('/api/dictionaries/callsigns', headers=headers, json={
        'entries': old['entries'] + [{'raw_line':'ясень: 90', 'enabled':True}],
        'expected_version': old['version'],
    })
    assert new.status_code == 200
    stale = client.put('/api/dictionaries/callsigns', headers=headers, json={
        'entries': old['entries'] + [{'raw_line':'береза: 57', 'enabled':True}],
        'expected_version': old['version'],
    })
    assert stale.status_code == 409
    assert client.get('/api/dictionaries').json()['callsigns'] == new.json()


def test_storage_status_endpoint_requires_auth_and_does_not_create_archive(setup, tmp_path):
    _, path = setup
    directory = tmp_path/'not-created'
    app = create_dashboard(path, KEY, recordings_dir=directory, diagnostics_path=tmp_path/'diagnostics.json')
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1',1)) as client:
        assert client.get('/api/storage').status_code == 401
        client.post('/session', json={'token':KEY}, headers={'Origin':ORIGIN})
        result = client.get('/api/storage')
        assert result.status_code == 200
        assert result.json()['audio']['available'] is False
        assert result.json()['backups']['keep'] == 7
        assert not directory.exists()


def test_list_is_evaluated_on_reviewed_records_without_saving(setup, tmp_path, monkeypatch):
    # Перевіряється сам шаблон фраз: кінцеве правило «прийнято, прийом» виправило б приклад і без нього.
    monkeypatch.setattr('shared.template_text.CLOSING_TURN', False)
    from shared import panel_jobs as text_jobs
    monkeypatch.setattr(text_jobs, "_launch", lambda root: None)
    """Кнопка «Перевірити на моїх еталонах»: порівняння до/після, нічого не зберігається."""
    _, path = setup
    import sqlite3
    from shared.recordings import RecordingStore
    store = RecordingStore(tmp_path/'recordings')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO dictionary_entries (dictionary_type, line_number, raw_line) VALUES ('callsigns', 2, 'Ліна: 63')")
    rec = store.save(pcm(segment()), 16000, {'status': 'ready', 'raw_text': 'ліна 63, приняте, прийом', 'before_llm': 'ліна 63, приняте, прийом'})
    store.review(rec, 'Ліна 63, прийнято, прийом', 'speech', 0)
    app = create_dashboard(path, KEY, recordings_dir=store.root)
    h = {'Origin': ORIGIN}
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1)) as client:
        client.post('/session', json={'token': KEY}, headers=h)
        revision = client.get('/api/text-lists').json()['revision']
        r = client.put('/api/text-lists/phrase_patterns/evaluate', headers=h,
                       json={'entries': [{'raw_line': '{П}, прийнято, прийом', 'enabled': True}]}).json()
        assert r['status'] == 'queued'
        text_jobs.work(text_jobs.directory(path))
        r = client.get('/api/text-jobs/' + r['id']).json()['result']
        assert r['records'] == 1 and r['better'] == 1 and r['worse'] == 0
        assert r['examples'][0]['after'] == 'Ліна 63, прийнято, прийом'
        assert r['examples'][0]['matched_patterns'] == ['{П}, прийнято, прийом']
        assert client.get('/api/text-lists').json()['revision'] == revision, "перевірка нічого не зберегла"
        bad = client.put('/api/text-lists/phrase_patterns/evaluate', headers=h, json={'entries': [{'raw_line': '{Х}', 'enabled': True}]})
        assert bad.status_code == 422
        assert client.put('/api/text-lists/blacklist/evaluate', headers=h, json={'entries': []}).status_code == 202
        assert client.put('/api/text-lists/whisper_prompt/evaluate', headers=h, json={'entries': []}).status_code == 404


def test_stale_events_are_updated_from_references_on_request(setup, tmp_path):
    _, path = setup
    import sqlite3
    from shared.event_store import save_event
    from shared.recordings import RecordingStore
    event = save_event("віра 68", "", "", "", "вира 68 прийом", path)
    store = RecordingStore(tmp_path/'recordings')
    rid = store.save(pcm(segment()), 16000, {'status': 'ready', 'fix_id': f'db:{event}'})
    store.review(rid, 'Віра 68, прийом', 'speech', 0)        # еталон є, але подія ще з текстом Whisper
    app = create_dashboard(path, KEY, recordings_dir=store.root)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1)) as client:
        client.post('/session', json={'token': KEY}, headers={'Origin': ORIGIN})
        assert client.post('/api/suggestions/sync-events').status_code == 403, "без Origin панелі"
        result = finish_job(client, path, client.post('/api/suggestions/sync-events', headers={'Origin': ORIGIN}))
        assert result['updated'] == 1
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT text FROM radio_events WHERE id=?", (event,)).fetchone()[0] == 'Віра 68, прийом'
        assert finish_job(client, path, client.post('/api/suggestions/sync-events', headers={'Origin': ORIGIN}))['updated'] == 0


def test_done_button_hides_a_suggestion_kind_and_can_be_undone(local):
    from shared.recordings import RecordingStore
    from shared.suggestions import refresh
    client, path, tmp_path = local
    store = RecordingStore(tmp_path / "recordings")
    for label in ("room", "noise"):
        rid = store.save(pcm(segment()), 16000, {"status": "ready", "raw_text": "та па", "before_llm": "та па"})
        store.review(rid, "", label, 0)
    refresh(path, store)
    assert [g["kind"] for g in client.get("/api/attention").json()["suggestions"]] == ["noise"]
    assert client.post("/api/suggestions/dismiss", headers={"Origin": ORIGIN}, json={"kind": "bogus"}).status_code == 422
    assert client.post("/api/suggestions/dismiss", headers={"Origin": ORIGIN}, json={"kind": "noise"}).json() == {"dismissed": 1}
    data = client.get("/api/attention").json()
    assert data["suggestions"] == [] and data["suggestions_hidden"] == 1
    assert client.post("/api/suggestions/restore", headers={"Origin": ORIGIN}).json() == {"restored": 1}
    assert client.get("/api/attention").json()["suggestions_hidden"] == 0
    # «Не перевіряти»: вид зникає одразу, не обчислюється знову й вмикається назад.
    assert client.post("/api/suggestions/mute", headers={"Origin": ORIGIN}, json={"kind": "bogus", "muted": True}).status_code == 422
    assert client.post("/api/suggestions/mute", headers={"Origin": ORIGIN}, json={"kind": "noise", "muted": True}).json() == {"kind": "noise", "muted": True}
    data = client.get("/api/attention").json()
    assert data["suggestions"] == [] and {"kind": "noise", "title": "Короткий шум і галюцинації", "muted": True} in data["suggestion_kinds"]
    current, _ = refresh(path, store)
    assert not [s for s in current if s["kind"] == "noise"]
    client.post("/api/suggestions/mute", headers={"Origin": ORIGIN}, json={"kind": "noise", "muted": False})
    refresh(path, store)
    assert [g["kind"] for g in client.get("/api/attention").json()["suggestions"]] == ["noise"]


def test_archive_card_deletes_a_sent_phrase_for_every_recipient(local):
    import time
    from shared.event_store import save_event
    from shared.recordings import RecordingStore
    from shared.telegram_sync import remember_delivery
    client, path, tmp_path = local
    store = RecordingStore(tmp_path / "recordings")
    fix = f'db:{save_event("", "", "", "", "Вишня 12, прийом", path)}'
    for chat in (1001, 2002):
        remember_delivery(path, fix, {"message_id": chat + 1, "chat": {"id": chat}}, "voice")
    fresh = store.save(pcm(segment()), 16000, {"status": "ready", "fix_id": fix})
    old = store.save(pcm(segment()), 16000, {"status": "ready", "fix_id": fix})
    with store.connect() as db:
        db.execute("UPDATE recordings SET created=? WHERE id=?", (time.time() - 49 * 3600, old))
    items = {i["id"]: i for i in client.get("/api/recordings?view=telegram").json()["items"]}
    assert items[fresh]["telegram"]["copies"] == 2 and items[fresh]["telegram"]["deletable"]
    assert not items[old]["telegram"]["deletable"]
    h = {"Origin": ORIGIN}
    assert client.post(f"/api/recordings/{old}/telegram-delete", headers=h).status_code == 422
    result = client.post(f"/api/recordings/{fresh}/telegram-delete", headers=h).json()
    assert result["queued"] == 2 and result["pending"] == 2 and result["hidden"]


def test_saved_panel_changes_are_journaled_but_checks_are_not(local):
    from server import user_activity
    client, path, _ = local
    h = {"Origin": ORIGIN}
    lists = client.get("/api/text-lists").json()
    client.put("/api/text-lists/short_garbage/check", headers=h, json={"entries": [{"raw_line": "пау пау", "enabled": True}]})
    saved = client.put("/api/text-lists/short_garbage", headers=h,
                       json={"entries": [{"raw_line": "пау пау", "enabled": True}], "expected_revision": lists["revision"]})
    assert saved.status_code == 200
    admin = client.get("/api/users").json()["items"][0]["user_id"]
    actions = [(i["action"], i["target"]) for i in user_activity.overview(path, admin)["items"]]
    assert actions.count(("panel", "Фільтри тексту: short_garbage")) == 1


def test_workdesk_shows_queues_quality_and_todays_codes(local):
    client, path, tmp = local
    from shared import daily_codes
    from shared.recordings import RecordingStore
    data = client.get("/api/workdesk").json()
    assert data["queue"] == {"radio_24h": 0, "no_roles": 0, "false_text": 0, "missed": 0, "unclear": 0}
    assert data["quality"] == [] and data["codes"]["codes"] == [] and data["codes"]["day"] == daily_codes.local_day()
    store = RecordingStore(tmp / "recordings")
    record = store.save(pcm(segment()), 16000, {"status": "ready", "raw_text": "клен", "final_text": "клен"})
    store.review(record, "клен", "speech", 0)
    daily_codes.write(path, data["codes"]["day"], "48 62")
    data = client.get("/api/workdesk").json()
    assert data["queue"]["no_roles"] == 1 and data["quality"][0]["no_edits"] == 1
    assert data["codes"]["codes"] == ["48 62"] and len(data["codes"]["period"]) == 2


def test_quality_errors_explain_what_needs_edits(local):
    client, path, tmp = local
    import sqlite3
    from shared.recordings import RecordingStore
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM dictionary_entries WHERE dictionary_type='callsigns'")
        db.execute("INSERT INTO dictionary_entries (dictionary_type,line_number,raw_line) VALUES ('callsigns',1,'клен: 48')")
    assert client.get("/api/quality/errors").json()["records"] == 0
    store = RecordingStore(tmp / "recordings")
    record = store.save(pcm(segment()), 16000, {"status": "ready", "raw_text": "клей 48", "final_text": "клей 48"})
    store.review(record, "Клен 48", "speech", 0)
    data = client.get("/api/quality/errors?days=7").json()
    assert data["with_edits"] == 1 and data["categories"]["callsigns"]["ids"] == [record]


def test_filter_stats_use_the_newest_capture_profile(local):
    client, _, tmp = local
    from shared.recordings import RecordingStore
    assert client.get("/api/filter-stats").json() == {"days": 14, "profile": None, "filters": []}
    store = RecordingStore(tmp / "recordings")
    store.save(pcm(segment()), 16000, {"status": "low_rms", "capture_source": "portaudio"})
    lost = store.save(pcm(segment()), 16000, {"status": "low_rms", "capture_source": "legacy"})
    store.review(lost, "Клен 48", "speech", 0)
    data = client.get("/api/filter-stats?days=7").json()
    assert data["profile"] == "pi-webcam" and data["days"] == 7
    assert [(f["status"], f["dropped"], f["lost"]) for f in data["filters"]] == [("low_rms", 1, 1)]


def test_quality_text_impact_endpoint_returns_local_countercheck(local, monkeypatch):
    from shared import panel_jobs as text_jobs
    monkeypatch.setattr(text_jobs, "_launch", lambda root: None)
    client, path, _ = local
    response = client.post("/api/quality/text-impact", headers={"Origin": ORIGIN})
    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "queued"
    text_jobs.work(text_jobs.directory(path))
    result = client.get("/api/text-jobs/" + job["id"]).json()["result"]
    assert result["records"] == 0
    assert [c["kind"] for c in result["checks"]] == ["text_fix"] * 4   # лише вимикачі «Виправлення тексту»


def test_suggestions_refresh_is_a_resumable_background_job(local, monkeypatch):
    from shared import panel_jobs as text_jobs
    monkeypatch.setattr(text_jobs, "_launch", lambda root: None)
    client, path, _ = local
    assert client.post("/api/suggestions/refresh").status_code == 403
    response = client.post("/api/suggestions/refresh", headers={"Origin": ORIGIN})
    assert response.status_code == 202 and response.json()["status"] == "queued"
    job_id = response.json()["id"]
    text_jobs.work(text_jobs.directory(path))
    result = client.get("/api/text-jobs/" + job_id).json()
    assert result["status"] == "done"
    assert set(result["result"]) == {"total", "new"}
    assert "entries" not in client.get("/api/text-jobs").json()["items"][0]


def test_lab_queue_is_managed_from_the_panel(setup, tmp_path, monkeypatch):
    _, path = setup
    from shared import lab_queue
    started = []
    monkeypatch.setattr(lab_queue, "start", lambda root, **kw: started.append(root) or True)
    runs = tmp_path / "runs"
    app = create_dashboard(path, KEY, recordings_dir=tmp_path / "recordings", experiments_dir=runs, diagnostics_path=tmp_path / "diagnostics.json")
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 12345)) as client:
        assert client.post("/session", json={"token": KEY}, headers={"Origin": ORIGIN}).status_code == 204
        h = {"Origin": ORIGIN}
        state = client.get("/api/lab/queue").json()
        assert {p["key"] for p in state["presets"]} >= {"base", "dictionary-blocks"} and "args" not in state["presets"][0]
        assert state["capture"] == {
            "pending_records": 0,
            "archive": {"saved": 0, "pending": 0, "processed": 0, "last_recorded_at": None, "audio_seconds": 0},
            "write_errors": 0, "capture_write_errors": 0,
        }
        assert client.post("/api/lab/queue/start", json={}, headers=h).status_code == 422, "порожня черга"
        assert client.post("/api/lab/queue", json={"preset": "nope"}, headers=h).status_code == 422
        a = client.post("/api/lab/queue", json={"preset": "base"}, headers=h).json()["jobs"][0]["id"]
        b = client.post("/api/lab/queue", json={"preset": "word-silence", "note": "друга перевірка"}, headers=h).json()["jobs"][1]["id"]
        order = client.post(f"/api/lab/queue/{b}/move", json={"delta": -1}, headers=h).json()["jobs"]
        assert [j["id"] for j in order] == [b, a]
        assert client.post("/api/lab/queue/start", json={"start_at": 4000000000}, headers=h).status_code == 200
        assert started == [runs] and lab_queue.read(runs)["runner"]["start_at"] == 4000000000
        assert [j["id"] for j in client.delete(f"/api/lab/queue/{a}", headers=h).json()["jobs"]] == [b]
        assert client.post("/api/lab/queue/stop", json={"now": False}, headers=h).json()["runner"]["stop"] is True


def test_lab_queue_requires_audio_recording_for_capture_mode(setup, tmp_path, monkeypatch):
    _, path = setup
    import config
    from shared import lab_queue
    started = []
    monkeypatch.setattr(config, "RECORD_AUDIO", False)
    monkeypatch.setattr(lab_queue, "start", lambda *args, **kwargs: started.append(True))
    runs = tmp_path / "runs"
    app = create_dashboard(path, KEY, recordings_dir=tmp_path / "recordings", experiments_dir=runs)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 12345)) as client:
        assert client.post("/session", json={"token": KEY}, headers={"Origin": ORIGIN}).status_code == 204
        h = {"Origin": ORIGIN}
        client.post("/api/lab/queue", json={"preset": "base"}, headers=h)
        response = client.post("/api/lab/queue/start", json={}, headers=h)
        assert response.status_code == 409
        assert "архів аудіо" in response.json()["detail"]
        assert started == []


def test_reference_checks_catch_doubled_words_self_role_and_digits(local):
    client, path, tmp = local
    import sqlite3
    from shared.recordings import RecordingStore
    from shared.suggestions import reference_checks
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM dictionary_entries WHERE dictionary_type='callsigns'")
        db.executemany("INSERT INTO dictionary_entries (dictionary_type,line_number,raw_line) VALUES ('callsigns',?,?)",
                       [(1, "клен: 48"), (2, "дуб: 7"), (3, "ясень")])
    store = RecordingStore(tmp / "recordings")
    import numpy as np
    def labelled(reference, duration=3.0, **roles):
        audio = np.full(int(16000 * duration), 2000, dtype=np.int16).tobytes()   # тривалість архів рахує зі звуку
        record = store.save(audio, 16000, {"status": "ready", "raw_text": "щось", "final_text": "щось"})
        store.review(record, reference, "speech", 0, **roles)
        return record
    double = labelled("Клен 48, прийом, прийом")
    callsign_twice = labelled("Ясень, Ясень, я Клен 48, прийом")
    wrong_sender = labelled("Дуб 7, я Клен 48, прийом", reference_recipient="дуб 7", reference_sender="дуб 7")
    unknown_roles = labelled("Дуб 7, я Клен 48, прийнято, прийом")
    digits = labelled("Клен 48, 4862, прийом")
    year = labelled("Клен 48, у 2026 році, прийом")
    found = {(s["kind"], s["record"]) for s in reference_checks(path, store)}
    assert ("ref_repeat", double) in found and not any(r == callsign_twice for k, r in found if k == "ref_repeat")
    assert ("ref_self", wrong_sender) in found and not any(r == unknown_roles for k, r in found if k == "ref_self")
    assert ("ref_format", digits) in found and not any(r == year for k, r in found if k == "ref_format")


def test_lab_queue_accepts_time_windows_and_reports_estimates(setup, tmp_path, monkeypatch):
    _, path = setup
    import time
    from shared import lab_queue
    monkeypatch.setattr(lab_queue, "start", lambda root, **kw: True)
    runs = tmp_path / "runs"
    app = create_dashboard(path, KEY, recordings_dir=tmp_path / "recordings", experiments_dir=runs)
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 12345)) as client:
        assert client.post("/session", json={"token": KEY}, headers={"Origin": ORIGIN}).status_code == 204
        h = {"Origin": ORIGIN}
        state = client.post("/api/lab/queue", json={"preset": "base"}, headers=h).json()
        assert set(state["estimates"]) == set(lab_queue.PRESETS) and state["records"] == 0
        now = time.time()
        bad = client.post("/api/lab/queue/start", json={"windows": [[now + 600, now + 60]]}, headers=h)
        assert bad.status_code == 422
        overlap = [[now + 60, now + 1200], [now + 600, now + 1800]]
        assert client.post("/api/lab/queue/start", json={"windows": overlap}, headers=h).status_code == 422
        assert client.post("/api/lab/queue/start", json={"windows": [[now + 60, now + 4 * 86400]]}, headers=h).status_code == 422
        good = [[now + 600, now + 7000], [now + 8000, now + 20000]]
        assert client.post("/api/lab/queue/start", json={"windows": good}, headers=h).status_code == 200
        assert lab_queue.read(runs)["runner"]["windows"] == good

        monkeypatch.setattr(lab_queue, "runner_active", lambda state: True)
        assert client.post("/api/lab/queue/start", json={"windows": []}, headers=h).status_code == 409
        assert lab_queue.read(runs)["runner"]["windows"] == good


def test_lab_plan_is_computed_without_starting_or_mutating_the_queue(local):
    from shared import lab_queue
    import time
    client, path, tmp = local
    # Цей екземпляр панелі використовує стандартну теку прогонів; підмінимо її через новий app.
    runs = tmp / 'isolated-runs'
    app = create_dashboard(path,KEY,recordings_dir=tmp/'recordings',experiments_dir=runs,diagnostics_path=tmp/'d.json')
    with TestClient(app,base_url=ORIGIN,client=('127.0.0.1',1)) as page:
        page.post('/session',json={'token':KEY},headers={'Origin':ORIGIN})
        page.post('/api/lab/queue',json={'preset':'base'},headers={'Origin':ORIGIN})
        original = lab_queue.read(runs)
        windows = [[time.time()+60,time.time()+7200]]
        assert page.post('/api/lab/plan',json={'windows':windows}).status_code == 403
        response = page.post('/api/lab/plan',json={'windows':windows},headers={'Origin':ORIGIN})
        assert response.status_code == 200 and response.json()['plan'][0]['jobs'][0]['job']['preset'] == 'base'
        assert lab_queue.read(runs) == original
        assert 'app;dur=' in response.headers['server-timing']




def test_audio_choice_belongs_to_the_machine(local, monkeypatch):
    import json, subprocess
    from types import SimpleNamespace
    from shared import audio_choice
    client, path, _ = local
    if __import__("sys").platform != "darwin":
        pytest.skip("керування пристроями — з Mac")
    listing = {"inputs": [{"name": "Synthetic USB Codec", "channels": 1, "default": False}], "outputs": []}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(listing)))
    for key in audio_choice.KEYS:
        monkeypatch.delenv(key, raising=False)
    url, h = "/api/devices/mac/audio", {"Origin": ORIGIN}
    data = client.get(url).json()
    assert data["devices"] == listing and data["settings"]["revision"] == 0 and data["settings"]["env_override"] == []
    values = {"RADIO_INPUT_DEVICE": "Synthetic USB Codec", "RADIO_OUTPUT_DEVICE": ""}
    assert client.put(url, headers=h, json={"values": values, "expected_revision": 0}).json()["revision"] == 1
    assert client.put(url, headers=h, json={"values": values, "expected_revision": 0}).status_code == 409
    assert client.put(url, headers=h, json={"values": {**values, "RADIO_INPUT_DEVICE": "a\nb"}, "expected_revision": 1}).status_code == 422
    target = SimpleNamespace()
    audio_choice.apply(path.parent, target)
    assert target.RADIO_INPUT_DEVICE == "Synthetic USB Codec"
    assert (place(path.parent, audio_choice.NAME)).stat().st_mode & 0o777 == 0o600
    assert client.get("/api/devices/pi/audio").status_code == 409, "Pi не налаштовано"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))
    data = client.get(url).json()
    assert data["devices"] is None and data["error"] and data["settings"]["revision"] == 1
    # Зріз гулу — галочка; на Mac мікшера ALSA немає, підсилення з панелі прибрано.
    hp = "/api/devices/mac/highpass"
    assert data["highpass"] is False and data["mixer"]["controls"] == []
    assert client.put(hp, headers=h, json={"enabled": True}).json() == {"highpass": True}
    assert client.put(hp, headers=h, json={"enabled": "yes"}).status_code == 422
    assert client.get(url).json()["highpass"] is True and audio_choice.read(path.parent)["revision"] == 1
    assert client.put("/api/devices/mac/mixer", headers=h, json={"name": "Capture", "value": 5}).status_code in (404, 405)


def test_settings_form_saves_everything_it_shows(local):
    """Форма шле всі значення разом: і числа, і так/ні, і текстовий режим."""
    client, path, _ = local
    h = {"Origin": ORIGIN}
    current = client.get("/api/runtime-settings").json()
    assert {type(v) for v in current["values"].values()} >= {bool, int, float}
    saved = client.put("/api/runtime-settings", headers=h, json={"values": {**current["values"], "LIVE_MIN_RMS": 0.025},
                                                                "expected_revision": current["revision"]})
    assert saved.status_code == 200, saved.text
    values = client.get("/api/runtime-settings").json()["values"]
    assert values == {**current["values"], "LIVE_MIN_RMS": 0.025}
    assert {k: type(v) for k, v in values.items()} == {k: type(v) for k, v in current["values"].items()}
    bad = client.put("/api/runtime-settings", headers=h, json={"values": {"MIN_RMS": "0.03"}, "expected_revision": current["revision"] + 1})
    assert bad.status_code == 422
