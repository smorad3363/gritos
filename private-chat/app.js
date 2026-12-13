'use strict';
const $=id=>document.getElementById(id);
let token=null, awayAt=null, epoch=0, currentNick='', isAdmin=false, peer='', roomVersion=0, roomMessages=[], people=[], online=[], pending=[], more=false, loadingOlder=false;
let active=false, busy=false, last='', viewing=false, url=null, timer=null, viewerSerial=0, viewingMessage=null;
let receiptBusy=false, receiptTimer=null;const confirmedReads=new Set();
if(location.hash||location.search)history.replaceState(null,'',location.pathname);
if('serviceWorker' in navigator){navigator.serviceWorker.getRegistrations().then(rs=>Promise.all(rs.map(r=>r.unregister()))).catch(()=>{});}
if('caches' in window)caches.keys().then(ks=>Promise.all(ks.map(k=>caches.delete(k)))).catch(()=>{});
async function api(path,opts={}){
 const headers=new Headers(opts.headers||{});if(token)headers.set('Authorization','Bearer '+token);
 const r=await fetch(path,{...opts,headers,cache:'no-store',credentials:'same-origin',referrerPolicy:'no-referrer'});
 if(!r.ok){let e={};try{e=await r.json()}catch{};throw Object.assign(new Error(e.error||'ارتباط برقرار نشد.'),{status:r.status});}return r;
}
function json(path,data){return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).then(r=>r.json());}
function notice(msg=''){$('notice').textContent=msg;}
function wipe(){closeViewer();clearTimeout(receiptTimer);confirmedReads.clear();receiptBusy=false;last='';$('feed').replaceChildren();$('text').value='';$('key').value='';$('nick').value='';$('file').value='';notice();$('status').textContent='';$('online').replaceChildren();$('onlineCount').textContent='۰ نفر آنلاین';$('rooms').replaceChildren();delete $('rooms').dataset.sig;$('roomTitle').textContent='';roomVersion++;peer='';roomMessages=[];people=[];online=[];pending=[];more=false;loadingOlder=false;}
function showLogin(){epoch++;token=null;active=false;awayAt=null;busy=false;wipe();$('chat').hidden=true;$('login').hidden=false;}
function showChat(nick,admin){currentNick=nick;isAdmin=!!admin;peer='';$('presence').hidden=!isAdmin;$('export').hidden=!isAdmin;$('older').hidden=true;$('login').hidden=true;$('chat').hidden=document.hidden;$('status').textContent=nick+' · متصل';active=true;awayAt=document.hidden?Date.now():null;refresh();}
$('loginform').addEventListener('submit',async e=>{e.preventDefault();const b=e.currentTarget.querySelector('button');b.disabled=true;$('loginerror').textContent='';try{const a=await json('/api/login',{key:$('key').value,nick:$('nick').value});$('key').value='';token=a.token;showChat(a.nick,a.admin);}catch(e){$('loginerror').textContent=e.message;}finally{$('key').value='';b.disabled=false;}});
$('logout').onclick=async()=>{try{await json('/api/logout',{});}catch{}showLogin();};
function formatTime(n){return new Date(n*1000).toLocaleTimeString('fa-IR',{hour:'2-digit',minute:'2-digit'});}
function render(messages){
 const sig=JSON.stringify(messages);if(sig===last)return;last=sig;
 const feed=$('feed');const bottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<100;
 const frag=document.createDocumentFragment();
 if(!messages.length){const p=document.createElement('p');p.className='empty';p.textContent='هنوز پیامی نیست.';frag.append(p);}
 for(const m of messages){
 const b=document.createElement('article');b.className='bubble'+(m.mine?' mine':'');if(!m.mine&&!m.read_by_me)b.dataset.unreadId=String(m.id);
 const meta=document.createElement('div');meta.className='meta';
 const name=document.createElement('span');name.textContent=m.mine?'شما':(m.admin?'مدیر':m.nick);
 const time=document.createElement('span');time.textContent=formatTime(m.created);meta.append(name,time);if(m.mine){const tick=document.createElement('span');tick.className='receipt'+(m.read?' read':'');tick.textContent=m.read?'✓✓':'✓';tick.title=m.read?(peer?'دیده شد':'حداقل یک نفر دیده است'):'ارسال شد';tick.setAttribute('aria-label',tick.title);meta.append(tick);}if(isAdmin&&m.expired){const e=document.createElement('span');e.textContent='بایگانی';meta.append(e);}b.append(meta);
 if(m.kind==='text'){const t=document.createElement('div');t.dir='auto';t.textContent=m.text;b.append(t);}
 else if(m.consumed){const p=document.createElement('span');p.className='consumed';p.textContent='✓ فایل مشاهده شد';b.append(p);}
 else {const f=document.createElement('button');f.type='button';f.className='filebtn';f.textContent=(m.mime.startsWith('image/')?'🖼 نمایش عکس':'▶ نمایش فیلم')+(isAdmin?'':' · یک‌بار');f.onclick=()=>openViewer(m);b.append(f);}
 frag.append(b);
 }
 feed.replaceChildren(frag);if(bottom||!feed.dataset.loaded)feed.scrollTop=feed.scrollHeight;feed.dataset.loaded='1';queueReads();
}
function queueReads(){clearTimeout(receiptTimer);receiptTimer=setTimeout(markVisible,180);}
async function markVisible(){
 if(!active||!token||document.hidden||!document.hasFocus()||viewing||receiptBusy)return;
 const feed=$('feed'),bounds=feed.getBoundingClientRect();const ids=[];
 for(const el of feed.querySelectorAll('[data-unread-id]')){const id=Number(el.dataset.unreadId);if(confirmedReads.has(id))continue;const r=el.getBoundingClientRect(),visible=Math.min(r.bottom,bounds.bottom,innerHeight)-Math.max(r.top,bounds.top,0);if(visible>=Math.min(r.height*0.5,32))ids.push(id);if(ids.length>=200)break;}
 if(!ids.length)return;receiptBusy=true;const e=epoch;
 try{await json('/api/read',{ids});if(e===epoch){for(const id of ids)confirmedReads.add(id);if(confirmedReads.size>4000)confirmedReads.clear();}}
 catch(err){if(err.status===401&&e===epoch)showLogin();}
 finally{if(e===epoch){receiptBusy=false;refresh();}}
}
$('feed').addEventListener('scroll',queueReads,{passive:true});window.addEventListener('focus',queueReads);
function roomUrl(before){
 const q=new URLSearchParams();if(peer)q.set('peer',peer);if(before)q.set('before',before);
 return '/api/messages'+(q.toString()?'?'+q.toString():'');
}
function switchRoom(value){
 if(peer===value)return;peer=value;roomVersion++;last='';roomMessages=[];more=false;closeViewer();$('text').value='';notice();$('feed').replaceChildren();renderRooms();refresh();
}
function renderRooms(){
 const rooms=$('rooms');const sig=JSON.stringify([peer,people,online,pending,isAdmin]);if(rooms.dataset.sig===sig)return;rooms.dataset.sig=sig;rooms.replaceChildren();
 const add=(id,label,on)=>{
  const btn=document.createElement('button');btn.type='button';btn.className='room'+(peer===id?' chosen':'');btn.append(document.createTextNode(label));if(on){const dot=document.createElement('span');dot.className='online-dot';dot.title='آنلاین';btn.append(dot);}if(pending.some(p=>p.uid===id)){const dot=document.createElement('span');dot.className='unread-dot';dot.title='پیام خوانده‌نشده';dot.setAttribute('aria-label',dot.title);btn.append(dot);}btn.onclick=()=>switchRoom(id);rooms.append(btn);
 };
 add('','گفت‌وگوی عمومی',false);
 if(isAdmin){
  for(const u of people)add(u.uid,u.nick,online.some(x=>x.uid===u.uid));
 }else add('admin','پی‌وی مدیر',false);
 $('roomTitle').textContent=!peer?'گفت‌وگوی عمومی':isAdmin?'گفت‌وگوی خصوصی · '+(people.find(u=>u.uid===peer)?.nick||'کاربر'):'گفت‌وگوی خصوصی با مدیر';
}
function renderOnline(users){
 online=users;
 if(!isAdmin)return;
 const others=users.filter(u=>!u.mine);
 $('onlineCount').textContent=others.length.toLocaleString('fa-IR')+' کاربر آنلاین';
 $('online').textContent=others.length?others.map(u=>u.nick).join('، '):'کاربر دیگری آنلاین نیست';
}
function saveBlob(blob,name){
 const u=URL.createObjectURL(blob);const a=document.createElement('a');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),3000);
}
$('export').onclick=async()=>{if(!isAdmin)return;try{const r=await api('/api/export'+(peer?'?peer='+encodeURIComponent(peer):''));saveBlob(await r.blob(),'chat-history-'+Date.now()+'.json');}catch(e){notice(e.message);}};
$('older').onclick=async()=>{
 if(!isAdmin||!more||loadingOlder||!roomMessages.length)return;
 loadingOlder=true;const rv=roomVersion;
 try{const a=await(await api(roomUrl(roomMessages[0].id))).json();if(rv!==roomVersion)return;roomMessages=[...a.messages,...roomMessages];more=a.more;last='';render(roomMessages);$('older').hidden=!more;}catch(e){notice(e.message);}finally{loadingOlder=false;}
};
async function refresh(){
 if(!active||!token||busy||document.hidden)return;
 if(awayAt!==null&&Date.now()-awayAt>=120000){showLogin();return;}
 busy=true;const e=epoch,rv=roomVersion;
 try{
  const a=await (await api(roomUrl())).json();
  if(active&&e===epoch&&rv===roomVersion&&!document.hidden){
   const old=isAdmin&&roomMessages.length&&a.messages.length?roomMessages.filter(m=>m.id<a.messages[0].id):[];
   if(!old.length)more=a.more;roomMessages=[...old,...a.messages];
   people=a.contacts||[];pending=a.pending||[];renderOnline(a.online||[]);renderRooms();render(roomMessages);queueReads();$('older').hidden=!(isAdmin&&more);
  }
 }catch(err){if(err.status===401&&e===epoch)showLogin();else if(e===epoch)notice(err.message);}
 finally{if(e===epoch){busy=false;if(rv!==roomVersion)refresh();}}
}
setInterval(refresh,2000);
$('composer').onsubmit=async e=>{e.preventDefault();const t=$('text');const value=t.value.trim();if(!value)return;$('send').disabled=true;try{await json('/api/text',{text:value,ttl:Number($('ttl').value),peer});if(t.value.trim()===value)t.value='';notice();await refresh();}catch(e){notice(e.message);}finally{$('send').disabled=false;t.focus();}};
$('text').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('composer').requestSubmit();}});
$('attach').onclick=()=>$('file').click();
$('file').onchange=async()=>{const f=$('file').files[0];$('file').value='';if(!f)return;if(f.size>50*1024*1024){notice('حداکثر حجم فایل ۵۰ مگابایت است.');return;}$('attach').disabled=true;notice('در حال ارسال فایل…');try{await api('/api/upload?'+new URLSearchParams({peer,ttl:$('ttl').value}),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:f});notice('فایل ارسال شد.');await refresh();}catch(e){notice(e.message);}finally{$('attach').disabled=false;}};
function cleanup(){$('download').onclick=null;$('download').disabled=true;viewerSerial++;viewing=false;viewingMessage=null;clearTimeout(timer);const media=$('media');for(const v of media.querySelectorAll('video')){v.pause();v.removeAttribute('src');v.load();}media.replaceChildren();if(url){URL.revokeObjectURL(url);url=null;}}
function closeViewer(){cleanup();if($('viewer').open)$('viewer').close();queueReads();}
$('close').onclick=closeViewer;$('viewer').addEventListener('cancel',e=>{e.preventDefault();closeViewer();});$('viewer').addEventListener('close',()=>{if(viewing)cleanup();});
$('media').addEventListener('contextmenu',e=>e.preventDefault());
document.addEventListener('visibilitychange',()=>{
 if(document.hidden){if(active){awayAt=Date.now();$('chat').hidden=true;closeViewer();last='';$('feed').replaceChildren();$('text').value='';notice();}return;}
 if(!active)return;
 if(awayAt!==null&&Date.now()-awayAt>=120000){showLogin();return;}
 awayAt=null;$('chat').hidden=false;refresh();
});
window.addEventListener('pagehide',()=>{showLogin();});
window.addEventListener('pageshow',e=>{if(e.persisted)showLogin();});
setInterval(()=>{if(active&&awayAt!==null&&Date.now()-awayAt>=120000)showLogin();},1000);
async function openViewer(m){
 if(viewing)return;viewing=true;viewingMessage=m;const serial=++viewerSerial;
 $('viewlabel').textContent=isAdmin?'نمایش فایل بایگانی':'نمایش یک‌باره';$('download').hidden=!isAdmin;$('download').disabled=true;
 $('viewhint').textContent=isAdmin?'مدیر می‌تواند فایل را دوباره مشاهده یا ذخیره کند.':'پس از بستن یا پایان نمایش، دیگر قابل مشاهده نیست. مدیر فایل را در بایگانی نگه می‌دارد.';
 $('media').textContent='در حال دریافت…';$('viewer').showModal();
 try{
 const r=await api('/api/view/'+m.id,{method:'POST'});const blob=await r.blob();if(!viewing||serial!==viewerSerial)return;
 if(isAdmin){$('download').disabled=false;$('download').onclick=()=>saveBlob(blob,'media-'+m.id+'.'+(m.mime.split('/')[1]||'bin').replace('jpeg','jpg'));}url=URL.createObjectURL(blob);const img=m.mime.startsWith('image/');const el=document.createElement(img?'img':'video');
 el.src=url;el.draggable=false;if(img){el.alt='تصویر ارسالی';el.onload=()=>{if(!isAdmin&&serial===viewerSerial)timer=setTimeout(closeViewer,30000);};}
 else{el.controls=true;el.playsInline=true;el.disablePictureInPicture=true;el.disableRemotePlayback=true;el.setAttribute('controlslist','nodownload noplaybackrate noremoteplayback');if(!isAdmin){el.onended=closeViewer;timer=setTimeout(closeViewer,5*60*1000);}}
 el.onerror=()=>{closeViewer();notice('نمایش فایل ممکن نیست.');};const mark=document.createElement('span');mark.className='watermark';mark.textContent=currentNick; $('media').replaceChildren(el,mark);
 await refresh();
 }catch(e){if(serial===viewerSerial){closeViewer();notice(e.message);refresh();}}
}
showLogin();
