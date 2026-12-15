"""Доменні операції панелі. Виконуються лише серверним фоновим виконавцем."""
from pathlib import Path
import tempfile
from shared.paths import place, root_of


def execute(job, progress):
    from shared.sqlite_connection import read_only
    from shared.text_replay import compare, countercheck, load_records, load_setup
    from shared.recordings import RecordingStore
    options = job.get("options") or {}
    actor = job.get("actor_id")
    if job["kind"] in ("backup", "archive_inventory", "archive_learning", "training_export", "sync_events") and actor is None:
        raise PermissionError("Для операції потрібен адміністратор")
    if actor is not None:
        from contextlib import closing
        from shared.user_store import _require_permission
        with closing(read_only(job["db_path"])) as db:
            _require_permission(db, actor, "users.manage")   # лише адміністратор: власник панелі — завжди, Telegram — чинний
    store = RecordingStore(job["archive"])
    progress(0, 0)
    if job['kind']=='archive_learning':
        from shared.archive_learning import learn_saved_archive
        return learn_saved_archive(job['db_path'],store,actor,progress=progress)
    if job["kind"] == "archive_inventory":
        from shared.archive_inventory import inventory
        return inventory(store.root)
    if job["kind"] == "backup":
        from shared.db_backup import create_backup
        path = create_backup(job["db_path"], options["backup_dir"])
        from shared.gdrive import upload_quietly
        return {"name": path.name, "drive": upload_quietly(job["db_path"], path) is not None}
    if job["kind"] == "training_export":
        from shared.training_set import export
        return export(store, place(root_of(job["db_path"]), ".local-training"), progress=progress)
    if job["kind"] == "sync_events":
        from shared.archive_event_sync import sync_event_from_reference
        from shared.suggestions import reference_checks, refresh
        result = {"updated": 0, "same": 0, "hidden": 0, "failed": 0, "none": 0}
        items = [i for i in reference_checks(job["db_path"], store) if i["kind"] == "ref_event"]
        for number, item in enumerate(items):
            progress(number, len(items))
            try:
                outcome = sync_event_from_reference(job["db_path"], store.get(item["record"]), actor)
            except LookupError:
                outcome = None
            result[outcome or "none"] += 1
        refresh(job["db_path"], store)
        return result
    if job["kind"] == "suggestions":
        from shared.suggestions import refresh
        current, fresh = refresh(job["db_path"], RecordingStore(job["archive"]), deep=job.get("deep", False),
                                 progress=lambda *_: progress(0, 0))
        progress(1, 1)
        return {"total": len(current), "new": len(fresh)}
    # Незмінні знімки: оператор може продовжувати розмітку й редагувати словники.
    with tempfile.TemporaryDirectory(prefix="snapshot-", dir=place(root_of(job["db_path"]), ".local-text-checks")) as tmp:
        import sqlite3
        root = Path(tmp)
        for source, name in ((job["db_path"], "events.db"), (Path(job["archive"]) / "index.sqlite3", "index.sqlite3")):
            if not Path(source).is_file() and name == "index.sqlite3":
                continue
            src = read_only(source)
            dst = sqlite3.connect(root / name)
            try:
                src.backup(dst)
            finally:
                src.close(); dst.close()
        progress(0, 1)
        if job["kind"] == "impact":
            return countercheck(root, root / "events.db", progress=progress)
        from shared.text_lists import parse
        dictionaries, garbage, values = load_setup(root / "events.db")
        before = {"phrases": values.get("phrase_templates", ()), "patterns": values.get("phrase_patterns", ()),
                  "aliases": (values.get("aliases", {}), values.get("callsign_aliases", {})),
                  "service": values.get("service_words")}
        parsed, _ = parse(job["list_type"], [(n, e["raw_line"]) for n, e in enumerate(job["entries"], 1)
                                           if e.get("enabled", True) and e["raw_line"].strip()])
        if job["list_type"] == "role_patterns":
            from shared.role_patterns import evaluate
            return evaluate(_role_rows(root / "index.sqlite3"), dictionaries[0], values.get("role_patterns", ()), parsed)
        after = dict(before)
        filters = {}
        if job["list_type"] in ("phrase_templates", "phrase_patterns"):
            after["phrases" if job["list_type"] == "phrase_templates" else "patterns"] = parsed
        elif job["list_type"] == "service_words":
            after["service"] = parsed
        elif job["list_type"] in ("blacklist", "short_garbage"):
            filters['after_blacklist' if job['list_type']=='blacklist' else 'after_short_garbage'] = parsed
        else:
            after["aliases"] = (parsed, before["aliases"][1]) if job["list_type"] == "aliases" else (before["aliases"][0], parsed)
        return compare(load_records(root, include_non_speech=True), dictionaries, garbage,
                       before=before, after=after, show=15, progress=progress, blacklist=values.get("blacklist", ()), **filters)


def _role_rows(index):
    """Розмічені вами ролі однієї передачі зі знімка архіву: (id, еталон, кому, від)."""
    import sqlite3
    if not index.is_file():
        return []
    db = sqlite3.connect(index)
    try:
        return db.execute("SELECT id, reference, COALESCE(reference_recipient, ''), COALESCE(reference_sender, '') "
                          "FROM recordings WHERE label = 'speech' AND reference IS NOT NULL AND reference_sender IS NOT NULL "
                          "AND COALESCE(multiple_messages, 0) = 0 ORDER BY created DESC").fetchall()
    finally:
        db.close()
