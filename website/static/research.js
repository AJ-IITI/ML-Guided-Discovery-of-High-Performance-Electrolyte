import { byId as $, get } from "./ui.js";

const models = ["HGB–SVR", "SMI-TED"];
const colors = ["#205a80", "#a35932"];
const ink = "#243744", grid = "#d4dce0";
const num = value => Number(value).toFixed(3);
const tick = value => Number(value.toPrecision(3)).toString();

function text(ctx, value, x, y, align = "left") {
  ctx.fillStyle = ink;
  ctx.textAlign = align;
  ctx.fillText(value, x, y);
}

function line(ctx, x1, y1, x2, y2, color = grid, dash = []) {
  ctx.strokeStyle = color;
  ctx.setLineDash(dash);
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  ctx.setLineDash([]);
}

function setup(id, height) {
  const canvas = $(id), width = canvas.clientWidth;
  const dpr = window.devicePixelRatio || 1;
  canvas.style.height = height + "px";
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.font = "11px system-ui, sans-serif";
  return { width, height, ctx };
}

function axis(f, bounds, tx, ty, xlabels, ylabels) {
  const { ctx } = f, { left, right, top, bottom } = bounds;
  for (const v of xlabels) {
    line(ctx,tx(v),top,tx(v),bottom);
    text(ctx,tick(v),tx(v),bottom+16,"center");
  }
  for (const v of ylabels) {
    line(ctx,left,ty(v),right,ty(v));
    text(ctx,tick(v),left-6,ty(v)+4,"right");
  }
  line(ctx,left,bottom,right,bottom,ink);
  line(ctx,left,top,left,bottom,ink);
}

function parity(data) {
  const scope = $("parity-split").value, isLog = $("parity-scale").value === "log";
  const source = data.parity[scope], usable = (x,y) => !isLog || (x>0&&y>0);
  const width = $("research-parity").clientWidth;
  const sideBySide = width >= 550;
  const f = setup("research-parity", sideBySide ? 295 : 530);
  const positives = source.flat().filter(v => v > 0);
  const high = Math.max(...positives);
  const lower = isLog ? 10**Math.floor(Math.log10(Math.min(...positives))) : 0;
  const upper = isLog ? 10**Math.ceil(Math.log10(high)) : high*1.04;
  const scale = isLog ? Math.log10 : v=>v;
  const span = scale(upper)-scale(lower);
  const ticks = isLog ? Array.from({length:Math.log10(upper)-Math.log10(lower)+1},
                    (_,i)=>10**(Math.log10(lower)+i)) : Array.from({length:5},(_,i)=>upper*i/4);
  for(let i=0;i<2;i++){
    const origin=sideBySide?i*f.width/2:i*264;
    const left=(sideBySide?origin:0)+48, right=(sideBySide?origin+f.width/2:f.width)-16;
    const top=(sideBySide?0:origin)+48,bottom=top+(sideBySide?190:167);
    const tx=v=>left+(scale(v)-scale(lower))/span*(right-left);
    const ty=v=>bottom-(scale(v)-scale(lower))/span*(bottom-top);
    const ctx=f.ctx;
    text(ctx,models[i],left,15+(sideBySide?0:origin));
    text(ctx,"Prediction (mS/cm)",left,top-12);
    axis(f,{left,right,top,bottom},tx,ty,ticks,ticks);
    line(ctx,left,bottom,right,top,ink,[5,4]);
    ctx.fillStyle=colors[i];
    ctx.globalAlpha=scope==="random"?.50:.20;
    for(const row of source){
      const x=row[0], y=row[i+1];
      if(usable(x,y)){ctx.beginPath();ctx.arc(tx(x),ty(y),scope==="random"?2:1.5,0,2*Math.PI);ctx.fill();}
    }
    ctx.globalAlpha=1;
    text(ctx,"OEDB MD reference (mS/cm)",(left+right)/2,bottom+35,"center");
  }
  const omitted=isLog?source.reduce((n,r)=>n+Number(!usable(r[0],r[1]))+Number(!usable(r[0],r[2])),0):0;
  $("parity-caption").textContent=`${source.length.toLocaleString()} held-out formulations per model. Dashed line marks equality.${omitted?` Log axes omit ${omitted} nonpositive model–reference pairs.`:""}`;
}

