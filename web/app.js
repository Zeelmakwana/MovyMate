'use strict';
const $ = id => document.getElementById(id);
const draw = {
  chat:'<path d="M20 14a4 4 0 0 1-4 4H9l-6 4V7a4 4 0 0 1 4-4h9a4 4 0 0 1 4 4v7Z"/><path d="m11.5 6.5 1.1 3 3 1.1-3 1.1-1.1 3-1.1-3-3-1.1 3-1.1z"/>',
  compass:'<circle cx="12" cy="12" r="9.5"/><path d="m16 8-2 6-6 2 2-6z"/>',
  bookmark:'<path d="M6 4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4-6 4z"/>',
  sparkles:'<path d="m10 4 2.4 6.6L19 13l-6.6 2.4L10 22l-2.4-6.6L1 13l6.6-2.4zM19 2v6m-3-3h6"/>',
  down:'<path d="m6 9 6 6 6-6"/>', right:'<path d="m9 6 6 6-6 6"/>',
  left:'<path d="m15 6-6 6 6 6"/>',arrow:'<path d="M3 12h18m-7-7 7 7-7 7"/>',
  search:'<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
  globe:'<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4" ry="9.5"/><path d="M2.5 12h19"/>',
  layers:'<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
  sort:'<path d="M7 3v18m-4-4 4 4 4-4M17 21V3m-4 4 4-4 4 4"/>',
  database:'<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0"/>',
  star:'<path d="m12 2 3 6.7 7.3.9-5.4 5 1.5 7.2-6.4-3.6-6.4 3.6 1.5-7.2-5.4-5L9 8.7z"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>'
};
const icon = key => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${draw[key]}</svg>`;
document.querySelectorAll('[data-icon]').forEach(n=>n.outerHTML=icon(n.dataset.icon));
const escapeHTML = v => String(v ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const e = escapeHTML;
const number = n => n.toLocaleString('en-IN');
const dateText = stamp => new Date(stamp).toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'});
const compact = new Intl.NumberFormat('en',{notation:'compact', maximumFractionDigits:1});
const json = async path => {
  const res = await fetch(path);
  if (!res.ok) throw new Error((await res.json().catch(()=>({}))).detail || 'Catalog unavailable');
  return res.json();
};
const options = (list, name) => (name ? '<option value="">'+name+'</option>':'') +
  list.map(s=>'<option>'+e(s)+'</option>').join('');
const fact = (key, text) => text ? `<div class="fact"><span>${e(key)}</span><span>${text}</span></div>` : '';
const link = (url, name) => /^https?:\/\//i.test(url) ?
  `<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(name)} ↗</a>` : e(name);
let tab='explore', page=1, catalog, timer, toastTimer, request=0, detailRequest=0, saved;
try {saved=new Set(JSON.parse(localStorage.getItem('cine.saved')||'[]'))} catch {saved=new Set()}
$('savedCount').textContent=saved.size;
function toast(msg){
  clearTimeout(toastTimer);$('toast').textContent=msg;$('toast').hidden=false;
  toastTimer=setTimeout(()=>$('toast').hidden=true,2400);
}
function toggle(mid){
  const remove=saved.has(mid);
  if(!remove && saved.size>=250) return toast('Watchlist holds up to 250 films');
  remove ? saved.delete(mid) : saved.add(mid);
  try {localStorage.setItem('cine.saved',JSON.stringify([...saved]))} catch {toast('Saved only for this session')}
  $('savedCount').textContent=saved.size;
  document.querySelectorAll('[data-save]').forEach(b=>{
    if(b.dataset.save!==mid)return;
    b.classList.toggle('on',!remove);
    b.setAttribute('aria-pressed',String(!remove));
    if(b.classList.contains('solid'))b.innerHTML=icon('bookmark')+(remove?'Save to watchlist':'Remove from watchlist');
  });
  if(tab==='saved')load(1);
  if(!$('modal').open)toast(remove?'Removed from watchlist':'Added to watchlist');
}
function fresh(data){
  const age=Math.floor((Date.now()-Date.parse(data.version))/60000);
  const job=data.update;
  const running=job.state==='running', failed=job.state==='failed';
  const stuck=running && Date.now()-Date.parse(job.at)>7200000;
  const overdue=age>30*60;
  $('dot').classList.toggle('warn',failed || stuck || overdue || Boolean(job.warning));
  const ago=age<1?'just now':age<60?age+'m ago':age<1440?Math.floor(age/60)+'h ago':Math.floor(age/1440)+'d ago';
  $('updated').textContent=stuck?'Update overdue':running?'Checking sources':failed?'Update failed':'Updated '+ago;
  const note=stuck?'The last check did not finish. Check the sync log.':failed?
    (job.stage==='export'?'CSV export failed. Close any open exports and rerun the update.':'Refresh failed. Showing the last successful snapshot.'):
    job.warning || (overdue?'Showing the last snapshot from '+dateText(data.version)+'.':'');
  $('notice').hidden=!note;$('notice').textContent=note;
}
async function initialize(){
  const prior=catalog;
  catalog=await json('/api/catalog');
  for(const [id,values,title] of [['language',catalog.languages,'All languages'],['genre',catalog.genres,'All genres'],
      ['favorite',catalog.genres,'Choose a genre']]){
    const old=$(id).value;
    $(id).innerHTML=options(values,title); if(values.includes(old))$(id).value=old;
  }
  const years=Array.from({length:catalog.latest-catalog.earliest+1},(_,i)=>catalog.latest-i);
  for(const field of ['first','last']){
    const old=Number($(field).value);
    $(field).innerHTML=options(years);
    $(field).value=prior && old!==prior[field==='first'?'earliest':'latest'] && years.includes(old)?
        old:catalog[field==='first'?'earliest':'latest'];
  }
  $('yearcuts').innerHTML=[catalog.latest-1,2020,2010].map(y=>`<button type="button" data-year="${y}">${y===catalog.latest-1?y:y+'s'}</button>`).join('');
  $('kicker').textContent=number(catalog.total)+' films · '+catalog.earliest+' – '+catalog.latest;
  fresh(catalog);
  if(tab==='ask'){
    $('kicker').textContent='Local AI · Catalog answers';
    if(prior && prior.version!==catalog.version)askIntro();
  }else await load(page);
}
function showError(error){
  $('notice').hidden=false;$('notice').textContent=error.message || 'Unable to reach the local catalog.';
  $('updated').textContent='Check connection';$('dot').classList.add('warn');
}
const taste = {favorite:[], director:[], actor:[]};
function renderChoices(){
  $('chosen').innerHTML=Object.entries(taste).map(([field,list])=>list.map((value,i)=>
    `<button data-key="${field}" data-index="${i}" aria-label="Remove ${e(value)}">${e(value)} ${icon('close')}</button>`).join('')).join('');
}
function addChoice(id){
  const value=$(id).value.trim(),list=taste[id];
  if(!value)return;
  if(!list.includes(value)){
    if(list.length>=5)return toast('Choose up to five per category');
    list.push(value);
  }
  $(id).value='';
  renderChoices();
}
function searchTaste(){
  for(const id of Object.keys(taste))addChoice(id);
  load();
}
function filters(){
  const p = new URLSearchParams();
  for (const id of ['language','genre','first','last','order']){
    if($(id).value && !(id==='genre' && tab==='picks')) p.set(id,$(id).value);
  }
  const q=$('search').value.trim();
  if(q)p.set('q',q);
  if($('hindi').checked)p.set('hindi','true');
  if(tab==='saved')p.set('saved',[...saved].join(','));
  if(tab==='picks'){
    for(const [id,list] of Object.entries(taste)){
      for(const v of list)p.append(id==='favorite'?'preferences':id,v);
    }
  }
  return p;
}
const rating = r=> r.rating!=null? `<span class="stars">${icon('star')}${r.rating.toFixed(1)}</span>`:'—';
function film(r,i){
  const g=r.genre.split(', ').filter(Boolean);
  const labels=g.slice(0,2).map(t=>`<span class="tag">${e(t)}</span>`).join('');
  const mid=e(r.id), name=e(r.movie_name), kept=saved.has(r.id);
  const mobile=[r.year,r.languages,g[0]].filter(Boolean).join(' · ');
  return `<div class="film entry">
  <div class="rank">${String(i).padStart(2,'0')}</div>
  <div><button class="title ell" data-film="${mid}" title="${name}">${name}</button>
    <span class="mobile">${e(mobile)}</span>
    <span class="ell sub ${r.reasons?'why':''}">${e(r.reasons?'Matches '+r.reasons.join(' · '):r.director || 'Director unknown')}</span></div>
  <div class="year">${r.year}${r.status?'<span class="sub">Upcoming</span>':''}</div>
  <div class="language ell" title="${e(r.languages)}">${e(r.languages||'Unknown')}</div>
  <div class="tags" title="${e(r.genre)}">${labels||'—'}</div>
  <div>${rating(r)}${r.votes?'<span class="sub">'+compact.format(r.votes)+' votes</span>':''}</div>
  <button class="save ${kept?'on':''}" data-save="${mid}" aria-label="Watchlist · ${name}" aria-pressed="${kept}">${icon('bookmark')}</button></div>`;
}
function empty(title,desc){
  $('empty').innerHTML=`<h2>${e(title)}</h2><p>${e(desc)}</p>`;$('empty').hidden=false;$('board').hidden=true;$('pages').hidden=true;
}
async function load(next=1,scroll=false){
  if(!catalog || tab==='ask')return;
  const n=++request;page=next;clearTimeout(timer);
  const p=filters();p.set('page',page);
  const years=+p.get('first')!==catalog.earliest || +p.get('last')!==catalog.latest;
  $('yearText').textContent=years?(p.get('first')===p.get('last')?p.get('first'):p.get('first')+' – '+p.get('last')):'All years';
  for(const id of ['language','genre'])$(id).parentNode.classList.toggle('selected',!!p.get(id));
  $('years').classList.toggle('selected',years);
  const picks=['preferences','actor','director'].some(k=>p.has(k));
  $('clear').hidden=!years && !picks && !['q','language','genre','hindi'].some(k=>p.has(k));
  $('order').parentElement.hidden=picks;
  $('order').parentElement.classList.toggle('wide',p.get('order')==='rating');
  $('resultTitle').textContent=tab==='saved'?'Watchlist':tab==='picks'?'Your matches':p.has('q')?'Search results':'Explore films';
  if(tab==='picks' && !picks){
    $('total').textContent='';return empty('What do you like?', 'Select a preference above for recommendations.');
  }
  if(tab==='saved' && !saved.size){
    $('total').textContent='';return empty('Your watchlist is empty','Use the bookmark beside a film to save it on this device.');
  }
  $('total').textContent='Searching…';
  try {
    const data=await json('/api/movies?'+p);
    if(n!==request)return;
    if(data.total && !data.items.length)return load(1);
    $('total').textContent=number(data.total)+(data.total===1?' film':' films');
    if(!data.total)return empty('No matches found',picks?'Choose a name from the suggestions or broaden your filters.':'Check the spelling or clear a filter.');
    $('board').hidden=false;$('empty').hidden=true;
    $('items').innerHTML=data.items.map((r,i)=>film(r,(page-1)*data.size+i+1)).join('');
    const pages=Math.ceil(data.total/data.size);
    $('pages').hidden=pages<=1;$('prev').disabled=page===1;$('next').disabled=page>=pages;
    $('page').textContent='Page '+number(page)+' of '+number(pages);
    if(scroll)$('resultTitle').scrollIntoView({block:'start'});
  }catch(err){if(n===request){$('total').textContent='';empty('Catalog unavailable',err.message)}}
}
function show(html){
  $('content').innerHTML=html;
  if(!$('modal').open)$('modal').showModal();
  $('modal').scrollTop=0;
}
async function openFilm(id){
  const n=++detailRequest;
  show('<p>Loading film…</p>');
  try{
    const r=await json('/api/film/'+encodeURIComponent(id));
    if(n!==detailRequest||!$('modal').open)return;
    const kept=saved.has(id);
    const aliases=r.titles.filter(t=>t!==r.movie_name).join(' · ');
    const sources=r.sources.map(s=>fact(s.source,link(s.url,s.names[0]||s.source_id)+(s.year?' · '+s.year:''))).join('');
    const audio=r.audio.map(s=>fact(s.kind,link(s.url,s.edition_id))).join('');
    show(`<div class="over">Title &amp; year matched · ${r.source_count} sources</div>
      <h2 id="dialogTitle">${e(r.movie_name)}</h2>
      <div class="meta"><b>${r.year} ${e(r.status)}</b>${r.runtime?'<span>'+r.runtime+' min</span>':''}
      ${r.rating?'<span>'+rating(r)+' IMDb · '+number(r.votes)+' votes</span>':''}</div>
      <div class="film-actions">
        <button class="solid" data-save="${e(id)}" aria-pressed="${kept}">${icon('bookmark')}${kept?'Remove from watchlist':'Save to watchlist'}</button>
        ${r.genre || r.overview ? '<button id="similar">'+icon('sparkles')+'Find similar</button>':''}
      </div>
      <p>${e(r.overview)}</p>
      ${fact('Also known as',e(aliases))}${fact('Director',e(r.director))}${fact('Languages',e(r.languages)||'Unknown')}
      ${fact('Genres',e(r.genre))}${fact('Countries',e(r.countries))}${fact('Cast',e(r.cast))}
      <h3>Hindi audio</h3>${audio||'<p class="small">No documented Hindi audio in these sources.</p>'}
      <h3>Source records</h3>
      <p class="small">Title and year agree across ${e(r.confirmed_by)}. Other details may come from one source. Audio evidence does not guarantee current streaming availability.</p>
      ${sources}`);
    if($('similar'))$('similar').onclick=()=>{
      $('modal').close();
      changeTab('ask');
      $('question').value=`Movies like ${r.movie_name} (${r.year})`;
      window.scrollTo(0,0);
      sendQuestion();
    };
  }catch(err){show('<p>'+e(err.message)+'</p>')}
}
function dataPanel(){
  if(!catalog)return;
  ++detailRequest;
  const feeds=catalog.feeds.map(f=>fact(f.name,dateText(f.fetched_utc))).join('');
  const records=catalog.review.map(r=>fact(r.reason,number(r.n))).join('');
  show(`<div class="over">Personal catalog</div><h2 id="dialogTitle">Data &amp; exports</h2>
    <p>Published ${dateText(catalog.version)}. The daily check can be skipped when this computer is unavailable. Sources publish on their own schedules.</p>
    ${fact('Verified films',number(catalog.total))}${fact('3+ sources',number(catalog.triple))}${fact('Hindi evidence',number(catalog.hindi))}
    <details><summary>Check for new data now</summary>
    <p class="small">A manual check contacts all sources. It may download several hundred MB and take a few minutes. You can keep browsing.</p>
    <button id="refresh" class="solid" ${catalog.update.state==='running'?'disabled':''}>Refresh sources</button>
    <p id="jobState" role="status"></p></details>
    <h3>Download CSV</h3>
    ${['movies','legacy','coverage'].map((key,i)=>fact(['Full catalog','IMDb IDs only','Coverage'][i],'<a download href="/download/'+key+'">'+['All fields','Original column layout','Year and language'][i]+' ↓</a>')).join('')}
    <details id="coverage"><summary>Explore coverage by year</summary>
      <select aria-label="Coverage year" id="byYear">${options([...new Set(catalog.coverage.map(r=>r[0]))])}</select>
      <div id="matrix"></div><p class="small">A multilingual title appears in each of its listed languages.</p>
    </details>
    <h3>Source files last downloaded</h3>${feeds}
    <p class="small">India-origin films and films with Hindi evidence from 1951 onward. At least two providers must agree on a title and year. Each field may have different coverage. Release dates may change.</p>
    <details><summary>Excluded and unresolved source rows</summary>${records}</details>
    <h3>Credits</h3>
    <p class="small">Information courtesy of ${link('https://www.imdb.com/','IMDb')}. Used with permission. For individual personal use only. ${link('https://data.imdb.com/non-commercial-datasets/','IMDb datasets')} · ${link('https://www.wikidata.org/wiki/Wikidata:Licensing','Wikidata')} · ${link('https://indiancine.ma/copyrights','Indiancine.ma')} · ${link('https://cbfc.watch/about','CBFC Watch')} · ${link('https://opendatacommons.org/licenses/odbl/1-0/','ODbL')}.</p>
    <p class="small">Optional TMDB integration uses the TMDB API but is not endorsed or certified by TMDB.</p>`);
  $('refresh').onclick=refreshSources;
  $('byYear').value=Math.min(catalog.latest,new Date().getFullYear());
  $('byYear').onchange=coverage;coverage();
}
async function refreshSources(){
  const b=$('refresh'),msg=$('jobState');
  b.disabled=true;
  try{
    const res=await fetch('/api/refresh',{method:'POST',headers:{'X-MovyMate':'refresh'}});
    const data=await res.json();
    msg.textContent=res.ok?'Update started. The catalog will reload when it finishes.':data.detail;
    if(res.ok)setTimeout(check,2500);else b.disabled=false;
  }catch{msg.textContent='Could not start the update.';b.disabled=false}
}
function coverage(){
  const rows=catalog.coverage.filter(r=>r[0]===+$('byYear').value);
  $('matrix').innerHTML='<table><thead><tr><th>Language</th><th>Films</th><th>Hindi audio</th></tr></thead><tbody>'+
    rows.map(r=>`<tr><td>${e(r[1])}</td><td>${number(r[2])}</td><td>${number(r[3])}</td></tr>`).join('')+'</tbody></table>';
  $('matrix').scrollTop=0;
}
function reset(){
  for(const field of Object.keys(taste))taste[field]=[];
  renderChoices();
  for(const id of ['search','language','genre','favorite','director','actor'])$(id).value='';
  $('hindi').checked=false;$('order').value='popular';
  if(catalog){$('first').value=catalog.earliest;$('last').value=catalog.latest}
  load();
}
function askIntro(){
  ++request;
  $('askSubmit').disabled=false;
  $('answer').innerHTML='<div class="intro"><h2>What would you like to watch?</h2><p>Ask in English, Hinglish, हिंदी or ગુજરાતી. Try a title, genre, rating or a story idea.</p><small>Answers use your local catalog. Story search covers films with a recorded plot.</small></div>';
  document.querySelector('.results').hidden=true;
}
async function sendQuestion(){
  const question=$('question').value.trim();
  if(!question || $('askSubmit').disabled)return;
  const n=++request;
  $('askSubmit').disabled=true;
  $('answer').innerHTML='<p class="thinking">Looking through your catalog…</p>';
  document.querySelector('.results').hidden=true;
  try{
    const res=await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question})});
    if(!res.ok)throw Error('Search unavailable. Check the catalog and try again.');
    const data=await res.json();
    if(n!==request)return;
    const lead=data.items.find(f=>f.id===data.focus);
    const proof=lead?lead.sources.map(r=>link(r.url,r.source)).join(' · '):'';
    $('answer').innerHTML=`<div class="reply"><div class="over">${e(data.mode)}</div>
      <p>${e(data.answer)}</p>
      ${data.filters.length?'<div class="answer-tags">'+data.filters.map(s=>'<span class="tag">'+e(s)+'</span>').join('')+'</div>':''}
      ${lead?'<div class="answer-links"><button data-film="'+e(lead.id)+'">Film details '+icon('right')+'</button><span>'+(proof?'Title &amp; year · '+proof:'')+'</span></div>':''}</div>`;
    if(data.items.length){
      document.querySelector('.results').hidden=false;
      $('board').hidden=false;$('pages').hidden=true;$('empty').hidden=true;
      $('total').textContent='';$('resultTitle').textContent=data.items.length===1?'Film details':'Catalog matches';
      $('items').innerHTML=data.items.map((r,i)=>film(r,i+1)).join('');
    }
  }catch(err){if(n===request)$('answer').textContent=err.message}
  finally{if(n===request)$('askSubmit').disabled=false}
}
$('askForm').onsubmit=event=>{event.preventDefault();sendQuestion()};
document.querySelectorAll('.examples button').forEach(btn=>btn.onclick=()=>{
  if($('askSubmit').disabled)return;
  $('question').value=btn.textContent;sendQuestion();
});
function changeTab(next){
  ++request;clearTimeout(timer);tab=next;
  const asking=tab==='ask';
  if(asking || location.hash==='#ask'){
    history.replaceState(null,'',location.pathname+location.search+(asking?'#ask':''));
  }
  $('askForm').hidden=!asking;$('assistant').hidden=!asking;
  $('search').parentElement.hidden=asking;
  document.querySelector('.tools').hidden=asking;
  document.querySelector('.results').hidden=asking;
  $('order').parentElement.hidden=asking;
  if(catalog)$('kicker').textContent=asking?'Local AI · Catalog answers':number(catalog.total)+' films · '+catalog.earliest+' – '+catalog.latest;
  document.querySelectorAll('[data-tab]').forEach(b=>{
    b.classList.toggle('active',b.dataset.tab===tab);
    if(b.dataset.tab===tab)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  });
  $('heading').innerHTML=({explore:'Find your next <em>film.</em>',ask:'Ask <em>MovyMate.</em>',saved:'Your <em>watchlist.</em>',picks:'Made for <em>you.</em>'})[tab];
  $('taste').hidden=tab!=='picks';$('genreFilter').hidden=tab==='picks';
  if(asking){askIntro();$('question').focus();return}
  reset();
}
function range(open){
  $('range').hidden=!open;
  $('years').setAttribute('aria-expanded',String(open));
}
$('years').onclick=()=>range($('range').hidden);
$('range').onsubmit=evt=>{
  evt.preventDefault();
  if(+$('first').value>+$('last').value)[$('first').value,$('last').value]=[$('last').value,$('first').value];
  range(false);load();
};
document.addEventListener('click', evt=>{
  if(!evt.target.closest('.yearbox'))range(false);
  const btn=evt.target.closest('button'); if(!btn)return;
  const d=btn.dataset;
  if(d.key){taste[d.key].splice(Number(d.index),1);renderChoices();load()}
  if(d.save)toggle(d.save);
  if(d.tab)changeTab(d.tab);
  if(d.film)openFilm(d.film);
  if(d.year){
    $('first').value=d.year;$('last').value=Math.min(catalog.latest,+d.year+(+d.year===catalog.latest-1?0:9));
    range(false);load();
  }
});
document.addEventListener('keydown',evt=>{
  if(evt.key==='Escape')range(false);
  if(evt.key==='/'&&!$('modal').open&&!/INPUT|SELECT/.test(evt.target.tagName)){
    evt.preventDefault();$(tab==='ask'?'question':'search').focus();
  }
});
$('search').oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>load(),220)};
for(const id of ['language','genre','hindi','order'])$(id).onchange=()=>load();
$('favorite').onchange=()=>{addChoice('favorite');load()};
for(const id of ['director','actor']){
  let debounce;
  $(id).oninput=()=>{
    clearTimeout(debounce);
    const query=$(id).value.trim();
    if(!query){$(id+'s').innerHTML='';return load()}
    debounce=setTimeout(async()=>{
      try {
        const names=await json('/api/people?role='+(id==='actor'?'cast':'director')+'&q='+encodeURIComponent(query));
        if(query!==$(id).value.trim())return;
        $(id+'s').innerHTML=options(names);
        if(names.includes(query)){addChoice(id);load()}
      }catch(err){showError(err)}
    },250);
  };
  $(id).onkeydown=evt=>{if(evt.key==='Enter')searchTaste()};
}
$('find').onclick=searchTaste;$('clear').onclick=reset;
$('next').onclick=()=>load(page+1,true);$('prev').onclick=()=>load(page-1,true);
$('health').onclick=$('sources').onclick=$('data').onclick=dataPanel;
$('close').onclick=()=>$('modal').close();
$('modal').onclick=evt=>{if(evt.target===$('modal'))$('modal').close()};
async function check(){
  if(document.hidden)return;
  try{
    const data=await json('/api/status');
    if(!catalog||catalog.version!==data.version){
      await initialize();
      if($('modal').open && $('byYear'))dataPanel();
    }else{catalog.update=data.update;fresh(catalog)}
    if($('refresh') && data.update.state==='running')$('refresh').disabled=true;
    if($('jobState') && data.update.state==='failed')$('jobState').textContent='Update failed. See the data log for details.'
  }catch(err){showError(err)}
}
if(location.hash==='#ask')changeTab('ask');
initialize().catch(showError);
setInterval(check,60000);
document.addEventListener('visibilitychange',check);
