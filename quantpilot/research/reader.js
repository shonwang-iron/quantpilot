(() => {
  const nav=document.querySelector("main nav"), chart=document.querySelector(".panel");
  if (!nav || !chart) return;
  const toolbar=document.createElement("div");
  toolbar.className="toolbar";
  const brand=document.createElement("strong");
  brand.textContent="QuantPilot";
  const jump=document.createElement("select");
  jump.setAttribute("aria-label","跳至研究章節");
  chart.id="plots";
  jump.add(new Option("互動圖表","plots"));
  nav.replaceChildren();
  const sections=document.querySelectorAll("main > section");
  for (const section of sections) {
    const name=section.querySelector("h2")?.textContent || section.id;
    const a=document.createElement("a");
    a.href="#"+section.id;a.textContent=name;
    nav.append(a);jump.add(new Option(name,section.id));
  }
  const theme=document.createElement("button");
  theme.textContent="切換深淺色";
  const root=document.documentElement;
  try { root.style.colorScheme=localStorage.getItem("qp:theme")||"light"; } catch {}
  theme.onclick=()=>{root.style.colorScheme=root.style.colorScheme==="dark"?"light":"dark";};
  const print=document.createElement("button");
  print.textContent="列印 / PDF";print.onclick=()=>window.print();
  toolbar.append(brand,jump,theme,print);
  document.body.prepend(toolbar);
  const search=document.createElement("input");
  search.type="search";search.placeholder="篩選章節或內容";search.setAttribute("aria-label",search.placeholder);
  const stats=document.createElement("small");
  nav.before(search,stats);
  function filter(){
    const q=search.value.trim().toLowerCase();
    let count=0;
    sections.forEach((s,i)=>{
      s.hidden=!s.textContent.toLowerCase().includes(q);
      nav.children[i].hidden=s.hidden;
      if(!s.hidden)count++;
    });
    stats.textContent="　顯示 "+count+" / "+sections.length+" 節";
  }
  search.oninput=filter;filter();
  jump.onchange=()=>{search.value="";filter();location.hash=jump.value;document.getElementById(jump.value).scrollIntoView();};
})();