function bars(id, rows, label, perRow) {
  const f=setup(id, Math.max(120,rows.length*perRow+52));
  const {ctx,width}=f, left=80,right=width-40;
  const high=Math.max(...rows.flatMap(r=>r.values),1);
  const x=v=>left+v/high*(right-left);
  text(ctx,label,left,14);
  rows.forEach((r,i)=>{
    const y=28+i*perRow;
    text(ctx,r.name,left-7,y+12,"right");
    r.values.forEach((v,j)=>{
      ctx.fillStyle=colors[j];
      ctx.fillRect(left,y+j*9,x(v)-left,7);
      text(ctx,tick(v),x(v)+4,y+j*9+7);
    });
  });
  text(ctx,models[0]+" (blue)    "+models[1]+" (brown)",left,f.height-8);
}

function curve(data) {
  const group=data.curves[Number($("curve-form").value)];
  const f=setup("research-curve", 239), {ctx,width}=f;
  const left=51,right=width-18,top=34,bottom=189;
  const high=Math.max(...group.points.flatMap(p=>p.slice(1)))*1.10;
  const tx=v=>left+(v-.5)/3.5*(right-left), ty=v=>bottom-v/high*(bottom-top);
  text(ctx,"Conductivity (mS/cm)",left,14);
  axis(f,{left,right,top,bottom},tx,ty,[.5,1,1.5,2,2.5,3,3.5,4],[0,high/3,high*2/3,high]);
  [ink,...colors].forEach((color,i)=>{
    for(let j=0;j<group.points.length;j++){
      const p=group.points[j], prev=group.points[j-1], y=ty(p[i+1]);
      if(prev)line(ctx,tx(prev[0]),ty(prev[i+1]),tx(p[0]),y,color,i===0?[4,3]:[]);
      ctx.fillStyle=color;ctx.beginPath();ctx.arc(tx(p[0]),y,2.6,0,2*Math.PI);ctx.fill();
    }
  });
  text(ctx,"Molality (mol/kg of solvent)",(left+right)/2,bottom+37,"center");
  $("curve-note").textContent=`Archived ${group.fold} solvent-holdout predictions. MD reference (dark dashed), HGB–SVR (blue), SMI-TED (brown).`;
}

export async function research() {
  let data;
  try { data=await get("/api/research"); }
  catch(e) {
    $("research-figures").textContent="Research figures require the private research release.";
    return;
  }
  [["Matched training only",data.matched],["Historical Phase 4 refit",data.phase4]].forEach(([protocol,metrics])=>{
    for(const r of metrics){
      const row=$("benchmark-rows").insertRow();
      for(const value of [protocol,r.model||models[0],r.scope==="random"?"Random test":"Pooled solvent holdout",
                          r.n.toLocaleString(),num(r.raw_R2),num(r.log_R2),num(r.MAE_mS_cm),num(r.RMSE_mS_cm)])
        row.insertCell().textContent=value;
    }
  });
  data.curves.forEach((g,i)=>$("curve-form").add(new Option(g.name,i)));
  const solvents=()=>bars("research-solvents",data.solvents[$("solvent-split").value]
      .slice().sort((a,b)=>b.mae[1]-a.mae[1]).map(r=>({name:r.solvent+" · "+r.n,values:r.mae})),"MAE (mS/cm)",22);
  const comparison=()=>bars("research-mae",["random","pooled"].map(scope=>({
      name:scope==="random"?"Random":"Solvent holdout",
      values:models.map(m=>data.matched.find(r=>r.scope===scope&&r.model===m).MAE_mS_cm)
    })),"MAE (mS/cm)",30);
  for(const id of ["parity-split","parity-scale"]) $(id).onchange=()=>parity(data);
  $("solvent-split").onchange=solvents;
  $("curve-form").onchange=()=>curve(data);
  const draw=()=>{parity(data);comparison();solvents();curve(data);};
  window.addEventListener("resize",draw);
  draw();
}
