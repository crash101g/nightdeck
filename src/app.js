"use strict";
/* Nightdeck. GPL-3.0-or-later. Everything from a music service is put on the page as text, never as HTML. */
const $=s=>document.querySelector(s);
const h=(tag,attrs={},...kids)=>{const e=document.createElement(tag);
  for(const[k,v]of Object.entries(attrs)){if(v==null||v===false)continue;if(k.startsWith('on'))e.addEventListener(k.slice(2),v);else if(k==='class')e.className=v;else if(k==='style')for(const[p,x]of Object.entries(v))p.startsWith('--')?e.style.setProperty(p,x):e.style[p]=x;else e.setAttribute(k,v===true?'':v)}
  e.append(...kids.filter(k=>k!=null&&k!==false&&k!==''));return e};
const svg=d=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const ICON={play:svg('M8 5v14l11-7z'),pause:svg('M6 5h4v14H6zm8 0h4v14h-4z'),next:svg('M6 18l8.5-6L6 6zM16 6h2v12h-2z'),prev:svg('M6 6h2v12H6zm3.5 6l8.5 6V6z'),
  down:svg('M7.400 8.600L12 13.200l4.600-4.600L18 10l-6 6-6-6z'),
  back:svg('M12 5V1L7 6l5 5V7a6 6 0 1 1-6 6H4a8 8 0 1 0 8-8z'),fwd:svg('M12 5V1l5 5-5 5V7a6 6 0 1 0 6 6h2a8 8 0 1 1-8-8z')};
const SERVICES=[{id:'applemusic',name:'Apple Music',c:'#ff5d73',about:'Sign in once. After that it plays here',inside:true},
  {id:'spotify',name:'Spotify',c:'#3ddc74',about:'Sign in once. After that it plays here',view:true},
  {id:'ytmusic',name:'YouTube Music',c:'#ff4b4b',about:'Plays here. Works with or without an account',view:true,free:true},
  {id:'soundcloud',name:'SoundCloud',c:'#ff8a3c',about:'Sign in once. After that it plays here',view:true},
  {id:'amazon',name:'Amazon Music',c:'#35d0e6',about:'Sign in once. After that it plays here',view:true},
  {id:'siriusxm',name:'SiriusXM',c:'#5b8cff',about:'Sign in once. After that it plays here. Needs a subscription',view:true,live:true}];
const ALL='#ff5d73';
const BY=Object.fromEntries(SERVICES.map(s=>[s.id,s]));
BY.all={id:'all',name:'All',c:'#c38bff'};  // one search in several services
const SEEK=['applemusic','spotify','ytmusic','soundcloud','amazon'];  // those services; the first that has a song plays it
const store={get(k,d){try{return localStorage.getItem(k)??d}catch{return d}},set(k,v){try{localStorage.setItem(k,v)}catch{}}};
const S={disk:[],in:[],svc:'applemusic',query:'',web:{},active:'',home:false,all:true,tab:'discover',open:[],past:[],lib:{},covers:{},found:null,busy:false,you:null,q:{items:[],at:-1,state:'idle'}};

const REMOTE=document.documentElement.dataset.remote==='1';  // this page is on another device: it controls the computer
if(REMOTE)Object.assign(S,{svc:'all',all:false});
let toastTimer;
function toast(m){const t=$('#toast');t.textContent=m;t.classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),6000)}
async function post(path,body={}){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.error||'That did not work. Try again.');return d}
const tryIt=async f=>{try{return await f()}catch(e){toast(e.message)}};
const fmt=ms=>{const s=Math.max(0,Math.floor(ms/1000)),m=Math.floor(s/60);return m>=60?`${Math.floor(m/60)}:${String(m%60).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`:`${m}:${String(s%60).padStart(2,'0')}`};
// What is on disk comes from Nightdeck itself: this page's address, and so its own storage, changes at every start.
const know=d=>{S.disk=d.saved;S.in=d.ready};
const ready=id=>S.in.includes(id);

/* ---------- what is playing ---------- */
function cover(url,name){const c=h('span',{class:'cover'},(name||'♪').trim().slice(0,1).toUpperCase());if(url){const i=h('img',{src:url,alt:''});i.addEventListener('load',()=>c.replaceChildren(i),{once:true});i.addEventListener('error',()=>i.remove(),{once:true});}return c}
const coverKey=w=>[w.service,w.title,w.artist,w.album].join('|');
// Ask once per song. Nightdeck looks up the song that is playing by itself; the page only says which service.
function findCover(){const w=S.web[S.active];if(!w||BY[S.active].inside||w.status!=='Playing'||!w.title||!w.artist)return;const k=coverKey(w);if(k in S.covers)return;S.covers[k]='';
  post('/cover',{service:S.active}).then(d=>{if(d.title!==w.title||d.artist!==(w.artist||''))delete S.covers[k];else if(d.art){S.covers[k]=d.art;paint()}}).catch(()=>{})}
function playing(){const w=S.web[S.active];if(!w||(!w.title&&w.status==='Stopped')||S.q.due&&w.status!=='Playing')return null;  // due: play goes on with the queue
  const q=S.q.state==='on'&&S.q.items[S.q.at];
  return{from:S.active,large:BY[S.active].inside?(q&&q.service===S.active?q.art:''):S.covers[coverKey(w)]||'',title:w.title||BY[S.active].name,sub:[w.artist,w.album].filter(Boolean).join(' · '),art:w.cover,on:w.status==='Playing',
    dur:w.length||0,pos:Math.min(w.length||1e12,(w.position||0)+(w.status==='Playing'?performance.now()-w.at:0)),next:w.can_next||!!queued(1),prev:w.can_previous||!!queued(-1),seek:w.can_seek&&w.length>0}}
// Apple's covers come in any size: the number is in the address. Others give one size only, and are left as they are.
const sized=(url,n)=>(url||'').replace(/(\.mzstatic\.com\/.*\/)\d+x\d+([a-z]{0,2}(?:-\d+)?\.\w+)$/,`$1${n}x${n}$2`);
const queued=d=>S.q.state!=='idle'&&S.q.items[S.q.at]?.service===S.active?S.q.items[S.q.at+d]:null;
const command=(a,value)=>tryIt(async()=>{const d={next:1,previous:-1}[a];if(d&&queued(d))return post('/queue',{action:'step',at:d});if(S.active)await post('/web/do',{service:S.active,action:a,value})});

let shown='',sharp='';
function paint(){
  const p=playing(),label=p?.on?'Pause':'Play';
  for(const b of['#bplay','#fplay']){$(b).innerHTML=p?.on?ICON.pause:ICON.play;$(b).setAttribute('aria-label',label);$(b).disabled=!p&&!waiting()}
  for(const b of['#bnext','#fnext'])$(b).disabled=!p?.next;for(const b of['#bprev','#fprev'])$(b).disabled=!p?.prev;
  for(const b of['#fback','#ffwd','#bseek'])$(b).disabled=!p?.seek;
  const id=p?p.from+p.title+p.sub+p.art:waiting()?'-queue':'-';findCover();
  if(id!==shown){shown=id;sharp='';$('#btitle').textContent=$('#ftitle').textContent=p?.title||'Nothing playing';$('#bsub').textContent=p?p.sub:id==='-queue'?'Press play to go on with your queue':'Search for a song to start';$('#bfrom').textContent=p?`Playing from ${BY[p.from].name}`:'';$('#bfrom').style.setProperty('--c',p?BY[p.from].c:'');$('#fsub').textContent=p?.sub||'';
    for(const b of['#bart','#fart']){$(b).replaceChildren(...cover('',p?.title).childNodes);if(p?.art){const i=h('img',{src:p.art,alt:''});i.onload=()=>{if(shown===id&&!$(b).querySelector('.sharp'))$(b).replaceChildren(i)}}}
    document.title=p?`${p.title} · Nightdeck`:'Nightdeck'}
  // the small cover is here at once; the sharp one takes its place when it has loaded
  if(p?.large&&p.large!==sharp){const url=sharp=p.large;for(const b of['#bart','#fart']){const i=h('img',{class:'sharp',src:sized(url,b==='#fart'?1000:200),alt:''});i.onload=()=>{if(shown===id&&sharp===url)$(b).replaceChildren(i)}}}
  $('#fwhere').textContent=p?BY[p.from].name:'';
  drawServices();times();lights();lyrics()}
let dragging=null;
function times(){const p=playing(),d=p?.dur||0,c=dragging??(p?.pos||0),f=d?Math.min(1,c/d):0;
  $('#ffill').style.width=f*100+'%';$('#fknob').style.left=f*100+'%';for(const x of['#bcur','#fcur'])$(x).textContent=fmt(c);for(const x of['#bdur','#fdur'])$(x).textContent=p&&!d&&BY[p.from].live?'Live':fmt(d);
  if(dragging==null||document.activeElement!==$('#bseek'))$('#bseek').value=f*1000;$('#fseek').setAttribute('aria-valuemax',Math.round(d/1000));$('#fseek').setAttribute('aria-valuenow',Math.round(c/1000));$('#fseek').setAttribute('aria-valuetext',fmt(c));sing(c-(KA.on&&KA.delay||0)-(HERE.on?HERE.delay:0))}
setInterval(()=>{if(!document.hidden)times()},250);

/* ---------- lyrics, in the big player ---------- */
// Only asked for while they are open. d: what came back; at: the line that is sung; hands: when the user last scrolled.
const L={open:false,key:'',d:null,at:-1,hands:0};
function lyrics(){const p=playing(),w=S.web[S.active],open=L.open&&!!p,shown=document.body.classList.contains('full'),key=open?[S.active,w.title,w.artist,w.length>0].join('|'):'';
  $('#flyrics').disabled=!p;$('#flyrics').setAttribute('aria-pressed',String(L.open));$('#full').classList.toggle('sung',open);$('#fwords').hidden=!open;
  if(!open){L.key='';return}if(!shown||key===L.key)return;
  L.key=key;L.d=null;drawLyrics();if(!w.title)return;const service=S.active,mine=d=>{if(L.key!==key)return;L.d=d;drawLyrics()};
  post('/lyrics',{service}).then(d=>{if(L.key===key&&d.title!==w.title)L.key='';else mine(d)}).catch(e=>mine({error:e.message}))}
function drawLyrics(){const d=L.d,box=$('#fwords'),say=(...t)=>[h('p',{class:'say',role:'status'},...t)];L.at=-1;L.hands=0;
  box.replaceChildren(...(!d?say('Looking for the lyrics…'):d.error?[...say(d.error),btn('Try again',()=>{L.key='';lyrics()})]:d.instrumental?say('This one is an instrumental: it has no words.'):!d.lines?say('No lyrics found for this song.')
    :[!d.timed&&h('p',{class:'from-lib'},'These don’t follow along: there is no timing for this version.'),h('ol',{class:d.timed?'timed':''},...d.lines.map(([,t])=>h('li',{},t||(d.timed?'♪':'\u00a0'))))].filter(Boolean)),
    ...(d?.lines?[h('p',{class:'from-lib'},'Lyrics from LRCLIB')]:[]));
  box.scrollTop=0;times()}
