'use strict';
(() => {
 const $=id=>document.getElementById(id),rows=[],seen=new Set();
 if(!$('library')||!$('date-picker')||!$('report-detail-panel')||!$('event-panel')||!$('count')){if($('sync'))$('sync').textContent='网页版本已更新，请刷新页面。';return;}
 let view='all',limit=18,current=[],feed=null,feedState='loading',stars=new Set(),dateMode='today',dateBasis='discovered',selectedDate='',selectedReport='',selectedEvent='',coverage=new Map(),collections=null,deepScrolled=false;
 try{const old=JSON.parse(localStorage.getItem('stars')||'[]');if(Array.isArray(old))stars=new Set(old.filter(x=>typeof x==='string'));}catch{}
 const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
 const normalize=s=>String(s??'').replace(/[\s\u3000]+/g,'').toLowerCase();
 const safeURL=url=>{try{const u=new URL(url);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null;}catch{return null;}};
 const aggregate=url=>{try{return /(^|\.)(news\.google\.com|bing\.com)$/.test(new URL(url).hostname)||/google\.com\/search/.test(url);}catch{return true;}};
 const usable=s=>typeof s==='string'&&s.trim()&&!/^(暂无|自动收录|标题导读|标题线索|待核|待补|暂未|无摘要)/.test(s.trim());
 const btn=(text,fn,cls)=>{const b=el('button',text,cls);b.type='button';b.addEventListener('click',fn);return b;};
 const external=(text,url,cls)=>{const a=el('a',text,cls);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a;};
 function add(raw,curated=false,info={}){
  if(!Array.isArray(raw)||raw.length<8||!raw.slice(0,8).every(x=>typeof x==='string'))return;
  const [domain,claim,date,title,summary,idea,source,url]=raw,href=safeURL(url);if(!href||!title.trim()||!source.trim())return;
  if(seen.has(href)){const r=rows.find(r=>r.href===href);if(r?.curated&&!curated){r.info=info;if(info.link_status==='direct_verified'&&!aggregate(href))r.verified=true;}return;}
  seen.add(href);
  const link=curated?(aggregate(href)?'aggregator':'publisher_unverified'):(info.link_status||(aggregate(href)?'aggregator':'unknown'));
  const verified=link==='direct_verified'&&!aggregate(href),editorial=info.summary_status==='reviewed_summary'||info.summary_origin==='editorial';
  rows.push({domain,claim,date,title,summary:(curated||info.summary_status==='source_excerpt'||editorial)&&usable(summary)?summary.trim():null,source,href,key:url,curated,link,verified,info});
 }
 if(typeof FINFIRST_SEED!=='undefined')for(const r of FINFIRST_SEED)add(r,true);
 function validDate(s){if(typeof s!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(s))return false;const d=new Date(s+'T00:00:00Z');return !isNaN(d.getTime())&&d.toISOString().slice(0,10)===s;}
 const day=(n=0)=>new Date(Date.now()+8*3600000-n*86400000).toISOString().slice(0,10);
 const shift=(d,n)=>new Date(Date.parse(d+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
 const pubDate=r=>r.info?.date_status==='confirmed'&&r.info?.date_kind==='publication'&&validDate(r.info?.publication_date)?r.info.publication_date:null;
 function seenAt(r){const i=r.info||{};if(i.first_seen_basis!=='observed')return null;const date=validDate(i.first_seen_date)?i.first_seen_date:null,s=i.first_seen_at;if(typeof s!=='string'||!/T.*(?:Z|[+-]\d\d:\d\d)$/.test(s)){return date?{date,label:date+'（时间未记录）',timed:false}:null;}const n=Date.parse(s);if(!Number.isFinite(n))return date?{date,label:date+'（时间未记录）',timed:false}:null;const t=new Date(n+8*3600000).toISOString().slice(0,16).replace('T',' ');return {date:t.slice(0,10),label:t,timed:true};}
 const seenDate=r=>seenAt(r)?.date||null;
 const basisDate=r=>dateBasis==='discovered'?seenDate(r):pubDate(r),single=()=>['today','yesterday','single'].includes(dateMode);
 function dateMatches(r){const p=basisDate(r);return single()?p===selectedDate:dateMode==='week'?!!p&&p>=day(6)&&p<=day():dateMode==='unknown'?!p:true;}
 const contentType=r=>r.info?.policy_evidence&&['policy_document','policy_explainer','policy_related_report'].includes(r.info.content_type)?r.info.content_type:'case_report';
 const contentLabel=r=>({policy_document:'政策原文',policy_explainer:'政策解读',policy_related_report:'政策相关报道',case_report:'案例报道'})[contentType(r)];
 function collectionFor(r){const id=collections?.by_url?.[r.key]||collections?.by_url?.[r.href];return id?collections.groups.find(g=>g.id===id):null;}
 function collectionEvent(id){const e=eventById(id),g=collections?.by_event?.[id]||collections?.by_event?.[e?.event_id]||id;return collections?.groups?.find(x=>x.id===g)||null;}
 const groupFavorite=g=>!!g&&g.members.some(m=>stars.has(m.url)||stars.has(safeURL(m.url)));
 const favorite=r=>stars.has(r.key)||stars.has(r.href)||groupFavorite(collectionFor(r));
 function collectionRows(g){
  const known=new Map(rows.map(r=>[r.href,r])),rep=known.get(safeURL(g.primary_url));
  if(!rep)return [];
  return g.members.map(m=>{
   const url=safeURL(m.url);if(!url)return null;
   if(known.has(url))return known.get(url);
   // Source-only members retain their own dates; never inherit another report's date.
   const info={date_status:validDate(m.published_date)?'confirmed':'unconfirmed',date_kind:validDate(m.published_date)?'publication':'unknown',publication_date:m.published_date,first_seen_basis:validDate(m.first_seen_date)?'observed':'unknown',first_seen_date:m.first_seen_date,first_seen_at:m.first_seen_at};
   return {...rep,href:url,key:m.url,title:m.title||'公开出处',source:m.source||'来源未知',summary:null,curated:false,verified:m.verified===true,link:m.verified?'direct_verified':aggregate(url)?'aggregator':'publisher_unverified',info,date:m.published_date||m.first_seen_date||'',sourceOnly:true};
  }).filter(Boolean);
 }
 const collectionNote=g=>g.kind==='title_only'?'同标题线索 · 正文及事件关系待核；各条独立保留。':'已核关联 · 官方原文、报道与重复入口分类保留；出处数量不等于独立佐证数量。';
 function collectionSources(g){const container=el('div',null,'collection-sources');container.append(el('p',collectionNote(g),'meta-note'));
  for(const m of g.members){const url=safeURL(m.url);if(!url)continue;
   const div=el('div',null,'related-source');
   const first=validDate(m.first_seen_date)?'收录 '+m.first_seen_date:'收录时间待核';
   div.append(el('small',[m.source,m.label,validDate(m.published_date)?m.published_date+' 发布':'发布日期待核',first].filter(Boolean).join(' · ')),external((m.title||'查看出处')+' ↗',url));container.append(div);
  }return container;
 }
 function canonicalURL(url){const aliases=feed?.aliases||{},u=safeURL(url);return u&&Object.prototype.hasOwnProperty.call(aliases,url)?safeURL(aliases[url])||u:u;}
 function verifiedPublisher(r){const c=coverage.get(r.href)||coverage.get(canonicalURL(r.href)),url=c?.status==='verified'?safeURL(c.source_url):null;return url&&!aggregate(url)?url:r.verified?r.href:null;}
 const readable=r=>!!(verifiedPublisher(r)&&r.summary);
 function matches(r){
  if(view==='curated'&&!r.curated||view==='favorites'&&!favorite(r)||!dateMatches(r))return false;
  const kind=$('kind').value,quality=$('quality').value,domain=$('domain').value,type=$('content-type').value,actual=contentType(r);
  if(domain&&r.domain!==domain)return false;
  if(type==='policy'&&actual==='case_report'||type==='policy_explainer'&&!['policy_explainer','policy_related_report'].includes(actual)||type&&type!=='policy'&&type!=='policy_explainer'&&actual!==type)return false;
  if(kind==='first'&&!/首创|首单|首例|首笔|首个|首家|首次|首批|率先|填补空白/.test(r.claim+' '+r.title)||kind==='pilot'&&!/试点|先行先试/.test(r.claim+' '+r.title))return false;
  if(quality==='verified'&&!readable(r)||quality==='manual'&&!r.curated||quality==='direct'&&!(verifiedPublisher(r)||r.link==='publisher_unverified')||quality==='pending'&&readable(r))return false;
  const q=normalize($('q').value);return !q||normalize([r.title,r.source,r.domain,r.claim,r.summary].join(' ')).includes(q);
 }
 function drawDate(){
  const today=day();
  for(const key of ['today','yesterday','week','all','unknown'])$('date-'+key).setAttribute('aria-pressed',String(dateMode===key));
  $('basis-publication').setAttribute('aria-pressed',String(dateBasis==='publication'));$('basis-discovery').setAttribute('aria-pressed',String(dateBasis==='discovered'));
  $('date-unknown').textContent=dateBasis==='discovered'?'收录未知':'日期待核';
  $('date-picker').value=selectedDate||today;$('date-picker').max=today;$('date-prev').disabled=!single();$('date-next').disabled=!single()||selectedDate>=today;
  const scope=single()?selectedDate:dateMode==='week'?'近7天':dateMode==='unknown'?(dateBasis==='discovered'?'收录未知':'日期待核'):'全部日期';
  $('date-hint').textContent=scope+' · '+(dateBasis==='discovered'?'按首次收录时间查看，不等于当日发布。':'按已确认网页发布日期查看（北京时间）。');
 }
 function updateURL(){
  try{const u=new URL(location.href);u.searchParams.set('date',dateMode==='single'?selectedDate:dateMode);
   const type=$('content-type').value;type?u.searchParams.set('kind',type):u.searchParams.delete('kind');
   dateBasis==='discovered'?u.searchParams.set('by','discovered'):u.searchParams.delete('by');
   selectedReport?u.searchParams.set('report',selectedReport):u.searchParams.delete('report');selectedEvent?u.searchParams.set('event',selectedEvent):u.searchParams.delete('event');history.replaceState(null,'',u.href);
  }catch{}
 }
 function setDate(mode,date=day(),renderNow=true){dateMode=mode;selectedDate=mode==='today'?day():mode==='yesterday'?day(1):validDate(date)&&date<=day()?date:day();limit=18;drawDate();updateURL();if(renderNow)render();}
 function setBasis(b){dateBasis=b==='discovered'?'discovered':'publication';limit=18;drawDate();updateURL();render();}
 function refreshDate(){if(dateMode==='today'||dateMode==='yesterday'){const now=day(dateMode==='today'?0:1);if(now!==selectedDate)setDate(dateMode,now);}}
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshDate();});setInterval(refreshDate,30000);
 function setView(v){view=v;limit=18;for(const k of ['all','curated','favorites'])$('view-'+k).setAttribute('aria-pressed',String(v===k));render();}
 function clearFilters(allDates=false){$('q').value='';for(const id of ['content-type','domain','kind','quality'])$(id).value='';limit=18;if(allDates)setDate('all',day(),false);else updateURL();}
 function starButton(r,g=null){
  g=g||collectionFor(r);const saved=()=>g?groupFavorite(g):favorite(r);
  const b=btn(saved()?'★ 已收藏':'☆ 收藏',()=>{if(saved()){if(g)for(const m of g.members){stars.delete(m.url);stars.delete(safeURL(m.url));}stars.delete(r.key);stars.delete(r.href);}else stars.add(g?.primary_url||r.key);try{localStorage.setItem('stars',JSON.stringify([...stars]));}catch{}render();},'star');b.setAttribute('aria-pressed',String(saved()));b.setAttribute('aria-label','收藏：'+(g?.title||r.title));return b;
 }
 function eventById(id){if(!id||!feed||!Array.isArray(feed.events))return null;const aliases=feed.event_id_aliases||{},visited=new Set();
  while(typeof aliases[id]==='string'&&!visited.has(id)&&visited.size<15){visited.add(id);id=aliases[id];}return feed.events.find(e=>e&&e.event_id===id)||null;}
 function eventFor(r){const index=feed?.report_url_index||{},reports=feed?.reports||{},id=r.info?.report_id||index[r.key]||index[r.href],e=eventById(r.info?.event_id||reports[id]?.event_id);return e?.review_status==='explicit'?e:null;}
 function eventHref(id){const u=new URL(location.pathname,location.href);u.searchParams.set('event',id);u.hash='event-panel';return u.href;}
 function openEvent(id){selectedEvent=id;updateURL();renderEvent();$('event-panel').scrollIntoView({block:'start'});}
 function card(r,g=null,matchedCount=0){
  const source=verifiedPublisher(r),url=source||r.href;
  const box=el('article',null,'case'),top=el('div',null,'card-meta'),meta=el('div',null,'meta-group');
  if(r.claim)meta.append(el('span',r.claim,'case-tag'));
  if(contentType(r)!=='case_report')meta.append(el('span',contentLabel(r),'case-tag'));else if(r.domain)meta.append(el('span',r.domain));
  meta.append(el('span',r.source||'来源未知'),el('span',pubDate(r)?pubDate(r)+' 发布':'发布日期待核','case-date'));
  if(dateBasis==='discovered'){const first=seenAt(r);meta.append(el('span',first?'收录 '+first.label+(first.timed?'（北京时间）':''):'收录时间待核','case-date'));}
  if(g){box.dataset.collectionId=g.id;meta.append(el('span',g.kind==='title_only'?'同标题 · 待核合集':'报道合集','case-tag'));}
  top.append(meta,starButton(r,g));box.append(top);
  const title=el('h3');if(g){const a=el('a',g.title||r.title);a.href=eventHref(g.id);a.addEventListener('click',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;e.preventDefault();const d=box.querySelector('.collection-disclosure');if(d){d.open=!d.open;if(d.open)d.querySelector('summary').focus();}});title.append(a);}else title.append(external(r.title,url));box.append(title);
  box.append(el('p',r.summary||'暂无摘要，查看来源了解详情。',r.summary?'':'meta-note'));
  if(contentType(r)==='policy_document'&&validDate(r.info?.document_date))box.append(el('p','文件落款：'+r.info.document_date+'（非网页发布日期）','meta-note'));
  const bottom=el('div',null,'case-actions');
  bottom.append(external(source?'阅读原文 ↗':aggregate(r.href)?'查看聚合线索 ↗':'查看来源（待核） ↗',url));
  // Keep the original bookmark URL, even if a publisher entrance was verified later.
  if(source&&source!==r.href)bottom.append(external('原报道入口 ↗',r.href));
  const event=eventFor(r);
  if(!g&&event){const a=el('a','相关报道 →');a.href=eventHref(event.event_id);a.addEventListener('click',e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;e.preventDefault();openEvent(event.event_id);});bottom.append(a);}
  box.append(bottom);
  if(g){
   const details=el('details',null,'collection-disclosure'),summary=el('summary','展开 '+g.members.length+' 个出处'+(matchedCount?' · 当前筛选命中 '+matchedCount+' 个':''));
   details.append(summary,collectionSources(g));
   const a=el('a','合集链接 ↗');a.href=eventHref(g.id);bottom.append(a);box.append(details);
  }return box;
 }
 function renderReport(){
  const panel=$('report-detail-panel');panel.replaceChildren();panel.hidden=!selectedReport;if(!selectedReport)return;
  panel.append(el('h3','单篇报道'));
  const canonical=canonicalURL(selectedReport);
  let row=rows.find(r=>r.href===selectedReport||r.href===canonical);
  if(!row){for(const [old,c] of coverage.entries())if(c?.status==='verified'&&safeURL(c.source_url)===selectedReport){row=rows.find(r=>r.href===old);if(row)break;}}
  if(row)panel.append(card(row));else{
   const ri=feed?.report_url_index||{},records=feed?.reports||{},report=records[ri[selectedReport]||ri[canonical]];
   if(report){const url=safeURL(report.url)||selectedReport;panel.append(el('p',[report.source,report.date_status==='confirmed'&&validDate(report.published_date)?report.published_date+' 发布':'发布日期待核'].filter(Boolean).join(' · '),'muted'));const h=el('h3');h.append(external(report.title||'查看报道',url));panel.append(h,external('打开报道来源 ↗',url));}
   else{panel.append(el('p',feedState==='loading'?'正在查找报道…':'此链接暂未匹配报道索引，请回到案例库查看。','muted'));}
  }
  panel.append(btn('关闭',()=>{selectedReport='';updateURL();renderReport();},'linked-close'));
 }
 function renderEvent(){
  const panel=$('event-panel');panel.replaceChildren();panel.hidden=!selectedEvent;if(!selectedEvent)return;
  const e=eventById(selectedEvent),reports=feed?.reports||{},g=collectionEvent(selectedEvent);
  if(g){panel.append(el('h3',g.title||'报道合集'),collectionSources(g));}
  else if(!e||e.review_status!=='explicit'){panel.append(el('h3',e?.title||'相关报道'),el('p',feedState==='loading'?'正在加载…':e?'当前未形成已核合集，保留原报道。':'暂未找到已确认的关联报道。','muted'));
   const r=reports[e?.primary_report_id],url=safeURL(r?.url);if(url)panel.append(external(r.title||'查看原报道',url));
  }
  else {
   panel.append(el('h3',e.title||'相关报道'));
   if(e.scope)panel.append(el('p',String(e.scope)));
   panel.append(el('p','不同来源可能为同一报道的转载。','muted'));
   const urls=new Set();
   for(const id of Array.isArray(e.report_ids)?e.report_ids:[]){
    const r=reports[id],url=safeURL(r?.url);if(!r||!url||r.is_alias||urls.has(url))continue;urls.add(url);
    const item=el('div',null,'related-source');item.append(el('small',[r.source,({official_origin:'官方发布',publisher:'发布者报道',repost:'转载',related:'相关报道',aggregator:'聚合线索'})[r.role],r.date_status==='confirmed'&&validDate(r.published_date)?r.published_date:''].filter(Boolean).join(' · ')),external(r.title||'查看来源',url));panel.append(item);
   }
  }
  if(e){
   for(const relation of (Array.isArray(feed?.event_relations)?feed.event_relations:[]).filter(x=>x?.from===e.event_id||x?.to===e.event_id)){
    const side=relation.from===e.event_id?'to':'from',other=eventById(relation[side]),item=el('div',null,'related-source');item.append(el('small','相关但非同一报道'));
    if(other?.review_status==='explicit'){const a=el('a',other.title||'相关事件');a.href=eventHref(other.event_id);item.append(a);}
    else{const ctx=feed?.context_sources?.[relation[side]],r=ctx||reports[other?.primary_report_id],url=safeURL(r?.url||relation[side+'_url']);if(!url)continue;item.append(external(r?.title||relation[side+'_title']||'公开出处',url));}panel.append(item);
   }
  }
  panel.append(btn('关闭',()=>{selectedEvent='';updateURL();renderEvent();},'linked-close'));
 }
 const topics=['绿色金融','科技金融','数字金融','财政改革','科创债','保险','试点','全国首单'];
 function renderTopics(){const panel=$('topic-list');panel.replaceChildren(...topics.map(topic=>{const b=btn(topic,()=>{$('q').value=normalize($('q').value)===normalize(topic)?'':topic;limit=18;render();},'topic-btn');b.setAttribute('aria-pressed',String(normalize($('q').value)===normalize(topic)));return b;}));}
 function render(){
  $('favorite-count').textContent=new Set(rows.filter(favorite).map(r=>collectionFor(r)?.id||r.href)).size;renderTopics();renderReport();renderEvent();
  const sortRows=(a,b)=>($('sort').value==='curated'?Number(b.curated)-Number(a.curated):0)||(basisDate(b)||'').localeCompare(basisDate(a)||'')||b.date.localeCompare(a.date)||Number(b.curated)-Number(a.curated);
  const raw=rows.filter(matches),cards=new Map(),matchedLinks=new Set(raw.map(r=>r.href));
  for(const r of raw){const g=collectionFor(r);if(!g)cards.set(r.href,{r,g:null,n:1});}
  for(const g of collections?.groups||[]){
   const rr=collectionRows(g).filter(matches);if(!rr.length)continue;
   for(const r of rr)if(!matchedLinks.has(r.href)){raw.push(r);matchedLinks.add(r.href);}
   const primary=rows.find(r=>r.href===safeURL(g.primary_url));
   const representative=rr.find(r=>r.href===safeURL(g.primary_url))||rr.filter(r=>!r.sourceOnly).sort(sortRows)[0]||primary;
   if(representative)cards.set(g.id,{r:representative,g,n:rr.length});
  }
  current=raw.sort(sortRows);
  const shown=[...cards.values()].sort((a,b)=>sortRows(a.r,b.r));
  $('count').textContent='共 '+shown.length+' 张卡 · '+current.length+' 个匹配出处'+(shown.length>limit?' · 已展示 '+limit+' 张':'');
  $('download').disabled=!current.length;
  const list=$('list');list.replaceChildren(...shown.slice(0,limit).map(x=>card(x.r,x.g,x.n)));
  if(!shown.length){const text=feedState==='loading'?'正在加载报道…':feedState==='failed'?'暂未加载到在线报道，稍后可刷新。':'当前日期与条件暂无匹配报道。';
   const box=el('div',text,'empty');if(feedState!=='loading'){box.append(el('br'),btn('清除筛选',()=>{clearFilters();setView('all');}));if(dateMode!=='all')box.append(btn('查看全部日期',()=>{clearFilters(true);setView('all');}));}list.append(box);}
  $('load-more').hidden=shown.length<=limit;
 }
 for(const id of ['q','content-type','domain','kind','quality','sort'])$(id).addEventListener(id==='q'?'input':'change',()=>{limit=18;if(id==='content-type')updateURL();render();});
 for(const v of ['all','curated','favorites'])$('view-'+v).addEventListener('click',()=>setView(v));
 $('favorites-nav').addEventListener('click',()=>{clearFilters(true);setView('favorites');$('library').scrollIntoView({block:'start'});});
 $('basis-publication').addEventListener('click',()=>setBasis('publication'));$('basis-discovery').addEventListener('click',()=>setBasis('discovered'));
 for(const key of ['today','yesterday','week','all','unknown'])$('date-'+key).addEventListener('click',()=>setDate(key));
 $('date-prev').addEventListener('click',()=>setDate('single',shift(selectedDate,-1)));$('date-next').addEventListener('click',()=>setDate('single',shift(selectedDate,1)));
 $('date-picker').addEventListener('change',()=>{if(validDate($('date-picker').value)&&$('date-picker').value<=day())setDate('single',$('date-picker').value);else drawDate();});
 $('date-share').addEventListener('click',async()=>{updateURL();const note=$('share-status'),u=new URL(location.href);if(single())u.searchParams.set('date',selectedDate);note.hidden=false;try{await navigator.clipboard.writeText(u.href);note.textContent='已复制日期链接。';}catch{note.textContent=u.href;}});
 $('load-more').addEventListener('click',()=>{limit+=18;render();});
 $('download').addEventListener('click',()=>{
  const cell=v=>{let t=String(v??'');if(/^\s*[=+\-@\t\r]/.test(t))t="'"+t;return '"'+t.replaceAll('"','""')+'"';};
  const head=['标题','来源','领域','创新口径','确认发布日期','首次收录日期','摘要','发布方已核链接','原索引链接'];
  const all=[head,...current.map(r=>[r.title,r.source,r.domain,r.claim,pubDate(r)||'',seenDate(r)||'',r.summary||'',verifiedPublisher(r)||'',r.href])];
  const a=el('a');const url=URL.createObjectURL(new Blob(['\uFEFF'+all.map(line=>line.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));a.href=url;a.download='首创观察.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });
 const params=new URLSearchParams(location.search),initialDate=params.get('date'),initialKind=params.get('kind');
 dateBasis=params.get('by')==='publication'?'publication':'discovered';selectedReport=safeURL(params.get('report'))||'';selectedEvent=String(params.get('event')||'').slice(0,150);
 if(['policy','policy_document','policy_explainer','case_report'].includes(initialKind))$('content-type').value=initialKind;
 if(['all','week','unknown','today','yesterday'].includes(initialDate))setDate(initialDate,day(),false);else if(validDate(initialDate)&&initialDate<=day())setDate('single',initialDate,false);else setDate('today',day(),false);
 function applyFeed(f,origin){
  if(!f||!Array.isArray(f.rows))throw new Error('Feed schema');feed=f;feedState='loaded';
  if(collections?.source_checked!==f.checked)collections=null;
  const aliases=f.aliases&&typeof f.aliases==='object'?f.aliases:{};
  for(const old of [...stars]){const mapped=Object.prototype.hasOwnProperty.call(aliases,old)?safeURL(aliases[old]):null;if(mapped){stars.delete(old);stars.add(mapped);}}
  try{localStorage.setItem('stars',JSON.stringify([...stars]));}catch{}
  const available=new Set(f.rows.filter(Array.isArray).map(r=>safeURL(r[7])).filter(Boolean));
  const aliasDest=u=>{const dest=Object.prototype.hasOwnProperty.call(aliases,u)?safeURL(aliases[u]):null;return dest&&dest!==safeURL(u)&&available.has(dest)?dest:null;};
  for(let i=rows.length-1;i>=0;i--)if(aliasDest(rows[i].key)){seen.delete(rows[i].href);rows.splice(i,1);}
  for(const row of f.rows)if(Array.isArray(row)&&!aliasDest(row[7]))add(row,false,f.quality?.[row[7]]||{});
  $('sync').textContent='更新：'+(typeof f.checked==='string'?f.checked+'（北京时间）':'时间未记录');
  const failed=['failed','error'].includes(f.scan?.status),partial=['partial','partial_success'].includes(f.scan?.status);
  $('sync-detail').textContent=origin==='cached'?'当前显示站点备份。':failed?'最近更新未完成，仍可查看历史报道。':partial?'部分来源更新未完成。':'';
  render();
  if(!deepScrolled&&(selectedReport||selectedEvent)){deepScrolled=true;$(selectedReport?'report-detail-panel':'event-panel').scrollIntoView({block:'start'});}
 }
 async function fetchJSON(name,consume){async function req(url){const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),6500);try{const res=await fetch(url,{cache:'no-store',signal:ctl.signal});if(!res.ok)throw new Error('HTTP');return await res.json();}finally{clearTimeout(timer);}}
  // Use the Pages deployment artifact as a coherent snapshot; never read the old blog repository.
  try{consume(await req('./'+name),'local');return true;}catch{return false;}
 }
 render();
 async function init(){
  let f=null;
  await Promise.all([
   fetchJSON('feed.json',data=>{f=data;}),
   fetchJSON('collections.json',data=>{if(data?.schema_version===1&&Array.isArray(data.groups)&&data.by_url&&data.by_event)collections=data;}),
   fetchJSON('coverage.json',data=>{if(!data||data.schema_version!==1||!data.records||typeof data.records!=='object')return;for(const [k,c] of Object.entries(data.records)){const u=safeURL(k);if(u&&c&&typeof c==='object')coverage.set(u,c);}})
  ]);
  if(!f)return false;applyFeed(f,'local');return true;
 }
 init().then(ok=>{if(!ok){feedState='failed';$('sync').textContent='在线更新暂不可用';$('sync-detail').textContent='保留已有精选资料，或查看日报。';render();}});
})();
