#!/usr/bin/env python3
"""Isolated API regression: legacy migration, room isolation, receipts, moderation and files."""
import os, sys, json, sqlite3, tempfile, subprocess, time, socket, urllib.request, urllib.error
from pathlib import Path
src=Path(__file__).resolve().parent
def check(ok,label):
    if not ok: raise AssertionError(label)
    print("PASS",label,flush=True)
with tempfile.TemporaryDirectory(prefix="chat-regression-") as tmp:
    data=Path(tmp)
    (data/"room.key").write_text("test-room-key")
    (data/"admin.key").write_text("test-admin-key")
    db=sqlite3.connect(data/"chat.sqlite3")
    db.executescript("""
    CREATE TABLE sessions(token TEXT PRIMARY KEY, uid TEXT NOT NULL, nick TEXT NOT NULL, until INTEGER NOT NULL);
    CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT NOT NULL, nick TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER, consumed INTEGER, mime TEXT, size INTEGER);
    INSERT INTO messages(uid,nick,kind,body,created) VALUES('legacy','Legacy','text','legacy content',1234);
    """)
    db.commit();db.close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    base="http://127.0.0.1:"+str(port)
    proc=subprocess.Popen([sys.executable,str(src/"server.py")],env={**os.environ,"CHAT_DATA":tmp,"CHAT_HOST":"test.local","CHAT_PORT":str(port)},stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    def req(path, token=None, body=None, raw=None, expected=200, cookie=None):
        h={"Origin":"https://test.local"}
        if token:h["Authorization"]="Bearer "+token
        if cookie:h["Cookie"]=cookie
        if body is not None:h["Content-Type"]="application/json";raw=json.dumps(body).encode()
        elif raw is not None:h["Content-Type"]="application/octet-stream"
        q=urllib.request.Request(base+path,data=raw,headers=h)
        try:
            with urllib.request.urlopen(q,timeout=5) as r:status=r.status;content=r.read();headers=r.headers
        except urllib.error.HTTPError as e:status=e.code;content=e.read();headers=e.headers
        if status!=expected:raise AssertionError((path,status,expected,content[:400]))
        return (json.loads(content) if headers.get("Content-Type","").startswith("application/json") else content),headers
    room_ids={"test-room-key":"default"}
    def approve(rid,nick):
        rows=req("/api/admissions?room="+rid,admin)[0]["requests"]
        item=next(x for x in rows if x["nick"]==nick and x["status"]=="pending")
        req("/api/admissions?room="+rid,admin,{"uid":item["uid"],"action":"approve"})
        return item
    def login(code,nick=""):
        r,h=req("/api/login",body={"key":code,"nick":nick})
        cookie=h.get("Set-Cookie","").split(";")[0]
        if r["status"]=="pending":
            check("token" not in r,"guest needs approval")
            approve(room_ids[code],nick)
            r,h=req("/api/login",body={"key":code,"nick":""},cookie=cookie)
        return r["token"],r,h.get("Set-Cookie","").split(";")[0]
    def msg(t,rid="default",peer=""):
        return req("/api/messages?room="+rid+("&peer="+peer if peer else ""),t)[0]
    def send(t,rid,body,peer=""):
        req("/api/text?room="+rid,t,{"text":body,"ttl":0,"peer":peer})
    def find(m,text):
        return next(x for x in m["messages"] if x.get("text")==text)
    try:
        for i in range(50):
            if proc.poll() is not None:raise RuntimeError("Server exited")
            try:req("/");break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("Server did not start")
        admin,_,_=login("test-admin-key")
        u,_,cookie=login("test-room-key","Alice")
        check(find(msg(admin),"legacy content")["text"]=="legacy content","legacy DB migrated")
        r1=req("/api/rooms",admin,{"action":"create","password":"unique-room-one"})[0]
        r2=req("/api/rooms",admin,{"action":"create","password":"unique-room-two"})[0]
        a,b=r1["room"],r2["room"]
        room_ids.update({"unique-room-one":a,"unique-room-two":b,"new-room-password":b})
        check(a!=b and r1["name"]!=r2["name"],"random independent rooms")
        req("/api/rooms",admin,{"action":"create","password":"unique-room-one"},expected=409)
        x,_,xc=login("unique-room-one","Bob")
        y,_,_=login("unique-room-two","Bob")
        x2,_=req("/api/login",body={"key":"unique-room-one","nick":""},cookie=xc)
        check(x2["nick"]=="Bob","remembered user")
        send(x,a,"only-one")
        send(y,b,"only-two")
        ma=msg(admin,a)
        m1=find(ma,"only-one")
        check(not any(m.get("text")=="only-two" for m in ma["messages"]),"room messages isolated")
        check(not any(m.get("text")=="only-one" for m in msg(y,b)["messages"]),"user room isolation")
        req("/api/messages?room="+a,y,expected=403)
        req("/api/text?room="+a,y,{"text":"cross","ttl":0},expected=403)
        req("/api/read?room="+b,y,{"ids":[m1["id"]]})
        check(not find(msg(x,a),"only-one")["read"],"cross-room receipt ignored")
        check(any(p["uid"]=="" for p in ma["pending"]),"unread public dot")
        req("/api/read?room="+a,admin,{"ids":[m1["id"]]})
        check(find(msg(x,a),"only-one")["read"],"actual read receipt")
        check(not any(p["uid"]=="" for p in msg(admin,a)["pending"]),"unread cleared")
        uid=msg(admin,a)["contacts"][0]["uid"]
        other=msg(admin,b)["contacts"][0]["uid"]
        check(uid!=other,"member lists isolated")
        send(admin,a,"private-to-bob",uid)
        check(find(msg(x,a,"admin"),"private-to-bob"),"private message delivered")
        req("/api/messages?room="+b+"&peer="+uid,admin,expected=404)
        req("/api/delete?room="+a,y,{"id":m1["id"]},expected=403)
        req("/api/delete?room="+a,x,{"id":m1["id"],"permanent":True},expected=403)
        req("/api/delete?room="+a,x,{"id":m1["id"]})
        check(not any(m["id"]==m1["id"] for m in msg(x,a)["messages"]),"delete for all")
        check(find(msg(admin,a),"only-one")["deleted"],"admin archive retained")
        req("/api/delete?room="+a,admin,{"id":m1["id"],"permanent":True})
        check(not any(m["id"]==m1["id"] for m in msg(admin,a)["messages"]),"permanent text removal")
        png=b"\x89PNG\r\n\x1a\n"+b"test data"
        req("/api/upload?room="+a+"&ttl=0",x,raw=png)
        f=req("/api/files?room="+a,admin)[0]["files"][0]
        check(f["size"]==len(png),"file inventory")
        req("/api/files?room="+a,x,expected=403)
        req("/api/view/"+str(f["id"])+"?room="+b,y,raw=b"",expected=404)
        check(req("/api/view/"+str(f["id"])+"?room="+a,admin,raw=b"")[0]==png,"admin file download")
        req("/api/kick?room="+a,admin,{"uid":uid,"permanent":False})
        req("/api/messages?room="+a,x,expected=401)
        req("/api/messages?room="+a,x2["token"],expected=401)
        check(req("/api/files?room="+a,admin)[0]["files"][0]["deleted_at"] is not None,"kick retains optional file archive")
        check(not any(m.get("text")=="private-to-bob" or m["id"]==f["id"] for m in msg(admin,a)["messages"]),"kicked history hidden from admin chat")
        missing,_=req("/api/login",body={"key":"unique-room-one","nick":""},cookie=xc,expected=422)
        check(missing["code"]=="name_required","fresh name required after kick")
        x3,_=req("/api/login",body={"key":"unique-room-one","nick":"Bob Again"},cookie=xc)
        check(x3["status"]=="pending" and "token" not in x3,"kicked user requires fresh approval")
        approve(a,"Bob Again")
        x3,_=req("/api/login",body={"key":"unique-room-one","nick":""},cookie=xc)
        check(x3["nick"]=="Bob Again","kicked user can rejoin")
        check(not msg(x3["token"],a,"admin")["messages"],"rejoined user has no previous private chat")
        req("/api/kick?room="+a,admin,{"uid":uid,"permanent":True})
        check(req("/api/files?room="+a,admin)[0]["total"]["count"]==0 and not list((data/"media").iterdir()),"kick permanent removes files")
        check(find(msg(y,b),"only-two"),"other room unaffected")
        req("/api/rooms",admin,{"action":"password","room":b,"password":"new-room-password"})
        req("/api/messages?room="+b,y,expected=401)
        req("/api/login",body={"key":"unique-room-two","nick":"New"},expected=403)
        y,_,_=login("new-room-password","New")
        req("/api/rooms",admin,{"action":"close","room":b})
        req("/api/messages?room="+b,y,expected=401)
        req("/api/rooms",admin,{"action":"open","room":b})
        req("/api/rooms",admin,{"action":"purge","room":b,"confirm":True})
        req("/api/messages?room="+b,admin,expected=404)
        check(find(msg(admin),"legacy content"),"original room preserved")
        check(msg(u)["room"]=="default","original room password works")
        credentials={"mode":"register","phone":"09120000000","nick":"Registered","password":"synthetic-test-password"}
        r,_=req("/api/login",body=credentials)
        check(r["status"]=="pending" and "token" not in r,"registration waits for approval")
        req("/api/login",body=credentials,expected=409)
        login_data={**credentials,"mode":"member","nick":"","phone":"+989120000000"}
        r,_=req("/api/login",body=login_data)
        check(r["status"]=="pending" and "token" not in r,"unapproved member cannot enter")
        members=req("/api/members",admin)[0]["members"]
        item=next(x for x in members if x["nick"]=="Registered")
        check(item["phone"]=="+989120000000" and item["assigned_room"] is None,"admin sees independent unassigned registration")
        check(msg(admin)["member_requests"]==1,"global member request count")
        req("/api/members",u,expected=403)
        req("/api/members",admin,{"uid":item["uid"],"action":"approve","room":"invalid"},expected=422)
        req("/api/members",admin,{"uid":item["uid"],"action":"approve","room":a})
        req("/api/login",body={**login_data,"password":"incorrect-test-password"},expected=403)
        r,_=req("/api/login",body=login_data)
        check(r["status"]=="approved" and r["nick"]=="Registered","member login by phone and password")
        member_token=r["token"]
        check(r["room"]==a,"member enters assigned room without room code")
        req("/api/messages?room=default",member_token,expected=403)
        check("phone" not in json.dumps(msg(member_token,a)),"phone not disclosed in public room")
        req("/api/admissions",member_token,expected=403)
        req("/api/members",admin,{"uid":item["uid"],"action":"approve","room":"default"})
        req("/api/messages?room="+a,member_token,expected=401)
        r,_=req("/api/login",body=login_data)
        check(r["room"]=="default","admin can reassign room")
        member_token=r["token"]
        req("/api/members",admin,{"uid":item["uid"],"action":"reject"})
        req("/api/messages",member_token,expected=401)
        r,_=req("/api/login",body=login_data)
        check(r["status"]=="rejected" and "token" not in r,"reject revokes access")
        req("/api/login",body={"key":"test-room-key","nick":"Invalid Note","guest_note":"x"*501},expected=422)
        pending,h=req("/api/login",body={"key":"test-room-key","nick":"Rejected Guest","guest_note":"Synthetic introduction to admin"})
        gc=h.get("Set-Cookie","").split(";")[0]
        guests=req("/api/admissions",admin)[0]["requests"]
        guest=next(x for x in guests if x["nick"]=="Rejected Guest")
        check(guest["kind"]=="guest" and guest["phone"] is None,"guest no phone")
        check(guest["guest_note"]=="Synthetic introduction to admin","admin receives guest note")
        check("guest_note" not in json.dumps(msg(u)),"guest note not public")
        req("/api/admissions",u,expected=403)
        req("/api/login",body={"key":"test-room-key","nick":"","guest_note":"Updated synthetic note"},cookie=gc)
        check(next(x for x in req("/api/admissions",admin)[0]["requests"] if x["uid"]==guest["uid"])["guest_note"]=="Updated synthetic note","pending guest can update note")
        req("/api/admissions",admin,{"uid":guest["uid"],"action":"reject"})
        r,_=req("/api/login",body={"key":"test-room-key","nick":""},cookie=gc)
        check(r["status"]=="rejected" and "token" not in r,"guest rejection works")
        req("/api/logout",u,{})
        r,_=req("/api/login",body={"key":"test-room-key","nick":""},cookie=cookie)
        check(r["status"]=="pending" and "token" not in r,"guest needs fresh approval after logout")
        approve("default","Alice")
        r,_=req("/api/login",body={"key":"test-room-key","nick":""},cookie=cookie)
        check(r["status"]=="approved" and r["nick"]=="Alice","returning guest approved without entering name")
        print("ALL TESTS PASSED",flush=True)
    finally:
        proc.terminate()
        try:out=proc.communicate(timeout=5)[0]
        except subprocess.TimeoutExpired:proc.kill();out=proc.communicate()[0]
        if out: print(out.decode(errors="replace")[-2000:])