// Marks the line that is sung and keeps it in the middle, unless the user just scrolled to read something else.
function sing(ms){const d=L.d;if(!d?.timed||$('#fwords').hidden)return;let n=d.lines.findIndex(l=>l[0]>ms+200);n=(n<0?d.lines.length:n)-1;const box=$('#fwords'),li=box.querySelectorAll('li');
  if(n===L.at&&!L.hands)return;if(n!==L.at){li[L.at]?.removeAttribute('aria-current');li[n]?.setAttribute('aria-current','true');L.at=n}
  if(L.hands){if(performance.now()-L.hands<5000)return;L.hands=0}
  const e=li[Math.max(0,n)];box.scrollTo({top:n<0?0:e.offsetTop-box.clientHeight/2+e.offsetHeight/2,behavior:calm.matches?'auto':'smooth'})}

/* ---------- services along the top ---------- */
let servicesKey='';
function drawServices(){const act=S.web[S.active]?.status==='Playing'?S.active:'',here=s=>!S.home&&(s.inside?S.all:!S.all&&s.id===S.svc),list=[BY.all,...SERVICES.filter(s=>!REMOTE||s.inside&&ready(s.id))];
  const key=list.map(s=>[ready(s.id),here(s),s.id===act]).join('|');if(key===servicesKey)return;servicesKey=key;const at=document.activeElement?.dataset?.svc;
  $('#services').replaceChildren(...list.map(s=>h('button',{'data-svc':s.id,'aria-pressed':String(here(s)),title:s===BY.all?'One search in all your services':null,class:[(s===BY.all||ready(s.id))&&'ready',s.id===act&&'playing'].filter(Boolean).join(' '),style:{'--c':s.c},onclick:()=>pick(s.id)},h('i'),s.name)));
  if(at)$(`[data-svc=${at}]`)?.focus()}
function pick(id){if(S.tab==='found'){remember();S.tab='discover';S.open=[]}S.svc=id;S.home=false;S.all=!!BY[id].inside;S.query='';$('#q').value=id==='all'?A.text:'';if(id==='all')A.at=0;show();if(id==='all'&&matchMedia('(hover:hover)').matches)$('#q').focus()}

/* ---------- pages ---------- */
const put=(...e)=>$('#view').replaceChildren(...e.filter(Boolean));
const btn=(t,f,main,extra={})=>h('button',{type:'button',class:'text'+(main?' main':''),onclick:f,...extra},t);
const link=(t,f)=>h('button',{type:'button',class:'link',onclick:f},t);

// A click only counts if its button is still there at the end of it, so nothing is redrawn while one is held down.
let pressing=false,late=false;
const released=()=>{pressing=false;if(late)show();further()};
addEventListener('pointerdown',e=>{pressing=e.button===0},true);addEventListener('click',()=>{pressing=false},true);
for(const t of ['pointerup','pointercancel','blur'])addEventListener(t,e=>{if(pressing&&(t!=='blur'||e.target===window))setTimeout(released)},true);
function show(){if(pressing){late=true;return}late=false;const svc=BY[S.svc];if(S.home||S.all||P?.id!==svc.id)closePane();drawServices();document.documentElement.style.setProperty('--accent',S.all&&!S.home?ALL:svc.c);
  $('#tools').replaceChildren();$('#tabs').replaceChildren();$('#accounts').setAttribute('aria-pressed',String(S.home));
  if(S.home)return accounts();
  $('#q').placeholder=svc===BY.all?'Search all your services':`Search ${S.all?'Apple Music':svc.name}`;$('#q').setAttribute('aria-label',$('#q').placeholder);
  if(svc===BY.all)return everywhere();
  if(S.all)return allMusic();
  $('#where').textContent=svc.name;
  if(!ready(svc.id)){closePane();return put(h('ul',{class:'accounts one'},row(svc)))}
  pane(svc)}

/* ---------- a service's own page, shown here as a live picture; clicks and typing go to the real one ---------- */
let P=null;
function closePane(){if(!P)return;clearInterval(P.timer);P.size.disconnect();P.img.removeAttribute('src');P.box.remove();P=null;$('#view').classList.remove('paned')}
function pane(svc){
  const back=()=>tryIt(async()=>{const d=await post('/back',{service:svc.id});if(!d.moved)toast('This is the first page.')});
  const tools=()=>$('#tools').replaceChildren(btn('← Back',back,false,{title:'The page before this one (Alt+←)'}),btn('↑ Top',()=>tryIt(()=>post('/top',{service:svc.id})),false,{title:'Up to the start of the list'}),btn(P?.bar?`Hide ${svc.name} controls`:`${svc.name} controls`,()=>tryIt(async()=>{const on=!P.bar;await post('/bar',{service:svc.id,on});if(P){P.bar=on;tools()}}),false,{title:'Its own player bar, with volume and more'}),btn('Home',()=>tryIt(()=>post('/web/open',{service:svc.id}))),btn('Reload',()=>{closePane();show()}));
  if(P)return tools();
  const img=h('img',{alt:`${svc.name}’s own page`,draggable:'false'}),note=h('p',{class:'note'},`Opening ${svc.name}…`),box=h('div',{id:'pane',tabindex:'0','aria-label':svc.name},img,note),mine=P={id:svc.id,box,img,note,todo:[],busy:false,held:false};
  $('#view').classList.add('paned');put(box);tools();
  let was='',wait;const draw=()=>{const w=Math.round(box.clientWidth),t=Math.round(box.clientHeight);if(P!==mine||w<50||was===w+'x'+t)return;was=w+'x'+t;img.src=`/view/${svc.id}?w=${w}&h=${t}&d=${Math.min(2,devicePixelRatio)}&n=${Date.now()}`};
  img.onload=()=>note.remove();img.onerror=()=>{if(P===mine&&img.getAttribute('src')){was='';note.textContent=`${svc.name} did not open. Press Reload to try again.`;if(!note.isConnected)box.append(note)}};
  mine.size=new ResizeObserver(()=>{clearTimeout(wait);wait=setTimeout(draw,150)});mine.size.observe(box);
  // signed out: that is done in a normal window, so a password is never typed through here
  const look=async()=>{if(document.hidden||mine.looking)return;mine.looking=true;try{const d=await post('/look',{service:svc.id});if(P!==mine)return;mine.out=d.out;if(!!d.bar!==!!mine.bar){mine.bar=d.bar;tools()}
    if(d.out&&!mine.ask){mine.ask=h('div',{class:'card ask'},h('h3',{},`Sign in to ${svc.name}`),h('p',{},'It opens in a normal window. Sign in there, then come back and press Done.'),h('div',{class:'row'},btn('Sign in',()=>openLogin(svc.id),true)));box.append(mine.ask)}
    else if(!d.out&&mine.ask){mine.ask.remove();mine.ask=null}}catch{}finally{mine.looking=false}};
  mine.timer=setInterval(look,3000);look();
  const flush=async()=>{if(mine.busy)return;mine.busy=true;while(mine.todo.length&&P===mine){try{await post('/touch',{service:svc.id,events:mine.todo.splice(0,100)})}catch(e){mine.todo=[];toast(e.message)}}mine.busy=false};
  const send=e=>{if(mine.out)return;const last=mine.todo.at(-1);if(last&&last.do===e.do&&e.do==='move')mine.todo.pop();else if(last&&last.do===e.do&&e.do==='wheel'){e.dx+=last.dx;e.dy+=last.dy;mine.todo.pop()}mine.todo.push(e);flush()};
  const at=e=>{const r=img.getBoundingClientRect();return{x:Math.round(e.clientX-r.left),y:Math.round(e.clientY-r.top)}};
  img.onpointerdown=e=>{if(e.button===3){e.preventDefault();return back()}if(e.button)return;e.preventDefault();box.focus({focusVisible:false});img.setPointerCapture(e.pointerId);mine.held=true;const n=performance.now();mine.count=n-(mine.last||0)<400?(mine.count||1)+1:1;mine.last=n;send({do:'down',...at(e),held:true,count:mine.count})};
  img.onpointermove=e=>send({do:'move',...at(e),held:mine.held});
  img.onpointerup=img.onpointercancel=e=>{if(!mine.held)return;mine.held=false;send({do:'up',...at(e),held:true,count:mine.count})};
  box.addEventListener('wheel',e=>{e.preventDefault();const k=e.deltaMode?32:1;send({do:'wheel',...at(e),dx:e.deltaX*k,dy:e.deltaY*k})},{passive:false});
  box.addEventListener('keydown',e=>{if(e.target===box&&e.altKey&&e.key==='ArrowLeft'){e.preventDefault();return back()}if(e.target!==box||e.ctrlKey||e.altKey||e.metaKey)return;e.stopPropagation();if(e.key.length===1){e.preventDefault();send({do:'text',text:e.key})}else if(/^(Enter|Backspace|Escape|Delete|Home|End|PageUp|PageDown|Arrow\w+)$/.test(e.key)){e.preventDefault();send({do:'key',key:e.key,shift:e.shiftKey})}});
  box.addEventListener('paste',e=>{e.preventDefault();const t=e.clipboardData.getData('text');if(t)send({do:'text',text:t})})}
const paneFind=()=>tryIt(async()=>{const d=await post('/look/for',{service:S.svc,text:S.query});P?.box.focus({focusVisible:false});if(!d.typed)toast('Its search page is open. Click the search box there and type.')});

/* ---------- all music: one search, suggestions and the queue ---------- */
async function suggest(){if(S.you)return;const mine=S.you={rows:[],recent:[],busy:true};try{const d=await post('/suggest');if(S.you===mine)S.you=d}catch(e){if(S.you===mine)S.you={rows:[],recent:[]};toast(e.message)}if(S.all&&!S.home&&S.tab==='you')show()}
const queue=(action,more={})=>tryIt(()=>post('/queue',{action,...more}));
const best=r=>r.versions.find(v=>ready(v.service))||r.versions[0];
const pickFrom=(rows,i,v)=>{const from=Math.max(0,i-20);return queue('play',{items:rows.slice(from,from+200).map((r,n)=>n+from===i&&v?v:best(r)),at:i-from})};
function songRow(v,on,play,...more){return h('li',{class:'hit'},h('button',{type:'button',class:'song'+(on?' on':''),onclick:play},cover(v.art,v.title),h('span',{class:'n'},h('b',{},v.title),h('span',{},v.artist)),h('span',{class:'al'},v.album),h('time',{},v.length?fmt(v.length):'')),...more)}
const chip=(v,f,on)=>h(f?'button':'span',{type:f?'button':null,class:'chip'+(on?' on':''),style:{'--c':BY[v.service].c},title:on?`Playing on ${BY[v.service].name}`:f?`Play on ${BY[v.service].name}`:null,onclick:f},h('i'),(on?'▶ ':'')+BY[v.service].name);
const addSong=v=>queue('add',{item:v}).then(d=>d&&toast(`Added “${v.title}” from ${BY[v.service].name} to the queue.${playing()?.on||S.q.state!=='idle'?'':' Press play at the bottom to hear it.'}`));
const isDue=(v,i)=>v.mine&&(i>S.q.at||S.q.due&&i===S.q.at),coming=()=>new Set(S.q.items.filter(isDue).map(v=>v.service+v.id));  // added, and still to be played
const dropSong=v=>{const at=S.q.items.findIndex((x,i)=>isDue(x,i)&&x.service===v.service&&x.id===v.id);if(at>=0)queue('remove',{at}).then(d=>d&&toast(`Took “${v.title}” out of the queue.`))};
// One service that has the song: play or stop it there, and put it in the queue. The second click of a double click is ignored.
function source(v,play,in_){const now=S.q.state!=='idle'&&S.q.items[S.q.at],mine=now&&now.service===v.service&&now.id===v.id,opening=mine&&S.q.state==='loading',here=mine&&!opening&&S.active===v.service,on=opening||here&&S.web[v.service]?.status==='Playing',
    name=BY[v.service].name,say=on?`Stop playing on ${name}`:here?`Go on playing on ${name}`:`Play on ${name}`,added=in_.has(v.service+v.id),put_=added?`In the queue from ${name}. Press to take it out`:`Add to the queue from ${name}, without playing it`;
  const p=h('button',{type:'button',class:'go','data-k':v.service+v.id+'>',title:say,'aria-label':`${say}: ${v.title}`,onclick:e=>{if(e.detail>1)return;opening?queue('halt'):on?command('pause'):here?command('toggle'):play()}},h('i'),name);p.firstChild.innerHTML=on?ICON.pause:ICON.play;
  return h('span',{class:'src'+(mine?' on':''),style:{'--c':BY[v.service].c}},p,h('button',{type:'button',class:'put'+(added?' in':''),'data-k':v.service+v.id+'+',title:put_,'aria-label':`${put_}: ${v.title}`,onclick:e=>{if(e.detail>1)return;added?dropSong(v):addSong(v)}},added?'✓':'+'))}
