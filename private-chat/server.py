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
def db():
    c=sqlite3.connect(DB,timeout=15)
    c.row_factory=sqlite3.Row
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
KEY=(DATA/"room.key").read_text().strip()
ADMIN_KEY=(DATA/"admin.key").read_text().strip()
ADMIN_UID="admin"
ADMIN_NICK="مدیر"
if not ADMIN_KEY or hmac.compare_digest(ADMIN_KEY,KEY): raise RuntimeError("Invalid admin key")
def clean_nick(value):
    name=unicodedata.normalize("NFC",str(value or "")).strip()
    if not 1<=len(name)<=24 or any(unicodedata.category(x) in ("Cc","Cs") or ord(x) in range(0x202a,0x202f) or ord(x) in range(0x2066,0x206a) for x in name):
        raise Error(422,"نام باید بین ۱ تا ۲۴ حرف باشد.")
    if name.casefold() in ("admin","administrator","مدیر","ادمین"): raise Error(422,"این نام مخصوص مدیر است.")
    return name
def target_for(c,session,value):
    if not value:return None
    if not isinstance(value,str):raise Error(400,"گیرنده نامعتبر است.")
    if session["uid"]==ADMIN_UID:
        if not re.fullmatch(r"[a-f0-9]{32}",value) or not c.execute("SELECT 1 FROM identities WHERE uid=?",(value,)).fetchone():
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
    def __init__(self,status,msg): self.status=status; self.msg=msg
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
                with LIMIT_LOCK:
                    if len(ATTEMPTS)>10000: ATTEMPTS.clear()
                    old=ATTEMPTS.get(ip,(t,0))
                    count=old[1] if t-old[0]<300 else 0
                    if count>=12: raise Error(429,"چند دقیقه دیگر دوباره تلاش کنید.")
                    key=str(a.get("key","")).encode()
                    is_admin=hmac.compare_digest(key,ADMIN_KEY.encode())
                    if not is_admin and not hmac.compare_digest(key,KEY.encode()):
                        ATTEMPTS[ip]=(old[0] if count else t,count+1)
                        raise Error(403,"کد ورود اشتباه است.")
                    ATTEMPTS.pop(ip,None)
                token="v2."+secrets.token_urlsafe(32)
                extra=None
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    if is_admin:
                        uid,nick=ADMIN_UID,ADMIN_NICK
                    else:
                        cookies=SimpleCookie()
                        try: cookies.load(self.headers.get("Cookie",""))
                        except Exception: cookies=SimpleCookie()
                        device=cookies["__Host-chat_identity"].value if "__Host-chat_identity" in cookies else ""
                        if not re.fullmatch(r"[A-Za-z0-9_-]{43}",device): device=secrets.token_urlsafe(32)
                        identity=c.execute("SELECT uid,nick,named FROM identities WHERE device_hash=?",(digest(device),)).fetchone()
                        if identity and identity["named"]:
                            uid,nick=identity["uid"],identity["nick"]
                        else:
                            nick=clean_nick(a.get("nick"))
                            if c.execute("SELECT 1 FROM identities WHERE lower(nick)=lower(?) AND named=1 AND device_hash<>?",(nick,digest(device))).fetchone():
                                raise Error(422,"این نام قبلاً انتخاب شده است.")
                            if identity:
                                uid=identity["uid"]
                                c.execute("UPDATE identities SET nick=?,named=1 WHERE uid=?",(nick,uid))
                                c.execute("UPDATE sessions SET nick=? WHERE uid=?",(nick,uid))
                            else:
                                uid=secrets.token_hex(16)
                                c.execute("INSERT INTO identities(device_hash,uid,nick,named) VALUES (?,?,?,1)",(digest(device),uid,nick))
                        extra={"Set-Cookie":f"__Host-chat_identity={device}; Path=/; Max-Age={IDENTITY_TTL}; Secure; HttpOnly; SameSite=Strict"}
                    c.execute("DELETE FROM sessions WHERE until<=?",(t,))
                    c.execute("INSERT INTO sessions(token,uid,nick,until,last_seen) VALUES (?,?,?,?,?)",(digest(token),uid,nick,t+SESSION_TTL,t))
                self.out(200,{"nick":nick,"token":token,"admin":is_admin},extra)
                return
            s=self.auth(renew=(p=="/api/messages" and method=="GET"))
            if p=="/api/me" and method=="GET": self.out(200,{"nick":s["nick"]}); return
            if p=="/api/logout" and method=="POST":
                with db() as c: c.execute("DELETE FROM sessions WHERE token=?",(s["token"],))
                self.out(200,{"ok":True}); return
            if p=="/api/messages" and method=="GET":
                admin=s["uid"]==ADMIN_UID
                q=parse_qs(urlsplit(self.path).query)
                peer=q.get("peer",[""])[0]
                try: before=int(q.get("before",["0"])[0])
                except ValueError:raise Error(400,"درخواست نامعتبر")
                if before<0:raise Error(400,"درخواست نامعتبر")
                with db() as c:
                    peer=target_for(c,s,peer)
                    args=[s["uid"],s["uid"]]
                    sql="SELECT m.*, EXISTS(SELECT 1 FROM media_views v WHERE v.message_id=m.id AND v.uid=?) AS seen, EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid=?) AS read_by_me, EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid<>m.uid AND (m.recipient IS NULL OR rr.uid=m.recipient)) AS read_by_other FROM messages m WHERE "
                    if peer:
                        sql+="((m.uid=? AND m.recipient=?) OR (m.uid=? AND m.recipient=?))"
                        args.extend([s["uid"],peer,peer,s["uid"]])
                    else:sql+="m.recipient IS NULL"
                    if not admin:
                        sql+=" AND (m.expires IS NULL OR m.expires>?)";args.append(now())
                    if before:sql+=" AND m.id<?";args.append(before)
                    rows=c.execute(sql+" ORDER BY m.id DESC LIMIT 201",args).fetchall()
                    online=c.execute("SELECT uid,nick FROM sessions WHERE until>? AND last_seen>? GROUP BY uid,nick ORDER BY nick",(now(),now()-ONLINE_TTL)).fetchall() if admin else []
                    users=c.execute("SELECT uid,nick FROM identities ORDER BY nick").fetchall() if admin else []
                    pending=[]
                    if not before:
                        unread_sql="SELECT CASE WHEN m.recipient IS NULL THEN '' ELSE m.uid END AS uid, MAX(m.id) AS latest FROM messages m WHERE m.uid<>? AND (m.recipient IS NULL OR m.recipient=?) AND NOT EXISTS(SELECT 1 FROM message_reads rr WHERE rr.message_id=m.id AND rr.uid=?)"
                        unread_args=[s["uid"]]*3
                        if not admin:
                            unread_sql+=" AND (m.expires IS NULL OR m.expires>?)";unread_args.append(now())
                        pending=c.execute(unread_sql+" GROUP BY CASE WHEN m.recipient IS NULL THEN '' ELSE m.uid END",unread_args).fetchall()
                def msg(r):
                    return {"id":r["id"],"nick":r["nick"],"mine":r["uid"]==s["uid"],"admin":r["uid"]==ADMIN_UID,"kind":r["kind"],"text":r["body"] if r["kind"]=="text" else None,"mime":r["mime"],"created":r["created"],"expires":r["expires"],"consumed":False if admin else bool(r["consumed"] or r["seen"]),"expired":bool(r["expires"] and r["expires"]<=now()),"read_by_me":bool(r["read_by_me"]),"read":bool(r["read_by_other"]) if r["uid"]==s["uid"] else False}
                self.out(200,{"online":[{"nick":u["nick"],"uid":u["uid"],"mine":u["uid"]==s["uid"]} for u in online],"contacts":[{"uid":u["uid"],"nick":u["nick"]} for u in users],"pending":[{"uid":u["uid"],"latest":u["latest"]} for u in pending],"messages":[msg(r) for r in reversed(rows[:200])],"more":len(rows)>200});return
            if p=="/api/read" and method=="POST":
                a=self.jbody()
                ids=a.get("ids")
                if not isinstance(ids,list) or len(ids)>200 or any(type(i) is not int or not 1<=i<10**15 for i in ids):
                    raise Error(400,"شناسه پیام نامعتبر است.")
                uid=s["uid"]; t=now()
                if ids:
                    marks=",".join("?" for _ in ids)
                    sql="INSERT OR IGNORE INTO message_reads(message_id,uid,read_at) SELECT id,?,? FROM messages WHERE id IN ("+marks+") AND uid<>? AND (recipient IS NULL OR recipient=?)"
                    args=[uid,t,*ids,uid,uid]
                    if uid!=ADMIN_UID:
                        sql+=" AND (expires IS NULL OR expires>?)";args.append(t)
                    with db() as c:c.execute(sql,args)
                self.out(200,{"ok":True});return
            if p=="/api/export" and method=="GET":
                if s["uid"]!=ADMIN_UID:raise Error(403,"فقط مدیر")
                q=parse_qs(urlsplit(self.path).query)
                with db() as c:
                    peer=target_for(c,s,q.get("peer",[""])[0])
                    sql="SELECT id,nick,uid,recipient,kind,CASE WHEN kind='text' THEN body ELSE NULL END AS text,mime,size,created,expires FROM messages WHERE "
                    if peer:rows=c.execute(sql+"((uid=? AND recipient=?) OR (uid=? AND recipient=?)) ORDER BY id",(ADMIN_UID,peer,peer,ADMIN_UID)).fetchall()
                    else:rows=c.execute(sql+"recipient IS NULL ORDER BY id").fetchall()
                self.out(200,{"messages":[dict(r) for r in rows]},{"Content-Disposition":'attachment; filename="chat-history.json"'})
                return
            if p=="/api/text" and method=="POST":
                a=self.jbody(); body=str(a.get("text","")).strip()
                ttl=valid_ttl(a.get("ttl",3600))
                if ttl not in (0,30,300,3600) or not 1<=len(body)<=4000: raise Error(400,"متن یا زمان حذف نامعتبر است.")
                with db() as c:
                    recipient=target_for(c,s,a.get("peer"))
                    c.execute("INSERT INTO messages(uid,nick,kind,body,created,expires,recipient) VALUES (?,?,?,?,?,?,?)",(s["uid"],s["nick"],"text",body,now(),now()+ttl if ttl else None,recipient))
                self.out(200,{"ok":True}); return
            if p=="/api/upload" and method=="POST":
                n=self.read_body(MAX)
                q=parse_qs(urlsplit(self.path).query)
                ttl=valid_ttl(q.get("ttl",["3600"])[0])
                with db() as c:recipient=target_for(c,s,q.get("peer",[""])[0])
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
                        with db() as c: c.execute("INSERT INTO messages(uid,nick,kind,body,created,mime,size,recipient,expires) VALUES (?,?,?,?,?,?,?,?,?)",(s["uid"],s["nick"],"media",name,now(),mime,n,recipient,now()+ttl if ttl else None))
                    except Exception: dest.unlink(missing_ok=True); raise
                    self.out(200,{"ok":True})
                finally:
                    tmp.unlink(missing_ok=True); UPLOAD_LOCK.release()
                return
            m=re.fullmatch(r"/api/view/([0-9]{1,15})",p)
            if m and method=="POST":
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    r=c.execute("SELECT * FROM messages WHERE id=? AND kind='media'",(int(m.group(1)),)).fetchone()
                    if not r or (r["recipient"] is not None and s["uid"] not in (r["uid"],r["recipient"])): raise Error(404,"فایل پیدا نشد.")
                    admin=s["uid"]==ADMIN_UID
                    if not admin and ((r["expires"] and r["expires"]<=now()) or r["consumed"] or c.execute("SELECT 1 FROM media_views WHERE message_id=? AND uid=?",(r["id"],s["uid"])).fetchone()): raise Error(410,"این فایل دیگر قابل مشاهده نیست.")
                    f=MEDIA/r["body"]
                    if not f.is_file(): raise Error(404,"فایل پیدا نشد.")
                    if not admin:c.execute("INSERT INTO media_views(message_id,uid,viewed_at) VALUES (?,?,?)",(r["id"],s["uid"],now()))
                self.response_headers(200,r["mime"],r["size"],{"Content-Disposition":"inline"})
                with f.open("rb") as stream: shutil.copyfileobj(stream,self.wfile,65536)
                return
            raise Error(404,"پیدا نشد.")
        except Error as e:
            try: self.out(e.status,{"error":e.msg})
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
