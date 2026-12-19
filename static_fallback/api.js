/* Browser-only educational catalogue API; parity-tested against Python. */
"use strict";
function createStaticApi(snapshot, storage) {
  const {schemes, flow, states, skip, interestTerms, nonInterests} = snapshot;
  const byId = new Map(schemes.map(s => [s.scheme_id, s]));
  const statuses = ["saved", "researching", "ready", "applied"];
  const key = "sarkari-saathi.static.shortlist.v1";
  const lower = v => String(v ?? "").trim().toLowerCase();
  const cmp = (a,b) => a < b ? -1 : a > b ? 1 : 0;
  const unique = arr => [...new Set(arr)];
  const unknown = v => ["", "unknown", "unknown - verify", "not catalogued", "not applicable", "n/a"].includes(lower(v));
  const number = v => {
    const match = unknown(v) ? null : String(v).match(/\d[\d,]*(?:\.\d+)?/);
    return match ? Number(match[0].replace(/,/g,"")) : null;
  };
  function matches(v, rule) {
    if (!v || unknown(rule)) return null;
    rule = lower(rule);
    if (["all india","all states","all genders","any","open to all"].includes(rule)) return true;
    const terms = lower(v).split(/\s+/).map(t => t.replace(/[.*+?^{}()|[\]\\$]/g, "\\$&"));
    if (!terms[0]) return null;
    terms[terms.length-1] += "s?";
    const pattern = new RegExp("(?<![\\w])" + terms.join("[\\s-]+") + "(?![\\w])", "g");
    for (const match of rule.matchAll(pattern)) {
      const prefix = rule.slice(Math.max(0,match.index-48),match.index);
      if (!/(?:\b(?:not|except|excluding)\s+(?:(?:the|state\s+of)\s+)*|non-)$/.test(prefix)) return true;
    }
    return false;
  }
  function gender(v, rule) {
    const x = lower(v).replace(/[^a-z]/g,"");
    const women = ["woman","women","female"], men = ["man","men","male"];
    const candidates = women.includes(x) ? women : men.includes(x) ? men : [v];
    const results = candidates.map(candidate => matches(candidate, rule));
    return results.includes(true) ? true : results.every(r => r === false) ? false : null;
  }
  function recommend(profile, limit=12) {
    const results = [];
    for (const s of schemes) {
      let points=0;
      const reasons=[], notes=[];
      let interests = profile.interests || [];
      if (typeof interests === "string") interests=interests.split(/[,;]/);
      if (interests.map(lower).filter(Boolean).some(t => lower(s.category).includes(t) || t.includes(lower(s.category)) || lower(s.scheme_name).includes(t))) {
        points+=6; reasons.push("Matches your interest in "+s.category.toLowerCase()+".");
      }
      if (profile.age != null) {
        const min=number(s.minimum_age),max=number(s.maximum_age);
        if ((min!==null && profile.age<min)||(max!==null && profile.age>max)) continue;
        if (min!==null || max!==null) {points+=2;reasons.push("Your age is within the listed age range.");}
        else notes.push("Age criteria are not catalogued.");
      }
      if (profile.annual_income != null) {
        const max=number(s.income_limit);
        if (max!==null && profile.annual_income>max) continue;
        if (max!==null) {points+=2;reasons.push("Your stated income is within the listed limit.");}
        else notes.push("Income criteria are not catalogued.");
      }
      let conflict=false;
      for (const [field,rule,label,weight] of [
        ["state","state_eligibility","State",3], ["gender","gender_eligibility","Gender",1],
        ["education","education_requirement","Education",1],["occupation","occupation_requirement","Occupation",2]
      ]) {
        const value = profile[field] || (field==="occupation" ? profile.employment_status : null);
        if (!value) continue;
        const match=(field==="gender"?gender:matches)(value,s[rule]);
        if (match===false) {conflict=true;break;}
        if (match===true) {points+=weight;reasons.push(label+" information is consistent with the listed criteria.");}
        else notes.push(label+" criteria are not catalogued.");
      }
      if (conflict) continue;
      if (profile.category) {
        const labels=["SC","ST","OBC","EBC","EWS","General","Minority"].filter(label=>new RegExp("\\b"+label+"\\b","i").test(s.eligibility_criteria));
        if (labels.length) {
          if (!labels.map(lower).includes(lower(profile.category))) continue;
          points++;reasons.push("Your social category is listed in the eligibility criteria.");
        } else notes.push("Social category criteria are not catalogued.");
      }
      if (!reasons.length) reasons.push("Shown as a candidate because no listed rule conflicts with the information provided.");
      results.push({...s,relevance_score:Math.min(100,25+points*8),recommendation_reasons:reasons,
        verification_notes:unique(notes),eligibility_status:notes.length?"Needs verification":"No listed conflicts"});
    }
    return results.sort((a,b)=>b.relevance_score-a.relevance_score||cmp(lower(b.scheme_name),lower(a.scheme_name))).slice(0,limit);
  }
  function question(i) {
    const [stage,question,input_type,options,optional]=flow[i];
    return {stage,question,input_type,options,optional,progress:{current:i+1,total:flow.length}};
  }
  function parse(stage,text,options) {
    const v=lower(text);
    if (stage==="age" || stage==="annual_income") {
      let n=text.replace(/^(?:₹|rs\.?|inr)\s*/i,"");
      n=stage==="age"?n.replace(/\s*years?\s*(?:old)?$/i,""):n.replace(/\s*(?:rupees?|per year|annually|annual)$/i,"");
      if (!/^(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})$/.test(n)) throw Error("Enter "+(stage==="age"?"age":"annual family income")+" as a whole number, or choose Skip.");
      n=Number(n.replace(/,/g,""));
      if (stage==="age" && n>120) throw Error("Please enter an age between 0 and 120.");
      if (stage==="annual_income" && n>1000000000) throw Error("Please enter an annual income between 0 and 1,000,000,000.");
      return n;
    }
    if (stage==="interests") {
      if (text.length>100) throw Error("Keep your focus area to 100 characters or fewer.");
      if (nonInterests.includes(v)||!/[a-z]{2}/.test(v)) throw Error("Choose a listed focus area or describe a related need, such as a scholarship, farm support, healthcare or housing.");
      if (!options.map(lower).includes(v) && !(v.match(/[a-z]+/g)||[]).some(x=>interestTerms.includes(x))) throw Error("I couldn’t match that to a scheme area. Choose one of the listed areas or mention a related need.");
      return [text];
    }
    if (stage==="state") {
      const name=v.replace(/^(?:i am from|i'm from|i live in|i am in|from|live in|located in)\s+/,"").replace(/[.,\s]+$/,"");
      if (!Object.hasOwn(states,name)) throw Error("Enter an Indian state or union territory, or choose Skip.");
      return states[name];
    }
    if (stage==="occupation") {
      if (text.length<2||text.length>100||!/[a-zA-Z]{2}/.test(text)) throw Error("Enter a short occupation or work area (2 to 100 characters), or choose Skip.");
      return text;
    }
    const option=options.find(c=>lower(c)===v);
    if (!option) throw Error("Please choose one of the listed options, or choose Skip.");
    return lower(option)==="prefer not to say"?null:option;
  }
  function chat({stage="interests",message="",profile={}}) {
    profile={...profile};
    if (stage==="start") return {reply:question(0).question,profile:{},...question(0)};
    if (stage==="complete") {
      const text=lower(message).replace(/[^a-z ]/g," ").trim().replace(/\s+/g," ");
      if (["restart","start over","new search","reset"].includes(text)) return {reply:"Let’s start fresh. What would you like help with?",profile:{},...question(0)};
      const more=["more","show more","more schemes","more options","see more"].includes(text);
      let reply;
      if (["why","why this","why recommended","why was this recommended","explain","explain ranking"].includes(text)) reply="Candidates are ranked using the information you shared and any criteria explicitly listed in the dataset. Unknown rules are not assumed to match; they are flagged for verification.";
      else if (more) reply="Here are more candidates. The score is a relative rule-match score, not a probability of approval.";
      else if (text) reply="I can explain why these candidates appeared, show more schemes, or start a new search. For scheme-specific rules, open its details and verify with the official department.";
      else reply="Choose a follow-up: ask ‘why’, request ‘more schemes’, or restart.";
      return {reply,stage:"complete",profile,recommendations:recommend(profile,more?25:12)};
    }
    const i=flow.findIndex(step=>step[0]===stage);
    if (i<0) throw Error("Unknown conversation stage. Restart the conversation to continue.");
    const current=question(i);
    const value=message.trim();
    if (!value||(current.optional&&skip.includes(lower(value)))) {
      if (!current.optional) return {reply:"Choose an area or type a short interest so I can focus the search.",profile,...current};
      delete profile[stage];
    } else {
      try {
        const answer=parse(stage,value,current.options);
        if (answer!==null) profile[stage]=answer; else delete profile[stage];
      } catch(e) {return {reply:e.message,profile,...current};}
    }
    if (i+1<flow.length) return {reply:question(i+1).question,profile,...question(i+1)};
    const recommendations=recommend(profile);
    return {reply:"I found "+recommendations.length+" candidates. Treat these as a starting point, not confirmation of eligibility.",stage:"complete",profile,recommendations};
  }
  let saved = [];
  try {
    const stored=JSON.parse(storage?.getItem(key)||"[]");
    if (Array.isArray(stored)) saved=stored.filter(item=>item&&byId.has(item.id)&&statuses.includes(item.status));
  } catch { /* unavailable or corrupt local storage; use memory */ }
  function workspace() {
    const items=saved.map(item=>({scheme:byId.get(item.id),status:item.status,available:true}));
    const counts=Object.fromEntries(statuses.map(s=>[s,items.filter(x=>x.status===s).length]));
    return {items,counts,total:items.length,csrf_token:"browser-only"};
  }
  function persist() {
    try {storage?.setItem(key,JSON.stringify(saved));} catch { /* current tab still works */ }
    return workspace();
  }
  async function api(url,options={}) {
    if (options.signal?.aborted) throw new DOMException("Aborted","AbortError");
    const {pathname,searchParams:p}=new URL(url,"https://static.invalid");
    const method=options.method||"GET", body=options.body?JSON.parse(options.body):{};
    if (pathname==="/api/categories") {
      const cats=unique(schemes.map(s=>s.category)).sort((a,b)=>cmp(lower(a),lower(b)));
      return {total:schemes.length,categories:cats.map(name=>({name,count:schemes.filter(s=>s.category===name).length}))};
    }
    if (pathname==="/api/schemes") {
      const q=lower(p.get("q")),category=lower(p.get("category")),sort=p.get("sort")||"catalogue";
      const page=Number(p.get("page")||1),limit=Number(p.get("limit")||12);
      if (!Number.isInteger(page)||page<1||page>10000||!Number.isInteger(limit)||limit<1||limit>50||q.length>120||category.length>120||!["name","catalogue"].includes(sort)) throw Error("Invalid catalogue filter.");
      const filtered=schemes.filter(s=>(!category||lower(s.category)===category)&&(!q||lower([s.scheme_name,s.category,s.description,s.government_department].join(" ")).includes(q)));
      if (sort==="name") filtered.sort((a,b)=>cmp(lower(a.scheme_name),lower(b.scheme_name))||cmp(a.scheme_id,b.scheme_id));
      return {count:filtered.length,page,page_size:limit,total_pages:Math.ceil(filtered.length/limit),schemes:filtered.slice((page-1)*limit,page*limit)};
    }
    if (pathname.startsWith("/api/scheme/")) {
      const scheme=byId.get(decodeURIComponent(pathname.split("/").pop()));
      if (!scheme) throw Error("Scheme not found."); return {scheme};
    }
    if (pathname==="/api/compare") {
      const ids=p.getAll("id");
      if (ids.length<2||ids.length>3||unique(ids).length!==ids.length||!ids.every(id=>byId.has(id))) throw Error("Choose two or three different schemes.");
      return {schemes:ids.map(id=>byId.get(id))};
    }
    if (pathname==="/api/chat"&&method==="POST") return chat(body);
    if (pathname==="/api/recommend"&&method==="POST") {
      const recommendations=recommend(body.profile||{}); return {count:recommendations.length,recommendations};
    }
    if (pathname==="/api/workspace") {
      if (method==="DELETE") {saved=[];return persist();}
      if (method==="GET") return workspace();
    }
    if (pathname.startsWith("/api/workspace/schemes/")) {
      const id=decodeURIComponent(pathname.split("/").pop());
      if (!byId.has(id)) throw Error("Scheme not found.");
      const item=saved.find(x=>x.id===id);
      if (method==="PUT"&&!item) saved.unshift({id,status:"saved"});
      else if (method==="PATCH") {
        if (!item||!statuses.includes(body.status)) throw Error("Choose a valid tracking status.");
        item.status=body.status;
      } else if (method==="DELETE") saved=saved.filter(x=>x.id!==id);
      return persist();
    }
    throw Error("Unavailable in the browser-only demo.");
  }
  return {api,recommend,chat};
}
if (typeof module==="object"&&module.exports) module.exports={createStaticApi};
if (typeof window!=="undefined") {
  let storage;
  try {storage=window.localStorage;} catch { /* memory-only in private mode */ }
  window.staticSarkariApi=createStaticApi(window.SARKARI_SNAPSHOT,storage).api;
}