function songs(rows,top=rows.length,mixed=false,from=0){const now=S.q.state!=='idle'&&S.q.items[S.q.at],in_=coming();
  return h('ul',{class:'hits'},...rows.slice(from,top).map((r,n)=>{const i=from+n,v=best(r),on=now&&r.versions.some(x=>x.service===now.service&&x.id===now.id);
    return songRow(v,on,()=>pickFrom(rows,i),
      mixed&&h('span',{class:'from all'},...r.versions.map(x=>source(x,()=>pickFrom(rows,i,x),in_))),
      !mixed&&h('span',{class:'adds'},r.versions.some(x=>in_.has(x.service+x.id))?h('span',{class:'added'},'✓ Added'):h('button',{type:'button',class:'text add',title:`Add the one from ${BY[v.service].name} to the queue`,onclick:()=>addSong(v)},'Add')))}))}
// Sorting. Songs that lack what is sorted by come last, and equal ones stay in the order they were found.
const SORTS={'':'Best match',date:'Newest',title:'Title',artist:'Artist',album:'Album',length:'Longest'},AZ=new Intl.Collator(undefined,{numeric:true,sensitivity:'base',ignorePunctuation:true});
const sorted=(rows,by)=>{if(!by)return rows;const get=r=>best(r)[by]||r.versions.find(v=>v[by])?.[by]||'',down=by==='date'||by==='length';
  return rows.map(r=>[get(r),r]).sort(([a],[b])=>!a||!b?!a-!b:down?(a<b)-(a>b):AZ.compare(a,b)).map(x=>x[1])};
const sortBar=(now,text,set)=>h('div',{class:'sorts',role:'group','aria-label':'Sort by'},h('span',{role:'status'},text),...Object.entries(SORTS).map(([k,name])=>h('button',{type:'button',class:'chip','data-sort':k,'aria-pressed':String(now===k),title:k==='date'?'By release date. Songs without one come last':null,
  onclick:()=>{set(k);show();$('#view').scrollTop=0;document.querySelector(`[data-sort="${k}"]`)?.focus();further()}},name)));
/* ---------- Apple Music: discover, search and the user's own library, read when a tab is opened ---------- */
const LIB={discover:'Discover',playlists:'My playlists',albums:'My albums',songs:'My songs'};
async function lib(what,id='',more=false){const key=what+id,was=S.lib[key];if(was?.busy||was&&!more)return;
  const mine=S.lib[key]={groups:was?.groups||[],next:null,busy:true,sort:was?.sort||''};
  try{const d=await post('/library',{what,id,offset:more?was.next:0});if(S.lib[key]!==mine)return;
    // more of a list goes on the end of the part it belongs to
    if(more)for(const g of d.groups){const into=mine.groups.find(x=>x.songs===g.songs);into?into.rows.push(...g.rows):mine.groups.push(g)}else mine.groups=d.groups;
    Object.assign(mine,{next:d.next,busy:false})}
  catch(e){if(S.lib[key]!==mine)return;Object.assign(mine,{busy:false,error:e.message,next:more?was.next:null})}
  if(S.all&&!S.home)show()}
const FIRST=10;
const wrap=rows=>rows.map(v=>({versions:[v]}));
const mix=a=>{a=[...a];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a};
// The pages seen in Apple Music, for Back: which tab, what was opened there, the search and how far down.
const shelves=()=>[...document.querySelectorAll('#view .tiles')];
const remember=()=>{S.past.push({tab:S.tab,open:[...S.open],query:S.query,...(S.all&&!S.home?{top:$('#view').scrollTop,side:shelves().map(x=>x.scrollLeft)}:{top:0,side:[]})});if(S.past.length>100)S.past.shift()};
function visit(tab,open=[],query=S.query){const last=S.open.at(-1),next=open.at(-1);
  if(tab!==S.tab||last?.what!==next?.what||last?.id!==next?.id||tab==='found'&&query!==S.query)remember();
  Object.assign(S,{tab,open,query});show();$('#view').scrollTop=0}
function goBack(){const p=S.past.pop();if(!p)return;Object.assign(S,{tab:p.tab,open:p.open,query:p.query});$('#q').value=p.tab==='found'?p.query:'';show();$('#view').scrollTop=p.top;shelves().forEach((x,i)=>x.scrollLeft=p.side[i]||0)}
function reload(){const open=S.open.at(-1);if(S.tab==='you')S.you=null;else delete S.lib[open?open.what+open.id:S.tab==='found'?'search'+S.query:S.tab];show();$('#view').scrollTop=0}
const goHome=()=>{$('#q').value='';visit('discover')};
const openList=r=>visit(S.tab,[...S.open,{what:r.open,id:r.id,name:r.name}]);
const tiles=rows=>h('div',{class:'tiles'},...rows.map(r=>h('button',{type:'button',class:'tile'+(r.open==='artist'?' artist':''),onclick:()=>openList(r)},cover(sized(r.art,400),r.name),h('b',{},r.name),h('span',{},r.artist))));
function more(what,id,d){const none=!d.groups.length;return d.busy?h('p',{class:'note'},none?'Asking Apple Music. The first time can take half a minute…':'Getting more…')
  :h('div',{},d.error&&h('p',{class:'note',role:'alert'},d.error),d.error&&none?h('p',{class:'fine'},btn('Try again',()=>{delete S.lib[what+id];show()})):d.next!=null&&h('p',{class:'fine'},btn('Show more',()=>{lib(what,id,true);show()})))}
function applePage(){const open=S.open.at(-1),what=open?open.what:S.tab==='found'?'search':S.tab,id=open?open.id:what==='search'?S.query:'';lib(what,id);const d=S.lib[what+id];
  const all=d.groups.filter(g=>g.songs).flatMap(g=>g.rows),mixed=what==='discover'||what==='search',go=rows=>pickFrom(wrap(rows),0);
  if(open)$('#where').textContent=open.name;
  $('#tools').replaceChildren(...(all.length&&!mixed?[...(open?[btn('Play',()=>go(all),true)]:[]),btn('Shuffle',()=>go(mix(all)))]:[]));
  // a search and an artist start with a few songs, then the albums and the like, then all the other songs
  const page=what+id,side=S.drawn===page?shelves().map(x=>x.scrollLeft):[],at=$('#view').scrollTop,flat=!mixed&&what!=='artist',long=what==='search'||what==='artist',rest=[],by=long&&d.sort||'';
  const parts=d.groups.map(g=>{const cut=long&&!by&&g.songs&&g.rows.length>FIRST,rows=g.songs&&sorted(wrap(g.rows),by),body=g.songs?songs(rows,cut?FIRST:undefined):tiles(g.rows);
    if(cut)rest.push(h('div',{class:'shelf'},h('h3',{},'More songs'),songs(rows,undefined,false,FIRST)));
    return flat?body:h('div',{class:'shelf'},g.title&&h('h3',{},g.title),long&&g.songs&&sortBar(by,`${g.rows.length} songs${d.busy||d.next!=null?' so far':''}`,k=>d.sort=k),body)});
  put(...parts,...rest,!d.groups.length&&!d.busy&&!d.error&&h('p',{class:'note'},what==='search'?`Nothing found for “${id}”.`:open?'Nothing in here that Nightdeck can play.':LIB[what]&&what!=='discover'?`No ${what} in your library yet.`:'Nothing to show right now.'),
    more(what,id,d));
  S.drawn=page;shelves().forEach((x,i)=>x.scrollLeft=side[i]||0);$('#view').scrollTop=at;requestAnimationFrame(further)}

// Queues with a name. K.name: the name being typed, or null; K.same: that name is taken; K.out: the one about to be deleted.
const K={list:[],name:null,same:false,out:null};
const saved=(action,more={})=>tryIt(async()=>{const d=await post('/saved',{action,...more});K.list=d.queues;return d});
const many=n=>`${n} song${n===1?'':'s'}`;
async function saveQueue(replace){const name=(K.name||'').trim();if(!name)return $('#qname')?.focus();const d=await saved('save',{name,replace});if(!d)return;
  if(d.done){K.name=null;K.same=false;toast(`Saved “${name}”.`)}else K.same=true;show()}
function saveForm(){if(K.name==null)return null;const f=h('form',{class:'savebox',onsubmit:e=>{e.preventDefault();saveQueue(K.same)}},
  h('input',{id:'qname',maxlength:'80',autocomplete:'off',placeholder:'Name, like Friday night','aria-label':'Name for this queue',oninput:e=>{K.name=e.target.value;if(K.same){K.same=false;show()}}}),
  h('button',{class:'text main'},K.same?'Replace it':'Save'),btn('Cancel',()=>{K.name=null;K.same=false;show()}),K.same&&h('span',{role:'alert'},'You already have a queue with that name.'));
  f.firstChild.value=K.name;return f}
function savedRow(q){const n=q.name,out=K.out===n;return h('li',{class:'saved'},h('span',{class:'n'},h('b',{},n),h('span',{},out?'Delete this saved queue?':many(q.songs))),h('span',{class:'from'},...q.services.map(x=>chip({service:x}))),
  h('span',{class:'acts'},...(out?[btn('Delete',()=>{K.out=null;saved('delete',{name:n}).then(d=>{if(d)toast(`Deleted “${n}”.`);show()})},true),btn('Keep',()=>{K.out=null;show()})]
    :[btn('Play',()=>saved('play',{name:n}),true,{title:'Takes the place of the queue you have now'}),btn('Delete',()=>{K.out=n;show()})])))}
