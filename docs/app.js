"use strict";
const labels={historical:"Historical deal median",units:"Pooled effort per unit",task:"Task-level estimates"};
const percent=x=>`${(x*100).toFixed(1)}%`;
const hours=x=>x.toFixed(1);
function render(key){
  const result=globalThis.quoteBenchResults[key];
  const entries=Object.entries(result.metrics);
  const max=Math.max(...entries.map(([,m])=>m.mae_hours));
  for(const button of document.querySelectorAll(".choices button"))button.setAttribute("aria-pressed",String(button.id===key));
  document.getElementById("scenario").textContent=key==="structured"?
    "Task types have distinct historical effort. Here, tracking them separately lowers the average error.":
    "The negative control removes systematic differences between task types. Here, pooling historical work does slightly better.";
  const cards=entries.map(([id,m])=>{
    const card=document.createElement("article");
    card.className="card";
    card.innerHTML='<h3></h3><div class="number"></div><div class="muted">Mean absolute error</div><div class="track" aria-hidden="true"><div class="bar"></div></div><dl><dt>Upper estimate coverage</dt><dd></dd><dt>Risk-buffered quote below labor cost</dt><dd></dd></dl>';
    card.querySelector("h3").textContent=labels[id];
    card.querySelector(".number").textContent=`${hours(m.mae_hours)} h`;
    card.querySelector(".bar").style.width=`${m.mae_hours/max*100}%`;
    const [coverage,cost]=card.querySelectorAll("dd");
    coverage.textContent=percent(m.upper_coverage);
    cost.textContent=percent(m.risk_quote_below_cost);
    return card;
  });
  document.getElementById("metrics").replaceChildren(...cards);
}
document.querySelectorAll(".choices button").forEach(b=>b.addEventListener("click",()=>render(b.id)));
render("structured");
