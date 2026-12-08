/* 对照用：同一段代码追加到底稿副本与 54，逐页导出 #main 文本（不含 54 自加的页脚与页签） */
(function(){if(!/dump54=1/.test((performance.getEntriesByType("navigation")[0]||{}).name||location.href))return;
 setTimeout(function(){var out={},roles=["pm","gw","ld","km","ex"],pages=Object.keys(PG).concat(PROJPG,["health","intake","order","tasks","projects","portfolio","deletions","poison","kops"]);
  function txt(){var m=Q("#main").cloneNode(true);[].forEach.call(m.querySelectorAll(".src54,.tabs54,.idx54"),function(e){e.remove();});return m.textContent.replace(/\s+/g," ").trim();}
  roles.forEach(function(r){["A","G"].forEach(function(pj){[0,3].forEach(function(s){["lite","std","deep"].forEach(function(tr){pages.forEach(function(id){
   if(tr!="std"&&!PG[id]&&PROJPG.indexOf(id)<0)return;
   try{UR=r;K_ROLE=r;K_ST=s;PROJ=pj;TV="t";TIER=tr;SV="auto";go(id);out[[r,pj,s,tr,id].join("|")]=txt();}catch(e){out[[r,pj,s,tr,id].join("|")]="EXC "+e.message;}});});});});});
  var p=document.createElement("pre");p.id="dump54";p.textContent=JSON.stringify(out);document.body.appendChild(p);document.title="DUMP54 "+Object.keys(out).length;},300);})();