const goOn=()=>queue('jump',{at:Math.max(0,S.q.at)});
const waiting=()=>!playing()&&S.q.state==='idle'&&S.q.items.length>0;  // the queue from last time, or one that was stopped
// The order of the songs still to come: by dragging, with the arrow keys on the handle, or sorted once. Undo goes back one step.
const upcoming=()=>S.q.items.slice(S.q.at+1),keyOf=v=>v.service+v.id;
let undo=null;
async function arrange(order,focus){const up=upcoming(),was=up.map(keyOf);if(order.every((n,i)=>n===i))return show();
  const before=S.q;S.q={...S.q,items:[...S.q.items.slice(0,S.q.at+1),...order.map(n=>up[n])]};undo=was;show();  // shown at once, then told to Nightdeck
  if(focus!=null)document.querySelectorAll('.grip')[focus]?.focus();
  try{await post('/queue',{action:'arrange',was,order})}catch(e){if(S.q.items.length===before.items.length&&S.q.at===before.at)S.q=before;undo=null;show();toast(e.message)}}
function move(from,to,focus){const order=upcoming().map((_,n)=>n);order.splice(to,0,...order.splice(from,1));return arrange(order,focus)}
function goBackTo(keys){const left=new Map();keys.forEach((k,i)=>left.set(k,[...(left.get(k)||[]),i]));  // songs played since are gone, and new ones go last
  return upcoming().map((v,n)=>[left.get(keyOf(v))?.shift()??1e9,n]).sort((a,b)=>a[0]-b[0]).map(x=>x[1])}
const orderBar=up=>h('div',{class:'sorts',role:'group','aria-label':'Sort the songs that are up next'},h('span',{},`${up.length} songs. Drag ⠿ to move one`),undo&&h('button',{type:'button',class:'chip undo',onclick:()=>{const to=undo;arrange(goBackTo(to)).then(()=>{undo=null;show()})}},'↶ Undo'),
  ...['title','artist','album','length'].map(k=>h('button',{type:'button',class:'chip',onclick:()=>{const rows=up.map((v,n)=>({versions:[v],n}));arrange(sorted(rows,k).map(r=>r.n))}},SORTS[k])),
  h('button',{type:'button',class:'chip',onclick:()=>arrange(mix(up.map((_,n)=>n)))},'Shuffle'));
const grip=(v,n)=>h('button',{type:'button',class:'grip',title:'Drag to move. Or use the ↑ and ↓ keys','aria-label':`Move “${v.title}”, number ${n+1}. Use the up and down arrow keys`,onkeydown:e=>{
  const to={ArrowUp:n-1,ArrowDown:n+1,Home:0,End:upcoming().length-1}[e.key];if(to==null||e.altKey||e.ctrlKey||e.metaKey)return;e.preventDefault();e.stopPropagation();if(to>=0&&to<upcoming().length)move(n,to,to)}},'⠿');
// Dragging a row, by its handle or, with a mouse, by any part of the song. Nothing is redrawn meanwhile: see pressing.
let drag=null;
function dragStart(e){const li=e.target.closest?.('.up>.hit');if(!li||e.button||!e.target.closest(e.pointerType==='mouse'?'.grip,.song':'.grip'))return;
  const ul=li.parentElement,rows=[...ul.children];
  drag={li,ul,rows,id:e.pointerId,from:rows.indexOf(li),to:rows.indexOf(li),x:e.clientX,y:e.clientY,grab:e.clientY-li.getBoundingClientRect().top,on:false,keys:upcoming().map(keyOf),tops:rows.map(x=>x.offsetTop),size:rows.length>1?rows[1].offsetTop-rows[0].offsetTop:li.offsetHeight}}
function dragDraw(){const d=drag,v=$('#view'),box=v.getBoundingClientRect(),near=60;if(!d?.on)return;
  const pull=d.y<box.top+near?d.y-box.top-near:d.y>box.bottom-near?d.y-box.bottom+near:0;if(pull)v.scrollTop+=Math.max(-22,Math.min(22,pull/3));  // near an edge the list moves along
  const last=d.rows.length-1,y=Math.max(d.tops[0],Math.min(d.tops[last],d.y-d.grab-d.ul.getBoundingClientRect().top+d.base));
  d.to=Math.max(0,Math.min(last,Math.round((y-d.tops[0])/d.size)));
  d.rows.forEach((x,n)=>x.style.transform=x===d.li?`translateY(${y-d.tops[d.from]}px)`:n>d.from&&n<=d.to?`translateY(${-d.size}px)`:n<d.from&&n>=d.to?`translateY(${d.size}px)`:'');
  requestAnimationFrame(dragDraw)}
function dragMove(e){const d=drag;if(!d||e.pointerId!==d.id)return;d.y=e.clientY;
  if(!d.on&&Math.hypot(e.clientX-d.x,e.clientY-(d.li.getBoundingClientRect().top+d.grab))>5){d.on=true;d.base=d.tops[0]-(d.rows[0].getBoundingClientRect().top-d.ul.getBoundingClientRect().top);
    d.ul.setPointerCapture(d.id);d.ul.classList.add('dragging');d.li.classList.add('held');dragDraw()}}
function dragEnd(keep){const d=drag;if(!d)return;drag=null;if(!d.on)return;
  d.rows.forEach(x=>x.style.transform='');d.ul.classList.remove('dragging');d.li.classList.remove('held');pressing=false;
  // that press moved a song, so it must not play one as well
  const eat=e=>{e.stopPropagation();e.preventDefault()};addEventListener('click',eat,{capture:true,once:true});setTimeout(()=>removeEventListener('click',eat,true));
  if(!keep||d.to===d.from)return show();
  if(upcoming().map(keyOf).join()===d.keys.join())return move(d.from,d.to);
  show();toast('The queue moved on while you were dragging. Try that again.')}
addEventListener('pointerdown',dragStart);addEventListener('pointermove',dragMove);addEventListener('pointerup',e=>{if(e.pointerId===drag?.id){dragMove(e);dragEnd(true)}});addEventListener('pointercancel',()=>dragEnd(false));addEventListener('blur',()=>dragEnd(false));
addEventListener('keydown',e=>{if(e.key==='Escape'&&drag?.on){e.stopPropagation();dragEnd(false)}},true);addEventListener('dragstart',e=>{if(e.target.closest?.('.up'))e.preventDefault()});
function queuePage(){const mixed=new Set(S.q.items.map(v=>v.service)).size>1,typing=document.activeElement?.id==='qname'?document.activeElement.selectionStart:null,fresh=K.name!=null&&!$('#qname');
  $('#tools').replaceChildren(...(waiting()?[btn('Continue',goOn,true)]:[]),...(S.q.items.length&&K.name==null?[btn('Save this queue',()=>{K.name='';show()})]:[]),btn(`Smooth transitions: ${S.q.smooth?'on':'off'}`,()=>queue('smooth',{on:!S.q.smooth})),S.q.items.length?btn('Clear the queue',()=>queue('clear')):'');
  const line=(v,i)=>{const n=i-S.q.at-1,li=songRow(v,i===S.q.at,()=>queue('jump',{at:i}),(mixed||v.mine)&&h('span',{class:'from'},v.mine&&n>=0&&h('span',{class:'own'},'Added by you'),chip(v,null,i===S.q.at&&S.q.state==='on')),
      h('span',{class:'adds'},n>0&&h('button',{type:'button',class:'text add from-which',title:'Play this one next','aria-label':`Play “${v.title}” next`,onclick:()=>move(n,0)},'⤒'),(i!==S.q.at||S.q.state==='idle')&&h('button',{type:'button',class:'text add',onclick:()=>queue('remove',{at:i})},'Remove')));
    if(n>=0)li.prepend(grip(v,n));return li};
  const up=S.q.items.slice(S.q.at+1),part=(name,rows,cls,bar)=>rows.length&&h('div',{class:'shelf'},h('h3',{},name),bar,h('ul',{class:'hits'+cls},...rows)),top=$('#view').scrollTop,held=[...document.querySelectorAll('.grip')].indexOf(document.activeElement);
  const parts=[part(S.q.due?'Ready to play':S.q.state==='idle'?'Stopped at':'Now playing',S.q.items[S.q.at]?[line(S.q.items[S.q.at],S.q.at)]:[],''),
    part('Up next',up.map((v,n)=>line(v,S.q.at+1+n)),' up',up.length>1&&orderBar(up)),part('Earlier in the list',S.q.items.slice(0,Math.max(0,S.q.at)).map(line),'')];
  put(S.q.items.length&&saveForm(),
    ...(S.q.items.length?parts:[h('p',{class:'note'},'Nothing in the queue. Play a song from a search and the rest of the list follows it, or press Add on the songs you want.')]),
    K.list.length&&h('div',{class:'shelf saves'},h('h3',{},'Saved queues'),h('ul',{class:'hits'},...K.list.map(savedRow))));
  $('#view').scrollTop=top;if(held>=0)document.querySelectorAll('.grip')[held]?.focus({preventScroll:true});
  if(typing!=null||fresh){const q=$('#qname');if(q){q.focus();if(typing!=null)q.setSelectionRange(typing,typing)}}}

/* ---------- all: one search in every service that is set up, with copies of a song in one row ---------- */
const A={text:'',rows:[],found:{},busy:new Set(),failed:[],fixed:false,at:0,shown:50,sort:'',radio:null};
const plain=t=>t.toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}_]+/gu,'');
const same=v=>plain(v.title.replace(/\s*[(\[](feat|ft|with)\b[^)\]]*[)\]]/gi,''))+'|'+plain(v.artist.split(/,|&| feat\.? | x /i)[0]);
// A turn from each service at a time. Rows that are already there stay where they are.
function merge(rows,lists){const seen=new Map(rows.map(r=>[same(r.versions[0]),r]));
  for(let i=0;lists.some(l=>i<l.length);i++)for(const v of lists.map(l=>l[i]).filter(Boolean)){let r=seen.get(same(v));if(!r){seen.set(same(v),r={versions:[]});rows.push(r)}
    if(!r.versions.some(x=>x.service===v.service)){r.versions.push(v);r.versions.sort((a,b)=>SEEK.indexOf(a.service)-SEEK.indexOf(b.service))}}
  return rows}
function searchAll(text){const ask=SEEK.filter(ready),mine=A.found={};Object.assign(A,{text,rows:[],busy:new Set(ask),failed:[],fixed:false,at:0,shown:50,sort:'',radio:null});channels(text);
  // the quick ones are mixed; after that nothing moves under the pointer, and later finds go below or join their row
  setTimeout(()=>{if(A.found===mine)A.fixed=A.rows.length>0},2000);
  const take=(service,songs)=>{mine[service]=songs;A.rows=merge(A.fixed?A.rows.slice(0,A.shown):[],SEEK.map(x=>mine[x]||[]))},draw=()=>{if(S.svc==='all'&&!S.home)show()};
  for(const service of ask)(async()=>{let d;
    try{d=await post('/search',{service,text});if(A.found!==mine)return;take(service,d.songs)}catch(e){if(A.found===mine)A.failed.push(e.message)}
    if(d?.more&&d.songs.length){draw();try{const all=await post('/search',{service,text,deep:true});if(A.found!==mine)return;if(all.songs.length>d.songs.length)take(service,all.songs)}catch{}}  // the first page is still there
    if(A.found===mine){A.busy.delete(service);draw()}})()}
