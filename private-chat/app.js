'use strict';
const $=id=>document.getElementById(id);
let token=null, awayAt=null, epoch=0, currentNick='', isAdmin=false, peer='', roomVersion=0, roomMessages=[], people=[], online=[], pending=[], more=false, loadingOlder=false;
let active=false, busy=false, last='', viewing=false, url=null, timer=null, viewerSerial=0, viewingMessage=null;
let receiptBusy=false, receiptTimer=null;const confirmedReads=new Set();
let groupId='default',groupName='روم اصلی',groups=[],adminBusy=false,decisionResolve=null,fileRows=[],fileMore=false,fileBusy=false,fileVersion=0,moderationVersion=null;
let loginMode="guest",loginStatus="",admissionBusy=false,admissionTab="guest",memberRequests=0;
if(location.hash||location.search)history.replaceState(null,'',location.pathname);
if('serviceWorker' in navigator){navigator.serviceWorker.getRegistrations().then(rs=>Promise.all(rs.map(r=>r.unregister()))).catch(()=>{});}
if('caches' in window)caches.keys().then(ks=>Promise.all(ks.map(k=>caches.delete(k)))).catch(()=>{});
async function api(path,opts={}){
 const headers=new Headers(opts.headers||{});if(token){headers.set('Authorization','Bearer '+token);if(!/^\/api\/(login|logout|rooms)(\?|$)/.test(path)){const u=new URL(path,location.origin);u.searchParams.set('room',groupId);path=u.pathname+u.search;}}
 const r=await fetch(path,{...opts,headers,cache:'no-store',credentials:'same-origin',referrerPolicy:'no-referrer'});
 if(!r.ok){let e={};try{e=await r.json()}catch{};throw Object.assign(new Error(e.error||'ارتباط برقرار نشد.'),{status:r.status,code:e.code});}return r;
}
function json(path,data){return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).then(r=>r.json());}
function notice(msg=''){$('notice').textContent=msg;}
function wipe(){closeViewer();closeAdminDialogs();groupId='default';groupName='روم اصلی';groups=[];memberRequests=0;moderationVersion=null;fileRows=[];adminBusy=false;delete $('groupbar').dataset.sig;isAdmin=false;clearTimeout(receiptTimer);confirmedReads.clear();receiptBusy=false;last='';$('feed').replaceChildren();$('text').value='';$('key').value='';$('nick').value='';$('file').value='';notice();$('status').textContent='';$('online').replaceChildren();$('onlineCount').textContent='۰ نفر آنلاین';$('rooms').replaceChildren();delete $('rooms').dataset.sig;$('roomTitle').textContent='';roomVersion++;peer='';roomMessages=[];people=[];online=[];pending=[];more=false;loadingOlder=false;}
function showLogin(){epoch++;token=null;active=false;awayAt=null;busy=false;wipe();$('chat').hidden=true;$('login').hidden=false;$('nameField').hidden=true;$('nick').required=false;$('phone').value='';$('personalPassword').value='';$('loginerror').textContent='';setLoginMode('guest');}
function showChat(nick,admin,room,name){currentNick=nick;isAdmin=!!admin;groupId=room||'default';groupName=name||'روم اصلی';peer='';$('groupbar').hidden=!isAdmin;$('groupName').textContent=groupName;renderGroups();$('presence').hidden=!isAdmin;$('export').hidden=!isAdmin;$('older').hidden=true;$('login').hidden=true;$('chat').hidden=document.hidden;$('status').textContent=nick+' · متصل';active=true;awayAt=document.hidden?Date.now():null;refresh();}
function setLoginMode(mode,keep=false){
 loginMode=mode;loginStatus='';
 for(const [id,value] of [['modeGuest','guest'],['modeMember','member'],['modeRegister','register']]){$(id).classList.toggle('selected',mode===value);$(id).setAttribute('aria-pressed',String(mode===value));}
 $('roomCodeField').hidden=mode!=='guest';$('key').required=mode==='guest';$('guestNoteField').hidden=mode!=='guest';
 $('accountFields').hidden=mode==='guest';$('phone').required=mode!=='guest';$('personalPassword').required=mode!=='guest';$('personalPassword').autocomplete=mode==='register'?'new-password':'current-password';
 $('nameField').hidden=mode!=='register';$('nick').required=mode==='register';
 $('loginSubmit').textContent=mode==='register'?'ثبت‌نام':'ورود';
 if(!keep){$('loginerror').textContent='';$('nick').value='';$('personalPassword').value='';$('guestNote').value='';}
}
$('modeGuest').onclick=()=>setLoginMode('guest');
$('modeMember').onclick=()=>setLoginMode('member');
$('modeRegister').onclick=()=>setLoginMode('register');
$('loginform').addEventListener('submit',async e=>{
 e.preventDefault();const b=$('loginSubmit');b.disabled=true;$('loginerror').textContent='';
 try{
  const result=await json('/api/login',{key:loginMode==='guest'?$('key').value:'',nick:$('nick').value,mode:loginMode,phone:$('phone').value,password:$('personalPassword').value,guest_note:loginMode==='guest'?$('guestNote').value:'',retry:loginStatus==='rejected'});
  if(result.status==='closed'){$('loginerror').textContent='روم بسته است.';return;}
  if(result.status==='pending'||result.status==='rejected'){
   if(loginMode==='register')setLoginMode('member',true);
   loginStatus=result.status;$('nameField').hidden=true;$('nick').required=false;
   $('loginerror').textContent=result.status==='pending'?'در انتظار تأیید مدیر':'رد شد';
   b.textContent=result.status==='pending'?'بررسی وضعیت':'درخواست دوباره';return;
  }
  $('key').value='';$('personalPassword').value='';$('phone').value='';$('guestNote').value='';token=result.token;showChat(result.nick,result.admin,result.room,result.room_name);
 }catch(err){
  $('loginerror').textContent=err.message;
  if(err.code==='name_required'){$('nameField').hidden=false;$('nick').required=true;$('nick').focus();}
  if(err.code==='account_exists')setLoginMode('member',true);
 }finally{b.disabled=false;}
});
$('logout').onclick=async()=>{try{await json('/api/logout',{});}catch{}showLogin();};
function formatTime(n){return new Date(n*1000).toLocaleTimeString('fa-IR',{hour:'2-digit',minute:'2-digit'});}
function render(messages){
 const sig=JSON.stringify(messages);if(sig===last)return;last=sig;
 const feed=$('feed');const bottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<100;
 const frag=document.createDocumentFragment();
 if(!messages.length){const p=document.createElement('p');p.className='empty';p.textContent='هنوز پیامی نیست.';frag.append(p);}
 for(const m of messages){
 const b=document.createElement('article');b.className='bubble'+(m.mine?' mine':'');if(!m.mine&&!m.read_by_me&&!m.deleted)b.dataset.unreadId=String(m.id);if(m.deleted)b.classList.add('archived');
 const meta=document.createElement('div');meta.className='meta';
 const name=document.createElement('span');name.textContent=m.mine?'شما':(m.admin?'مدیر':m.nick);
 const time=document.createElement('span');time.textContent=formatTime(m.created);meta.append(name,time);if(m.mine){const tick=document.createElement('span');tick.className='receipt'+(m.read?' read':'');tick.textContent=m.read?'✓✓':'✓';tick.title=m.read?(peer?'دیده شد':'حداقل یک نفر دیده است'):'ارسال شد';tick.setAttribute('aria-label',tick.title);meta.append(tick);}if(isAdmin&&(m.expired||m.deleted)){const e=document.createElement('span');e.textContent=m.deleted?'حذف‌شده':'بایگانی';meta.append(e);}if(isAdmin||m.mine){const del=document.createElement('button');del.type='button';del.className='msg-delete';del.textContent='⋯';del.title='حذف پیام';del.setAttribute('aria-label','حذف پیام');del.onclick=()=>deleteMessage(m.id,m.deleted);meta.append(del);}b.append(meta);
 if(m.kind==='text'){const t=document.createElement('div');t.dir='auto';t.textContent=m.text;b.append(t);}
 else if(m.consumed){const p=document.createElement('span');p.className='consumed';p.textContent='✓ فایل مشاهده شد';b.append(p);}
 else {const f=document.createElement('button');f.type='button';f.className='filebtn';f.textContent=(m.mime.startsWith('image/')?'🖼 نمایش عکس':'▶ نمایش فیلم')+(isAdmin?'':' · یک‌بار');f.onclick=()=>openViewer(m);b.append(f);}
 frag.append(b);
 }
 feed.replaceChildren(frag);if(bottom||!feed.dataset.loaded)feed.scrollTop=feed.scrollHeight;feed.dataset.loaded='1';queueReads();
}
function queueReads(){clearTimeout(receiptTimer);receiptTimer=setTimeout(markVisible,180);}
async function markVisible(){
 if(!active||!token||document.hidden||!document.hasFocus()||viewing||receiptBusy||document.querySelector('dialog[open]'))return;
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
 if(peer===value)return;peer=value;roomVersion++;last='';roomMessages=[];more=false;delete $('feed').dataset.loaded;closeViewer();$('text').value='';notice();$('feed').replaceChildren();renderRooms();refresh();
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
 $('roomTitle').textContent=!peer?'گفت‌وگوی عمومی':isAdmin?(people.find(u=>u.uid===peer)?.nick||'کاربر'):'پی‌وی مدیر';$('kick').hidden=!(isAdmin&&peer);
}
function renderGroups(){
 if(!isAdmin)return;
 const bar=$('groupbar'),sig=JSON.stringify([groupId,groups,memberRequests]);if(bar.dataset.sig===sig)return;bar.dataset.sig=sig;
 const sel=$('groupSelect');sel.replaceChildren();
 for(const g of groups.length?groups:[{id:groupId,name:groupName,active:1}]){const op=document.createElement('option');op.value=g.id;op.textContent=g.name+(g.active?'':' · بسته')+(g.unread||g.requests?' ●':'');sel.append(op);}
 sel.value=groupId;const g=groups.find(g=>g.id===groupId);
 $('roomToggle').textContent=g&&!g.active?'باز کردن':'بستن روم';
 const totalRequests=(g?.requests||0)+memberRequests;$('requestCount').textContent=totalRequests?String(totalRequests):'';$('admissions').classList.toggle('has-requests',!!totalRequests);$('roomPassword').hidden=groupId==='default';$('roomPurge').hidden=groupId==='default';
}
function switchGroup(id){
 if(!isAdmin||id===groupId)return;groupId=id;groupName=groups.find(g=>g.id===id)?.name||'روم';moderationVersion=null;
 peer='';roomVersion++;last='';roomMessages=[];people=[];online=[];pending=[];more=false;
 closeViewer();closeAdminDialogs();$('text').value='';$('feed').replaceChildren();delete $('feed').dataset.loaded;delete $('rooms').dataset.sig;
 $('groupName').textContent=groupName;renderGroups();renderRooms();refresh();
}
$('groupSelect').onchange=e=>switchGroup(e.target.value);
function closeAdminDialogs(){
 fileVersion++;fileBusy=false;fileRows=[];fileMore=false;
 $('fileList').replaceChildren();$('fileSummary').textContent='';$('roomSecret').textContent='';$('roomSecretName').textContent='';
 for(const id of ['fileDialog','secretDialog','decision','admissionDialog'])if($(id).open)$(id).close();
 if(decisionResolve){const r=decisionResolve;decisionResolve=null;r('cancel');}
}
function decide(title,options){
 if(decisionResolve)return Promise.resolve('cancel');
 return new Promise(resolve=>{
  decisionResolve=resolve;$('decisionTitle').textContent=title;const buttons=$('decisionButtons');buttons.replaceChildren();
  for(const [value,label,danger] of options){const btn=document.createElement('button');btn.type='button';btn.textContent=label;if(danger)btn.className='danger';btn.onclick=()=>finishDecision(value);buttons.append(btn);}
  $('decision').showModal();
 });
}
function finishDecision(value){const resolve=decisionResolve;decisionResolve=null;if($('decision').open)$('decision').close();if(resolve)resolve(value);}
$('decision').addEventListener('cancel',e=>{e.preventDefault();finishDecision('cancel');});
$('decision').addEventListener('close',()=>{if(!$('decision').open&&decisionResolve)finishDecision('cancel');});
$('secretClose').onclick=()=>{$('secretDialog').close();$('roomSecret').textContent='';};
$('secretDialog').addEventListener('close',()=>{$('roomSecret').textContent='';$('roomSecretName').textContent='';});
$('secretCopy').onclick=async()=>{try{await navigator.clipboard.writeText($('roomSecret').textContent);notice('رمز کپی شد.');}catch{notice('رمز را انتخاب و کپی کنید.');}};
async function roomAction(action){
 if(!isAdmin||adminBusy)return;const id=groupId,e=epoch;let password;
 if(action==='purge'||action==='close'){
  const choice=await decide(action==='purge'?'روم و تمام داده‌های فعال آن حذف شود؟':'روم بسته شود؟',[['ok',action==='purge'?'حذف دائمی':'بستن',true],['cancel','انصراف']]);if(choice!=='ok')return;
 }
 if(action==='create'||action==='password'){
  password=prompt(action==='create'?'رمز روم (خالی = تصادفی)':'رمز جدید (خالی = تصادفی)','');if(password===null)return;
 }
 if(e!==epoch||!isAdmin)return;adminBusy=true;
 try{const r=await json('/api/rooms',{action,room:id,password,confirm:action==='purge'});if(e!==epoch)return;
  groups=r.rooms||[];if(action==='create')switchGroup(r.room);else if(action==='purge')switchGroup('default');else renderGroups();
  if(r.password){$('roomSecretName').textContent=r.name;$('roomSecret').textContent=r.password;$('secretDialog').showModal();}
  await refresh();
 }catch(err){notice(err.message);}finally{if(e===epoch)adminBusy=false;}
}
$('roomCreate').onclick=()=>roomAction('create');
$('roomPassword').onclick=()=>roomAction('password');
$('roomToggle').onclick=()=>roomAction(groups.find(g=>g.id===groupId)?.active===0?'open':'close');
$('roomPurge').onclick=()=>roomAction('purge');
async function deleteMessage(id,deleted=false){
 const e=epoch,rv=roomVersion;
 const choice=await decide('حذف پیام',isAdmin?(deleted?[['purge','حذف از سرور',true],['cancel','انصراف']]:[['hide','حذف همه'],['purge','حذف از سرور',true],['cancel','انصراف']]):[['hide','حذف همه',true],['cancel','انصراف']]);
 if(choice==='cancel'||e!==epoch||rv!==roomVersion)return;
 if(choice==='purge'&&!confirm('از دیتای فعال سرور حذف شود؟ بکاپ‌های قبلی باقی می‌مانند.'))return;
 try{await json('/api/delete',{id,permanent:choice==='purge'});if(e!==epoch||rv!==roomVersion)return;roomMessages=[];moderationVersion=null;last='';render(roomMessages);if($('fileDialog').open)await loadFiles(true);await refresh();}
 catch(err){notice(err.message);}
}
$('kick').onclick=async()=>{
 if(!isAdmin||!peer)return;const uid=peer,e=epoch,rv=roomVersion;const name=people.find(u=>u.uid===uid)?.nick||'کاربر';
 const choice=await decide('اخراج '+name,[['hide','اخراج و حفظ فایل'],['purge','اخراج و حذف داده',true],['cancel','انصراف']]);
 if(choice==='cancel'||e!==epoch||rv!==roomVersion)return;
 if(choice==='purge'&&!confirm('حذف دائمی چت‌ها و فایل‌های فعال؟ بکاپ‌های قبلی باقی می‌مانند.'))return;
 try{await json('/api/kick',{uid,permanent:choice==='purge'});if(e!==epoch||rv!==roomVersion)return;roomMessages=[];moderationVersion=null;last='';render([]);notice('کاربر خارج شد.');switchRoom('');await refresh();}catch(err){notice(err.message);}
};
function fileSize(n){return n>=1048576?(n/1048576).toFixed(1)+' MB':(n/1024).toFixed(1)+' KB';}
function renderFiles(){
 const list=$('fileList');list.replaceChildren();
 for(const f of fileRows){const row=document.createElement('div');row.className='file-row';const info=document.createElement('div');const name=document.createElement('strong');name.textContent=(f.mime?.startsWith('image/')?'عکس':'فیلم')+' · '+f.nick;const meta=document.createElement('small');meta.textContent=fileSize(f.size||0)+' · '+new Date(f.created*1000).toLocaleString('fa-IR')+(f.deleted_at?' · حذف‌شده':f.expires&&f.expires*1000<=Date.now()?' · بایگانی':'');info.append(name,meta);row.append(info);
 const actions=document.createElement('div');actions.className='file-actions';
 for(const [label,fn] of [['نمایش',()=>{$('fileDialog').close();openViewer(f);}],['دانلود',async()=>{try{const r=await api('/api/view/'+f.id,{method:'POST'});saveBlob(await r.blob(),'media-'+f.id+'.'+(f.mime.split('/')[1]||'bin').replace('jpeg','jpg'));}catch(err){notice(err.message);}}],['حذف',()=>deleteMessage(f.id,!!f.deleted_at)]]){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;if(label==='حذف')b.className='danger';actions.append(b);}
 row.append(actions);list.append(row);}
 $('fileMore').hidden=!fileMore;
 if(!fileRows.length)list.textContent='فایلی نیست.';
}
async function loadFiles(reset){
 if(!isAdmin||fileBusy)return;fileBusy=true;const e=epoch,rv=roomVersion,v=++fileVersion;
 try{const before=!reset&&fileRows.length?fileRows[fileRows.length-1].id:0;const r=await(await api('/api/files?before='+before)).json();if(e!==epoch||rv!==roomVersion||v!==fileVersion)return;
  fileRows=reset?r.files:[...fileRows,...r.files];fileMore=r.more;$('fileSummary').textContent=r.total.count.toLocaleString('fa-IR')+' فایل · '+fileSize(r.total.bytes)+' · فضای آزاد '+fileSize(r.disk_free);renderFiles();
 }catch(err){if(e===epoch)notice(err.message);}finally{if(v===fileVersion)fileBusy=false;}
}
$('files').onclick=()=>{if(!isAdmin)return;fileRows=[];$('fileList').textContent='در حال دریافت…';$('fileSummary').textContent='';$('fileDialog').showModal();loadFiles(true);};
$('fileMore').onclick=()=>loadFiles(false);$('fileClose').onclick=()=>$('fileDialog').close();
$('fileDialog').addEventListener('close',()=>{fileVersion++;fileBusy=false;fileRows=[];$('fileList').replaceChildren();$('fileSummary').textContent='';});
async function loadAdmissions(){
 if(!isAdmin||admissionBusy||!$('admissionDialog').open)return;
 admissionBusy=true;const e=epoch,rv=roomVersion,tab=admissionTab;
 $('guestRequests').classList.toggle('selected',tab==='guest');$('memberRequests').classList.toggle('selected',tab==='member');
 try{
  const r=await(await api(tab==='member'?'/api/members':'/api/admissions')).json();
  if(e!==epoch||rv!==roomVersion||tab!==admissionTab||!$('admissionDialog').open)return;
  const list=$('admissionList'),items=tab==='member'?r.members:r.requests;
  if(list.dataset.signature===JSON.stringify([tab,items,(r.rooms||[]).map(g=>[g.id,g.name,g.active])]))return;
  list.dataset.signature=JSON.stringify([tab,items,(r.rooms||[]).map(g=>[g.id,g.name,g.active])]);list.replaceChildren();
  for(const item of items){
   const row=document.createElement('div');row.className='file-row';const info=document.createElement('div');
   const title=document.createElement('strong');title.textContent=item.nick||'بدون نام';
   const sub=document.createElement('small');sub.textContent=[item.phone,item.room_name,({pending:'در انتظار',approved:'تأیید',rejected:'رد شده'}[item.status]||'')].filter(Boolean).join(' · ');
   info.append(title,sub);if(tab==='guest'&&item.guest_note){const note=document.createElement('div');note.className='guest-note';note.textContent=item.guest_note;info.append(note);}row.append(info);
   const actions=document.createElement('div');actions.className='file-actions';let select=null;
   if(tab==='member'&&item.nick){
    select=document.createElement('select');select.setAttribute('aria-label','روم عضو');
    const empty=document.createElement('option');empty.value='';empty.textContent='انتخاب روم';select.append(empty);
    for(const g of (r.rooms||[]).filter(g=>g.active)){const opt=document.createElement('option');opt.value=g.id;opt.textContent=g.name;select.append(opt);}
    select.value=item.assigned_room||'';actions.append(select);
   }
   for(const [action,label] of [['approve','تأیید'],['reject','رد']]){
    if(action==='reject'&&item.status==='rejected'||action==='approve'&&((tab==='guest'&&item.status==='approved')||(tab==='member'&&!item.nick)))continue;
    const b=document.createElement('button');b.type='button';b.textContent=label;b.className=action==='reject'?'danger':'primary';
    b.onclick=async()=>{
     const targetRoom=select?.value;if(action==='approve'&&tab==='member'&&!targetRoom){select.focus();return;}
     const selectedName=select?.selectedOptions[0]?.textContent||'';
     const title=action==='reject'?'رد '+item.nick+'؟':item.status==='rejected'?'تأیید مجدد '+item.nick+'؟':item.status==='approved'?'تغییر روم '+item.nick+'؟':'تأیید '+item.nick+'؟';
     const choice=await decide(title+(action==='approve'&&selectedName?' · '+selectedName:''),[['ok',action==='reject'?'رد':item.status==='approved'?'تغییر':'تأیید',action==='reject'],['cancel','انصراف']]);
     if(choice!=='ok'||e!==epoch||rv!==roomVersion||tab!==admissionTab||!$('admissionDialog').open)return;
     b.disabled=true;try{await json(tab==='member'?'/api/members':'/api/admissions',{uid:item.uid,action,room:targetRoom});delete list.dataset.signature;await loadAdmissions();await refresh();}catch(err){notice(err.message);}finally{b.disabled=false;}
    };actions.append(b);
   }
   row.append(actions);list.append(row);
  }
  if(!items.length)list.textContent='درخواستی نیست.';
 }catch(err){notice(err.message);}finally{admissionBusy=false;if(tab!==admissionTab&&$('admissionDialog').open)loadAdmissions();}
}
function chooseAdmissionTab(tab){admissionTab=tab;delete $('admissionList').dataset.signature;$('admissionList').replaceChildren();loadAdmissions();}
$('guestRequests').onclick=()=>chooseAdmissionTab('guest');$('memberRequests').onclick=()=>chooseAdmissionTab('member');
$('admissions').onclick=()=>{if(!isAdmin)return;$('admissionDialog').showModal();chooseAdmissionTab(memberRequests?'member':'guest');};
$('admissionClose').onclick=()=>$('admissionDialog').close();
$('admissionDialog').addEventListener('close',()=>{delete $('admissionList').dataset.signature;$('admissionList').replaceChildren();});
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
   const old=isAdmin&&moderationVersion===a.revision&&roomMessages.length&&a.messages.length?roomMessages.filter(m=>m.id<a.messages[0].id):[];moderationVersion=a.revision;
   if(!old.length)more=a.more;roomMessages=[...old,...a.messages];
   people=a.contacts||[];pending=a.pending||[];groups=a.groups||[];memberRequests=a.member_requests||0;groupName=a.room_name||groupName;$('groupName').textContent=groupName;renderGroups();if(isAdmin&&$('admissionDialog').open)loadAdmissions();if(!isAdmin&&viewingMessage&&!a.messages.some(m=>m.id===viewingMessage.id)&&roomMessages.length<200)closeViewer();renderOnline(a.online||[]);renderRooms();render(roomMessages);queueReads();$('older').hidden=!(isAdmin&&more);
  }
 }catch(err){if(err.status===401&&e===epoch)showLogin();else if(err.status===404&&isAdmin&&e===epoch&&groupId!=='default')switchGroup('default');else if(e===epoch)notice(err.message);}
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
 if(document.hidden){if(active){awayAt=Date.now();$('chat').hidden=true;closeViewer();closeAdminDialogs();last='';$('feed').replaceChildren();$('text').value='';notice();}return;}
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
 $('viewhint').textContent=isAdmin?'':'یک‌بار نمایش';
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
