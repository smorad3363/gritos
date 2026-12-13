import os, json, sqlite3, secrets, hashlib, time, re, threading, shutil, hmac
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import unicodedata
from http.cookies import SimpleCookie

ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get("CHAT_DATA","/var/lib/simple-chat"))
DATA.mkdir(parents=True,exist_ok=True)
MEDIA=DATA/"media"; MEDIA.mkdir(exist_ok=True)
DB=DATA/"chat.sqlite3"
HOST=os.environ.get("CHAT_HOST","localhost")
PORT=int(os.environ.get("CHAT_PORT","18765"))
SESSION_TTL=120
ONLINE_TTL=15
IDENTITY_TTL=365*24*3600
MAX=50*1024*1024
QUOTA=2*1024**3
UPLOAD_LOCK=threading.Lock()
LIMIT_LOCK=threading.Lock()
ATTEMPTS={}
ACCOUNT_ATTEMPTS={}
def db():
    c=sqlite3.connect(DB,timeout=15)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA secure_delete=ON")
    return c
with db() as c:
    c.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid TEXT NOT NULL, nick TEXT NOT NULL, until INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT NOT NULL, nick TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER, consumed INTEGER, mime TEXT, size INTEGER);
    CREATE TABLE IF NOT EXISTS identities(device_hash TEXT PRIMARY KEY, uid TEXT NOT NULL UNIQUE, nick TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS media_views(message_id INTEGER NOT NULL, uid TEXT NOT NULL, viewed_at INTEGER NOT NULL, PRIMARY KEY(message_id,uid));
    """)
    if "last_seen" not in {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}:
        c.execute("ALTER TABLE sessions ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0")
    if "named" not in {r["name"] for r in c.execute("PRAGMA table_info(identities)")}:
        c.execute("ALTER TABLE identities ADD COLUMN named INTEGER NOT NULL DEFAULT 0")
    if "recipient" not in {r["name"] for r in c.execute("PRAGMA table_info(messages)")}:
        c.execute("ALTER TABLE messages ADD COLUMN recipient TEXT")
    c.execute("CREATE INDEX IF NOT EXISTS messages_recipient ON messages(recipient,id)")
    c.execute("CREATE TABLE IF NOT EXISTS message_reads(message_id INTEGER NOT NULL, uid TEXT NOT NULL, read_at INTEGER NOT NULL, PRIMARY KEY(message_id,uid))")
    c.execute("CREATE INDEX IF NOT EXISTS message_reads_uid ON message_reads(uid,message_id)")
    c.execute("CREATE TABLE IF NOT EXISTS rooms(id TEXT PRIMARY KEY, name TEXT NOT NULL, password_hash TEXT UNIQUE, active INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL)")
    c.execute("INSERT OR IGNORE INTO rooms(id,name,active,created) VALUES ('default','روم اصلی',1,0)")
    if "revision" not in {r["name"] for r in c.execute("PRAGMA table_info(rooms)")}:
        c.execute("ALTER TABLE rooms ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
    c.execute("CREATE TABLE IF NOT EXISTS room_members(room_id TEXT NOT NULL,uid TEXT NOT NULL,nick TEXT NOT NULL,named INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(room_id,uid))")
    if "room_id" not in {r["name"] for r in c.execute("PRAGMA table_info(messages)")}:
        c.execute("ALTER TABLE messages ADD COLUMN room_id TEXT NOT NULL DEFAULT 'default'")
        c.execute("INSERT OR IGNORE INTO room_members(room_id,uid,nick,named) SELECT 'default',uid,nick,named FROM identities")
    if "room_id" not in {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}:
        c.execute("ALTER TABLE sessions ADD COLUMN room_id TEXT NOT NULL DEFAULT 'default'")
    if "deleted_at" not in {r["name"] for r in c.execute("PRAGMA table_info(messages)")}:
        c.execute("ALTER TABLE messages ADD COLUMN deleted_at INTEGER")
    if "kicked_at" not in {r["name"] for r in c.execute("PRAGMA table_info(messages)")}:
        c.execute("ALTER TABLE messages ADD COLUMN kicked_at INTEGER")
    c.execute("CREATE INDEX IF NOT EXISTS messages_room ON messages(room_id,id)")
    c.execute("CREATE INDEX IF NOT EXISTS sessions_room ON sessions(room_id,until)")
    c.execute("CREATE TABLE IF NOT EXISTS accounts(uid TEXT PRIMARY KEY,phone TEXT UNIQUE NOT NULL,salt TEXT NOT NULL,password_hash TEXT NOT NULL,created INTEGER NOT NULL)")
    first_approval=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admissions'").fetchone() is None
    c.execute("CREATE TABLE IF NOT EXISTS admissions(room_id TEXT NOT NULL,uid TEXT NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL,requested INTEGER NOT NULL,updated INTEGER NOT NULL,PRIMARY KEY(room_id,uid))")
    c.execute("CREATE INDEX IF NOT EXISTS admissions_status ON admissions(room_id,status)")
    if "guest_note" not in {r["name"] for r in c.execute("PRAGMA table_info(admissions)")}:
        c.execute("ALTER TABLE admissions ADD COLUMN guest_note TEXT NOT NULL DEFAULT ''")
    if "used" not in {r["name"] for r in c.execute("PRAGMA table_info(admissions)")}:
        c.execute("ALTER TABLE admissions ADD COLUMN used INTEGER NOT NULL DEFAULT 0")
        c.execute("UPDATE admissions SET used=1 WHERE kind='guest' AND status='approved'")
    if "nick" not in {r["name"] for r in c.execute("PRAGMA table_info(accounts)")}:
        c.execute("ALTER TABLE accounts ADD COLUMN nick TEXT NOT NULL DEFAULT ''")
        c.execute("ALTER TABLE accounts ADD COLUMN assigned_room TEXT")
        c.execute("ALTER TABLE accounts ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")
        for acc in c.execute("SELECT uid FROM accounts").fetchall():
            row=c.execute("SELECT a.room_id,a.status,m.nick FROM admissions a JOIN room_members m ON a.room_id=m.room_id AND a.uid=m.uid JOIN rooms r ON r.id=a.room_id WHERE a.uid=? ORDER BY CASE a.status WHEN 'approved' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END,a.updated DESC LIMIT 1",(acc["uid"],)).fetchone()
            if row:
                rid=row["room_id"] if row["status"]=="approved" else None
                c.execute("UPDATE accounts SET nick=?,assigned_room=?,status=? WHERE uid=?",(row["nick"],rid,row["status"],acc["uid"]))
                c.execute("DELETE FROM sessions WHERE uid=? AND (? IS NULL OR room_id<>?)",(acc["uid"],rid,rid))
                c.execute("DELETE FROM admissions WHERE uid=? AND (? IS NULL OR room_id<>?)",(acc["uid"],rid,rid))
    if first_approval:
        c.execute("DELETE FROM sessions WHERE uid<>'admin'")
KEY=(DATA/"room.key").read_text().strip()
ADMIN_KEY=(DATA/"admin.key").read_text().strip()
ADMIN_UID="admin"
ADMIN_NICK="مدیر"
if not ADMIN_KEY or hmac.compare_digest(ADMIN_KEY,KEY): raise RuntimeError("Invalid admin key")
PEPPER_PATH=DATA/"rooms.key"
try:
    with PEPPER_PATH.open("xb") as f:
        os.chmod(PEPPER_PATH,0o600)
        f.write(secrets.token_bytes(32))
except FileExistsError: pass
PEPPER=PEPPER_PATH.read_bytes()
if len(PEPPER)!=32:raise RuntimeError("Invalid room key material")
def room_hash(code):
    return hmac.new(PEPPER,code.encode(),hashlib.sha256).hexdigest()
def room_code(c,value):
    code=value if isinstance(value,str) and value else secrets.token_urlsafe(12)
    if not 8<=len(code)<=128 or code.strip()!=code or any(ord(x)<32 for x in code):raise Error(422,"رمز روم باید ۸ تا ۱۲۸ کاراکتر باشد.")
    if code in (KEY,ADMIN_KEY) or c.execute("SELECT 1 FROM rooms WHERE password_hash=?",(room_hash(code),)).fetchone():raise Error(409,"این رمز از قبل استفاده شده است.")
    return code
def normalize_phone(value):
    phone=unicodedata.normalize("NFKC",str(value or "")).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789"))
    phone=re.sub(r"[ ()-]","",phone)
    if phone.startswith("0098"):phone="+98"+phone[4:]
    elif re.fullmatch(r"09[0-9]{9}",phone):phone="+98"+phone[1:]
    elif re.fullmatch(r"989[0-9]{9}",phone):phone="+"+phone
    if not re.fullmatch(r"\+?[0-9]{8,15}",phone):raise Error(422,"شماره نامعتبر است.")
    return phone
def password_digest(password,salt):
    return hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),310000).hex()
def account_password(value):
    if not isinstance(value,str) or not 8<=len(value)<=128:raise Error(422,"رمز شخصی حداقل ۸ کاراکتر باشد.")
    return value
def check_account_limit(ip,phone):
    with LIMIT_LOCK:
        if len(ACCOUNT_ATTEMPTS)>10000:ACCOUNT_ATTEMPTS.clear()
        for k in ("ip:"+ip,"phone:"+phone):
            t,count=ACCOUNT_ATTEMPTS.get(k,(now(),0))
            if now()-t<300 and count>=10:raise Error(429,"چند دقیقه دیگر تلاش کنید.")
def fail_account(ip,phone):
    with LIMIT_LOCK:
        for k in ("ip:"+ip,"phone:"+phone):
            t,count=ACCOUNT_ATTEMPTS.get(k,(now(),0))
            ACCOUNT_ATTEMPTS[k]=(t,count+1) if now()-t<300 else (now(),1)
def list_rooms(c):
    return [dict(r) for r in c.execute("SELECT r.id,r.name,r.active,r.created,(SELECT COUNT(*) FROM room_members m WHERE m.room_id=r.id AND m.named=1) AS members,EXISTS(SELECT 1 FROM messages m WHERE m.room_id=r.id AND m.deleted_at IS NULL AND m.kicked_at IS NULL AND m.uid<>'admin' AND (m.recipient IS NULL OR m.recipient='admin') AND NOT EXISTS(SELECT 1 FROM message_reads mr WHERE mr.message_id=m.id AND mr.uid='admin')) AS unread,(SELECT COUNT(*) FROM admissions a WHERE a.room_id=r.id AND a.status='pending' AND a.kind='guest') AS requests FROM rooms r ORDER BY r.created,r.id")]
def purge_messages(c,where,args):
    files=[r["body"] for r in c.execute("SELECT body FROM messages WHERE kind='media' AND "+where,args) if re.fullmatch(r"[a-f0-9]{64}",r["body"])]
    c.execute("DELETE FROM media_views WHERE message_id IN (SELECT id FROM messages WHERE "+where+")",args)
    c.execute("DELETE FROM message_reads WHERE message_id IN (SELECT id FROM messages WHERE "+where+")",args)
    c.execute("DELETE FROM messages WHERE "+where,args)
    return files
def remove_media(files):
    for name in files:
        (MEDIA/name).unlink(missing_ok=True)
def require_session(c,s):
    if not c.execute("SELECT 1 FROM sessions WHERE token=? AND until>?",(s["token"],now())).fetchone():raise Error(401,"ورود مجدد لازم است.")
def clean_nick(value):
    name=unicodedata.normalize("NFC",str(value or "")).strip()
    if not 1<=len(name)<=24 or any(unicodedata.category(x) in ("Cc","Cs") or ord(x) in range(0x202a,0x202f) or ord(x) in range(0x2066,0x206a) for x in name):
        raise Error(422,"نام باید بین ۱ تا ۲۴ حرف باشد.")
    if name.casefold() in ("admin","administrator","مدیر","ادمین"): raise Error(422,"این نام مخصوص مدیر است.")
    return name
def target_for(c,session,value,room):
    if not value:return None
    if not isinstance(value,str):raise Error(400,"گیرنده نامعتبر است.")
    if session["uid"]==ADMIN_UID:
        if not re.fullmatch(r"[a-f0-9]{32}",value) or not c.execute("SELECT 1 FROM room_members m JOIN admissions a ON a.room_id=m.room_id AND a.uid=m.uid WHERE m.uid=? AND m.room_id=? AND m.named=1 AND a.status='approved'",(value,room)).fetchone():
            raise Error(404,"کاربر پیدا نشد.")
    elif value!=ADMIN_UID:raise Error(403,"ارسال خصوصی فقط به مدیر مجاز است.")
    return value
def valid_ttl(value):
    try: value=int(value)
    except (ValueError,TypeError):raise Error(400,"زمان حذف نامعتبر است.")
    if value not in (0,30,300,3600):raise Error(400,"زمان حذف نامعتبر است.")
    return value
def now(): return int(time.time())
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def media_type(buf):
    if buf.startswith(b'\xff\xd8\xff'): return 'image/jpeg'
    if buf.startswith(b'\x89PNG\r\n\x1a\n'): return 'image/png'
    if buf[:6] in (b'GIF87a',b'GIF89a'): return 'image/gif'
    if buf[:4]==b'RIFF' and buf[8:12]==b'WEBP': return 'image/webp'
    if buf[4:8]==b'ftyp': return 'video/mp4'
    if buf.startswith(b'\x1a\x45\xdf\xa3'): return 'video/webm'
    return None

class Error(Exception):
    def __init__(self,status,msg,code=None): self.status=status; self.msg=msg; self.code=code
class Handler(BaseHTTPRequestHandler):
    server_version="Server"
    sys_version=""
    def log_message(self,*a): pass
    def response_headers(self,status,typ,length,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",typ)
        self.send_header("Content-Length",str(length))
        self.send_header("Cache-Control","no-store, private, max-age=0")
        self.send_header("Pragma","no-cache")
        self.send_header("Expires","0")
        self.send_header("X-Robots-Tag","noindex, nofollow, noarchive, nosnippet")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob: data:; media-src blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if extra:
            for k,v in extra.items(): self.send_header(k,v)
        self.end_headers()
    def out(self,status,obj,extra=None):
        b=json.dumps(obj,ensure_ascii=False).encode()
        self.response_headers(status,"application/json; charset=utf-8",len(b),extra)
        self.wfile.write(b)
    def read_body(self,limit):
        try: n=int(self.headers.get("Content-Length","0"))
        except ValueError: raise Error(400,"درخواست نامعتبر")
        if n<1 or n>limit: raise Error(413,"حجم درخواست بیش از حد مجاز است.")
        return n
    def jbody(self):
        n=self.read_body(16384)
        try:
            a=json.loads(self.rfile.read(n))
            if not isinstance(a,dict): raise ValueError()
            return a
        except (ValueError,UnicodeError): raise Error(400,"درخواست نامعتبر")
    def same_origin(self):
        if self.headers.get("Origin")!="https://"+HOST: raise Error(403,"درخواست غیرمجاز")
    def auth(self, renew=False):
        header=self.headers.get("Authorization","")
        if not re.fullmatch(r"Bearer v2\.[A-Za-z0-9_-]{43}",header):
            raise Error(401,"ورود مجدد لازم است.")
        token=digest(header[7:])
        t=now()
        with db() as c:
            if renew:
                c.execute("UPDATE sessions SET until=?,last_seen=? WHERE token=? AND until>?",(t+SESSION_TTL,t,token,t))
            row=c.execute("SELECT * FROM sessions WHERE token=? AND until>?",(token,t)).fetchone()
        if not row: raise Error(401,"ورود مجدد لازم است.")
        return row
    def do_GET(self): self.run("GET")
    def do_HEAD(self): self.run("HEAD")
    def do_POST(self): self.run("POST")
    def run(self,method):
        try:
            p=urlsplit(self.path).path
            if method in ("GET","HEAD") and p in ("/","/app.js","/style.css","/sw.js"):
                names={"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),"/sw.js":("sw.js","text/javascript; charset=utf-8")}
                name,mime=names[p]; b=(ROOT/name).read_bytes()
                self.response_headers(200,mime,len(b),{"Set-Cookie":"chat_session=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict"} if p=="/" else None)
                if method=="GET": self.wfile.write(b)
                return
            if method=="POST": self.same_origin()
            if p=="/api/login" and method=="POST":
                a=self.jbody()
                # Per-client failure limit; only the local nginx supplies X-Real-IP.
                ip=self.headers.get("X-Real-IP",self.client_address[0])
                t=now()
                mode=a.get("mode","guest")
                if mode not in ("guest","member","register"):raise Error(400,"روش ورود نامعتبر است.")
                if mode!="guest":
                    phone=normalize_phone(a.get("phone"))
                    password=account_password(a.get("password"))
                    check_account_limit(ip,phone)
                    with db() as c:
                        acc=c.execute("SELECT * FROM accounts WHERE phone=?",(phone,)).fetchone()
                    if mode=="register":
                        if acc:raise Error(409,"این شماره قبلاً ثبت شده است.","account_exists")
                        nick=clean_nick(a.get("nick"))
                        uid=secrets.token_hex(16);salt=secrets.token_hex(16)
                        hashed=password_digest(password,salt)
                        with db() as c:
                            try:c.execute("INSERT INTO accounts(uid,phone,salt,password_hash,created,nick,status) VALUES (?,?,?,?,?,?,'pending')",(uid,phone,salt,hashed,t,nick))
                            except sqlite3.IntegrityError:raise Error(409,"این شماره قبلاً ثبت شده است.","account_exists")
                        self.out(200,{"status":"pending"});return
                    salt=acc["salt"] if acc else "0"*32
                    hashed=password_digest(password,salt)
                    if not acc or not hmac.compare_digest(hashed,acc["password_hash"]):
                        fail_account(ip,phone);raise Error(403,"شماره یا رمز شخصی اشتباه است.")
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE")
                        acc=c.execute("SELECT * FROM accounts WHERE uid=?",(acc["uid"],)).fetchone()
                        uid=acc["uid"];status=acc["status"];rid=acc["assigned_room"];nick=acc["nick"]
                        if not nick:
                            if not str(a.get("nick") or "").strip():raise Error(422,"نام را وارد کنید.","name_required")
                            nick=clean_nick(a.get("nick"))
                            c.execute("UPDATE accounts SET nick=?,status='pending',assigned_room=NULL WHERE uid=?",(nick,uid))
                            status="pending"
                        if status=="rejected" and a.get("retry") is True:
                            c.execute("UPDATE accounts SET status='pending',assigned_room=NULL WHERE uid=?",(uid,))
                            status="pending"
                        if status!="approved":
                            result={"status":status}
                        else:
                            selected=c.execute("SELECT * FROM rooms WHERE id=? AND active=1",(rid,)).fetchone()
                            if not selected:
                                result={"status":"closed"}
                            else:
                                grant=c.execute("SELECT 1 FROM admissions WHERE room_id=? AND uid=? AND kind='member' AND status='approved'",(rid,uid)).fetchone()
                                if not grant:raise Error(403,"دسترسی تأیید نشده است.")
                                token="v2."+secrets.token_urlsafe(32)
                                c.execute("DELETE FROM sessions WHERE until<=?",(t,))
                                c.execute("INSERT INTO sessions(token,uid,nick,until,last_seen,room_id) VALUES (?,?,?,?,?,?)",(digest(token),uid,nick,t+SESSION_TTL,t,rid))
                                result={"status":"approved","nick":nick,"token":token,"admin":False,"room":rid,"room_name":selected["name"]}
                    self.out(200,result);return
                with LIMIT_LOCK:
                    if len(ATTEMPTS)>10000: ATTEMPTS.clear()
                    old=ATTEMPTS.get(ip,(t,0))
                    count=old[1] if t-old[0]<300 else 0
                    if count>=12: raise Error(429,"چند دقیقه دیگر دوباره تلاش کنید.")
                    key=str(a.get("key","")).encode()
                    is_admin=hmac.compare_digest(key,ADMIN_KEY.encode())
                    with db() as c:
                        if is_admin or hmac.compare_digest(key,KEY.encode()):
                            selected=c.execute("SELECT * FROM rooms WHERE id='default'").fetchone()
                        else:
                            selected=c.execute("SELECT * FROM rooms WHERE password_hash=?",(room_hash(str(a.get("key",""))),)).fetchone()
                    if not is_admin and (not selected or not selected["active"]):
                        ATTEMPTS[ip]=(old[0] if count else t,count+1)
                        raise Error(403,"کد ورود اشتباه است.")
                    ATTEMPTS.pop(ip,None)
                token="v2."+secrets.token_urlsafe(32)
                extra=None; status="approved"
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    rid=selected["id"]
                    current=c.execute("SELECT * FROM rooms WHERE id=?",(rid,)).fetchone()
                    if not current or (not is_admin and (not current["active"] or current["password_hash"]!=selected["password_hash"])):raise Error(403,"روم در دسترس نیست.")
                    if is_admin:
                        uid,nick=ADMIN_UID,ADMIN_NICK
                    else:
                        kind="guest"
                        cookies=SimpleCookie()
                        try: cookies.load(self.headers.get("Cookie",""))
                        except Exception: cookies=SimpleCookie()
                        device=cookies["__Host-chat_identity"].value if "__Host-chat_identity" in cookies else ""
                        if not re.fullmatch(r"[A-Za-z0-9_-]{43}",device):device=secrets.token_urlsafe(32)
                        identity=c.execute("SELECT uid FROM identities WHERE device_hash=?",(digest(device),)).fetchone()
                        uid=identity["uid"] if identity else secrets.token_hex(16)
                        extra={"Set-Cookie":f"__Host-chat_identity={device}; Path=/; Max-Age={IDENTITY_TTL}; Secure; HttpOnly; SameSite=Strict"}
                        member=c.execute("SELECT * FROM room_members WHERE room_id=? AND uid=?",(rid,uid)).fetchone()
                        if member and member["named"]:
                            nick=member["nick"]
                        else:
                            if not str(a.get("nick") or "").strip():raise Error(422,"نام را وارد کنید.","name_required")
                            nick=clean_nick(a.get("nick"))
                            if c.execute("SELECT 1 FROM room_members WHERE room_id=? AND lower(nick)=lower(?) AND named=1 AND uid<>?",(rid,nick,uid)).fetchone():
                                raise Error(422,"این نام در این روم قبلاً انتخاب شده است.")
                            if mode=="guest" and not identity:
                                c.execute("INSERT INTO identities(device_hash,uid,nick,named) VALUES (?,?,?,1)",(digest(device),uid,nick))
                            c.execute("INSERT INTO room_members(room_id,uid,nick,named) VALUES (?,?,?,1) ON CONFLICT(room_id,uid) DO UPDATE SET nick=excluded.nick,named=1",(rid,uid,nick))
                        guest_note=a.get("guest_note","")
                        if not isinstance(guest_note,str) or len(guest_note)>500:raise Error(422,"پیام حداکثر ۵۰۰ کاراکتر است.")
                        guest_note=guest_note.strip()
                        admission=c.execute("SELECT * FROM admissions WHERE room_id=? AND uid=?",(rid,uid)).fetchone()
                        if not admission:
                            c.execute("INSERT INTO admissions(room_id,uid,kind,status,requested,updated,guest_note) VALUES (?,?,?,'pending',?,?,?)",(rid,uid,kind,t,t,guest_note))
                            status="pending"
                        else:
                            status=admission["status"]
                            if status=="approved" and admission["used"] and not c.execute("SELECT 1 FROM sessions WHERE room_id=? AND uid=? AND until>?",(rid,uid,t)).fetchone():
                                c.execute("UPDATE admissions SET status='pending',used=0,requested=?,updated=?,guest_note=? WHERE room_id=? AND uid=?",(t,t,guest_note,rid,uid))
                                status="pending"
                            if status=="rejected" and a.get("retry") is True and t-admission["updated"]>=30:
                                c.execute("UPDATE admissions SET status='pending',requested=?,updated=?,guest_note=? WHERE room_id=? AND uid=?",(t,t,guest_note,rid,uid))
                                status="pending"
                            if status=="pending" and "guest_note" in a:
                                c.execute("UPDATE admissions SET guest_note=? WHERE room_id=? AND uid=?",(guest_note,rid,uid))
                    if status=="approved":
                        if not is_admin:c.execute("UPDATE admissions SET used=1 WHERE room_id=? AND uid=?",(rid,uid))
                        c.execute("DELETE FROM sessions WHERE until<=?",(t,))
                        c.execute("INSERT INTO sessions(token,uid,nick,until,last_seen,room_id) VALUES (?,?,?,?,?,?)",(digest(token),uid,nick,t+SESSION_TTL,t,rid))
                if status!="approved":
                    self.out(200,{"status":status,"room_name":selected["name"]},extra);return
                self.out(200,{"status":"approved","nick":nick,"token":token,"admin":is_admin,"room":rid,"room_name":selected["name"]},extra)
                return
            s=self.auth(renew=(p=="/api/messages" and method=="GET"))
            if p=="/api/me" and method=="GET": self.out(200,{"nick":s["nick"]}); return
            if p=="/api/logout" and method=="POST":
                with db() as c: c.execute("DELETE FROM sessions WHERE token=?",(s["token"],))
                self.out(200,{"ok":True}); return
            admin=s["uid"]==ADMIN_UID
            q=parse_qs(urlsplit(self.path).query)
            if p=="/api/members":
                if not admin:raise Error(403,"فقط مدیر")
                if method=="GET":
                    with db() as c:
                        rows=[dict(r) for r in c.execute("SELECT a.uid,a.phone,a.nick,a.status,a.assigned_room,r.name AS room_name FROM accounts a LEFT JOIN rooms r ON r.id=a.assigned_room ORDER BY CASE a.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,a.created DESC")]
                        rooms=list_rooms(c)
                    self.out(200,{"members":rows,"rooms":rooms});return
                if method=="POST":
                    a=self.jbody();uid=a.get("uid");action=a.get("action");rid=a.get("room")
                    if not isinstance(uid,str) or not re.fullmatch(r"[a-f0-9]{32}",uid) or action not in ("approve","reject"):raise Error(400,"درخواست نامعتبر")
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE");require_session(c,s)
                        acc=c.execute("SELECT * FROM accounts WHERE uid=?",(uid,)).fetchone()
                        if not acc:raise Error(404,"عضو پیدا نشد.")
                        if action=="approve":
                            if not isinstance(rid,str) or not c.execute("SELECT 1 FROM rooms WHERE id=? AND active=1",(rid,)).fetchone():raise Error(422,"روم فعال انتخاب کنید.")
                            nick=clean_nick(acc["nick"])
                            if c.execute("SELECT 1 FROM room_members WHERE room_id=? AND lower(nick)=lower(?) AND named=1 AND uid<>?",(rid,nick,uid)).fetchone():raise Error(409,"این نام در روم تکراری است.")
                            c.execute("DELETE FROM admissions WHERE uid=? AND room_id<>?",(uid,rid))
                            c.execute("DELETE FROM sessions WHERE uid=? AND room_id<>?",(uid,rid))
                            c.execute("INSERT INTO room_members(room_id,uid,nick,named) VALUES (?,?,?,1) ON CONFLICT(room_id,uid) DO UPDATE SET nick=excluded.nick,named=1",(rid,uid,nick))
                            t=now()
                            c.execute("INSERT INTO admissions(room_id,uid,kind,status,requested,updated) VALUES (?,?,'member','approved',?,?) ON CONFLICT(room_id,uid) DO UPDATE SET status='approved',updated=excluded.updated",(rid,uid,t,t))
                            c.execute("UPDATE accounts SET status='approved',assigned_room=? WHERE uid=?",(rid,uid))
                        else:
                            c.execute("UPDATE accounts SET status='rejected',assigned_room=NULL WHERE uid=?",(uid,))
                            c.execute("DELETE FROM admissions WHERE uid=?",(uid,))
                            c.execute("DELETE FROM sessions WHERE uid=?",(uid,))
                    self.out(200,{"ok":True});return
            if p=="/api/rooms":
                if not admin:raise Error(403,"فقط مدیر")
                if method=="GET":
                    with db() as c:rooms=list_rooms(c)
                    self.out(200,{"rooms":rooms});return
                if method=="POST":
                    a=self.jbody(); action=a.get("action"); rid=a.get("room"); files=[]
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE");require_session(c,s)
                        if action=="create":
                            code=room_code(c,a.get("password"))
                            rid=secrets.token_hex(16);name="Room-"+secrets.token_hex(6).upper()
                            c.execute("INSERT INTO rooms(id,name,password_hash,active,created) VALUES (?,?,?,1,?)",(rid,name,room_hash(code),now()))
                        else:
                            if not isinstance(rid,str):raise Error(400,"روم نامعتبر است.")
                            r=c.execute("SELECT * FROM rooms WHERE id=?",(rid,)).fetchone()
                            if not r:raise Error(404,"روم پیدا نشد.")
                            code=None;name=r["name"]
                            if action=="password":
                                if rid=="default":raise Error(400,"رمز روم اصلی از تنظیمات سرور تغییر می‌کند.")
                                code=room_code(c,a.get("password"))
                                c.execute("UPDATE rooms SET password_hash=? WHERE id=?",(room_hash(code),rid))
                                c.execute("DELETE FROM sessions WHERE room_id=? AND uid<>?",(rid,ADMIN_UID))
                            elif action in ("close","open"):
                                c.execute("UPDATE rooms SET active=? WHERE id=?",(int(action=="open"),rid))
                                if action=="close":c.execute("DELETE FROM sessions WHERE room_id=? AND uid<>?",(rid,ADMIN_UID))
                            elif action=="purge":
                                if rid=="default":raise Error(400,"روم اصلی قابل حذف کامل نیست.")
                                if a.get("confirm") is not True:raise Error(400,"تأیید حذف دائمی لازم است.")
                                files=purge_messages(c,"room_id=?",(rid,))
                                c.execute("UPDATE accounts SET assigned_room=NULL,status='pending' WHERE assigned_room=?",(rid,))
                                c.execute("DELETE FROM admissions WHERE room_id=?",(rid,))
                                c.execute("DELETE FROM room_members WHERE room_id=?",(rid,))
                                c.execute("DELETE FROM sessions WHERE room_id=? AND uid<>?",(rid,ADMIN_UID))
                                c.execute("DELETE FROM rooms WHERE id=?",(rid,))
                            else:raise Error(400,"عملیات نامعتبر است.")
                        rooms=list_rooms(c)
                    remove_media(files)
                    self.out(200,{"ok":True,"rooms":rooms,"room":rid,"name":name,"password":code});return
            room=q.get("room",[s["room_id"]])[0] if admin else s["room_id"]
            if not admin and "room" in q and q["room"][0]!=room:raise Error(403,"دسترسی به روم دیگر مجاز نیست.")
            with db() as c:
                room_row=c.execute("SELECT * FROM rooms WHERE id=?",(room,)).fetchone()
            if not room_row or (not admin and not room_row["active"]):raise Error(401 if not admin else 404,"روم در دسترس نیست.")
            if p=="/api/admissions":
                if not admin:raise Error(403,"فقط مدیر")
                if method=="POST":
                    a=self.jbody();uid=a.get("uid");action=a.get("action")
                    if not isinstance(uid,str) or not re.fullmatch(r"[a-f0-9]{32}",uid) or action not in ("approve","reject"):raise Error(400,"درخواست نامعتبر")
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE");require_session(c,s)
                        changed=c.execute("UPDATE admissions SET status=?,updated=?,used=0 WHERE room_id=? AND uid=? AND kind='guest'",("approved" if action=="approve" else "rejected",now(),room,uid)).rowcount
                        if not changed:raise Error(404,"درخواست پیدا نشد.")
                        if action=="reject":c.execute("DELETE FROM sessions WHERE room_id=? AND uid=?",(room,uid))
                    self.out(200,{"ok":True});return
                if method=="GET":
                    with db() as c:
                        rows=c.execute("SELECT a.uid,a.kind,a.status,a.requested,a.guest_note,m.nick,acc.phone FROM admissions a JOIN room_members m ON m.uid=a.uid AND m.room_id=a.room_id LEFT JOIN accounts acc ON acc.uid=a.uid WHERE a.room_id=? AND a.kind='guest' ORDER BY CASE a.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,a.requested DESC",(room,)).fetchall()
                    self.out(200,{"requests":[dict(r) for r in rows]});return
            if p=="/api/messages" and method=="GET":
                admin=s["uid"]==ADMIN_UID
                q=parse_qs(urlsplit(self.path).query)
                peer=q.get("peer",[""])[0]
                try: before=int(q.get("before",["0"])[0])
                except ValueError:raise Error(400,"درخواست نامعتبر")
                if before<0:raise Error(400,"درخواست نامعتبر")
                with db() as c:
                    peer=target_for(c,s,peer,room)
                    args=[s["uid"],s["uid"],room]
                    sql="SELECT m.*, EXISTS(SELECT 1 FROM media_views v WHERE v.message_id=m.id AND v.uid=?) AS seen, EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid=?) AS read_by_me, EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid<>m.uid AND (m.recipient IS NULL OR rr.uid=m.recipient)) AS read_by_other FROM messages m WHERE m.room_id=? AND m.kicked_at IS NULL AND "
                    if peer:
                        sql+="((m.uid=? AND m.recipient=?) OR (m.uid=? AND m.recipient=?))"
                        args.extend([s["uid"],peer,peer,s["uid"]])
                    else:sql+="m.recipient IS NULL"
                    if not admin:
                        sql+=" AND m.deleted_at IS NULL AND (m.expires IS NULL OR m.expires>?)";args.append(now())
                    if before:sql+=" AND m.id<?";args.append(before)
                    rows=c.execute(sql+" ORDER BY m.id DESC LIMIT 201",args).fetchall()
                    online=c.execute("SELECT uid,nick FROM sessions WHERE room_id=? AND until>? AND last_seen>? GROUP BY uid,nick ORDER BY nick",(room,now(),now()-ONLINE_TTL)).fetchall() if admin else []
                    users=c.execute("SELECT m.uid,m.nick FROM room_members m JOIN admissions a ON a.room_id=m.room_id AND a.uid=m.uid WHERE m.room_id=? AND m.named=1 AND a.status='approved' ORDER BY m.nick",(room,)).fetchall() if admin else []
                    groups=list_rooms(c) if admin else []
                    member_requests=c.execute("SELECT COUNT(*) FROM accounts WHERE status='pending' AND nick<>''").fetchone()[0] if admin else 0
                    pending=[]
                    if not before:
                        unread_sql="SELECT CASE WHEN m.recipient IS NULL THEN '' ELSE m.uid END AS uid, MAX(m.id) AS latest FROM messages m WHERE m.room_id=? AND m.deleted_at IS NULL AND m.kicked_at IS NULL AND m.uid<>? AND (m.recipient IS NULL OR m.recipient=?) AND NOT EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid=?)"
                        unread_args=[room]+[s["uid"]]*3
                        if not admin:
                            unread_sql+=" AND (m.expires IS NULL OR m.expires>?)";unread_args.append(now())
                        pending=c.execute(unread_sql+" GROUP BY CASE WHEN m.recipient IS NULL THEN '' ELSE m.uid END",unread_args).fetchall()
                def msg(r):
                    return {"id":r["id"],"nick":r["nick"],"mine":r["uid"]==s["uid"],"admin":r["uid"]==ADMIN_UID,"kind":r["kind"],"text":r["body"] if r["kind"]=="text" else None,"mime":r["mime"],"created":r["created"],"expires":r["expires"],"consumed":False if admin else bool(r["consumed"] or r["seen"]),"expired":bool(r["expires"] and r["expires"]<=now()),"read_by_me":bool(r["read_by_me"]),"read":bool(r["read_by_other"]) if r["uid"]==s["uid"] else False,"deleted":bool(r["deleted_at"])}
                self.out(200,{"room":room,"room_name":room_row["name"],"revision":room_row["revision"],"groups":groups,"member_requests":member_requests,"online":[{"nick":u["nick"],"uid":u["uid"],"mine":u["uid"]==s["uid"]} for u in online],"contacts":[{"uid":u["uid"],"nick":u["nick"]} for u in users],"pending":[{"uid":u["uid"],"latest":u["latest"]} for u in pending],"messages":[msg(r) for r in reversed(rows[:200])],"more":len(rows)>200});return
            if p=="/api/read" and method=="POST":
                a=self.jbody()
                ids=a.get("ids")
                if not isinstance(ids,list) or len(ids)>200 or any(type(i) is not int or not 1<=i<10**15 for i in ids):
                    raise Error(400,"شناسه پیام نامعتبر است.")
                uid=s["uid"]; t=now()
                if ids:
                    marks=",".join("?" for _ in ids)
                    sql="INSERT OR IGNORE INTO message_reads(message_id,uid,read_at) SELECT id,?,? FROM messages WHERE room_id=? AND deleted_at IS NULL AND kicked_at IS NULL AND id IN ("+marks+") AND uid<>? AND (recipient IS NULL OR recipient=?)"
                    args=[uid,t,room,*ids,uid,uid]
                    if uid!=ADMIN_UID:
                        sql+=" AND (expires IS NULL OR expires>?)";args.append(t)
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE");require_session(c,s);c.execute(sql,args)
                self.out(200,{"ok":True});return
            if p=="/api/delete" and method=="POST":
                a=self.jbody();mid=a.get("id"); permanent=a.get("permanent") is True
                if type(mid) is not int or mid<1:raise Error(400,"شناسه پیام نامعتبر است.")
                if permanent and not admin:raise Error(403,"فقط مدیر مجاز به حذف دائمی است.")
                with db() as c:
                    c.execute("BEGIN IMMEDIATE");require_session(c,s)
                    msg=c.execute("SELECT * FROM messages WHERE id=? AND room_id=?",(mid,room)).fetchone()
                    if not msg or (not admin and (msg["uid"]!=s["uid"] or msg["deleted_at"] or (msg["expires"] and msg["expires"]<=now()))):raise Error(404,"پیام پیدا نشد.")
                    if permanent:
                        files=purge_messages(c,"id=? AND room_id=?",(mid,room))
                    else:
                        files=[]
                        c.execute("UPDATE messages SET deleted_at=? WHERE id=? AND room_id=?",(now(),mid,room))
                    c.execute("UPDATE rooms SET revision=revision+1 WHERE id=?",(room,))
                remove_media(files)
                self.out(200,{"ok":True});return
            if p=="/api/kick" and method=="POST":
                if not admin:raise Error(403,"فقط مدیر")
                a=self.jbody();uid=a.get("uid")
                if not isinstance(uid,str) or not re.fullmatch(r"[a-f0-9]{32}",uid):raise Error(400,"کاربر نامعتبر است.")
                with db() as c:
                    c.execute("BEGIN IMMEDIATE");require_session(c,s)
                    if not c.execute("SELECT 1 FROM room_members WHERE room_id=? AND uid=?",(room,uid)).fetchone():raise Error(404,"کاربر پیدا نشد.")
                    c.execute("DELETE FROM sessions WHERE room_id=? AND uid=?",(room,uid))
                    c.execute("UPDATE room_members SET named=0 WHERE room_id=? AND uid=?",(room,uid))
                    c.execute("DELETE FROM admissions WHERE room_id=? AND uid=?",(room,uid))
                    c.execute("UPDATE accounts SET nick='',status='pending',assigned_room=NULL WHERE uid=? AND assigned_room=?",(uid,room))
                    where="room_id=? AND (uid=? OR recipient=?)";args=(room,uid,uid)
                    files=[]
                    if a.get("permanent") is True:files=purge_messages(c,where,args)
                    else:c.execute("UPDATE messages SET deleted_at=?,kicked_at=? WHERE "+where,(now(),now(),*args))
                    c.execute("UPDATE rooms SET revision=revision+1 WHERE id=?",(room,))
                remove_media(files)
                self.out(200,{"ok":True});return
            if p=="/api/files" and method=="GET":
                if not admin:raise Error(403,"فقط مدیر")
                try:before=int(q.get("before",["0"])[0])
                except ValueError:raise Error(400,"درخواست نامعتبر")
                with db() as c:
                    sql="SELECT id,nick,mime,size,created,expires,deleted_at FROM messages WHERE room_id=? AND kind='media'"
                    args=[room]
                    if before:sql+=" AND id<?";args.append(before)
                    rows=c.execute(sql+" ORDER BY id DESC LIMIT 101",args).fetchall()
                    total=c.execute("SELECT COUNT(*) AS count,COALESCE(SUM(size),0) AS bytes FROM messages WHERE room_id=? AND kind='media'",(room,)).fetchone()
                self.out(200,{"files":[dict(r) for r in rows[:100]],"more":len(rows)>100,"total":dict(total),"quota":QUOTA,"disk_free":shutil.disk_usage(DATA).free});return
            if p=="/api/export" and method=="GET":
                if s["uid"]!=ADMIN_UID:raise Error(403,"فقط مدیر")
                q=parse_qs(urlsplit(self.path).query)
                with db() as c:
                    peer=target_for(c,s,q.get("peer",[""])[0],room)
                    sql="SELECT id,nick,uid,recipient,kind,CASE WHEN kind='text' THEN body ELSE NULL END AS text,mime,size,created,expires,deleted_at FROM messages WHERE room_id=? AND "
                    if peer:rows=c.execute(sql+"((uid=? AND recipient=?) OR (uid=? AND recipient=?)) ORDER BY id",(room,ADMIN_UID,peer,peer,ADMIN_UID)).fetchall()
                    else:rows=c.execute(sql+"recipient IS NULL ORDER BY id",(room,)).fetchall()
                self.out(200,{"messages":[dict(r) for r in rows]},{"Content-Disposition":'attachment; filename="chat-history.json"'})
                return
            if p=="/api/text" and method=="POST":
                a=self.jbody(); body=str(a.get("text","")).strip()
                ttl=valid_ttl(a.get("ttl",3600))
                if ttl not in (0,30,300,3600) or not 1<=len(body)<=4000: raise Error(400,"متن یا زمان حذف نامعتبر است.")
                with db() as c:
                    c.execute("BEGIN IMMEDIATE");require_session(c,s)
                    if not c.execute("SELECT 1 FROM rooms WHERE id=?",(room,)).fetchone():raise Error(404,"روم پیدا نشد.")
                    recipient=target_for(c,s,a.get("peer"),room)
                    c.execute("INSERT INTO messages(uid,nick,kind,body,created,expires,recipient,room_id) VALUES (?,?,?,?,?,?,?,?)",(s["uid"],s["nick"],"text",body,now(),now()+ttl if ttl else None,recipient,room))
                self.out(200,{"ok":True}); return
            if p=="/api/upload" and method=="POST":
                n=self.read_body(MAX)
                q=parse_qs(urlsplit(self.path).query)
                ttl=valid_ttl(q.get("ttl",["3600"])[0])
                with db() as c:recipient=target_for(c,s,q.get("peer",[""])[0],room)
                if not UPLOAD_LOCK.acquire(blocking=False): raise Error(429,"فایل دیگری در حال ارسال است؛ دوباره تلاش کنید.")
                name=secrets.token_hex(32); tmp=MEDIA/(name+".tmp"); dest=MEDIA/name
                try:
                    used=sum(f.stat().st_size for f in MEDIA.iterdir() if f.is_file())
                    if used+n>QUOTA or shutil.disk_usage(DATA).free<n+512*1024**2: raise Error(507,"فضای ذخیره‌سازی پر است.")
                    head=self.rfile.read(min(n,64)); mime=media_type(head)
                    if not mime: raise Error(415,"فقط تصویر JPG، PNG، GIF، WebP یا ویدیو MP4 و WebM پشتیبانی می‌شود.")
                    with tmp.open("xb") as f:
                        f.write(head); left=n-len(head)
                        while left:
                            chunk=self.rfile.read(min(left,65536))
                            if not chunk: raise Error(400,"ارسال فایل ناقص بود.")
                            f.write(chunk); left-=len(chunk)
                    tmp.rename(dest)
                    try:
                        with db() as c:
                            c.execute("BEGIN IMMEDIATE");require_session(c,s)
                            if not c.execute("SELECT 1 FROM rooms WHERE id=?",(room,)).fetchone():raise Error(404,"روم پیدا نشد.")
                            c.execute("INSERT INTO messages(uid,nick,kind,body,created,mime,size,recipient,expires,room_id) VALUES (?,?,?,?,?,?,?,?,?,?)",(s["uid"],s["nick"],"media",name,now(),mime,n,recipient,now()+ttl if ttl else None,room))
                    except Exception: dest.unlink(missing_ok=True); raise
                    self.out(200,{"ok":True})
                finally:
                    tmp.unlink(missing_ok=True); UPLOAD_LOCK.release()
                return
            m=re.fullmatch(r"/api/view/([0-9]{1,15})",p)
            if m and method=="POST":
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    require_session(c,s)
                    r=c.execute("SELECT * FROM messages WHERE id=? AND room_id=? AND kind='media'",(int(m.group(1)),room)).fetchone()
                    if not r or (not admin and r["recipient"] is not None and s["uid"] not in (r["uid"],r["recipient"])): raise Error(404,"فایل پیدا نشد.")
                    admin=s["uid"]==ADMIN_UID
                    if not admin and (r["deleted_at"] or (r["expires"] and r["expires"]<=now()) or r["consumed"] or c.execute("SELECT 1 FROM media_views WHERE message_id=? AND uid=?",(r["id"],s["uid"])).fetchone()): raise Error(410,"این فایل دیگر قابل مشاهده نیست.")
                    f=MEDIA/r["body"]
                    if not f.is_file(): raise Error(404,"فایل پیدا نشد.")
                    if not admin:c.execute("INSERT INTO media_views(message_id,uid,viewed_at) VALUES (?,?,?)",(r["id"],s["uid"],now()))
                    if r["uid"]!=s["uid"]:c.execute("INSERT OR IGNORE INTO message_reads(message_id,uid,read_at) VALUES (?,?,?)",(r["id"],s["uid"],now()))
                self.response_headers(200,r["mime"],r["size"],{"Content-Disposition":"inline"})
                with f.open("rb") as stream: shutil.copyfileobj(stream,self.wfile,65536)
                return
            raise Error(404,"پیدا نشد.")
        except Error as e:
            try: self.out(e.status,{"error":e.msg,"code":e.code})
            except (BrokenPipeError,ConnectionResetError): pass
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e:
            print(type(e).__name__,flush=True)
            try: self.out(500,{"error":"خطای سرور"})
            except (BrokenPipeError,ConnectionResetError): pass

class Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=64
if __name__=="__main__":
    Server(("127.0.0.1",PORT),Handler).serve_forever()