// Long lists go on by themselves when their end comes near.
// To sort a search, all of its songs are needed.
function further(){const v=$('#view'),near=v.scrollHeight-v.scrollTop-v.clientHeight<1200;if(S.home||pressing)return;
  if(S.svc==='all'){if(near&&A.at===0&&A.rows.length>A.shown){A.shown+=50;show()}return}
  if(!S.all||S.tab==='you'||S.tab==='queue')return;
  const open=S.open.at(-1),what=open?open.what:S.tab==='found'?'search':S.tab,id=open?open.id:what==='search'?S.query:'',d=S.lib[what+id];
  if(d&&(near||d.sort)&&!d.busy&&!d.error&&d.next!=null){lib(what,id,true);show()}}
// SiriusXM has channels instead of songs. They get a tab of their own; the search goes through its guide on this computer.
async function channels(text){if(!ready('siriusxm')){A.radio=null;return}const mine=A.radio={rows:[],busy:true};
  try{mine.rows=(await post('/channels',{text})).channels}catch(e){mine.error=e.message}mine.busy=false;if(A.radio===mine&&S.svc==='all'&&!S.home)show()}
const tune=c=>tryIt(async()=>{pick('siriusxm');toast(`Opening ${c.name} in SiriusXM…`);await post('/channel',{id:c.id})});
function radioPage(){const d=A.radio;put(d.rows.length?h('ul',{class:'hits'},...d.rows.map(c=>h('li',{class:'hit radio'},h('button',{type:'button',class:'song',onclick:()=>tune(c)},cover(c.art,c.name),h('span',{class:'n'},h('b',{},c.name),h('span',{},c.about)),h('span',{class:'al'},c.plays&&`Plays ${c.plays}`),h('time',{},`Ch ${c.number}`)))))
  :h('p',{class:'note',role:d.error?'alert':'status'},d.busy?'Looking through SiriusXM’s channels…':d.error||`No SiriusXM channel goes with “${A.text}”. Try an artist or a kind of music.`),
  d.rows.length&&h('p',{class:'fine'},'A channel opens in SiriusXM, here in Nightdeck.'))}
function everywhere(){const v=$('#view'),names=l=>l.map(x=>BY[x].name).join(', '),not=SEEK.filter(x=>!ready(x)),at=v.scrollTop,held=document.activeElement?.dataset?.k;
  $('#where').textContent=A.text&&A.at!==1?`“${A.text}”`:'All';
  $('#tabs').replaceChildren(...[['Search results',0],[`Queue${S.q.items.length?` (${S.q.items.length})`:''}`,1],...(A.radio?[[`SiriusXM channels${A.radio.rows.length?` (${A.radio.rows.length})`:''}`,2]]:[])].map(([n,i])=>h('button',{type:'button',role:'tab','aria-selected':String(A.at===i),onclick:()=>{A.at=i;show();v.scrollTop=0}},n)));
  if(A.at===1){queuePage();v.scrollTop=at;return}
  if(A.at===2&&A.radio){radioPage();v.scrollTop=at;return}
  put(...[A.text?(A.rows.length?[sortBar(A.sort,`${A.rows.length} songs${A.busy.size?` so far. Still asking ${names([...A.busy])}…`:''}`,k=>{A.sort=k;A.shown=50}),h('p',{class:'how'},h('b',{},'▶'),' plays the song from that service. ',h('b',{},'❚❚'),' stops it. ',h('b',{},'+'),' adds it to the queue without playing it.'),songs(sorted(A.rows,A.sort),A.shown,true)]:!A.busy.size&&h('p',{class:'note'},SEEK.some(ready)?`Nothing found for “${A.text}”.`:'Set up a service first.')):h('p',{class:'note'},`Type a song or artist at the top. It searches ${names(SEEK.filter(ready))||'the services you set up'} at once.`)].flat(),
    A.busy.size&&!A.rows.length&&h('p',{class:'note',role:'status'},`Asking ${names([...A.busy])}…`),...A.failed.map(t=>h('p',{class:'fine',role:'alert'},t)),
    not.length&&h('p',{class:'fine'},'Not searched until set up: ',...not.flatMap((x,i)=>[i?', ':'',link(BY[x].name,()=>pick(x))])));
  v.scrollTop=at;if(held)document.querySelector(`[data-k="${CSS.escape(held)}"]`)?.focus({preventScroll:true})}

function allMusic(){allPage();
  if(ready('applemusic')||S.past.length)$('#tools').prepend(btn('← Back',goBack,false,{title:'The page before this one (Alt+←)',disabled:!S.past.length}),btn('↑ Top',()=>{$('#view').scrollTop=0},false,{title:'Up to the start of the list'}),btn('Home',goHome,false,{title:'To the start of Apple Music'}),btn('Reload',reload,false,{title:'Get this page again'}))}
function allPage(){const tabs=[...Object.entries(LIB),['you','Played lately'],...(S.query?[['found','Search results']]:[]),['queue',`Queue${S.q.items.length?` (${S.q.items.length})`:''}`]];
  $('#where').textContent='Apple Music';
  $('#tabs').replaceChildren(...tabs.map(([id,name])=>h('button',{type:'button',role:'tab','aria-selected':String(S.tab===id),onclick:()=>visit(id)},name)));
  if(LIB[S.tab]||S.tab==='found')return ready('applemusic')||S.tab==='found'?applePage():put(h('ul',{class:'accounts one'},row(BY.applemusic)));
  if(S.tab==='queue')return queuePage();
  suggest();const y=S.you;
  if(y.recent.length)$('#tools').replaceChildren(btn('Forget what I played',()=>tryIt(async()=>{await post('/forget');S.you=null;show()})));
  put(y.rows.length&&h('div',{class:'shelf'},h('h3',{},'Suggested from what you play'),songs(y.rows)),y.recent.length&&h('div',{class:'shelf'},h('h3',{},'Songs you played here'),songs(y.recent)),
    !y.rows.length&&!y.recent.length&&h('p',{class:'note'},y.busy?'One moment…':'Search for a song at the top to start.'))}

/* ---------- accounts: every sign-in on one page ---------- */
const G={ask:null,out:null,error:{},tour:null};  // who we ask "are you in?", who may be signed out, who is next
const redraw=()=>{drawServices();show()};
function row(s){const id=s.id,on=ready(id),ask=G.ask===id,acts=[],extra=[];let line;
  const out=()=>extra.push(link('Sign out',()=>{G.out=id;redraw()}));
  if(ask){line=`Sign in on the ${s.name} window, then come back and press Done. That window then closes.`;acts.push(btn('Done',()=>webDone(id),true),btn('Open it again',()=>openLogin(id)))}
  else if(G.out===id){line=`Sign out and delete the saved ${s.name} sign-in from this computer?`;acts.push(btn('Sign out',()=>signOut(id),true),btn('Keep',()=>{G.out=null;redraw()}))}
  else if(on){line='Ready. Plays right here in Nightdeck';acts.push(btn('Open',()=>pick(id)));extra.push(link('Sign in again',()=>openLogin(id)));out()}
  else{line=s.about;if(s.free)acts.push(btn('No account',()=>webDone(id),false,{title:`Use ${s.name} without signing in`}));acts.push(btn('Sign in',()=>openLogin(id),true));if(S.disk.includes(id)){line='You may still be signed in from last time';out()}}
  return h('li',{'data-row':id,class:[on&&'ready',ask&&'now'].filter(Boolean).join(' '),style:{'--c':s.c}},h('i'),h('div',{class:'who'},h('b',{},s.name),h('span',{},line),G.error[id]&&h('span',{class:'bad',role:'alert'},G.error[id]),extra.length?h('div',{class:'extra'},...extra):null),h('div',{class:'acts'},...acts))}
function accounts(){const left=SERVICES.filter(s=>!ready(s.id)),none=left.length===SERVICES.length;
  $('#where').textContent=none?'Welcome. Let’s connect your music':'Accounts';
  $('#tools').replaceChildren(...(G.tour?[btn('Skip this one',()=>{G.ask=null;G.tour.shift();step()}),btn('Stop',()=>{G.tour=G.ask=null;redraw()})]:left.length>1&&!G.ask?[btn(none?'Set up all six':`Set up the other ${left.length}`,()=>{G.tour=left.map(s=>s.id);step()},true)]:[]));
  put(h('ul',{class:'accounts'},...SERVICES.map(row)),h('p',{class:'fine'},'You type your password on each service’s own page, and your browser keeps the sign-in. Nightdeck never sees either.'));
  if(G.ask)$(`[data-row=${G.ask}]`)?.scrollIntoView({block:'nearest'})}
async function openLogin(id){delete G.error[id];try{know(await post('/web/open',{service:id,login:true}));G.ask=id}catch(e){G.error[id]=e.message;G.tour=null}S.home=true;redraw()}
async function webDone(id){G.ask=null;try{know(await post('/ready',{service:id}));toast(`${BY[id].name} is ready.`);if(BY[id].inside){S.lib={};S.open=[];S.past=[];S.tab='discover'}if(!G.tour)pick(id)}catch(e){G.error[id]=e.message}redraw();if(G.tour?.[0]===id){G.tour.shift();step()}}
async function signOut(id){G.out=null;try{know(await post('/signout',{service:id}));if(BY[id].inside){S.lib={};S.open=[];S.past=[]}web({service:id,open:false});toast(`Signed out of ${BY[id].name}.`)}catch(e){G.error[id]=e.message}redraw()}
function step(){const id=G.tour[0];if(id)return openLogin(id);G.tour=null;toast('All done. Pick a service at the top.');redraw()}
$('#view').addEventListener('scroll',further,{passive:true});
$('#find').addEventListener('submit',e=>{e.preventDefault();const text=$('#q').value.trim();S.home=false;if(S.all)return visit(text?'found':'discover',[],text);S.query=text;if(S.svc==='all'){if(S.query)searchAll(S.query);A.at=0;show();$('#view').scrollTop=0;return}show();if(S.query&&ready(S.svc))paneFind()});

