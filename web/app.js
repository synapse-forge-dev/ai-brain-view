// Live requests come from /events. Only /ask supplies the conversation shown
// here. The six subjects are keyword guesses, not model internals.
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const box = $('#say'), form = $('#say form'), input = form.querySelector('input');
  const src = $('.src'), note = $('.n'), chat = $('#chat'), card = $('.savings');
  const about = $('#about'), reader = $('#reader'), expand = $('#expand');
  const send = $('form button[type="submit"]');
  const checkOverflow = () => {
    if (!reader.open) expand.hidden = chat.scrollHeight <= chat.clientHeight + 1;
  };
  new ResizeObserver(checkOverflow).observe(chat);
  expand.onclick = () => {
    reader.append(chat);
    reader.showModal();
    chat.scrollTop = chat.scrollHeight;
  };
  $('#reader button').onclick = () => reader.close();
  reader.onclose = () => {
    form.before(chat);
    chat.scrollTop = chat.scrollHeight;
    checkOverflow();
  };
  $('.info').onclick = () => about.showModal();
  $('#about button').onclick = () => about.close();

  const subjects = [
    ['memory', 'Knowledge', 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14'],
    ['logic', 'Reasoning', 'M8 7h6m-2-3 3 3-3 3m-2 7h6m-5-3-3 3 3 3M4 10v4m16-4v4M7 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0m16 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0'],
    ['language', 'Language', 'M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 4ZM8 8h8m-8 4h5'],
    ['security', 'Planning', 'M6 5H4a1 1 0 0 0-1 1v14q0 1 1 1h16q1 0 1-1V6q0-1-1-1h-2M8 3h8v4H8ZM8 14l3 3 5-6'],
    ['creative', 'Code', 'm7 7-5 5 5 5m10-10 5 5-5 5m-3-13-4 16'],
    ['emotion', 'Creativity', 'M10 3q.8 9 9 10-8.2 1-9 9-.8-8-9-9 8.2-1 9-10Zm9-2v6m-3-3h6']
  ];
  const names = {}, place = {}, rows = {}, pool = {};
  for (const [lobe, name, icon] of subjects) {
    names[lobe] = name;
    place[name.toLowerCase()] = lobe;
    pool[lobe] = [];
    const row = document.createElement('div');
    row.className = 'region';
    row.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+icon+'"/></svg>'+name+
      '<svg aria-hidden="true" class="trace" viewBox="0 0 148 40" preserveAspectRatio="none">'+
      '<line x1="0" y1="20" x2="145" y2="20"/><path/><circle cx="145" cy="20" r="2.4"/></svg>';
    $('#regions').append(row);
    rows[lobe] = { row, trace: row.querySelector('.trace path'), samples: [] };
  }
  // A short trail of actual output events. Each stroke is one recent token.
  function trace(lobe, strength) {
    const {samples, trace} = rows[lobe];
    samples.push(strength);
    if (samples.length > 17) samples.shift();
    let d = 'M' + (144 - samples.length * 8) + ' 20';
    for (const v of samples) {
      const h = Math.round(3 + 15 * v);
      d += 'l2 0 1.5 -'+h+' 2 '+(h*1.6)+' 1.5 -'+(h*.6)+' 1 0';
    }
    trace.setAttribute('d',d);
  }

  // Decorative engraving, independent of token history.
  const silk = $('.silk');
  for (let i = 0; i < 32; i++) {
    const path = document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d','M76 '+(154+i*2)+' C218 '+(10+i*5)+' 310 '+(274-i*6)+' 497 '+(24+i*3));
    path.setAttribute('stroke',i<18 ? '#73f6dd' : '#78b5ff');
    path.setAttribute('opacity',.12+.24*Math.sin(Math.PI*i/32));
    silk.append(path);
  }

  let name = 'Your AI', lastAt = 0;
  const count = v => v.toLocaleString('en-US',v < 1e6 ? {} : {notation:'compact',maximumFractionDigits:2});
  const money = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
  let latest = 0;
  async function tget() {
    const id = ++latest;
    try {
      const r = await fetch('tokens.json', {cache:'no-store'});
      if (!r.ok) throw Error();
      const d = await r.json(), t = d.all, p = d.compare;
      if (id !== latest) return;
      if (!t || !p?.name || ![t.in,t.out,t.tasks].every(v => Number.isSafeInteger(v) && v>=0) ||
          ![p.in,p.out].every(v => Number.isFinite(v) && v>=0)) throw Error();
      const estimate = (t.in * p.in + t.out * p.out) / 1e6;
      $('.who').textContent = name;
      $('.amount').textContent = estimate > 0 && estimate < .005 ? '< $0.01' : money.format(estimate);
      $('.tasks').textContent = count(t.tasks);
      $('.tokens').textContent = count(t.in+t.out);
      $('.comparison').textContent = 'Estimate vs '+p.name;
      const start = new Date(d.since?.replace(' ','T'));
      $('time').textContent = Number.isFinite(+start) ? 'Since '+start.toLocaleDateString('en-US',{month:'short',day:'numeric'}) : '';
      card.hidden = false;
    } catch { if (id === latest) card.hidden = true }
  }

  // A node belongs to its nearest topic for the initial burst. Travelling
  // signals can cross boundaries, following actual curves in the drawing.
  for (const n of nodes) {
    if (n.r) continue;
    let best = Infinity, closest;
    for (const l of lobes) {
      const d = Math.hypot((n.x-l.x)/l.w,(n.y-l.y)/l.h);
      if (d < best) { closest = l.name; best = d }
    }
    pool[closest].push(n);
  }
  const live = new Map();
  let watching = false, resting = 0, connected = false;
  function fireIn(lobe, k, strength) {
    const candidates = lobe ? pool[lobe] : nodes;
    const angle = Math.random()*Math.PI*2;
    for (let j=0; j<k; j++) {
      const n = candidates[Math.floor(Math.random()*candidates.length)];
      n.power = Math.min(1.55,.35+strength*1.2);
      fire(n,angle+j*2.4,lobe ? 3 : 1);
    }
  }
  function illuminate() {
    const pillars = {};
    for (const request of live.values()) {
      pillars[request.lobe] = Math.max(pillars[request.lobe] || 0,request.heat);
    }
    const active = live.size>0 || watching;
    setNeural(active);
    window.setMind({level:active ? .8 : 0, pillars, labels:names, honesty:1});
    box.classList.toggle('working',active);
    for (const [lobe,{row,trace,samples}] of Object.entries(rows)) {
      const on = lobe in pillars;
      row.classList.toggle('active',on);
      if (!on) {samples.length=0;trace.removeAttribute('d')}
    }
  }
  const ago = s => s<90 ? Math.round(s)+'s' : s<5400 ? Math.round(s/60)+'m' :
    s<172800 ? Math.round(s/3600)+'h' : Math.round(s/86400)+'d';
  function status() {
    if (!connected) {src.textContent='Connecting';note.textContent='';return}
    const request = Array.from(live.values()).pop();
    if (request) {
      src.textContent = 'Thinking';
      const label = document.createElement('strong');
      label.textContent = names[request.lobe];
      note.replaceChildren('Looks like ',label);
      note.title = 'A keyword guess from the latest request';
    } else {
      note.title = '';
      src.textContent = watching ? 'Thinking' : 'Resting';
      note.textContent = watching ? 'Model is busy' :
        lastAt ? (Date.now()/1000-lastAt < 5 ? 'Just active' : 'Last active '+ago(Date.now()/1000-lastAt)+' ago') : 'Ready for a question';
    }
  }
  function settle() {
    clearTimeout(resting);
    if (live.size || watching) {illuminate();status();return}
    resting = setTimeout(()=>{illuminate();status()},480);
  }
  function onEvent(e) {
    if (e.kind === 'start') {
      const lobe = place[e.region] || 'memory';
      live.set(e.id,{lobe,heat:.55,last:Date.now(),burst:0});
      settle();fireIn(lobe,10,.68);
    } else if (e.kind === 'token') {
      const r = live.get(e.id);
      if (!r) return;
      const p = Number.isFinite(e.p) ? Math.max(0,Math.min(1,e.p)) : null;
      r.heat = p === null ? .61 : .55*r.heat+.45*(.24+.76*p);
      r.last = Date.now();
      if (r.last-r.burst>50) {
        r.burst = r.last;
        fireIn(r.lobe,5,p ?? .6);
        trace(r.lobe,p ?? .6);
        illuminate();
      }
    } else if (e.kind === 'end') {
      const request = live.get(e.id);
      if (!e.streamed && request) fireIn(request.lobe,12,.75);
      live.delete(e.id); lastAt=Date.now()/1000; settle();tget();
    } else if (e.kind === 'busy') {
      watching=e.on;
      if (!watching) lastAt=Date.now()/1000;
      settle();
    }
  }
  // Only requests waiting for tokens and the backend's busy flag can
  // create pulses between output events.
  setInterval(()=>{
    if (watching && !live.size) fireIn(null,3,.45);
    for (const r of live.values()) if (Date.now()-r.last>550) fireIn(r.lobe,3,.5);
  },400);
  setInterval(()=>{if (!live.size && !watching && !box.classList.contains('working')) status()},1000);
  illuminate();
  const es = new EventSource('events');
  es.onopen = () => {connected=true;box.classList.add('connected');status()};
  es.onerror = () => {
    connected=false;box.classList.remove('connected');live.clear();watching=false;illuminate();status();
  };
  es.onmessage = m => {
    try { onEvent(JSON.parse(m.data)) } catch { /* Ignore malformed events. */ }
  };

  // One scrollable transcript. Escape model output before the small subset
  // of formatting below. No conversation is persisted across reloads.
  const history = [];
  function line(who,text,cls) {
    const field = cls==='you'?'q':'a';
    const previous = chat.querySelector('.'+field);
    let t = previous;
    if (!t || !t.parentNode.hidden || cls==='note') {
      if (previous) previous.classList.remove(field);
      const m=document.createElement('div');
      m.className='m '+cls;
      if (who) {
        const b=document.createElement('b');b.textContent=who;m.append(b);
      }
      t=document.createElement('span');t.className=field;
      m.append(t);chat.append(m);
    }
    t.parentNode.hidden=false;
    t.textContent=text;
    chat.classList.add('on');
    chat.scrollTop=chat.scrollHeight;
    checkOverflow();
    return t;
  }
  function md(t) {
    const d=document.createElement('div');d.textContent=t;
    return d.innerHTML.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
      .replace(/^\s*\*\s+/gm,'• ').replace(/\*\*/g,'');
  }
  let busy=false;
  async function ask(text) {
    busy=true;send.disabled=true;
    line('You',text,'you');
    const cur=line('AI','','ai');
    cur.classList.add('streaming');
    let said='',ended=false;
    try {
      const r=await fetch('/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({q:text,history})});
      if (!r.ok) throw Error();
      const rd=r.body.getReader(),dec=new TextDecoder();
      let buf='';
      for (;;) {
        const {value,done}=await rd.read();
        if (done) break;
        buf+=dec.decode(value,{stream:true});
        let cut;
        while ((cut=buf.indexOf('\n\n'))>=0) {
          const part=buf.slice(0,cut);buf=buf.slice(cut+2);
          if (!part.startsWith('data:')) continue;
          const e=JSON.parse(part.slice(5));
          if (e.kind==='token' && e.w) {
            const follow=chat.scrollHeight-chat.scrollTop-chat.clientHeight<30;
            said+=e.w;cur.innerHTML=md(said.trim());
            if (follow) chat.scrollTop=chat.scrollHeight;
            checkOverflow();
          } else if (e.kind==='error') throw Error();
          else if (e.kind==='done') ended=true;
        }
      }
      if (!ended) throw Error();
      if (!said) line('','The model returned no text.','note');
      if (said) {history.push([text,said.trim()]);if(history.length>4) history.shift()}
    } catch {
      if (!said) cur.parentNode.remove();
      line('',said?'The reply was interrupted.':'Could not reach the model. Check your connection and try again.','note');
    } finally {
      cur.classList.remove('streaming');
      checkOverflow();
      busy=false;send.disabled=false;
    }
  }
  form.onsubmit = ev => {
    ev.preventDefault();
    const t=input.value.trim();
    if (!t || busy) return;
    input.value='';ask(t);
  };
  fetch('config.json').then(r=>r.json()).then(c=>{
    name=c.name||name;lastAt=Math.max(lastAt,c.last||0);
    $('.model span').textContent=name;status();
  }).catch(()=>{ $('.model span').textContent=name }).finally(tget);
  setInterval(tget,30000);
  fetch('update.json').then(r=>r.json()).then(u=>{
    if (!u.available) return;
    const update=document.createElement('p');update.className='p';
    update.textContent='Update available · '+u.latest+' (installed '+u.current+'). Run python server.py --update to install.';
    $('.activity').append(update);
  }).catch(()=>{});
})();
