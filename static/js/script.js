"use strict";
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const state = {
  view:"explore", category:"", q:"", sort:"catalogue", page:1, catalogue:null, categories:[],
  workspace:null, workspaceBusy:false, compared:new Map(), matches:[], chat:null, chatBusy:false,
  catalogueController:null, chatController:null, toastTimer:null,
};
const statuses = {saved:"Saved", researching:"Researching", ready:"Ready to apply", applied:"Applied"};
const detailFields = [
  ["Eligibility criteria","eligibility_criteria"],["Minimum age","minimum_age"],["Maximum age","maximum_age"],
  ["Gender eligibility","gender_eligibility"],["Income limit","income_limit"],["Location","state_eligibility"],
  ["Education requirement","education_requirement"],["Occupation requirement","occupation_requirement"],
  ["Benefits","benefits"],["Application process","application_process"],["Required documents","required_documents"]
];
function safeLink(raw) {
  try {const url=new URL(raw); return url.protocol==="https:" ? url.href:null;} catch {return null;}
}
async function api(url, options={}) {
  const res = await fetch(url, {credentials:"same-origin", ...options, headers:{
    Accept:"application/json", ...(options.body ? {"Content-Type":"application/json"}:{}), ...options.headers
  }});
  let data;
  try {data=await res.json();} catch {throw new Error("The service returned an unexpected response. Please retry.");}
  if (!res.ok) throw new Error(data.error || "The request failed. Please try again.");
  return data;
}
function toast(message) {
  $("toast").textContent=message; $("toast").hidden=false; clearTimeout(state.toastTimer);
  state.toastTimer=setTimeout(()=>{$("toast").hidden=true;},4000);
}
function empty(title,description,action="") {
  return `<div class="empty-state"><h3>${esc(title)}</h3><p>${esc(description)}</p>${action}</div>`;
}
function showView() {
  const target=location.hash.slice(1);
  const view=["explore","matches","shortlist"].includes(target)?target:"explore";
  if(target==="main") return;
  for(const el of document.querySelectorAll(".view")) el.hidden=el.id!==`view-${view}`;
  for(const link of document.querySelectorAll("[data-view]")) {
    if(link.dataset.view===view) link.setAttribute("aria-current","page"); else link.removeAttribute("aria-current");
  }
  if(view!==state.view) window.scrollTo(0,0);
  state.view=view;
  if(view==="shortlist") renderWorkspace();
}
function isSaved(id) {return Boolean(state.workspace?.items.some(i=>i.scheme.scheme_id===id));}
function card(s, match=false) {
  const id=esc(s.scheme_id), saved=isSaved(s.scheme_id), checked=state.compared.has(s.scheme_id);
  const reasons=match?`<div class="match-reasons"><strong>${esc(s.eligibility_status)}</strong><ul>${(s.recommendation_reasons||[]).map(r=>`<li>${esc(r)}</li>`).join("")}</ul><p class="muted">${esc((s.verification_notes||[]).length)} criteria to verify. Open details for the complete notes.</p></div>`:"";
  return `<article class="scheme-card">
    <div class="card-top"><span class="category-tag">${esc(s.category)}</span><button type="button" class="card-save ${saved?"selected":""}" data-save="${id}" aria-pressed="${saved}" aria-label="${saved?"Remove from":"Save to"} shortlist: ${esc(s.scheme_name)}" title="${saved?"Remove from":"Save to"} shortlist" ${!state.workspace||state.workspaceBusy?"disabled":""}>${saved?"✓ Saved":"+ Save"}</button></div>
    <h3>${esc(s.scheme_name)}</h3><p class="department">${esc(s.government_department)}</p>
    <p class="description">${esc(s.description)}</p>${reasons}
    <div class="card-actions"><button type="button" class="button button-outline" data-details="${id}" ${match?'data-match="true"':""}>View details <span aria-hidden="true">→</span></button><label class="compare-control"><input type="checkbox" data-compare="${id}" ${checked?"checked":""}> Compare</label></div></article>`;
}
function renderCards() {
  if(state.catalogue) $("catalogue-grid").innerHTML=state.catalogue.schemes.length?state.catalogue.schemes.map(s=>card(s)).join(""):empty("No schemes found","Try a different keyword or clear your filters.",'<button class="button button-outline" data-reset type="button">Clear filters</button>');
  if(state.chat?.stage==="complete") $("match-grid").innerHTML=state.matches.length?state.matches.map(s=>card(s,true)).join(""):empty("No candidates found","Try another focus area, or skip optional criteria to broaden your search.",'<button class="button button-outline" data-followup="restart" type="button">Find other matches</button>');
}
function renderCategories() {
  $("categories").innerHTML=[{name:"",count:state.categories.reduce((n,x)=>n+x.count,0)},...state.categories].map(c=>`<button type="button" data-category="${esc(c.name)}" class="chip ${state.category===c.name?"active":""}" aria-pressed="${state.category===c.name}">${esc(c.name||"All schemes")} <span>${c.count}</span></button>`).join("");
}
async function loadCategories(){
  try{
    const data=await api("/api/categories");
    state.categories=data.categories; $("hero-count").textContent=data.total; $("hero-categories").textContent=data.categories.length; renderCategories();
  }catch { $("categories").innerHTML='<button type="button" class="chip active" data-category="">All schemes</button><button type="button" class="chip" data-retry-categories>Retry categories</button>'; }
}
function renderPagination(){
  const p=state.catalogue; if(!p||p.total_pages<=1){$("pagination").innerHTML="";return;}
  const nums=new Set([1,p.total_pages]); for(let i=Math.max(1,p.page-2);i<=Math.min(p.total_pages,p.page+2);i++) nums.add(i);
  let previous=0;
  $("pagination").innerHTML=`<button type="button" data-page="${p.page-1}" aria-label="Previous page" ${p.page<=1?"disabled":""}>‹</button>`+[...nums].sort((a,b)=>a-b).map(n=>{const dots=previous&&n-previous>1?"<span>…</span>":"";previous=n;return `${dots}<button type="button" data-page="${n}" aria-label="Page ${n}" ${n===p.page?'aria-current="page"':""}>${n}</button>`;}).join("")+`<button type="button" data-page="${p.page+1}" aria-label="Next page" ${p.page>=p.total_pages?"disabled":""}>›</button>`;
}
async function loadCatalogue(){
  state.catalogueController?.abort(); const controller=new AbortController(); state.catalogueController=controller;
  state.catalogue=null; $("catalogue-grid").setAttribute("aria-busy","true"); $("result-count").textContent="Loading schemes…";
  $("catalogue-grid").innerHTML='<div class="placeholder"></div>'.repeat(6); $("pagination").innerHTML="";
  $("reset-filters").hidden=!(state.q||state.category||state.sort!=="catalogue");
  const params=new URLSearchParams({page:state.page,limit:12,sort:state.sort,q:state.q,category:state.category});
  try{
    const data=await api("/api/schemes?"+params,{signal:controller.signal});
    if(controller.signal.aborted)return;
    state.catalogue=data;
    const start=(data.page-1)*data.page_size+1;
    $("result-count").textContent=data.count ? `Showing ${start}–${start+data.schemes.length-1} of ${data.count} schemes` : "0 schemes found";
    renderCards();renderPagination();
  }catch(e){if(e.name==="AbortError")return; $("result-count").textContent="Could not load schemes";$("catalogue-grid").innerHTML=empty("Catalogue unavailable",e.message,'<button data-retry-catalogue class="button button-outline" type="button">Try again</button>');}
  finally{if(!controller.signal.aborted)$("catalogue-grid").setAttribute("aria-busy","false");}
}
function resetFilters(){state.q="";state.category="";state.sort="catalogue";state.page=1;$("search").value="";$("sort").value="catalogue";renderCategories();loadCatalogue();}
function findScheme(id){return state.catalogue?.schemes.find(s=>s.scheme_id===id)||state.matches.find(s=>s.scheme_id===id)||state.workspace?.items.find(i=>i.scheme.scheme_id===id)?.scheme;}
function refreshCompare(){
  const n=state.compared.size; $("compare-tray").hidden=n===0; $("compare-count").textContent=`${n} of 3 selected`;
  $("compare-names").textContent=[...state.compared.values()].map(s=>s.scheme_name).join(" · ");
  $("open-compare").disabled=n<2;
  for(const el of document.querySelectorAll("[data-compare]")) el.checked=state.compared.has(el.dataset.compare);
}
let workspaceError="";
async function loadWorkspace(){
  try{state.workspace=await api("/api/workspace");workspaceError="";}catch(e){workspaceError=e.message;}
  renderWorkspace();renderCards();
}
function renderWorkspace(){
  const data=state.workspace; $("nav-count").textContent=data?.total??0;
  $("summary-grid").innerHTML=Object.entries(statuses).map(([key,label])=>`<div class="summary-card"><span>${label}</span><strong>${data?data.counts[key]:"—"}</strong></div>`).join("");
  $("shortlist-list").setAttribute("aria-busy",String(!data&&!workspaceError));
  $("clear-workspace").hidden=!data?.total; $("clear-workspace").disabled=state.workspaceBusy;
  $("shortlist-description").textContent=data?`${data.total} saved scheme${data.total===1?"":"s"}`:"Your private workspace";
  if(!data){$("shortlist-list").innerHTML=workspaceError?empty("Workspace unavailable",workspaceError,'<button class="button button-outline" data-retry-workspace type="button">Try again</button>'):"<p>Loading…</p>";return;}
  $("shortlist-list").innerHTML=data.items.length?data.items.map(({scheme:s,status,available})=>`<article class="saved-row"><div><span class="category-tag">${esc(s.category)}</span><h3>${esc(s.scheme_name)}</h3><p class="department">${esc(s.government_department)}</p>${!available?'<p class="error-text">No longer in the active catalogue.</p>':""}</div><div class="actions"><label class="status-label">Status <select class="status-select" data-status="${esc(s.scheme_id)}" aria-label="Tracking status for ${esc(s.scheme_name)}" ${state.workspaceBusy?"disabled":""}>${Object.entries(statuses).map(([key,label])=>`<option value="${key}" ${status===key?"selected":""}>${label}</option>`).join("")}</select></label>${available?`<button data-details="${esc(s.scheme_id)}" class="button button-outline" type="button">Details</button>`:""}<button data-remove="${esc(s.scheme_id)}" class="text-button danger" type="button" ${state.workspaceBusy?"disabled":""}>Remove</button></div></article>`).join(""):empty("Your shortlist is empty","Save schemes as you browse to organize your next steps.",'<a class="button button-primary" href="#explore">Explore schemes →</a>');
}
async function mutateWorkspace(method,id,body){
  if(state.workspaceBusy)return;
  if(!state.workspace){toast("Your workspace is not ready. Please retry.");await loadWorkspace();return;}
  state.workspaceBusy=true; renderCards();renderWorkspace();
  try{
    state.workspace=await api("/api/workspace"+(id?"/schemes/"+encodeURIComponent(id):""),{
      method,headers:{"X-CSRF-Token":state.workspace.csrf_token},...(body?{body:JSON.stringify(body)}:{})
    });
    toast(method==="PUT"?"Saved to your shortlist.":method==="PATCH"?"Tracking status updated.":id?"Removed from shortlist.":"Shortlist cleared.");
  }catch(e){toast(e.message);await loadWorkspace();}
  finally{state.workspaceBusy=false;renderCards();renderWorkspace();updateDialogSave();}
}
const dialog=$("detail-dialog");
let dialogRequest=0, dialogScheme=null;
function openDialog(type){
  dialogScheme=null; $("dialog-type").textContent=type;
  $("dialog-content").innerHTML='<h2 id="dialog-title">Loading…</h2>';
  if(!dialog.open)dialog.showModal();
}
function updateDialogSave(){
  const b=$("dialog-save");if(!b||!dialogScheme)return;
  const saved=isSaved(dialogScheme.scheme_id);b.textContent=saved?"Remove from shortlist":"Save to shortlist";
  b.disabled=!state.workspace||state.workspaceBusy;b.setAttribute("aria-pressed",String(saved));
}
async function openDetails(id,match){
  const token=++dialogRequest;openDialog("SCHEME DETAILS");
  try{
    const {scheme:s}=await api("/api/scheme/"+encodeURIComponent(id));
    if(token!==dialogRequest||!dialog.open)return;
    dialogScheme=s;
    const m=match?state.matches.find(x=>x.scheme_id===id):null, url=safeLink(s.official_website);
    $("dialog-content").innerHTML=`<span class="category-tag">${esc(s.category)}</span><h2 id="dialog-title">${esc(s.scheme_name)}</h2><p class="department">${esc(s.government_department)}</p><p>${esc(s.description)}</p>
      ${m?`<div class="match-reasons"><strong>Why this appeared</strong><ul>${m.recommendation_reasons.map(x=>`<li>${esc(x)}</li>`).join("")}</ul><strong>What to verify</strong><ul>${m.verification_notes.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></div>`:""}
      <dl class="detail-grid">${detailFields.map(([label,key])=>`<div><dt>${label}</dt><dd>${esc(s[key]||"Unknown — verify")}</dd></div>`).join("")}</dl>
      <div class="notice"><strong>${esc(s.verification_status)}</strong><p>${esc(s.source_note)}. Confirm current eligibility and procedures through an official source.</p></div>
      <div class="actions"><button id="dialog-save" data-save="${esc(s.scheme_id)}" class="button button-primary" type="button">Save to shortlist</button>${url?`<a class="button button-outline" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Open official portal ↗</a>`:""}</div>`;
    updateDialogSave();
  }catch(e){if(token===dialogRequest&&dialog.open)$("dialog-content").innerHTML=`<h2 id="dialog-title">Could not load details</h2><p>${esc(e.message)}</p><button class="button button-outline" data-details="${esc(id)}" type="button">Retry</button>`;}
}
async function openComparison(){
  if(state.compared.size<2)return;
  const token=++dialogRequest;openDialog("SCHEME COMPARISON");
  const p=new URLSearchParams();for(const id of state.compared.keys())p.append("id",id);
  try{
    const {schemes}=await api("/api/compare?"+p);
    if(token!==dialogRequest||!dialog.open)return;
    const fields=[["Focus area","category"],["Department","government_department"],["Overview","description"],...detailFields,["Verification","verification_status"]];
    $("dialog-content").innerHTML=`<h2 id="dialog-title">Compare schemes</h2><p class="muted">Review requirements side by side. Unknown values require verification.</p><div class="compare-table-wrap" tabindex="0" aria-label="Scrollable scheme comparison"><table class="compare-table"><thead><tr><th scope="col">Criteria</th>${schemes.map(s=>`<th scope="col">${esc(s.scheme_name)}</th>`).join("")}</tr></thead><tbody>${fields.map(([label,key])=>`<tr><th scope="row">${label}</th>${schemes.map(s=>`<td>${esc(s[key]||"Unknown — verify")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }catch(e){if(token===dialogRequest&&dialog.open)$("dialog-content").innerHTML=`<h2 id="dialog-title">Comparison unavailable</h2><p>${esc(e.message)}</p>`;}
}
function chatBusy(busy){state.chatBusy=busy;for(const node of document.querySelectorAll("#match-question button,#match-question input,#match-complete button,#start-match"))node.disabled=busy;}
function renderChat(focus=true){
  const c=state.chat,done=c?.stage==="complete"; $("match-start").hidden=Boolean(c);$("match-question").hidden=!c||done;$("match-complete").hidden=!done;$("match-results").hidden=!done;
  if(!c)return;
  if(done){state.matches=c.recommendations||[];$("match-summary").textContent=`${state.matches.length} candidates found`;$("match-reply").textContent=c.reply;renderCards();return;}
  $("step-label").textContent=`Question ${c.progress.current} of ${c.progress.total}`;$("progress").max=c.progress.total;$("progress").value=c.progress.current;
  $("question").textContent=c.question;$("question-note").textContent=c.optional?"Optional · Skip if you prefer not to answer.":"Choose an area or describe your need.";
  $("options").innerHTML=(c.options||[]).map(option=>`<button class="button button-outline" data-answer="${esc(option)}" type="button">${esc(option)}</button>`).join("");
  $("answer-form").hidden=c.input_type==="select"&&c.stage!=="interests";$("answer").value="";
  $("answer").inputMode=c.input_type==="number"?"numeric":"text";$("answer").placeholder=c.input_type==="number"?"Enter a whole number":c.stage==="interests"?"e.g. college scholarship":c.stage==="state"?"e.g. Rajasthan":"Type your answer";
  $("skip-answer").hidden=!c.optional;$("match-error").textContent=c.reply!==c.question&&!c.reply.startsWith("Let’s start fresh")?c.reply:"";
  if(focus)$("question").focus();
}
async function sendChat(message,stage=state.chat?.stage||"start"){
  if(state.chatBusy)return;
  const controller=new AbortController();state.chatController=controller;chatBusy(true);$("match-error").textContent="";
  try{state.chat=await api("/api/chat",{method:"POST",body:JSON.stringify({message,stage,profile:stage==="start"?{}:state.chat?.profile||{}}),signal:controller.signal});renderChat();}
  catch(e){if(e.name!=="AbortError"){if(state.chat&&state.chat.stage!=="complete")$("match-error").textContent=e.message;else toast(e.message);}}
  finally{chatBusy(false);}
}
function onClick(e){
  const button=e.target.closest("button");if(!button)return;
  const d=button.dataset;
  if("category" in d){state.category=d.category;state.page=1;renderCategories();loadCatalogue();}
  else if("page" in d){state.page=Number(d.page);loadCatalogue();$("catalogue-title").scrollIntoView({block:"start"});}
  else if("details" in d)openDetails(d.details,d.match==="true");
  else if("save" in d)mutateWorkspace(isSaved(d.save)?"DELETE":"PUT",d.save);
  else if("remove" in d)mutateWorkspace("DELETE",d.remove);
  else if("answer" in d)sendChat(d.answer);
  else if("followup" in d)sendChat(d.followup);
  else if("reset" in d)resetFilters();
  else if("retryCatalogue" in d)loadCatalogue();
  else if("retryCategories" in d)loadCategories();
  else if("retryWorkspace" in d)loadWorkspace();
}
document.addEventListener("click",onClick);
document.addEventListener("change",e=>{
  if(e.target.matches("[data-compare]")){
    const id=e.target.dataset.compare;
    if(e.target.checked){if(state.compared.size>=3){e.target.checked=false;toast("Compare up to three schemes at a time.");return;}const s=findScheme(id);if(s)state.compared.set(id,s);}
    else state.compared.delete(id);
    refreshCompare();
  }else if(e.target.matches("[data-status]"))mutateWorkspace("PATCH",e.target.dataset.status,{status:e.target.value});
});
$("search-form").addEventListener("submit",e=>{e.preventDefault();state.q=$("search").value.trim();state.page=1;loadCatalogue();});
$("sort").addEventListener("change",()=>{state.sort=$("sort").value;state.page=1;loadCatalogue();});
$("reset-filters").addEventListener("click",resetFilters);
$("clear-compare").addEventListener("click",()=>{state.compared.clear();refreshCompare();});
$("open-compare").addEventListener("click",openComparison);
$("clear-workspace").addEventListener("click",()=>{if(confirm("Remove every saved scheme from this browser workspace?"))mutateWorkspace("DELETE");});
$("close-dialog").addEventListener("click",()=>dialog.close());
dialog.addEventListener("close",()=>{dialogRequest++;dialogScheme=null;});
$("start-match").addEventListener("click",()=>sendChat("","start"));
$("restart-question").addEventListener("click",()=>sendChat("","start"));
$("answer-form").addEventListener("submit",e=>{e.preventDefault();sendChat($("answer").value);});
$("skip-answer").addEventListener("click",()=>sendChat("skip"));
window.addEventListener("hashchange",showView);
showView();loadCategories();loadWorkspace();loadCatalogue();
