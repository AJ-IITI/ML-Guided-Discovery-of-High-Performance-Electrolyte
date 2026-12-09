import { byId as $, choices, get, error, toolStatus, chemicalLabel } from "./ui.js";

export async function predict(s) {
  const f=$("prediction-form"), fields=f.elements, msg=$("form-result");
  const cn=["coordination_cation_anion","coordination_cation_solvent"];
  const base=["cation","anion","solvent","concentration_mol_kg","viscosity_mpa_s"];
  for (const key of base.slice(0,4)) {
    choices(fields[key],s.choices[key],"Select "+(key==="concentration_mol_kg"?"molality":key),v=>key==="solvent"?s.solvent_names[v]+" ("+v+")":chemicalLabel(key,v));
  }
  const state=await get("/api/models/status");
  if(state.models.hgb_svr.configurations?.includes("G")){
    fields.coordination_mode.add(new Option("Composition only — hierarchical HGB-SVR","hierarchical"));
  }
  let generation=0;
  const fmt=v=>v==null?"—":String(Number(v.toPrecision(5)));
  const renderViscosity=(v,source)=>{
    $("viscosity-result").textContent=v==null?"—":fmt(v)+" mPa·s";
    $("viscosity-source").textContent=source==="manual"?"(supplied)":source==="model"?"(ML estimate)":"";
  };
  function panels(models){
    const container=$("model-panels");container.replaceChildren();
    for (const m of Object.values(models)) {
      const row=document.createElement("div"),section=document.createElement("div"),name=document.createElement("strong"),badge=document.createElement("span"),output=document.createElement("p");
      row.className="out-row";section.className="section-line";name.textContent=m.model;
      toolStatus(badge,m);section.append(name,badge);
      output.textContent=(m.conductivity_mS_cm==null?"—":Number(m.conductivity_mS_cm).toPrecision(4))+" mS/cm"+(m.configuration?" · Case "+m.configuration:"")+(m.version?" · "+m.version:"");
      row.append(section,output);container.append(row);
    }
  }
  function reset(){
    generation++;msg.textContent="";$("coord-anion").textContent=$("coord-solvent").textContent="—";
    $("coord-source").textContent=fields.coordination_mode.value==="manual"?"Manual values will be labelled as supplied.":(state.coordination.loaded?"Model available · "+state.coordination.version:"Coordination model not loaded on this instance.");
    $("domain").textContent="Single solvent, single salt, sampled molality and 298 K only.";
    $("comparison").textContent="Requires both conductivity predictions.";
    $("interval").textContent="Prediction interval not calibrated.";renderViscosity(null);panels(state.models);
  }
  function mode(){
    const selected=fields.coordination_mode.value, manual=selected==="manual";
    const usesViscosity=manual || selected==="automatic";
    $("manual-inputs").hidden=!manual;
    $("viscosity-input").hidden=!usesViscosity;
    fields.viscosity_mpa_s.disabled=!usesViscosity;
    fields.viscosity_mpa_s.required=usesViscosity;
    for(const key of cn){fields[key].disabled=!manual;fields[key].required=manual;}
    $("mode-help").textContent=manual?"Supply both positive, dimensionless coordination numbers. Fractional values are allowed.":usesViscosity?"Viscosity is supplied; coordination is estimated from composition.":"Use the four composition inputs. Property estimates are available as separate actions.";
    reset();
  }
  function validate(){const el=fields.viscosity_mpa_s;el.setCustomValidity(el.value&&!(el.valueAsNumber>0)?"Enter a viscosity greater than zero.":"");}
  f.addEventListener("input",()=>{reset();validate();});
  fields.coordination_mode.addEventListener("change",mode);mode();
  $("example").onclick=async()=>{
    const seq=++generation;
    try{
      const d=await get("/api/dataset/records?availability=reported&limit=1");if(seq!==generation)return;
      const r=d.records[0],manual=fields.coordination_mode.value==="manual";
      for(const key of [...base,...(manual?cn:[])])fields[key].value=r[key];
      reset();validate();msg.className="message";msg.textContent="Inputs copied from OEDB record "+r.id+". "+(manual?"Manual coordination values are from MD.":"No coordination or conductivity values were copied.");
    }catch(e){error(e);}
  };
  async function estimate(property,button){
    for (const k of base.slice(0,4)) if(!fields[k].reportValidity()) return;
    const seq=++generation;
    const body=Object.fromEntries(base.slice(0,4).map(k=>[k,fields[k].value]));
    body.concentration_mol_kg=Number(body.concentration_mol_kg);
    button.disabled=true;msg.className="message";msg.textContent="Estimating "+property+"…";
    try {
      const res=await fetch("/api/"+property,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      const out=await res.json();
      if(seq!==generation)return;
      if(!res.ok)throw new Error(typeof out.detail==="string"?out.detail:"The "+property+" model is unavailable.");
      if(property==="viscosity")renderViscosity(out.viscosity_mpa_s,out.source);
      else{
        $("coord-anion").textContent=fmt(out.cation_anion_coordination);
        $("coord-solvent").textContent=fmt(out.cation_solvent_coordination);
        $("coord-source").textContent="Source: composition-based ML estimate · "+out.version;
      }
      msg.textContent="Independent "+property+" estimate from composition.";
    } catch(e){if(seq===generation){msg.className="message bad";msg.textContent=e.message;}}
    finally{button.disabled=false;}
  };
  for(const property of ["coordination","viscosity"]){
    const button=$("estimate-"+property);
    button.onclick=()=>estimate(property,button);
  }
  f.onsubmit=async e=>{
    e.preventDefault();validate();if(!f.reportValidity())return;
    const seq=++generation,body=Object.fromEntries(new FormData(f)),button=f.querySelector("[type=submit]");
    for(const key of [base[3],base[4],...cn])if(key in body)body[key]=Number(body[key]);
    button.disabled=true;msg.textContent="Evaluating…";msg.className="message";
    try {
      const res=await fetch("/api/predict",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      const out=await res.json();if(seq!==generation)return;
      if(res.status===422)throw new Error(Array.isArray(out.detail)?out.detail.map(x=>x.field+": "+x.message).join("; "):out.detail);
      if(!out.input_valid)throw new Error("Prediction service unavailable.");
      const c=out.coordination;
      renderViscosity(out.viscosity.viscosity_mpa_s,out.viscosity.source);
      $("coord-anion").textContent=fmt(c.cation_anion_coordination);$("coord-solvent").textContent=fmt(c.cation_solvent_coordination);
      $("coord-source").textContent=c.source==="manual"?"Source: supplied values; these are not model predictions.":c.source==="model"?"Source: composition-based ML prediction · "+c.version:c.status==="NOT_REQUIRED"?"Not used in direct composition mode.":"Coordination prediction unavailable.";
      panels(out.predictions);$("domain").textContent=out.domain_warnings.join(" ");
      $("comparison").textContent=out.comparison_mS_cm==null?"Requires both conductivity predictions.":fmt(out.comparison_mS_cm)+" mS/cm";
      const intervals=Object.values(out.predictions).filter(x=>Array.isArray(x.interval_mS_cm)&&x.interval_mS_cm.length===2);
      if(intervals.length)$("interval").textContent=intervals.map(x=>x.model+": "+x.interval_mS_cm.map(fmt).join("–")+" mS/cm").join("; ");
      msg.textContent=out.status==="RESULT"?"Conductivity estimated by the selected CPU model.":"Formulation validated; no conductivity was predicted.";
    }catch(e){if(seq===generation){msg.className="message bad";msg.textContent=e.message;}}finally{button.disabled=false;}
  };
}