/* ---------- controls ---------- */
const set=(s,icon,label,f)=>{const b=$(s);b.innerHTML=icon;b.setAttribute('aria-label',label);b.title=label;b.onclick=f};
for(const x of['b','f']){set(`#${x}play`,ICON.play,'Play',()=>waiting()?goOn():command('toggle'));set(`#${x}next`,ICON.next,'Next song',()=>command('next'));set(`#${x}prev`,ICON.prev,'Previous song',()=>command('previous'))}
set('#fclose',ICON.down,'Close the big player',()=>full(false));
const jump=d=>{const p=playing();if(p?.seek)command('seek',Math.max(0,Math.min(p.dur-1000,p.pos+d)))};
set('#fback',ICON.back+'<b>15</b>','Back 15 seconds',()=>jump(-15000));set('#ffwd',ICON.fwd+'<b>15</b>','Forward 15 seconds',()=>jump(15000));
$('#now').onclick=$('#big').onclick=()=>full(true);
$('#bseek').oninput=()=>{dragging=$('#bseek').value/1000*(playing()?.dur||0);times()};
const drop=()=>{const at=dragging;if(at==null)return;command('seek',at).finally(()=>setTimeout(()=>{dragging=null;times()},250))};
$('#bseek').onchange=()=>{drop();$('#bseek').blur()};
const fs=$('#fseek'),fat=e=>{const r=fs.getBoundingClientRect();dragging=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*(playing()?.dur||0);times()};
fs.onpointerdown=e=>{if(!playing()?.seek)return;fs.setPointerCapture(e.pointerId);fat(e);fs.onpointermove=fat};fs.onpointerup=fs.onpointercancel=()=>{fs.onpointermove=null;drop()};
// Karaoke, an experiment: Nightdeck turns down what is in the middle of the sound, which is mostly the singer.
const KA={on:false,voice:0,busy:false,timer:0,delay:0,ai:{}};
function karaoke(){$('#fkaraoke').setAttribute('aria-pressed',String(KA.on));$('#fkaraoke').disabled=KA.busy;$('#fvoice').hidden=!KA.on;$('#fvoice input').value=KA.voice;$('#fvoice output').textContent=KA.voice?KA.voice+'%':'Off';
  const a=KA.ai;$('#fai').hidden=!KA.on||REMOTE;$('#fai').textContent=a.doing==='download'?`Downloading… ${a.part}%`:a.doing==='unpack'?'Unpacking…':a.doing?'Testing…':a.use?'AI voice removal: on':a.installed?'AI voice removal: off':'Better voice removal…';if($('#ai').open)drawAi()}
const ai=what=>tryIt(async()=>{Object.assign(KA,await post('/karaoke/ai',{do:what}));karaoke()});
function drawAi(){const a=KA.ai,box=$('#ai'),p=(t,c='')=>h('p',{class:c},t),close=btn('Close',()=>box.close()),was=document.activeElement?.closest?.('#ai')&&document.activeElement.textContent;
  const [say,does]=a.doing?[[p(a.doing==='download'?`Downloading: ${a.part}%. You can close this, it goes on by itself.`:a.doing==='unpack'?'Downloaded. Unpacking it, which takes about half a minute.':'Testing how fast this computer is. This takes a few seconds.'),a.doing==='download'?h('progress',{max:100,value:a.part,'aria-label':'Download'}):h('progress',{'aria-label':'Working'})],[a.doing==='download'&&btn('Stop the download',()=>ai('stop')),close]]
    :a.installed?[[p(a.use?'On. The AI picks out the singer and turns them down.':'Off. Karaoke uses the simple voice removal.'),p('With the AI, pause and skip are heard about a second later while karaoke is on.')],[btn(a.use?'Turn off':'Turn on',()=>ai(a.use?'off':'on'),true),btn('Remove it',()=>ai('remove')),close]]
    :a.no?[[p('A small AI can take out the singer better, but not on this computer.'),p(a.no),p('Karaoke still works with the simple voice removal.')],[close]]
    :[[p('A small, free AI (Spleeter, by Deezer) takes out more of the singer and keeps more of the music. It is optional.'),p('It downloads about 120 MB, takes about 210 MB of disk space, and uses about 250 MB of memory while karaoke is on. Nightdeck then tests if this computer is fast enough.'),p('It runs on this computer. Your music is not recorded or sent anywhere.')],[btn('Download and test',()=>ai('install'),true),btn('Not now',()=>box.close())]];
  if(a.error)say.unshift(p(a.error,'bad'));box.replaceChildren(h('h2',{id:'aititle'},'Better voice removal'),...say,h('div',{class:'does'},...does.filter(Boolean)));
  if(box.open){const b=[...box.querySelectorAll('button')];(b.find(x=>x.textContent===was)||b.at(-1)).focus({focusVisible:false})}}
$('#fai').onclick=()=>{drawAi();$('#ai').showModal()};
$('#fkaraoke').onclick=()=>tryIt(async()=>{KA.busy=true;karaoke();try{Object.assign(KA,await post('/karaoke',{on:!KA.on,voice:KA.voice}));if(KA.on&&!L.open){L.open=true;lyrics()}}finally{KA.busy=false;karaoke();$('#fkaraoke').focus({focusVisible:false})}});
$('#fvoice input').oninput=e=>{KA.voice=+e.target.value;karaoke();clearTimeout(KA.timer);KA.timer=setTimeout(()=>tryIt(()=>post('/karaoke',{on:KA.on,voice:KA.voice})),120)};
addEventListener('resize',()=>{L.hands=1});  // long ago: the line goes back to the middle
// Microphones: phones and USB. The sound never comes here, only levels and settings.
const M={n:0,mics:[],open:new Set,held:false,late:false,timer:0,look:0};
const mic=(what,more={})=>tryIt(async()=>{const d=await post('/mics',{do:what,...more});if(d.mics)micNews(d)});
const micNews=d=>{if(d.n>M.n){Object.assign(M,d);mics()}};
const SOUNDS={Plain:{bass:0,mid:0,treble:0,compress:0,reverb:0,echo:0},Karaoke:{bass:0,mid:1,treble:2,compress:40,reverb:25,echo:0},'Big stage':{bass:1,mid:1,treble:3,compress:50,reverb:55,echo:18},Ballad:{bass:2,mid:0,treble:2,compress:45,reverb:45,echo:8},'Radio DJ':{bass:4,mid:1,treble:3,compress:85,reverb:0,echo:0}};
const KNOBS=[['gate','Noise gate',0,100,'%'],['bass','Bass',-12,12,' dB'],['mid','Middle',-12,12,' dB'],['treble','Treble',-12,12,' dB'],['compress','Even out',0,100,'%'],['reverb','Reverb',0,100,'%'],['echo','Echo',0,100,'%'],['time','Echo time',60,800,' ms']];
const micSet=m=>{clearTimeout(m.timer);m.timer=setTimeout(()=>mic('settings',{key:m.key,settings:m.settings}),60)};
function slide(name,value,low,high,unit,change){const out=h('output',{},value+unit),input=h('input',{type:'range',min:low,max:high,value,oninput:e=>{out.textContent=e.target.value+unit;change(+e.target.value)}});input.value=value;return h('label',{},h('span',{},name),input,out)}
function qrPicture(rows){const n=rows.length+8,s=document.createElementNS('http://www.w3.org/2000/svg','svg'),p=document.createElementNS('http://www.w3.org/2000/svg','path');s.setAttribute('viewBox',`0 0 ${n} ${n}`);s.setAttribute('role','img');s.setAttribute('aria-label','QR code for a phone');s.setAttribute('shape-rendering','crispEdges');
  p.setAttribute('d',rows.map((r,y)=>r.map((v,x)=>v?`M${x+4} ${y+4}h1v1h-1z`:'').join('')).join(''));p.setAttribute('fill','#000');s.append(p);return s}
function micCard(m){const p=(t,c='fine')=>h('p',{class:c},t),t=m.measured,phone=m.kind==='phone',state=phone&&{joined:'connecting…',live:'connected',away:'connection lost, trying again…'}[m.state];
  return h('section',{'data-mic':m.key,'aria-label':m.title},h('div',{class:'line'},h('h3',{},m.title),state?h('span',{class:'fine'},state):!m.here&&h('span',{class:'fine'},'unplugged, comes back by itself'),
      m.on&&btn('Mute',()=>mic('mute',{key:m.key,on:!m.muted}),false,{'aria-pressed':String(m.muted)}),phone?btn('Remove',()=>mic('remove',{key:m.key})):btn(m.on?'Turn off':'Turn on',()=>mic(m.on?'off':'on',{key:m.key}),!m.on)),
    m.error&&p(m.error,'bad'),
    ...(!m.on?[]:[h('div',{class:'level',role:'img','aria-label':'Level'},h('i')),slide('Volume',m.settings.volume,0,200,'%',v=>{m.settings.volume=v;micSet(m)}),slide('Boost',m.settings.boost,0,24,' dB',v=>{m.settings.boost=v;micSet(m)}),
      h('details',{open:M.open.has(m.key),ontoggle:e=>M.open[e.target.open?'add':'delete'](m.key)},h('summary',{},'Sound'),h('div',{class:'line'},...Object.entries(SOUNDS).map(([n,v])=>btn(n,()=>{Object.assign(m.settings,v);micSet(m);mics()},false,{'aria-pressed':String(Object.keys(v).every(k=>m.settings[k]===v[k]))}))),
        ...KNOBS.map(([k,n,a,b,u])=>slide(n,m.settings[k],a,b,u,v=>{m.settings[k]=v;micSet(m)})),h('div',{class:'line'},btn('Stop feedback by itself',()=>{m.settings.guard=!m.settings.guard;micSet(m);mics()},false,{'aria-pressed':String(m.settings.guard)}),m.notches.length>0&&h('span',{class:'fine'},'Holding back a whistle at '+m.notches.map(x=>x+' Hz').join(', ')))),
      h('div',{class:'line'},btn(M.testing===m.key?'Listening…':'Measure the delay',()=>mic('test',{key:m.key}),false,{disabled:!!M.testing,title:'Plays short chirps on your speakers and times how long they take to come back through this microphone'}),h('span',{class:'fine','data-delay':''},t?.ms?`Measured: ${t.ms} ms from microphone to speaker`:'')),
      t?.error&&p(t.error,'bad'),t?.ours!=null&&p(`Of the ${Math.round(t.ms)} ms, about ${t.ours} ms are Nightdeck and the Wi-Fi. The other ${Math.round(t.ms-t.ours)} ms are the phone and the speakers.`+(t.ms-t.ours>90?' That is a lot. If a TV, soundbar or Bluetooth speaker plays the sound, switch it to Game mode or try wired speakers.':''))]))}
// The mixer: a voice each, the music and DJ mode, in the big player and above the player bar while a microphone is on.
const djButton=()=>btn('DJ mode',()=>mic('dj',{on:!M.dj}),false,{'aria-pressed':String(!!M.dj),title:'Turns the music down while someone talks'});
const airButton=()=>btn(M.talk?'On air':'Hold music down',()=>mic('talk',{on:!M.talk}),false,{class:'text air','aria-pressed':String(!!M.talk),title:'Keeps the music down until you press it again (T)'});
const musicSet=v=>{M.music=v;clearTimeout(M.timer);M.timer=setTimeout(()=>mic('music',{value:v}),60)};
function mixer(live){for(const id of ['#fmix','#bmix']){const box=$(id);box.hidden=!live.length;if(box.hidden){box.replaceChildren();continue}const was=box.contains(document.activeElement)&&[document.activeElement.closest('[data-mic]')?.dataset.mic,document.activeElement.textContent];
  const one=(name,v,high,change,label)=>{const out=h('output',{},v+'%'),i=h('input',{type:'range',min:0,max:high,step:5,value:v,'aria-label':label,oninput:e=>{out.textContent=e.target.value+'%';change(+e.target.value)}});return h('label',{},h('span',{title:name},name),i,out)};
  box.replaceChildren(...live.map(m=>h('div',{class:'one','data-mic':m.key},one(m.title,m.settings.volume,200,v=>{m.settings.volume=v;micSet(m)},'Volume of '+m.title),h('div',{class:'level',role:'img','aria-label':'Level'},h('i')),btn(m.muted?'Muted':'Mute',()=>mic('mute',{key:m.key,on:!m.muted}),false,{'aria-pressed':String(m.muted)}))),
    one('Music',M.music,100,musicSet,'Volume of the music'),djButton(),...(M.dj?[airButton()]:[]));
  if(was)[...(was[0]?[...box.querySelectorAll('[data-mic]')].find(x=>x.dataset.mic===was[0])||box:box).querySelectorAll('button')].find(b=>b.textContent===was[1])?.focus({focusVisible:false})}}
