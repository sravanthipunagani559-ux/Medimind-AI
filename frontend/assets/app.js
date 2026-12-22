(function () {
  const state = { user:null, page:'dashboard', theme:localStorage.getItem('theme') || 'light', language:localStorage.getItem('language') || 'en', chatLanguage:localStorage.getItem('chatLanguage') || (localStorage.getItem('language')==='te'?'te':'en'), aiStatus:null, activity:[], reminders:[], appointments:[], reports:[], health:[] };
  document.documentElement.dataset.theme = state.theme;
  const $ = (s, r=document) => r.querySelector(s);
  const $$ = (s,r=document) => [...r.querySelectorAll(s)];
  const tr = text => window.MediMindI18n.translate(text, state.language);
  const api = async (url, options={}) => {
    const res = await fetch(url, {headers:{'Content-Type':'application/json','X-MediMind-Language':state.language}, ...options});
    const contentType=res.headers.get('content-type')||'';
    let data=null;
    if(contentType.includes('application/json')){
      data=await res.json().catch(()=>null);
    }
    if (!res.ok) {
      throw new Error(tr(data?.error || `The server could not complete this request. Please try again.`));
    }
    if(!data||typeof data!=='object'){
      throw new Error(tr("The server returned an invalid response. Please try again."));
    }
    return data;
  };
  function toast(message){const el=document.createElement('div');el.className='toast';el.textContent=tr(message);$('#toastRegion').appendChild(el);window.MediMindI18n.localize(el,state.language);setTimeout(()=>el.remove(),3800)}
  function escapeHtml(v){const d=document.createElement('div');d.textContent=v??'';return d.innerHTML}
  function formatDate(v){if(!v)return '';return new Intl.DateTimeFormat(state.language==='te'?'te-IN':'en',{month:'short',day:'numeric',year:'numeric'}).format(new Date(v+'T12:00:00'))}
  function dateMarkup(v){return v?`<time class="localized-date" datetime="${escapeHtml(v)}" data-local-date="${escapeHtml(v)}">${formatDate(v)}</time>`:''}
  function formatTime(v){
    if(!v)return '';
    const [h,m]=(v||'').split(':');
    const formatted=new Intl.DateTimeFormat(state.language==='te'?'te-IN':'en',{hour:'numeric',minute:'2-digit'}).format(new Date(2000,0,1,Number(h),Number(m)));
    return state.language==='te'?formatted.replace(/\bAM\b/i,'ఉదయం').replace(/\bPM\b/i,'సాయంత్రం'):formatted;
  }
  function timeMarkup(v){return v?`<time class="localized-time" data-local-time="${escapeHtml(v)}">${formatTime(v)}</time>`:''}
  function updateFormattedDateTimes(){
    $$('[data-local-date]').forEach(element=>{element.textContent=formatDate(element.dataset.localDate)});
    $$('[data-local-time]').forEach(element=>{element.textContent=formatTime(element.dataset.localTime)});
  }

  function updateTodayDate(){ $('#todayDate').textContent = new Intl.DateTimeFormat(state.language==='te'?'te-IN':'en',{weekday:'long',month:'short',day:'numeric'}).format(new Date()) }
  function applyLanguage(language){
    state.language=language==='te'?'te':'en';
    localStorage.setItem('language',state.language);
    document.documentElement.lang=state.language;
    window.MediMindI18n.localize(document,state.language);
    window.MediMindI18n.setLanguageButtons(state.language);
    updateFormattedDateTimes();
    $$('[data-toggle]').forEach(button=>{
      const input=$(`#${button.dataset.toggle}`);
      button.textContent=tr(input.type==='password'?'Show':'Hide');
      button.setAttribute('aria-label',tr(`${input.type==='password'?'Show':'Hide'} password`));
    });
    updateTodayDate();
    refreshAiStatus();
  }
  $$('[data-language]').forEach(button=>button.onclick=()=>applyLanguage(button.dataset.language));
  applyLanguage(state.language);
  async function refreshAiStatus(){
    try{
      const result=await api('/api/status');
      state.aiStatus=result.ai;
      const isReal=result.ai.mode==='real_ai';
      const statusText=tr(isReal?'Real AI configured':result.ai.configured?'Demo Mode':'Demo Mode (AI not configured)');
      const indicator=$('#aiModeStatus');
      if(indicator)indicator.textContent=statusText;
      const assistantMode=$('#assistantMode');
      if(assistantMode)assistantMode.textContent=assistantStatusLabel();
      const modeLabel=$('#settingsAiMode');
      if(modeLabel)modeLabel.textContent=statusText;
      const description=$('#settingsAiDescription');
      if(description)description.textContent=tr(isReal?'Requests use the configured OpenAI provider; availability depends on provider access.':'Deterministic local responses are active; no LLM is being used.');
      return result.ai;
    }catch(error){
      const indicator=$('#aiModeStatus');
      if(indicator)indicator.textContent=tr('Status unavailable');
      const assistantMode=$('#assistantMode');
      if(assistantMode)assistantMode.textContent=tr('Status unavailable');
      state.aiStatus=null;
      return null;
    }
  }
  function assistantStatusLabel(mode=state.aiStatus?.mode){
    if(mode==='openai'||mode==='real_ai')return tr('Real AI configured');
    if(mode==='demo_fallback')return tr('Demo fallback');
    if(mode==='demo')return tr('Demo Mode');
    return tr('Status unavailable');
  }
  $('#themeButton').onclick=()=>{state.theme=state.theme==='light'?'dark':'light';document.documentElement.dataset.theme=state.theme;localStorage.setItem('theme',state.theme)};
  $('#menuButton').onclick=()=>$('#sidebar').classList.toggle('open');
  $('#modalClose').onclick=closeModal;
  $('#modal').onclick=e=>{if(e.target.id==='modal')closeModal()};
  function openModal(html){$('#modalContent').innerHTML=html;window.MediMindI18n.localize($('#modalContent'),state.language);$('#modal').classList.remove('hidden')}
  function closeModal(){$('#modal').classList.add('hidden')}

  function setAuthMode(mode){
    const registering=mode==='register';
    $('#registerForm').classList.toggle('hidden',!registering);
    $('#loginForm').classList.toggle('hidden',registering);
    $('#authHeading').textContent=registering?tr('Create your account'):tr('Welcome back');
    $('#authDescription').textContent=registering?tr('Create a secure account for your MediMind workspace.'):tr('Sign in using your username and password.');
  }
  $('#showLogin').onclick=()=>setAuthMode('login');
  $('#showRegister').onclick=()=>setAuthMode('register');
  $$('[data-toggle]').forEach(button=>button.onclick=()=>{
    const input=$(`#${button.dataset.toggle}`);
    const reveal=input.type==='password';
    input.type=reveal?'text':'password';
    button.textContent=tr(reveal?'Hide':'Show');
    button.setAttribute('aria-label',`${reveal?'Hide':'Show'} password`);
  });
  function updatePasswordRules(){
    const password=$('#registerPassword').value;
    const rules={
      length:password.length>=12,
      lower:/[a-z]/.test(password),
      upper:/[A-Z]/.test(password),
      number:/\d/.test(password),
      symbol:/[^A-Za-z0-9]/.test(password)
    };
    Object.entries(rules).forEach(([rule,valid])=>{
      const item=$(`[data-rule="${rule}"]`);
      item.classList.toggle('valid',valid);
      item.textContent=`${valid?'✓':'○'} ${{
        length:'At least 12 characters',lower:'Lowercase letter',upper:'Uppercase letter',
        number:'Number',symbol:'Symbol'
      }[rule]}`;
      item.textContent=`${valid?'✓':'○'} ${tr(item.textContent.replace(/^[✓○]\s*/,''))}`;
    });
  }
  $('#registerPassword').oninput=updatePasswordRules;
  $$('.password-field input').forEach(input=>input.oninput=()=>{
    if(input.id==='confirmPassword')input.setCustomValidity(input.value!==$('#registerPassword').value?tr('Passwords do not match.'):'');
  });
  $('#registerPassword').oninput=()=>{
    updatePasswordRules();
    $('#confirmPassword').setCustomValidity($('#confirmPassword').value && $('#confirmPassword').value!==$('#registerPassword').value?tr('Passwords do not match.'):'');
  };
  $('#registerUsername').oninput=()=>{
    const valid=/^[a-zA-Z0-9._-]{3,30}$/.test($('#registerUsername').value);
    $('#registerUsername').setCustomValidity(valid?'':tr('Use 3–30 letters, numbers, dots, underscores, or hyphens.'));
  };
  document.addEventListener('invalid',event=>{
    if(event.target.required&&!event.target.validity.valid){
      event.target.setCustomValidity(tr('Please fill out this field.'));
    }
  },true);
  document.addEventListener('input',event=>{
    const emptyFieldMessages=['en','te'].map(language=>window.MediMindI18n.translate('Please fill out this field.',language));
    if(event.target.required&&event.target.validity.valid&&emptyFieldMessages.includes(event.target.validationMessage)){
      event.target.setCustomValidity('');
    }
  },true);
  async function login(payload, endpoint='/api/auth/login'){
    try{
      const data=await api(endpoint,{method:'POST',body:JSON.stringify(payload)});
      state.user=data.user;await enterApp();
    }catch(e){toast(e.message)}
  }
  $('#demoLogin').onclick=()=>login({},'/api/auth/demo');
  $('#registerForm').onsubmit=async e=>{
    e.preventDefault();
    const payload={
      name:$('#registerName').value.trim(),
      username:$('#registerUsername').value.trim(),
      password:$('#registerPassword').value,
      confirm_password:$('#confirmPassword').value
    };
    try{
      const data=await api('/api/auth/register',{method:'POST',body:JSON.stringify(payload)});
      state.user=data.user;
      e.target.reset();updatePasswordRules();
      await enterApp();
      toast('Account created successfully');
    }catch(error){toast(error.message)}
  };
  $('#loginForm').onsubmit=e=>{
    e.preventDefault();
    login({username:$('#loginUsername').value.trim(),password:$('#loginPassword').value});
  };
  $('#logoutButton').onclick=async()=>{
    try{
      await api('/api/auth/logout',{method:'POST'});
      state.user=null;
      $('#appShell').classList.add('hidden');
      $('#loginScreen').classList.remove('hidden');
      $('#loginForm').reset();$('#registerForm').reset();
      setAuthMode('register');updatePasswordRules();
      toast('You have been logged out');
    }catch(error){toast(error.message)}
  };
  async function enterApp(){
    $('#loginScreen').classList.add('hidden');$('#appShell').classList.remove('hidden');
    $('#topName').textContent=state.user.name;
    $('#topAvatar').textContent=state.user.name.split(' ').map(x=>x[0]).join('').slice(0,2).toUpperCase();
    $('.user-chip small').textContent=`@${state.user.username}`;
    await navigate('dashboard');
  }
  async function checkSession(){
    try{const d=await api('/api/auth/me');state.user=d.user;await enterApp()}catch(_){/* stay at login */}
  }

  $$('.nav-item').forEach(b=>b.onclick=()=>navigate(b.dataset.page));
  $$('.user-chip').forEach(b=>b.onclick=()=>navigate(b.dataset.page));
  $('#privacyShortcut').onclick=()=>navigate('settings');
  document.addEventListener('click',event=>{
    if(event.target.closest('.topbar-search'))return;
    const search=$('#doctorSearch'),results=$('#doctorSearchResults');
    if(search&&results){results.hidden=true;search.setAttribute('aria-expanded','false')}
  });
  async function navigate(page){
    state.page=page;$$('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.page===page));$('#sidebar').classList.remove('open');$('#appShell').classList.toggle('dashboard-active',page==='dashboard');
    const box=$('#pageContainer');box.innerHTML='<div class="page-head"><div><h1>Loading…</h1></div></div>';
    try{
      if(page==='dashboard')await renderDashboard(box);
      if(page==='chat')renderChat(box);
      if(page==='reminders')await renderReminders(box);
      if(page==='reports')await renderReports(box);
      if(page==='appointments')await renderAppointments(box);
      if(page==='tracker')await renderTracker(box);
      if(page==='agents')await renderAgents(box);
      if(page==='profile')renderProfile(box);
      if(page==='settings')await renderSettings(box);
      window.MediMindI18n.localize(box,state.language);
    }catch(e){box.innerHTML=`<div class="card card-pad"><h3>Unable to load</h3><p>${escapeHtml(e.message)}</p></div>`}
  }

  function pageHead(title,subtitle,action=''){
    return `<div class="page-head welcome"><div><h1>${title}</h1><p>${subtitle}</p></div>${action}</div>`;
  }
  function empty(text){return `<div style="padding:18px;text-align:center;color:var(--muted);font-size:11px">${text}</div>`}
  async function renderDashboard(box){
    const [d,healthData,doctorData]=await Promise.all([
      api('/api/dashboard'),
      api('/api/health'),
      api('/api/doctors')
    ]);
    state.health=healthData.records;
    setupDashboardDoctorSearch(doctorData.doctors);
    await refreshAiStatus();
    let datasetCard='';
    try{
      datasetCard=renderDatasetInsights(await api('/api/dataset/summary'));
    }catch(error){
      datasetCard=renderDatasetInsights({available:false,reason_code:'request_failed',errorMessage:error.message});
    }
    state.reminders=d.reminders;state.appointments=d.appointments;state.reports=d.reports;
    const metrics=[
      {label:'Heart Rate',value:d.health.heart_rate??'—',unit:'bpm',note:d.health.heart_rate===null?'No recent reading':'Latest',tone:'blue',icon:'heart'},
      {label:'Blood Pressure',value:d.health.blood_pressure??'—',unit:d.health.blood_pressure?'mmHg':'',note:d.health.blood_pressure?'Latest':'No recent reading',tone:'mint',icon:'pressure'},
      {label:'Sleep',value:d.health.sleep??'—',unit:d.health.sleep!==null?'h':'',note:d.health.sleep!==null?'Last record':'No recent reading',tone:'pink',icon:'sleep'},
      {label:'Water',value:d.health.water??'—',unit:d.health.water!==null?'L':'',note:d.health.water!==null?'Last record':'No recent reading',tone:'lavender',icon:'water'}
    ];
    box.innerHTML=`<section class="dashboard-hero">
      <div class="dashboard-hero-copy"><span class="hero-eyebrow">${tr('PERSONAL HEALTH OVERVIEW')}</span>
        <h1>${tr('Welcome back,')} <span>${escapeHtml(state.user.name.split(' ')[0])}</span> <span class="wave-emoji" aria-hidden="true">👋</span></h1>
        <p>${tr('Your health. Our priority.')}</p>
        <div class="hero-ai-status"><i></i><span>${tr('AI System')}: <b id="assistantHeroStatus">${escapeHtml(assistantStatusLabel())}</b></span></div>
      </div>
      <div class="hospital-illustration" aria-hidden="true">
        <svg viewBox="0 0 420 190" role="presentation">
          <path class="sky-wave" d="M0 113C46 75 78 90 119 61s78-22 120 4 87 28 181-24v149H0Z"/>
          <path class="hospital-shape" d="M106 166V83l34-17v17l35-17v100h-69Zm83 0V47h108v119h-108Z"/>
          <path class="hospital-roof" d="M183 48h118l-15-17h-88z"/>
          <path class="hospital-window" d="M201 62h20v20h-20zm37 0h20v20h-20zm-37 34h20v20h-20zm37 0h20v20h-20zm-37 34h20v20h-20zm37 0h20v20h-20z"/>
          <path class="hospital-door" d="M269 125h16v41h-16z"/>
          <path class="hospital-cross" d="M236 22v20m-10-10h20"/>
          <path class="hospital-tree" d="M334 164c0-34 9-51 26-67 16 15 25 33 25 67m-51-23h51m-41-22h32"/>
          <path class="hospital-pulse" d="M13 105h78l12-21 17 43 23-63 19 42h40"/>
          <path class="hospital-ground" d="M24 168h372"/>
        </svg>
      </div>
    </section>
    <section class="dashboard-metrics" aria-label="${tr('Health Statistics')}">
      ${metrics.map(metric=>`<article class="metric-card metric-${metric.tone}"><div class="metric-top"><span>${tr(metric.label)}</span>${metricIcon(metric.icon)}</div><strong>${escapeHtml(metric.value)}${metric.unit?`<small>${tr(metric.unit)}</small>`:''}</strong><span class="metric-note">${tr(metric.note)}</span></article>`).join('')}
    </section>
    <div class="dashboard-layout">
      <div class="dashboard-primary">
        <section class="card card-pad health-insights">
          <div class="card-title"><div><h3>${tr('Health Insights')}</h3><small>${tr('Personal trends from your saved records')}</small></div><button data-go="tracker">${tr('View details')} →</button></div>
          <div class="insights-content">
            <div class="medicine-insight"><h4>${tr("Today's medicine status")}</h4>${medicineDonut(d.reminders)}</div>
            <div class="trend-insight"><div class="insight-chart-title"><h4>${tr('Heart Rate Trend')}</h4><span class="badge">BPM</span></div><div class="chart-wrap">${heartChart(healthData.records)}</div></div>
          </div>
        </section>
        <div class="dashboard-pair">
          <section class="card card-pad">
            <div class="card-title"><h3>${tr('Quick Actions')}</h3></div>
            <div class="quick-actions">
              <button class="quick-action quick-blue" data-go="chat"><i>AI</i><b>${tr('Ask AI Assistant')}</b><span>${tr('General health questions')}</span></button>
              <button class="quick-action quick-mint" data-go="reminders"><i>Rx</i><b>${tr('Add Reminder')}</b><span>${tr('Prescribed schedule only')}</span></button>
              <button class="quick-action quick-lavender" data-go="appointments"><i>▦</i><b>${tr('Book Appointment')}</b><span>${tr('Demo appointment slots')}</span></button>
              <button class="quick-action quick-pink" data-go="reports"><i>↥</i><b>${tr('Upload Report')}</b><span>${tr('Plain-language summary')}</span></button>
            </div>
          </section>
          <section class="card card-pad doctor-availability">
            <div class="card-title"><div><h3>${tr('Doctor Availability')}</h3><small>${tr('Fictional demo doctors')}</small></div><button data-go="appointments">${tr('View all')} →</button></div>
            ${doctorData.doctors.length?doctorData.doctors.slice(0,3).map(doctor=>`<div class="availability-row"><div class="doctor-avatar" style="background:${escapeHtml(doctor.color)}">${escapeHtml(doctor.initials)}</div><div class="availability-info"><b>${escapeHtml(doctor.name)}</b><small>${escapeHtml(doctor.specialty)}</small><small class="available-days">${escapeHtml(doctor.available_days)}</small></div><span class="availability-badge">${tr('Demo availability')}</span></div>`).join(''):empty(tr('No doctors available'))}
          </section>
        </div>
        <div class="dashboard-pair">
          <section class="card card-pad dashboard-schedule">
            <div class="card-title"><h3>${tr("Today's Medicine Schedule")}</h3><span class="badge">${d.reminders.length} ${tr('MEDICINES')}</span></div>
            ${d.reminders.length?d.reminders.map(r=>`<div class="schedule-row"><div class="med-icon">Rx</div><div class="info"><b>${escapeHtml(r.name)}</b><small>${escapeHtml(r.dosage||tr('Prescribed dose'))} · ${timeMarkup(r.time)}</small></div><div class="dose-management"><span class="dose-status ${r.today_status||'pending'}">${tr((r.today_status||'pending').replace(/^\w/,c=>c.toUpperCase()))}</span>${doseStatusSelect(r.id,r.today_status)}</div></div>`).join(''):empty(tr('No medicines scheduled today'))}
          </section>
          <section class="card card-pad dashboard-appointments">
            <div class="card-title"><h3>${tr('Upcoming Appointments')}</h3><button data-go="appointments">${tr('View all')} →</button></div>
            ${d.appointments.length?d.appointments.map(a=>`<div class="appointment-mini"><div class="doctor-avatar" style="background:${escapeHtml(a.color)}">${escapeHtml(a.initials)}</div><div><b>${escapeHtml(a.doctor)}</b><small>${escapeHtml(a.specialty)}</small></div><div class="date">${dateMarkup(a.appointment_date)}<br>${timeMarkup(a.appointment_time)}</div></div>`).join(''):empty(tr('No upcoming appointments'))}
          </section>
        </div>
        <div class="dashboard-pair">
          <section class="card card-pad">
            <div class="card-title"><h3>${tr('Recent Medical Reports')}</h3><button data-go="reports">${tr('View all')} →</button></div>
            ${d.reports.length?d.reports.map(r=>`<div class="report-row"><div class="file-icon">PDF</div><div><b>${escapeHtml(r.filename)}</b><small>${tr('Analyzed')} · ${dateMarkup(r.created_at?.slice(0,10))}</small></div><button class="text-button" data-report="${r.id}">${tr('Open')}</button></div>`).join(''):empty(tr('No medical reports uploaded'))}
          </section>
          <section class="card card-pad">
            <div class="card-title"><h3>${tr('Agent Activity')}</h3><button data-go="agents">${tr('View')} →</button></div>
            ${d.activity.length?d.activity.map(a=>`<div class="activity-item"><i class="activity-dot"></i><div><b>${escapeHtml(a.agent)}</b><small>${escapeHtml(a.detail)}</small></div></div>`).join(''):empty(tr('No agent activity yet'))}
          </section>
        </div>
        ${datasetCard}
      </div>
      <aside class="dashboard-rail">
        ${dashboardAssistantMarkup()}
      </aside>
    </div>
    <footer class="dashboard-footer"><span>${tr('Smarter Healthcare, Better Tomorrow.')}</span><span>${tr('Educational information only. Not a diagnosis.')}</span></footer>`;
    $$('[data-go]').forEach(b=>b.onclick=()=>navigate(b.dataset.go));
    $$('[data-dose-id]').forEach(select=>select.onchange=()=>recordIntake(select.dataset.doseId,select.value));
    $$('[data-report]').forEach(button=>button.onclick=()=>navigate('reports'));
    setupDashboardAssistant();
  }
  function setupDashboardDoctorSearch(doctors){
    const input=$('#doctorSearch');
    const results=$('#doctorSearchResults');
    if(!input||!results)return;
    const hideResults=()=>{
      results.hidden=true;
      input.setAttribute('aria-expanded','false');
    };
    input.oninput=()=>{
      const query=input.value.trim().toLocaleLowerCase();
      results.replaceChildren();
      if(!query){hideResults();return}
      const matches=doctors.filter(doctor=>`${doctor.name} ${doctor.specialty}`.toLocaleLowerCase().includes(query));
      if(matches.length){
        results.innerHTML=matches.map(doctor=>`<button type="button" class="doctor-search-option" role="option" data-doctor-id="${escapeHtml(doctor.id)}"><span class="doctor-search-avatar">${escapeHtml(doctor.initials)}</span><span><b>${escapeHtml(doctor.name)}</b><small>${escapeHtml(doctor.specialty)}</small></span><i aria-hidden="true">→</i></button>`).join('');
      }else{
        const emptyOption=document.createElement('div');
        emptyOption.className='doctor-search-empty';
        emptyOption.setAttribute('role','option');
        emptyOption.textContent=tr('No matching doctors or departments.');
        results.appendChild(emptyOption);
      }
      results.hidden=false;
      input.setAttribute('aria-expanded','true');
      results.querySelectorAll('[data-doctor-id]').forEach(option=>option.onclick=async()=>{
        const selectedDoctorId=option.dataset.doctorId;
        input.value='';
        hideResults();
        await navigate('appointments');
        openAppointmentModal(doctors,null,selectedDoctorId);
      });
    };
    input.onkeydown=event=>{
      if(event.key==='Escape')hideResults();
      if(event.key==='Enter'&&!results.hidden){
        const firstResult=results.querySelector('[data-doctor-id]');
        if(firstResult){event.preventDefault();firstResult.click()}
      }
    };
  }
  function metricIcon(name){
    const paths={
      heart:'<path d="M20.8 8.7c0 5.2-8.8 11-8.8 11s-8.8-5.8-8.8-11A4.9 4.9 0 0 1 12 6.2a4.9 4.9 0 0 1 8.8 2.5Z"/><path d="M6.5 12h3l1.5-3 2.3 6 1.5-3h3"/>',
      pressure:'<path d="M4 13a8 8 0 1 1 16 0M12 13l4-4M7 18h10"/>',
      sleep:'<path d="M19 15.5A8 8 0 0 1 8.5 5 8 8 0 1 0 19 15.5Z"/><path d="M17 4v4m-2-2h4"/>',
      water:'<path d="M12 3s-6 7-6 11a6 6 0 0 0 12 0c0-4-6-11-6-11Z"/><path d="M9 15a3 3 0 0 0 3 3"/>'
    };
    return `<svg class="metric-icon" viewBox="0 0 24 24" aria-hidden="true">${paths[name]||paths.heart}</svg>`;
  }
  function medicineDonut(reminders){
    const statuses=['taken','missed','pending'];
    const counts=statuses.map(status=>reminders.filter(reminder=>(reminder.today_status||'pending')===status).length);
    const total=counts.reduce((sum,count)=>sum+count,0);
    if(!total)return empty(tr('No medicines scheduled today'));
    const radius=46,circumference=2*Math.PI*radius;
    let offset=0;
    const colors=['#17b897','#ed7181','#6b80e8'];
    const circles=counts.map((count,index)=>{
      const length=count/total*circumference;
      const circle=`<circle class="donut-segment" cx="60" cy="60" r="${radius}" stroke="${colors[index]}" stroke-dasharray="${length} ${circumference-length}" stroke-dashoffset="${-offset}"/>`;
      offset+=length;
      return circle;
    }).join('');
    return `<div class="medicine-donut-layout"><div class="donut-chart"><svg viewBox="0 0 120 120" role="img" aria-label="${escapeHtml(tr('Medicine status distribution'))}"><circle class="donut-track" cx="60" cy="60" r="${radius}"/>${circles}</svg><div class="donut-center"><b>${total}</b><span>${tr('MEDICINES')}</span></div></div><div class="donut-legend">${statuses.map((status,index)=>`<div><i style="--legend-color:${colors[index]}"></i><span>${tr(status[0].toUpperCase()+status.slice(1))}</span><b>${counts[index]}</b></div>`).join('')}</div></div>`;
  }
  function dashboardAssistantMarkup(){
    return `<section class="dashboard-assistant">
      <header class="assistant-header"><div class="assistant-brand"><span class="assistant-avatar">AI</span><div><b>${tr('MediMind AI Assistant')}</b><small>${tr('General health education')}</small></div></div><span id="assistantMode" class="assistant-mode">${escapeHtml(assistantStatusLabel())}</span></header>
      <div class="assistant-body">
        <div class="assistant-welcome">${tr('Hello! I can help with general health questions and your MediMind tools.')}</div>
        <div id="dashboardChatMessages" class="dashboard-chat-messages" aria-live="polite"></div>
      </div>
      <div class="assistant-controls">
        <div class="assistant-voice-row"><label class="sr-only" for="dashboardChatLanguage">${tr('Chat and voice language')}</label><select id="dashboardChatLanguage" aria-label="${tr('Chat and voice language')}"><option value="en">English</option><option value="te">తెలుగు</option><option value="tl">Tanglish</option></select><button id="dashboardVoiceInput" class="voice-control" type="button" aria-label="${tr('Voice input')}" title="${tr('Voice input')}">🎙</button><button id="dashboardSpeakLatest" class="voice-control" type="button" aria-label="${tr('Speak reply')}" title="${tr('Speak reply')}">🔊</button></div>
        <form id="dashboardChatForm" class="dashboard-chat-form"><input id="dashboardChatInput" placeholder="${tr('Ask a health question…')}" maxlength="2000" autocomplete="off" required><button type="submit" aria-label="${tr('Send message')}">➤</button></form>
        <div class="quick-replies" aria-label="${tr('Quick replies')}">
          <button type="button" data-prompt="What is fever?">${tr('Fever?')}</button>
          <button type="button" data-prompt="What can I track in my health tracker?">${tr('Track health')}</button>
          <button type="button" data-prompt="Help me book a doctor appointment">${tr('Book doctor')}</button>
        </div>
        <small class="assistant-disclaimer">${tr('Educational information only. Not a diagnosis.')}</small>
      </div>
    </section>`;
  }
  function setupDashboardAssistant(){
    const languageSelect=$('#dashboardChatLanguage');
    languageSelect.value=state.chatLanguage;
    languageSelect.onchange=()=>{
      state.chatLanguage=languageSelect.value;
      localStorage.setItem('chatLanguage',state.chatLanguage);
    };
    $('#dashboardVoiceInput').onclick=()=>startVoiceInput({
      inputId:'dashboardChatInput',
      formId:'dashboardChatForm',
      buttonId:'dashboardVoiceInput',
      language:state.chatLanguage
    });
    $('#dashboardSpeakLatest').onclick=()=>speakReply(
      $('#dashboardChatMessages .dashboard-reply:last-child')?.textContent||tr('Hello! I can help with general health questions and your MediMind tools.'),
      state.chatLanguage
    );
    $('#dashboardChatForm').onsubmit=event=>{
      event.preventDefault();
      const input=$('#dashboardChatInput');
      const message=input.value.trim();
      if(!message)return;
      input.value='';
      sendDashboardMessage(message);
    };
    $$('.quick-replies [data-prompt]').forEach(button=>button.onclick=()=>{
      sendDashboardMessage(button.dataset.prompt);
    });
  }
  function addDashboardChatMessage(role,text,loading=false){
    const messages=$('#dashboardChatMessages');
    const row=document.createElement('div');
    row.className=`dashboard-message ${role}`;
    if(role==='assistant'){
      const avatar=document.createElement('span');
      avatar.className='assistant-avatar small';
      avatar.textContent='AI';
      row.appendChild(avatar);
    }
    const bubble=document.createElement('div');
    bubble.className='dashboard-message-bubble';
    if(loading){
      const spinner=document.createElement('span');
      spinner.className='loading';
      bubble.appendChild(spinner);
    }else{
      bubble.textContent=text;
      if(role==='assistant')bubble.classList.add('dashboard-reply');
    }
    row.appendChild(bubble);
    messages.appendChild(row);
    messages.scrollTop=messages.scrollHeight;
    return bubble;
  }
  async function sendDashboardMessage(message){
    const language=state.chatLanguage;
    if(!$('#dashboardChatMessages'))return;
    addDashboardChatMessage('user',message);
    const loading=addDashboardChatMessage('assistant','',true);
    $$('.quick-replies button').forEach(button=>button.disabled=true);
    const input=$('#dashboardChatInput');
    if(input)input.disabled=true;
    try{
      const result=await api('/api/chat',{method:'POST',body:JSON.stringify({message,language})});
      loading.classList.remove('loading');
      loading.textContent=result.response;
      loading.classList.add('dashboard-reply');
      const assistantMode=$('#assistantMode');
      if(assistantMode)assistantMode.textContent=assistantStatusLabel(result.mode);
      if(result.confirmation_required)showConfirmation(result.confirmation_id,result.intent);
    }catch(error){
      loading.classList.remove('loading');
      loading.textContent=error.message;
      loading.classList.add('dashboard-reply');
    }finally{
      $$('.quick-replies button').forEach(button=>button.disabled=false);
      const currentInput=$('#dashboardChatInput');
      if(currentInput){currentInput.disabled=false;currentInput.focus()}
    }
  }
  function renderDatasetInsights(summary){
    const overview=summary.scope==='overview';
    const heading=overview?'Dataset Overview':'Population Dataset Insights';
    const badge=overview?'Demo dataset':'Kaggle source verified';
    if(!summary.available){
      const message=summary.errorMessage||(
        summary.reason_code==='analytics_disabled'
          ?'Dataset charts are disabled by server configuration.'
          :summary.reason_code==='dataset_not_imported'
            ?'No imported dataset is available in this database.'
            :summary.reason_code==='dataset_source_mismatch'
              ?'The imported dataset does not match the verified Kaggle source.'
            :'The aggregate dataset summary is currently unavailable.'
      );
      return `<section class="card card-pad dataset-insights"><div class="card-title"><h3>${tr(heading)}</h3><span class="badge warning-badge">${tr(badge)}</span></div><p class="dataset-notice">${escapeHtml(message)}</p><p class="dataset-privacy-note">${tr('Dataset record details are never sent to this dashboard.')}</p></section>`;
    }
    if(overview){
      return `<section class="card card-pad dataset-insights">
        <div class="card-title"><h3>${tr(heading)}</h3><span class="badge">${tr(badge)}</span></div>
        <p class="dataset-privacy-note">${tr('The publisher describes this dataset as synthetic and fictitious; it has not been independently audited.')}</p>
        <p class="dataset-privacy-note">${tr('Aggregate statistics only.')} ${tr('No individual records are returned.')}</p>
        <div class="stat-grid dataset-metrics dataset-overview-metrics">
          <div class="stat-card"><span>${tr('Total records')}</span><b>${summary.record_count}</b></div>
        </div>
        <div class="dataset-chart-grid dataset-overview-chart">
          <div><h4>${tr('Age distribution')}</h4>${datasetDistributionChart(summary.age_distribution)}</div>
        </div>
      </section>`;
    }
    const source=summary.source;
    return `<section class="card card-pad dataset-insights">
      <div class="card-title"><h3>Population Dataset Insights</h3><span class="badge">${tr('Kaggle source verified')}</span></div>
      <p class="dataset-source">${tr('Contains information from')} <a href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)} (${escapeHtml(source.owner)}, v${source.version})</a>, ${tr('made available under the')} <a href="${escapeHtml(source.odbl_url)}" target="_blank" rel="noopener noreferrer">${tr('Open Database License (ODbL) 1.0')}</a>. ${tr('Content terms:')} <a href="${escapeHtml(source.dbcl_url)}" target="_blank" rel="noopener noreferrer">${tr('Database Contents License (DbCL) 1.0')}</a>.</p>
      <p class="dataset-privacy-note">${tr('The Kaggle publisher describes these records as synthetic and fictitious; they have not been independently audited.')}</p>
      <p class="dataset-privacy-note">${tr('Aggregate statistics only.')}</p>
      <p class="dataset-privacy-note">${tr('Minimum group size:')} ${summary.privacy.minimum_group_size}. ${tr('Small groups are suppressed.')}</p>
      <p class="dataset-privacy-note">${tr('No individual records are returned.')}</p>
      <div class="stat-grid dataset-metrics">
        <div class="stat-card"><span>Total records</span><b>${summary.record_count}</b></div>
        <div class="stat-card"><span>Average age</span><b>${summary.average_age}<small> years</small></b></div>
        <div class="stat-card"><span>Average length of stay</span><b>${summary.average_length_of_stay}<small> days</small></b></div>
      </div>
      <div class="dataset-chart-grid">
        <div><h4>Age distribution</h4>${datasetDistributionChart(summary.age_distribution)}</div>
        <div><h4>Health conditions in dataset</h4>${datasetDistributionChart(summary.condition_distribution)}</div>
      </div>
    </section>`;
  }
  function datasetDistributionChart(groups){
    const counts=groups.map(group=>group.count).filter(Number.isInteger);
    if(!counts.length)return empty('No groups meet the privacy threshold');
    const maximum=Math.max(...counts,1);
    return `<div class="dataset-chart" role="list">${groups.map(group=>{
      const count=Number.isInteger(group.count)?group.count:null;
      const width=count===null?0:Math.max(1,count/maximum*100);
      const shown=count===null?tr('Suppressed'):count;
      return `<div class="dataset-chart-row" role="listitem" aria-label="${escapeHtml(`${group.label}: ${shown}`)}"><span>${escapeHtml(tr(group.label))}</span><div class="dataset-bar-track" aria-hidden="true"><i style="width:${width}%"></i></div><b>${shown}</b></div>`;
    }).join('')}</div>`;
  }
  function doseStatusSelect(id,status){
    return `<select class="dose-status-select" data-dose-id="${id}" aria-label="Today's dose status">${['pending','taken','missed'].map(value=>`<option value="${value}" ${value===(status||'pending')?'selected':''}>${value[0].toUpperCase()+value.slice(1)}</option>`).join('')}</select>`;
  }
  async function recordIntake(id,status){
    try{await api(`/api/reminders/${id}/intake`,{method:'POST',body:JSON.stringify({status})});toast('Dose status updated');await navigate(state.page)}catch(e){toast(e.message)}
  }

  function renderChat(box){
    box.innerHTML=pageHead('AI Health Chat','Education, guidance, and transparent multi-agent support')+
    `<div class="chat-layout"><section class="card chat-panel"><div class="chat-voice-tools"><label for="chatLanguage">Chat and voice language</label><select id="chatLanguage"><option value="en">English</option><option value="te">తెలుగు</option><option value="tl">Tanglish</option></select><button type="button" class="secondary" id="voiceInput">🎙 Voice input</button><button type="button" class="secondary" id="stopVoiceOutput">Stop speaking</button></div><small class="voice-privacy-note">Speech recognition depends on browser support and may use a browser speech service. Do not speak real patient identifiers or private health details.</small><div id="chatMessages" class="chat-messages"></div><form id="chatForm" class="chat-input"><input id="chatInput" placeholder="Ask a health question or describe a task…" maxlength="2000" autocomplete="off"><button class="send-button" type="submit">➤</button></form></section>
    <aside class="card agent-panel"><div class="card-title"><h3>Agent Activity</h3><span class="badge">LIVE</span></div><div id="agentSteps"></div><div class="disclaimer" style="margin-top:18px">Demo mode uses deterministic routing unless a server-side LLM is configured.</div></aside></div>`;
    $('#chatLanguage').value=state.chatLanguage;
    $('#chatLanguage').onchange=event=>{
      state.chatLanguage=event.target.value;
      localStorage.setItem('chatLanguage',state.chatLanguage);
    };
    $('#voiceInput').onclick=startVoiceInput;
    $('#stopVoiceOutput').onclick=()=>window.speechSynthesis?.cancel();
    loadChatHistory();
    $('#chatForm').onsubmit=async e=>{
      e.preventDefault();const input=$('#chatInput'),text=input.value.trim();if(!text)return;input.value='';
      addMessage('user',text);const loading=addMessage('assistant','');const spinner=document.createElement('div');spinner.className='loading';loading.appendChild(spinner);
      $('#agentSteps').innerHTML='<div class="agent-step"><i>1</i><div><b>User Input Agent</b><span>Processing request…</span></div></div>';
      try{
        const d=await api('/api/chat',{method:'POST',body:JSON.stringify({message:text,language:state.chatLanguage})});loading.textContent=d.response;
        renderSteps(d.activity,d.mode);
        window.MediMindI18n.localize($('#agentSteps'),state.language);
        if(d.confirmation_required)showConfirmation(d.confirmation_id,d.intent);
      }catch(e){loading.textContent=e.message}
    };
  }
  function startVoiceInput({
    inputId='chatInput',
    formId='chatForm',
    buttonId='voiceInput',
    language=state.chatLanguage
  }={}){
    const SpeechRecognition=window.SpeechRecognition||window.webkitSpeechRecognition;
    if(!SpeechRecognition){toast('Voice recognition is not supported in this browser.');return}
    const recognition=new SpeechRecognition();
    const button=$(`#${buttonId}`);
    const input=$(`#${inputId}`);
    const form=$(`#${formId}`);
    if(!button||!input||!form)return;
    recognition.lang={en:'en-US',te:'te-IN',tl:'en-IN'}[language]||'en-US';
    recognition.interimResults=false;recognition.maxAlternatives=1;
    const defaultLabel=button.textContent;
    recognition.onstart=()=>{button.disabled=true;button.textContent=tr('Listening…')};
    recognition.onend=()=>{button.disabled=false;button.textContent=defaultLabel};
    recognition.onerror=()=>toast('Voice input could not be completed. Check microphone permission and try again.');
    recognition.onresult=event=>{
      const transcript=event.results?.[0]?.[0]?.transcript?.trim();
      if(!transcript){toast('No speech was recognized. Please try again.');return}
      input.value=transcript;
      form.requestSubmit();
    };
    try{recognition.start()}catch(_error){toast('Voice recognition could not be started. Please try again.')}
  }
  function speakReply(text,language=state.chatLanguage){
    if(!('speechSynthesis' in window)||typeof SpeechSynthesisUtterance==='undefined'){
      toast('Speech output is not supported in this browser.');return;
    }
    window.speechSynthesis.cancel();
    const utterance=new SpeechSynthesisUtterance(text);
    utterance.lang={en:'en-US',te:'te-IN',tl:'en-IN'}[language]||'en-US';
    const voices=window.speechSynthesis.getVoices();
    const preferred=voices.find(voice=>voice.lang.toLowerCase()===utterance.lang.toLowerCase());
    if(preferred)utterance.voice=preferred;
    window.speechSynthesis.speak(utterance);
  }
  async function loadChatHistory(){
    try{const d=await api('/api/chat/history');const messages=$('#chatMessages');if(!messages)return;messages.innerHTML='';if(!d.messages.length)addMessage('assistant',tr('Hello! I’m MediMind AI. Ask me a general health question, or say “Remind me to take my prescribed medicine every day at 8 AM.”'));else d.messages.forEach(m=>addMessage(m.role,m.content));}catch(e){toast(e.message)}
  }
  function addMessage(role,text){
    const el=document.createElement('div');el.className=`message ${role==='user'?'user':'assistant'}`;
    let content;
    if(role==='user'){
      const bubble=document.createElement('div');bubble.className='message-bubble';bubble.textContent=text;el.appendChild(bubble);content=bubble;
    }else{
      const avatar=document.createElement('div');avatar.className='message-avatar';avatar.textContent='AI';
      const bubble=document.createElement('div');bubble.className='message-bubble';
      content=document.createElement('span');content.className='message-content';content.textContent=text;
      const speak=document.createElement('button');speak.type='button';speak.className='speak-reply';speak.textContent='🔊';speak.setAttribute('aria-label',tr('Speak reply'));speak.title=tr('Speak reply');
      speak.onclick=()=>speakReply(content.textContent);
      bubble.append(content,speak);el.append(avatar,bubble);
    }
    const messages=$('#chatMessages');if(!messages)return content;
    messages.appendChild(el);messages.scrollTop=messages.scrollHeight;return content;
  }
  function renderSteps(activity,mode){
    const modeLabel=mode==='demo_fallback'?'DEMO FALLBACK · AI RATE-LIMITED':mode==='demo'?'DEMO ROUTING':'OPENAI';
    $('#agentSteps').innerHTML=(activity||[]).map((a,i)=>`<div class="agent-step"><i>${i+1}</i><div><b>${escapeHtml(a.split(' · ')[0])}</b><span>${escapeHtml(a.split(' · ')[1]||'Complete')}</span></div></div>`).join('')+
    `<div class="badge ${mode==='demo_fallback'?'warning':''}" style="margin-top:12px">${modeLabel}</div>`;
  }

  async function renderReminders(box){
    const d=await api('/api/reminders');state.reminders=d.reminders;
    box.innerHTML=pageHead('Medicine Reminders','Manage your prescribed schedule with explicit confirmation',
      '<button class="primary" id="addReminder">+ Add Reminder</button>')+
    `<div class="card table-list"><div class="table-row header"><span>Medicine</span><span>Schedule</span><span>Frequency</span><span>Period</span><span>Actions</span></div>
    ${d.reminders.length?d.reminders.map(r=>`<div class="table-row"><b>${escapeHtml(r.name)}<small style="display:block;color:var(--muted);font-weight:400">${escapeHtml(r.dosage||'Prescribed dose')}</small></b><span>${timeMarkup(r.time)}<small style="display:block;color:var(--muted)">${doseStatusSelect(r.id,r.today_status)}</small></span><span>${escapeHtml(r.frequency)}</span><span>${dateMarkup(r.start_date)}${r.end_date?' – '+dateMarkup(r.end_date):''}</span><div class="row-actions"><button data-edit-r="${r.id}">Edit</button><button data-delete-r="${r.id}">Delete</button></div></div>`).join(''):empty('No reminders yet')} </div>`;
    $('#addReminder').onclick=()=>openReminderModal();
    $$('[data-edit-r]').forEach(b=>b.onclick=()=>openReminderModal(d.reminders.find(r=>r.id==b.dataset.editR)));
    $$('[data-delete-r]').forEach(b=>b.onclick=()=>confirmDelete('reminder',b.dataset.deleteR));
    $$('[data-dose-id]').forEach(select=>select.onchange=()=>recordIntake(select.dataset.doseId,select.value));
  }
  function openReminderModal(r={}){
    openModal(`<h2>${r.id?'Edit':'Add'} medicine reminder</h2><form id="reminderForm" class="form-grid">
      <label>Medicine name<input name="name" maxlength="120" required value="${escapeHtml(r.name||'')}" placeholder="Prescribed medicine name"></label>
      <label>Dosage<input name="dosage" maxlength="80" value="${escapeHtml(r.dosage||'')}" placeholder="Use exactly as prescribed"></label>
      <label>Time<input name="time" type="time" required value="${r.time||'08:00'}"></label>
      <label>Frequency<select name="frequency">${['Daily','Twice daily','Every other day','Weekly'].map(v=>`<option ${r.frequency===v?'selected':''}>${v}</option>`).join('')}</select></label>
      <label>Start date<input name="start_date" type="date" required value="${r.start_date||new Date().toISOString().slice(0,10)}"></label>
      <label>End date<input name="end_date" type="date" value="${r.end_date||''}"></label>
      <div class="span2"><small style="color:var(--muted)">MediMind AI cannot recommend medicines or modify your prescribed schedule.</small></div>
      <div class="modal-actions span2"><button type="button" class="cancel" id="cancelModal">Cancel</button><button type="submit" class="primary">Review & Confirm</button></div></form>`);
    $('#cancelModal').onclick=closeModal;
    $('#reminderForm').onsubmit=async e=>{
      e.preventEvent?.();e.preventDefault();const f=new FormData(e.target),payload=Object.fromEntries(f.entries());
      try{const d=await api(r.id?`/api/reminders/${r.id}`:'/api/reminders',{method:r.id?'PUT':'POST',body:JSON.stringify(payload)});closeModal();showConfirmation(d.confirmation_id,'reminder')}catch(x){toast(x.message)}
    };
  }
  function confirmDelete(type,id){
    openModal(`<h2>Confirm deletion</h2><p style="color:var(--muted);font-size:12px">This request requires confirmation before anything is deleted.</p><div class="modal-actions"><button class="cancel" id="cancelModal">Cancel</button><button class="primary" id="approveDelete">Confirm Delete</button></div>`);
    $('#cancelModal').onclick=closeModal;
    $('#approveDelete').onclick=async()=>{
      try{
        const d=type==='reminder'?await api(`/api/reminders/${id}`,{method:'DELETE'}):await api(`/api/appointments/${id}`,{method:'DELETE'});
        closeModal();showConfirmation(d.confirmation_id,type);
      }catch(e){toast(e.message)}
    };
  }
  function showConfirmation(id,type){
    openModal(`<h2>Confirm important action</h2><p style="color:var(--muted);font-size:12px;line-height:1.6">Please review and approve this ${type==='appointment'?'appointment':'reminder'} change. No data has been saved yet.</p><div class="modal-actions"><button class="cancel" id="rejectAction">Reject</button><button class="primary" id="approveAction">Approve & Save</button></div>`);
    $('#rejectAction').onclick=async()=>confirmPending(id,false);
    $('#approveAction').onclick=async()=>confirmPending(id,true);
  }
  async function confirmPending(id,approved){
    try{await api(`/api/confirmations/${id}`,{method:'POST',body:JSON.stringify({approved})});closeModal();toast(approved?'Confirmed change saved':'Action cancelled');await navigate(state.page)}catch(e){toast(e.message)}
  }

  async function renderReports(box){
    const d=await api('/api/reports');state.reports=d.reports;
    box.innerHTML=pageHead('Medical Reports','Upload and summarize fictional or authorized PDF reports',
      '<button class="primary" id="openUpload">+ Upload PDF</button>')+
    `<div class="cards-grid"><section class="card card-pad col-7"><div class="card-title"><h3>Uploaded Reports</h3><span class="badge">${d.reports.length} FILES</span></div>
    ${d.reports.length?d.reports.map(r=>`<div class="report-row"><div class="file-icon">PDF</div><div><b>${escapeHtml(r.filename)}</b><small>Uploaded ${dateMarkup(r.created_at?.slice(0,10))}</small>${r.review_required?`<small class="review-warning">${escapeHtml(r.review_reason)}</small><small>${r.review_status==='demo_queued'?tr('Demo review request queued; it was not sent to a clinician.'):tr('Demo review only; not sent to a clinician.')}</small>`:''}</div><button class="text-button" data-open-report="${r.id}">Summary</button>${r.review_required&&r.review_status!=='demo_queued'?`<button class="text-button" data-report-review="${r.id}">Queue demo review</button>`:''}<button class="danger-link" data-delete-report="${r.id}">Delete</button></div>`).join(''):empty('No reports uploaded')}
    </section><section class="card card-pad col-5"><div class="card-title"><h3>Upload a report</h3></div><div id="uploadZone" class="upload-zone"><i>PDF</i><b>Choose or drop a PDF</b><span>Maximum size: 10 MB</span><input id="reportFile" type="file" accept=".pdf,application/pdf" style="margin-top:12px"></div><p style="font-size:9px;color:var(--muted);line-height:1.5">Uploads are extracted locally. Summary may omit context and is not a diagnosis. Review flags are unvalidated text heuristics; demo requests are not sent to a clinician.</p></section></div>`;
    $('#openUpload').onclick=()=>$('#reportFile').click();
    const upload=async(file)=>{
      if(!file)return;const fd=new FormData();fd.append('file',file);
      const res=await fetch('/api/reports',{method:'POST',body:fd});const data=await res.json();if(!res.ok){toast(data.error||'Upload failed');return}toast('Report analyzed');await renderReports(box);
    };
    $('#reportFile').onchange=e=>upload(e.target.files[0]);
    const zone=$('#uploadZone');zone.ondragover=e=>{e.preventDefault();zone.classList.add('drag')};zone.ondragleave=()=>zone.classList.remove('drag');zone.ondrop=e=>{e.preventDefault();zone.classList.remove('drag');upload(e.dataTransfer.files[0])};
    $$('[data-open-report]').forEach(b=>b.onclick=()=>{const r=d.reports.find(x=>x.id==b.dataset.openReport);openModal(`<h2>${escapeHtml(r.filename)}</h2>${r.review_required?`<p class="review-warning">${escapeHtml(r.review_reason)} ${r.review_status==='demo_queued'?tr('Demo review request queued; it was not sent to a clinician.'):tr('Demo review only; not sent to a clinician.')}</p>`:''}<div class="summary-text">${escapeHtml(formatReportSummary(r.summary))}</div>`)});
    $$('[data-report-review]').forEach(button=>button.onclick=async()=>{
      try{
        const result=await api(`/api/reports/${button.dataset.reportReview}/review`,{method:'POST'});
        toast(result.message);await renderReports(box);
      }catch(error){toast(error.message)}
    });
    $$('[data-delete-report]').forEach(b=>b.onclick=async()=>{openModal(`<h2>Delete report?</h2><p style="font-size:12px;color:var(--muted)">This permanently removes the PDF and saved summary.</p><div class="modal-actions"><button class="cancel" id="cancelModal">Cancel</button><button class="primary" id="confirmReportDelete">Delete Report</button></div>`);$('#cancelModal').onclick=closeModal;$('#confirmReportDelete').onclick=async()=>{await api(`/api/reports/${b.dataset.deleteReport}`,{method:'DELETE'});closeModal();toast('Report deleted');await renderReports(box)}})
    window.MediMindI18n.localize(box,state.language);
  }
  function formatReportSummary(summary){
    if(state.language==='en')return summary;
    const sections=summary.split('\n\n');
    const overview=sections[0]?.split('\n')||[];
    const reference=sections[1]?.split('\n')||[];
    const excerpt=overview.slice(1).join('\n');
    const ranges=reference.slice(1).join('\n');
    return `${tr('Plain-language overview')}\n${excerpt}\n\n${tr('Reference ranges shown in report')}\n${ranges}\n\n${tr('This summary is educational, may omit context, and is not a medical diagnosis. Discuss results with a qualified healthcare professional.')}`;
  }

  async function renderAppointments(box){
    const [ds,aps]=await Promise.all([api('/api/doctors'),api('/api/appointments')]);
    box.innerHTML=pageHead('Doctor Appointments','Clearly labeled demo doctors — no real hospital booking',
      '<button class="primary" id="bookAppointment">+ Book Appointment</button>')+
    `<div class="card card-pad"><div class="card-title"><h3>Your appointments</h3><span class="badge">DEMO DATA</span></div>
    ${aps.appointments.length?aps.appointments.map(a=>`<div class="table-row"><b>${escapeHtml(a.doctor)}</b><span>${escapeHtml(a.specialty)}</span><span>${dateMarkup(a.appointment_date)} · ${timeMarkup(a.appointment_time)}</span><span class="badge">${escapeHtml(a.status)}</span><div class="row-actions">${a.status==='Scheduled'?`<button data-reschedule-a="${a.id}">Reschedule</button><button data-cancel-a="${a.id}">Cancel</button>`:'—'}</div></div>`).join(''):empty('No appointments yet')}</div>`;
    $('#bookAppointment').onclick=()=>openAppointmentModal(ds.doctors);
    $$('[data-cancel-a]').forEach(b=>b.onclick=()=>confirmAppointmentDelete(b.dataset.cancelA));
    $$('[data-reschedule-a]').forEach(b=>b.onclick=()=>openAppointmentModal(ds.doctors,aps.appointments.find(a=>a.id==b.dataset.rescheduleA)));
  }
  function openAppointmentModal(doctors,existingAppointment=null,selectedDoctorId=null){
    const existingId=existingAppointment?.id||null;
    const selectedDoctor=existingAppointment?.doctor_id??doctors.find(doctor=>String(doctor.id)===String(selectedDoctorId))?.id??doctors[0]?.id;
    openModal(`<h2>${existingId?'Reschedule':'Book'} demo appointment</h2><form id="appointmentForm">
      ${existingId?'':'<div id="doctorGrid" class="doctor-grid">'+doctors.map(d=>`<button type="button" class="card doctor-card ${String(d.id)===String(selectedDoctor)?'selected':''}" data-doctor="${d.id}"><div class="doctor-avatar" style="background:${d.color}">${d.initials}</div><b>${escapeHtml(d.name)}</b><small>${escapeHtml(d.specialty)}</small><small class="available">${escapeHtml(d.available_days)}</small></button>`).join('')+'</div><input type="hidden" id="doctorId" value="'+(selectedDoctor??'')+'">'}
      <div class="form-grid" style="margin-top:14px"><label>Date<input id="appointmentDate" type="date" min="${new Date().toISOString().slice(0,10)}" value="${existingAppointment?.appointment_date||''}" required></label><label>Reason<textarea id="appointmentReason" rows="2" maxlength="300" placeholder="Reason for visit">${escapeHtml(existingAppointment?.reason||'')}</textarea></label></div>
      <label style="margin-top:12px">Available time slots</label><div class="slot-grid" id="slotGrid">${tr('Choose a date to view available slots.')}</div>
      <input type="hidden" id="appointmentTime" value="${existingAppointment?.appointment_time||''}"><div class="modal-actions"><button type="button" class="cancel" id="cancelModal">Cancel</button><button type="submit" class="primary">Review & Confirm</button></div></form>`);
    $('#cancelModal').onclick=closeModal;
    $$('[data-doctor]').forEach(b=>b.onclick=()=>{$$('.doctor-card').forEach(x=>x.classList.remove('selected'));b.classList.add('selected');$('#doctorId').value=b.dataset.doctor});
    const loadSlots=async()=>{
      const selectedDate=$('#appointmentDate').value;
      const selectedDoctor=existingAppointment?.doctor_id||$('#doctorId')?.value;
      $('#appointmentTime').value='';
      if(!selectedDate||!selectedDoctor){$('#slotGrid').textContent=tr('Choose a date to view available slots.');return}
      try{
        const appointmentQuery=existingAppointment?.id?`&appointment_id=${encodeURIComponent(existingAppointment.id)}`:'';
        const result=await api(`/api/appointments/slots?doctor_id=${encodeURIComponent(selectedDoctor)}&date=${encodeURIComponent(selectedDate)}${appointmentQuery}`);
        const slots=result.slots||[];
        $('#slotGrid').innerHTML=slots.map(slot=>`<button type="button" class="slot ${slot.time===existingAppointment?.appointment_time?'selected':''}" data-slot="${slot.time}" ${slot.available?'':'disabled'}>${timeMarkup(slot.time)}${slot.available?'':' · '+tr(slot.reason==='doctor_unavailable'?'Doctor unavailable':slot.reason==='time_passed'?'Time has passed':'Booked or reserved')}</button>`).join('')||tr('No appointment slots are available on this date.');
        const selected=$('#slotGrid .slot.selected:not(:disabled)')||$('#slotGrid .slot:not(:disabled)');
        if(selected){selected.classList.add('selected');$('#appointmentTime').value=selected.dataset.slot}
        $$('#slotGrid [data-slot]:not(:disabled)').forEach(button=>button.onclick=()=>{
          $$('#slotGrid .slot').forEach(item=>item.classList.remove('selected'));
          button.classList.add('selected');$('#appointmentTime').value=button.dataset.slot;
        });
      }catch(error){$('#slotGrid').textContent=error.message}
    };
    $('#appointmentDate').onchange=loadSlots;
    $$('[data-doctor]').forEach(b=>b.addEventListener('click',loadSlots));
    if(existingAppointment?.appointment_date)loadSlots();
    $('#appointmentForm').onsubmit=async e=>{
      e.preventDefault();
      if(!$('#appointmentTime').value){toast('Choose an available appointment slot.');return}
      const payload={doctor_id:Number(existingAppointment?.doctor_id||$('#doctorId')?.value),appointment_date:$('#appointmentDate').value,appointment_time:$('#appointmentTime').value,reason:$('#appointmentReason').value};
      try{const d=existingId?await api(`/api/appointments/${existingId}`,{method:'PUT',body:JSON.stringify(payload)}):await api('/api/appointments',{method:'POST',body:JSON.stringify(payload)});closeModal();showConfirmation(d.confirmation_id,'appointment')}catch(x){toast(x.message)}
    };
  }
  async function confirmAppointmentDelete(id){
    openModal(`<h2>Cancel appointment?</h2><p style="font-size:12px;color:var(--muted)">The demo appointment will remain in history as cancelled after confirmation.</p><div class="modal-actions"><button class="cancel" id="cancelModal">Keep</button><button class="primary" id="cancelConfirmed">Cancel Appointment</button></div>`);$('#cancelModal').onclick=closeModal;
    $('#cancelConfirmed').onclick=async()=>{try{const d=await api(`/api/appointments/${id}`,{method:'DELETE'});closeModal();showConfirmation(d.confirmation_id,'appointment')}catch(e){toast(e.message)}};
  }

  async function renderTracker(box){
    const d=await api('/api/health');
    state.health=d.records;
    box.innerHTML=pageHead('Personal Health Tracker','Record daily values and view trends over time',
      '<button class="primary" id="addHealth">+ Record Health Data</button>')+
    `<div class="cards-grid"><section class="card card-pad col-8"><div class="card-title"><h3>Heart Rate Trend</h3><span class="badge">BPM</span></div><div class="chart-wrap">${heartChart(d.records)}</div></section>
    <section class="card card-pad col-4"><div class="card-title"><h3>Latest Entry</h3><span class="badge">PERSONAL</span></div>${latestHealth(d.records)}</section>
    <section class="card card-pad col-12"><div class="card-title"><h3>Recent entries</h3></div><div class="table-list">${d.records.length?`<div class="table-row header"><span>Recorded</span><span>BP</span><span>Heart rate</span><span>Sleep / Water</span><span>Weight</span></div>`+d.records.map(r=>`<div class="table-row"><span>${escapeHtml(r.recorded_at?.slice(0,16).replace('T',' '))}</span><span>${r.systolic&&r.diastolic?r.systolic+'/'+r.diastolic:'—'}</span><span>${r.heart_rate??'—'} bpm</span><span>${r.sleep??'—'} h / ${r.water??'—'} L</span><b>${r.weight?r.weight+' kg':'—'}</b></div>`).join(''):empty('No health entries yet')}</div></section></div>`;
    $('#addHealth').onclick=()=>openHealthModal();
  }
  function heartChart(records){
    const values=records.filter(r=>r.heart_rate).slice(0,12).reverse().map(r=>r.heart_rate);
    if(!values.length)return empty('Record a heart rate to begin the chart');
    const w=700,h=180,p=25,min=Math.max(35,Math.min(...values)-10),max=Math.max(...values)+10;
    const pts=values.map((v,i)=>`${p+i*(w-p*2)/Math.max(1,values.length-1)},${h-p-(v-min)*(h-p*2)/(max-min||1)}`);
    const area=`${pts.join(' ')} ${w-p},${h-p} ${p},${h-p}`;
    return `<svg class="chart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><defs><linearGradient id="areaGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#70cbbd" stop-opacity=".35"/><stop offset="1" stop-color="#70cbbd" stop-opacity="0"/></linearGradient></defs><line class="chart-grid" x1="${p}" y1="${h-p}" x2="${w-p}" y2="${h-p}"/><line class="chart-grid" x1="${p}" y1="${h/2}" x2="${w-p}" y2="${h/2}"/><polygon class="chart-area" points="${area}"/><polyline class="chart-line" points="${pts.join(' ')}"/>${pts.map(p=>`<circle class="chart-dot" cx="${p.split(',')[0]}" cy="${p.split(',')[1]}" r="4"/>`).join('')}</svg>`;
  }
  function latestHealth(records){
    if(!records.length)return empty('No entries yet');
    const r=records[0];return `<div class="stat-grid" style="grid-template-columns:1fr 1fr"><div class="stat-card"><span>Temperature</span><b>${r.temperature??'—'}°C</b></div><div class="stat-card"><span>Heart rate</span><b>${r.heart_rate??'—'} bpm</b></div><div class="stat-card"><span>Sleep</span><b>${r.sleep??'—'} h</b></div><div class="stat-card"><span>Water</span><b>${r.water??'—'} L</b></div></div>`;
  }
  function openHealthModal(){
    openModal(`<h2>Record health information</h2><form id="healthForm" class="form-grid">
      <label>Temperature (°C)<input name="temperature" type="number" min="34" max="43" step="0.1" placeholder="36.7"></label>
      <label>Heart rate (bpm)<input name="heart_rate" type="number" min="25" max="250" placeholder="68"></label>
      <label>Systolic BP (mmHg)<input name="systolic" type="number" min="50" max="300" placeholder="118"></label>
      <label>Diastolic BP (mmHg)<input name="diastolic" type="number" min="30" max="200" placeholder="76"></label>
      <label>Sleep (hours)<input name="sleep" type="number" min="0" max="24" step="0.1" placeholder="7.5"></label>
      <label>Water (liters)<input name="water" type="number" min="0" max="30" step="0.1" placeholder="1.8"></label>
      <label class="span2">Weight (kg)<input name="weight" type="number" min="1" max="500" step="0.1" placeholder="68.4"></label>
      <div class="modal-actions span2"><button type="button" class="cancel" id="cancelModal">Cancel</button><button type="submit" class="primary">Save Entry</button></div></form>`);
    $('#cancelModal').onclick=closeModal;
    $('#healthForm').onsubmit=async e=>{e.preventDefault();const payload=Object.fromEntries(new FormData(e.target).entries());try{await api('/api/health',{method:'POST',body:JSON.stringify(payload)});closeModal();toast('Health entry saved');await renderTracker($('#pageContainer'))}catch(x){toast(x.message)}};
  }

  async function renderAgents(box){
    const d=await api('/api/activity');
    box.innerHTML=pageHead('Agent Activity','Transparent view of MediMind’s specialized agent workflow')+
    `<div class="cards-grid"><section class="card card-pad col-8"><div class="card-title"><h3>Workflow Timeline</h3><span class="badge">${d.activity.length} EVENTS</span></div><div class="activity-stream">${d.activity.length?d.activity.map((a,i)=>`<div class="activity-item"><i class="activity-dot"></i><div><b>${escapeHtml(a.agent)}</b><small>${escapeHtml(a.detail)}</small><small>${escapeHtml(a.created_at||'')}</small></div></div>`).join(''):empty('No agent activity yet')}</div></section>
    <section class="card card-pad col-4"><div class="card-title"><h3>Architecture</h3><span class="badge">LANGGRAPH</span></div><div class="agent-step"><i>1</i><div><b>User Input Agent</b><span>Receives and normalizes the request</span></div></div><div class="agent-step"><i>2</i><div><b>Main Orchestrator</b><span>Identifies intent and routes the task</span></div></div><div class="agent-step"><i>3</i><div><b>Specialist Agent</b><span>Processes with an appropriate tool</span></div></div><div class="agent-step"><i>4</i><div><b>Response Agent</b><span>Safety checks and prepares the reply</span></div></div></section></div>`;
  }
  function renderProfile(box){
    box.innerHTML=pageHead('Profile','Personal workspace and account controls')+
    `<div class="cards-grid"><section class="card card-pad col-4 profile-card"><div class="avatar">${escapeHtml(state.user.name.split(' ').map(x=>x[0]).join('').slice(0,2).toUpperCase())}</div><h3>${escapeHtml(state.user.name)}</h3><p>@${escapeHtml(state.user.username)}</p><span class="badge">MEDIMIND ACCOUNT</span></section>
    <section class="card card-pad col-8"><div class="card-title"><h3>Account data</h3></div><div class="setting-row"><div><b>Export account data</b><small>Download your health and account records as JSON</small></div><button class="secondary" id="exportProfile">Export JSON</button></div><div class="setting-row"><div><b>Delete account and all health data</b><small>Permanently removes reminders, reports, appointments, chat, and records</small></div><button class="secondary" id="deleteProfile" style="color:var(--danger)">Delete</button></div></section></div>`;
    $('#exportProfile').onclick=async()=>{
      try{
        const data=await api('/api/account/export');
        const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});
        const url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download='medimind-account-export.json';link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      }catch(error){toast(error.message)}
    };
    $('#deleteProfile').onclick=()=>{
      openModal(`<h2>Delete account?</h2><p style="font-size:12px;color:var(--muted)">This permanently deletes all account data. This action cannot be undone.</p><div class="modal-actions"><button class="cancel" id="cancelModal">Cancel</button><button class="primary" id="confirmAccountDelete">Delete Everything</button></div>`);
      $('#cancelModal').onclick=closeModal;
      $('#confirmAccountDelete').onclick=async()=>{
        await api('/api/account',{method:'DELETE'});
        closeModal();sessionStorage.clear();location.reload();
      };
    };
  }
  async function renderSettings(box){
    const audit=await api('/api/audit?limit=20');
    box.innerHTML=pageHead('Settings','Application preferences')+
    `<div class="cards-grid"><section class="card card-pad col-12" style="max-width:760px"><div class="settings-list">
    <div class="setting-row"><div><b>Dark mode</b><small>Use a low-light interface theme</small></div><button class="toggle ${state.theme==='dark'?'on':''}" id="settingsTheme"><i></i></button></div>
    <div class="setting-row"><div><b>Medication notifications</b><small>Browser notifications are not implemented in this demo. Dose status is tracked manually.</small></div><span class="badge">Unavailable in demo</span></div>
    <div class="setting-row"><div><b>AI provider mode</b><small id="settingsAiDescription">Checking provider configuration…</small></div><span class="badge" id="settingsAiMode">Checking…</span></div>
    </div></section>
    <section class="card card-pad col-12"><div class="card-title"><h3>Privacy & access audit</h3><span class="badge">${audit.entries.length} EVENTS</span></div>
    <p class="audit-note">${escapeHtml(audit.privacy_note)}</p>
    <div class="table-list audit-list"><div class="table-row header"><span>Method</span><span>Route</span><span>Status</span><span>Time</span></div>
    ${audit.entries.length?audit.entries.map(entry=>`<div class="table-row"><b>${escapeHtml(entry.method)}</b><span class="audit-resource">${escapeHtml(entry.resource)}</span><span>${entry.response_status}</span><span>${escapeHtml(entry.created_at)}</span></div>`).join(''):empty('No access events recorded yet')}</div></section></div>`;
    $('#settingsTheme').onclick=e=>{$('#themeButton').click();e.currentTarget.classList.toggle('on')};
    refreshAiStatus();
  }

  $('#notificationButton').onclick=()=>navigate('reminders');
  checkSession();
})();
