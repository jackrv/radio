"""Тільки синтетична БД/аудіо для tools/check_panel_ui.cjs; без живих служб."""
import sys,json,socket,math,struct
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
import uvicorn
import sqlite3
from shared.dictionary_store import init_db
from shared.event_store import init_db as init_events
from shared.user_store import init_users_db,bootstrap_admin,create_user
from shared import android_enrollment
from shared.recordings import RecordingStore
from server.api.local_dashboard import create_dashboard
from server.management import users as user_management
user_management._tailnet_profiles = lambda: {"9007199254740999": ("listener@example.invalid", "Синтетичний слухач", False)}
root=Path(sys.argv[1]);db=root/'events.db'
import config;from shared import model_library
# Моделі — синтетичні в тимчасовій теці: справжня .local-models не читається й не переноситься.
config.TINY_MODEL_DIR=root/'models'/'whisper-tiny';model_library.SEED=root/'seed'
for _d,_v in ((config.TINY_MODEL_DIR,'v9'),(root/'seed','stock')):
 _d.mkdir(parents=True);(_d/'model.bin').write_bytes(b'\0'*(model_library.MIN_MODEL_BYTES+1));(_d/'VERSION').write_text(_v)
 for _n in ('config.json','tokenizer.json','vocabulary.json'):(_d/_n).write_text('{}')
init_db(db);init_events(db);init_users_db(db);bootstrap_admin(db,1001)
create_user(db,1001,2002)
code=android_enrollment.issue(db,1001)
assert android_enrollment.claim(db,code) and android_enrollment.bind(db,code,'synthetic-node')
with sqlite3.connect(db) as connection:
 connection.executemany("INSERT INTO dictionary_entries(dictionary_type,line_number,raw_line) VALUES('callsigns',?,?)",[(1,'Клен: 12'),(2,'Дуб: 34')])
from shared.telegram_sync import remember_delivery,queue_correction
from shared.sqlite_connection import get_db
remember_delivery(db,'db:999',{'chat':{'id':1001},'message_id':1},'voice')
with get_db(db) as connection:
 queue_correction(connection,'db:999')
 connection.execute('UPDATE telegram_deliveries SET attempts=8')
from shared.word_store import save_word_feedback
for token in ('1','2'):
 save_word_feedback(db,'archive:'+token*32,'дорга','дорога')
for token in ('3','4'):
 save_word_feedback(db,'archive:'+token*32,'стежко','стежка')
save_word_feedback(db,'db:77','стежко','стежку')
store=RecordingStore(root/'recordings')
for text in ['Клен 12, прийом','Клен 12, я Дуб 34','Без збігу']:
 data={'status':'ready','raw_text':text,'final_text':text,'signal':{'duration_s':4},'predicted_recipient':'Клен 12' if 'Клен' in text else ''}
 if text=='Клен 12, прийом':
  data['fix_id']='mem:'+'f'*32
  remember_delivery(db,data['fix_id'],{'chat':{'id':1001},'message_id':88},'voice')
 store.save(b''.join(struct.pack('<h',int(8000*math.sin(i*.1))) if .2 <= i/16000 < 1.4 or 2 <= i/16000 < 3.7 else b'\0\0' for i in range(64000)),16000,data)
sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
app=create_dashboard(db,'x'*43,port=port,diagnostics_path=root/'diagnostics.json',
 recordings_dir=store.root,launcher_root=root,experiments_dir=root/'experiments',backup_dir=root/'backups')
print(json.dumps({'port':port}),flush=True)
uvicorn.Server(uvicorn.Config(app,log_level='error')).run(sockets=[sock])