function mics(){if(M.held){M.late=true;return}const live=M.mics.filter(m=>m.on&&m.here&&(m.kind!=='phone'||m.state==='live'));mixer(live);$('#fmics').classList.toggle('live',live.length>0);$('#fmics').textContent=live.length>1?`Mic (${live.length})`:'Mic';$('#fmics').setAttribute('aria-label',live.length?`Mic, ${live.length} on`:'Mic');
  const box=$('#mics');M.late=false;if(!box.open)return;
  const p=(t,c='')=>h('p',{class:c},t),was=document.activeElement?.closest?.('#mics')&&[document.activeElement.closest('[data-mic]')?.dataset.mic,document.activeElement.textContent],top=box.scrollTop;
  box.replaceChildren(...[h('h2',{id:'micstitle'},'Microphones'),p(M.no||'Sing over the music. Your voice goes straight to the speakers and is not recorded. Keep the microphone away from them.',M.no?'bad':''),h('br'),
    ...(M.no?[]:[...M.mics.map(micCard),!M.mics.some(m=>m.kind!=='phone')&&h('section',{},p('Plug in a USB microphone and it shows up here by itself.')),
    h('section',{},h('div',{class:'line'},h('h3',{},'Phones as microphones'),btn(M.phones?'Close to phones':'Add a phone',()=>mic('phones',{on:!M.phones}),!M.phones)),M.error&&p(M.error,'bad'),
      M.phones&&(M.code&&M.ready?h('div',{class:'join'},qrPicture(M.code),h('ol',{},h('li',{},'Connect the phone to the same Wi-Fi as this computer.'),h('li',{},'Point its camera at this code and open the link. The code lets one phone in.'),h('li',{},'The phone warns that the page is not private, because the page comes from your own computer. iPhone: Show Details, then visit this website. Android: Advanced, then Proceed.'),h('li',{},'Press Start singing and allow the microphone.')))
        :M.ready?btn('Show a new code',()=>mic('invite')):p('Getting ready…')),
      M.phones&&M.ready&&h('details',{open:M.open.has('mark'),ontoggle:e=>M.open[e.target.open?'add':'delete']('mark')},h('summary',{},'Is it really this computer?'),h('p',{class:'fine'},'The certificate the phone shows should have this SHA-256 fingerprint: ',M.mark))),
    live.length>0&&h('section',{},h('div',{class:'line'},h('h3',{},'DJ mode'),djButton()),p('Talk over songs or between them, like on the radio: the music goes down while someone talks and comes back after. Try the sound “Radio DJ” on your microphone.','fine'),
      ...(M.dj?[slide('Music then',M.low,0,100,'%',v=>{M.low=v;clearTimeout(M.timer);M.timer=setTimeout(()=>mic('low',{value:v}),60)}),slide('Sensitivity',M.sense,0,100,'%',v=>{M.sense=v;clearTimeout(M.timer);M.timer=setTimeout(()=>mic('sense',{value:v}),60)}),p('If the music goes down without anyone talking, lower the sensitivity.','fine')]:[])),
    h('section',{},slide('Music',M.music,0,100,'%',musicSet),
      h('div',{class:'line'},h('label',{style:{display:'flex'}},'Buffer ',h('select',{onchange:e=>mic('buffer',{value:e.target.value})},...[['auto','Automatic'],['fast','Fastest'],['normal','Normal'],['safe','Safe'],['extra','Safest']].map(([v,n])=>h('option',{value:v,selected:(M.auto?'auto':M.buffer)===v},n)))),
        h('span',{class:'fine'},`${M.milliseconds} ms at a time`+(M.xruns?`, ${M.xruns} hiccups so far`:'')+'. Smaller is quicker, larger is steadier.')))]),
    h('div',{class:'does line'},btn('Close',()=>box.close()))].filter(Boolean));
  box.scrollTop=top;if(was){const b=[...(was[0]?[...box.querySelectorAll('[data-mic]')].find(x=>x.dataset.mic===was[0])||box:box).querySelectorAll('button,select,summary')];b.find(x=>x.textContent===was[1])?.focus({focusVisible:false,preventScroll:true})}}
$('#fmics').onclick=()=>{$('#mics').showModal();mics();mic('look');clearInterval(M.look);M.look=setInterval(()=>$('#mics').open?tryIt(()=>post('/mics',{do:'look'})):clearInterval(M.look),8000)};
for(const id of ['#mics','#fmix','#bmix'])$(id).addEventListener('pointerdown',e=>{M.held=e.target.type==='range'});for(const t of ['pointerup','pointercancel'])addEventListener(t,()=>{if(M.held){M.held=false;if(M.late)setTimeout(mics,150)}});
function micLevel({key,level,clipped,stats}){for(const one of document.querySelectorAll('.mixer [data-mic]'))if(one.dataset.mic===key){const l=one.querySelector('.level');l.firstChild.style.width=100*Math.max(0,1+Math.log10(level+1e-6)/2.5)+'%';l.classList.toggle('clip',clipped)}
  const c=[...document.querySelectorAll('#mics [data-mic]')].find(x=>x.dataset.mic===key),bar=c?.querySelector('.level');if(!bar)return;bar.style.setProperty('--w',bar.clientWidth+'px');bar.firstChild.style.width=100*Math.max(0,1+Math.log10(level+1e-6)/2.5)+'%';bar.classList.toggle('clip',clipped);
  const m=M.mics.find(x=>x.key===key),d=c.querySelector('[data-delay]'),s=stats||{};if(!d||!m)return;const now=s.buffer!=null?Math.round((s.rtt||0)/2+s.packet+s.buffer+s.card+s.gulp):0;
  d.textContent=[m.measured?.ms&&`Measured: ${m.measured.ms} ms from microphone to speaker`,now&&s.live&&`Wi-Fi and buffers now: about ${now} ms`+(s.gaps?`, ${s.gaps} gaps`:''),clipped&&'Too loud: move back a little'].filter(Boolean).join(' · ')}
$('#flyrics').onclick=()=>{L.open=!L.open;lyrics();times()};
for(const t of ['wheel','touchmove','keydown','pointerdown'])$('#fwords').addEventListener(t,()=>{L.hands=performance.now()},{passive:true});
function full(on){$('#full').classList.toggle('hidden',!on);document.body.classList.toggle('full',on);lyrics();(on?$('#fplay'):$('#big')).focus({focusVisible:false});lights()}
document.addEventListener('keydown',e=>{if($('#ai').open||$('#mics').open)return;const box=/^(INPUT|SELECT)$/.test(e.target.tagName)&&e.target.type!=='range',btn=e.target.tagName==='BUTTON';if(box||e.ctrlKey||e.altKey||e.metaKey)return;
  if(e.key==='Escape')full(false);else if(e.key===' '&&!btn){e.preventDefault();waiting()?goOn():command('toggle')}else if(e.key==='ArrowLeft'&&e.target.type!=='range')jump(-15000);else if(e.key==='ArrowRight'&&e.target.type!=='range')jump(15000);else if((e.key==='t'||e.key==='T')&&M.dj&&!$('#bmix').hidden)mic('talk',{on:!M.talk});else if(e.key==='/'){e.preventDefault();full(false);$('#q').focus()}});

// Alt+← and the mouse's back button, in Apple Music. A service's own page handles its own.
const canBack=()=>S.all&&!S.home&&!document.body.classList.contains('full');
document.addEventListener('keydown',e=>{if(e.altKey&&e.key==='ArrowLeft'&&canBack()){e.preventDefault();goBack()}});
document.addEventListener('mouseup',e=>{if(e.button===3&&canBack()){e.preventDefault();goBack()}});

/* ---------- the club ---------- */
const FOLLOW=false;  // the lights only float; true lets them glow with the music again, with their button in the big player
document.body.classList.toggle('floatonly',!FOLLOW);
const calm=matchMedia('(prefers-reduced-motion:reduce)');
const banks=[0,1,2].map(()=>h('div',{class:'bank'})),washes=[h('div',{class:'wash w1'}),h('div',{class:'wash w2'})];
(()=>{const L=$('#club'),R=(a,b)=>a+Math.random()*(b-a),cols=['#ffcf7a','#ffb347','#ff6ac1','#c38bff','#fff1c4','#ff8f5a'];
  L.append(h('div',{class:'haze'}),h('div',{class:'haze h2'}));
  for(let i=0;i<40;i++){const z=R(18,140),b=z>90?0:z>50?1:2;banks[b].append(h('div',{class:'orb',style:{left:R(-5,100)+'%',top:R(-5,100)+'%',width:z+'px',height:z+'px','--c':cols[i%cols.length],filter:`blur(${z>80?R(6,14):R(1,5)}px)`,opacity:R(.25,.8),animationDuration:R(14,30)+'s',animationDelay:-R(0,30)+'s'}}))}
  for(let i=0;i<28;i++)banks[2].append(h('div',{class:'spark',style:{left:R(0,100)+'%',top:R(0,60)+'%',animationDelay:-R(0,4)+'s',animationDuration:R(2,5)+'s'}}));
  L.append(...banks,...washes,h('div',{class:'vignette'}),h('div',{class:'shade'}))})();
let react=store.get('react','1')==='1',target=[0,0,0],level=[0,0,0],loop=0,asked=null;
function lights(){const on=FOLLOW&&react&&!calm.matches&&!document.hidden&&!!playing()?.on;$('#flights').textContent=react?'Lights: follow the music':'Lights: drifting';$('#flights').title='Switch how the lights move';
  document.body.classList.toggle('hiddenpage',document.hidden);
  if(on!==asked){asked=on;post('/levels',{on}).catch(()=>{asked=null})}
  if(on&&!loop)loop=requestAnimationFrame(beat);if(!on)target=[0,0,0]}
function beat(){let live=!!asked;
  for(let i=0;i<3;i++){const t=target[i];level[i]+=(t-level[i])*(t>level[i]?.5:.09);if(level[i]>.004)live=true}
  const[b,m,t]=level,base=asked?.5:1;  // dim between beats so a beat has somewhere to go
  banks[0].style.opacity=Math.min(1,base+b*.6);banks[1].style.opacity=Math.min(1,base+m*.6);banks[2].style.opacity=Math.min(1,base+t*.7);
  banks[0].style.transform=`scale(${1+b*.035})`;washes[0].style.opacity=.26+b*.44;washes[1].style.opacity=.26+(b*.6+m*.4)*.44;
  if(live)loop=requestAnimationFrame(beat);else{loop=0;for(const x of[...banks,...washes]){x.style.opacity='';x.style.transform=''}}}
$('#flights').onclick=()=>{react=!react;store.set('react',react?'1':'0');lights()};
document.addEventListener('visibilitychange',lights);calm.addEventListener('change',lights);

/* ---------- other devices ---------- */
let F={on:false,devices:[]};
const farDo=(what,more={})=>tryIt(async()=>farNews(await post('/devices',{do:what,...more})));
const farNews=d=>{F=d;if(d.say)toast(d.say);$('#devices').classList.toggle('live',d.on);farBox()};
function farBox(){const box=$('#far'),p=(t,c='')=>h('p',{class:c},t);if(!box.open)return;const was=box.contains(document.activeElement)&&document.activeElement.textContent;
  box.replaceChildren(...[h('h2',{id:'fartitle'},'Nightdeck on your other devices'),p('Control the music from the browser of a phone, tablet or another computer. The sound still comes from this computer, and Nightdeck has to stay open here.'),h('br'),
    h('section',{},h('div',{class:'line'},h('h3',{},F.on?'On':'Off'),btn(F.on?'Turn off':'Turn on',()=>farDo(F.on?'off':'on'),!F.on)),F.error&&p(F.error,'bad'),p('Only devices you let in can use it, and only on your home network. They can’t reach your accounts and sign-ins.','fine')),
    F.on&&h('section',{},...(F.code?[h('h3',{},'Let in a device'),h('div',{class:'join'},qrPicture(F.picture),h('ol',{},h('li',{},'Connect the device to the same network as this computer.'),h('li',{},'Phone or tablet: point the camera at this code and open the link.'),
        h('li',{},'Computer: open ',h('span',{class:'address'},F.link),' in a browser and type this code: ',h('div',{class:'code'},F.code)),h('li',{},'The browser warns that the page is not private, because it comes from your own computer. Go on anyway (iPhone and Safari: Show Details; others: Advanced).'))),p('The code lets in one device and lasts 10 minutes.','fine')]
      :[h('div',{class:'line'},h('h3',{},'Let in a device'),btn('Show a code',()=>farDo('code'),true))])),
    F.devices.length>0&&h('section',{},h('h3',{},'Devices that may control Nightdeck'),...F.devices.map(d=>h('div',{class:'line'},h('h3',{},d.name),d.here&&h('span',{class:'fine'},HERE.who.includes(d.id)?'connected, plays the music':'connected'),btn('Remove',()=>farDo('remove',{id:d.id}),false,{'aria-label':'Remove '+d.name})))),
    F.on&&h('section',{},h('details',{},h('summary',{},'Is it really this computer?'),h('p',{class:'fine'},'The certificate the device shows should have this SHA-256 fingerprint: ',F.mark))),
    h('div',{class:'does line'},btn('Close',()=>box.close()))].filter(Boolean));
  if(was)([...box.querySelectorAll('button')].find(b=>b.textContent===was)||box.querySelector('button')).focus({focusVisible:false})}
$('#devices').onclick=()=>{$('#far').showModal();farBox()};
// On such a device: the volume of the computer's speakers, and a way to leave.
let loudTimer,loudHeld=0;
const loudShow=v=>{for(const i of document.querySelectorAll('.loud input'))i.value=v};
const loudness=()=>{if(document.hidden||performance.now()-loudHeld<3000)return;post('/volume').then(d=>{loudShow(d.volume);for(const x of document.querySelectorAll('.loud'))x.hidden=false}).catch(()=>{})};
if(REMOTE){$('#fmics').hidden=$('#accounts').hidden=true;const b=$('#devices');b.textContent='Leave';b.title='Take this device off Nightdeck';b.removeAttribute('aria-haspopup');b.onclick=()=>{if(confirm('Leave Nightdeck on this device? You need a new code from the computer to come back.'))post('/leave').then(()=>location.reload()).catch(e=>toast(e.message))};
  for(const i of document.querySelectorAll('.loud input'))i.oninput=()=>{loudHeld=performance.now();loudShow(i.value);clearTimeout(loudTimer);loudTimer=setTimeout(()=>tryIt(()=>post('/volume',{value:+i.value})),80)};
  for(const x of document.querySelectorAll('.loud span'))x.textContent='Computer volume';
  setInterval(loudness,5000);document.addEventListener('visibilitychange',loudness)}

// Where the sound plays: on the computer, on this device, or on both.
const HERE={on:false,going:false,delay:0,ctx:null,node:null,stop:null,awake:null,speakers:true,who:[]};
const THIS=/iPhone/.test(navigator.userAgent)?'This iPhone':/iPad/.test(navigator.userAgent)?'This iPad':/Android|Mobile/.test(navigator.userAgent)?'This phone':'This device';
function sound(){for(const box of document.querySelectorAll('.sound')){const tab=(t,on,f,title)=>btn(t,f,false,{'aria-pressed':String(on),title});
  box.hidden=!REMOTE&&HERE.speakers;
  if(REMOTE)box.replaceChildren(h('span',{},'Sound on'),tab('Computer',HERE.speakers,()=>speakers(!HERE.speakers),'Switches the speakers of the computer on or off, for all its sounds'),tab(HERE.on&&!HERE.going?'Connecting…':THIS,HERE.on,()=>HERE.on?hereOff():hereOn(),'Plays the music here. It comes about half a second later than on the computer'));
  else box.replaceChildren(h('span',{},'The speakers are off. The music plays on another device.'),btn('Turn the speakers on',()=>speakers(true),true))}}
const soundNews=d=>{HERE.speakers=d.speakers;HERE.who=d.listening;sound();if(!REMOTE)farBox()};
const speakers=on=>tryIt(async()=>{if(!on&&REMOTE&&!HERE.on)return toast('Turn on “'+THIS+'” first, or nobody hears the music.');soundNews(await post('/sound',{speakers:on}))});
const stayAwake=async()=>{try{HERE.awake=await navigator.wakeLock?.request('screen')}catch{}};
async function hereOn(){
  if(!window.AudioWorkletNode)return toast('This browser can’t play the sound here. Update it, or try another one.');
  HERE.on=true;sound();
  try{
    try{if(navigator.audioSession)navigator.audioSession.type='playback'}catch{}  // or an iPhone's silent switch would silence it
    if(!HERE.ctx){const c=HERE.ctx=new AudioContext({latencyHint:'playback'});c.resume();await c.audioWorklet.addModule('/listen-sound.js');
      HERE.node=new AudioWorkletNode(c,'play',{numberOfInputs:0,outputChannelCount:[2]});HERE.node.connect(c.destination);
      HERE.node.port.onmessage=({data:d})=>{HERE.delay=(d.store+(c.outputLatency||c.baseLatency||0)+.08)*1000;HERE.gaps=d.gaps;if(d.going!==HERE.going){HERE.going=d.going;sound()}};
      c.onstatechange=()=>{if(HERE.on&&c.state!=='running'&&!document.hidden)c.resume()}}
    await HERE.ctx.resume();stayAwake();hereRun();
  }catch(e){hereOff();toast('The sound did not start here: '+e.message)}}
async function hereRun(){
  if(HERE.stop)return;const stop=HERE.stop=new AbortController();
  while(HERE.on&&HERE.stop===stop){
    try{HERE.node.port.postMessage('clear');const r=await fetch('/listen',{signal:stop.signal,cache:'no-store'});
      if(r.status===409){const e=await r.json().catch(()=>({}));toast(e.error||'The sound can’t play here.');HERE.stop=null;return hereOff()}
      if(!r.ok)throw Error();const from=r.body.getReader();let rest=new Uint8Array(0);
      for(;;){const {done,value}=await from.read();if(done)break;const all=new Uint8Array(rest.length+value.length);all.set(rest);all.set(value,rest.length);const n=all.length-all.length%4;rest=all.slice(n);if(n){const b=all.slice(0,n).buffer;HERE.node.port.postMessage(b,[b])}}
    }catch{}
    if(HERE.on&&HERE.stop===stop)await new Promise(f=>setTimeout(f,1000))}}
async function hereOff(){
  if(!HERE.speakers)try{soundNews(await post('/sound',{speakers:true}))}catch{}
  HERE.on=HERE.going=false;HERE.delay=0;HERE.stop?.abort();HERE.stop=null;HERE.node?.port.postMessage('clear');HERE.ctx?.suspend();HERE.awake?.release?.().catch(()=>{});HERE.awake=null;sound()}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&HERE.on){HERE.ctx?.resume();stayAwake()}});

/* ---------- live updates ---------- */
let ev;const NEWS=[],on=(n,f)=>NEWS.push([n,e=>f(JSON.parse(e.data))]);
function hear(){ev=new EventSource('/events');for(const [n,f] of NEWS)ev.addEventListener(n,f);ev.onerror=()=>{$('#bsub').textContent=REMOTE?'No connection. Is Nightdeck open on the computer?':'Nightdeck stopped. Start it again from the app menu.'}}
function web(w){const id=w.service,was=S.web[id];
  if(!w.open){delete S.web[id];if(S.active===id)S.active=Object.keys(S.web)[0]||''}
  else{S.web[id]={...w,at:performance.now()};if(!S.active||w.status==='Playing'&&was?.status!=='Playing')S.active=id}
  if(!!was!==!!w.open&&(S.home||S.svc===id)||was?.status!==w.status&&S.svc==='all'&&!S.home&&A.at===0)show();paint()}
on('queue',d=>{S.q=d;if(d.note)toast(d.note);if(d.state==='on')S.you=null;if(!S.home&&(S.all?S.tab!=='you':S.svc==='all'))show();paint()});
on('hello',d=>{if(REMOTE&&S.version&&S.version!==d.version)return location.reload();S.version=d.version;if(d.devices)farNews(d.devices);if(REMOTE)loudness();M.n=0;S.q=d.queue;K.list=d.saved_queues;Object.assign(KA,d.karaoke);karaoke();Object.assign(M,d.mics);mics();soundNews(d.sound);asked=null;S.web={};S.active='';shown='';know(d);for(const w of d.web)web(w);if(!S.asked){S.asked=true;if(!REMOTE&&!SERVICES.some(s=>ready(s.id)))S.home=true}show();paint()});
on('web',web);on('mics',micNews);on('devices',farNews);on('sound',soundNews);on('miclevel',micLevel);on('karaoke',d=>{const was=KA.ai.doing;Object.assign(KA,d);karaoke();if(d.say)toast(d.say);else if(was&&!d.ai.doing&&!$('#ai').open&&(d.ai.error||d.ai.installed))toast(d.ai.error||'The AI voice removal is ready.')});on('l',l=>{target=l});
$('#accounts').onclick=()=>{S.home=!S.home;show()};
hear();
if(REMOTE)setInterval(()=>{if(ev.readyState===2)fetch('/').then(async r=>{if(r.ok)(await r.text()).includes('data-remote')?hear():location.reload()}).catch(()=>{})},4000);  // let in again, or not
show();paint();
