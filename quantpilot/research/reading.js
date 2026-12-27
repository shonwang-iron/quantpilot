"use strict";

// Keep the local reading position separate from research content and run parameters.
const readingDesk=(()=>{
  let owner="", pending="", current="", sections=[], frame=0, dirty=true, save=false;
  let pins=[], filterState=null, destination=null;
  const pref=name=>storageKey("qp:reader:"+name);
  function get(name){
    try{return localStorage.getItem(pref(name))||"";}catch{return "";}
  }
  function put(name,value){
    try{localStorage.setItem(pref(name),value);}catch{}
  }
  function highlightPins(){
    const page=pageKey(), pinned=pins.includes(page);
    const host=$("pinned");
    host.hidden=!pins.length||!!filterState;
    host.replaceChildren(...pins.map(key=>{
      const link=element("a",pages[key]);
      link.href="#"+key;
      if(key===page)link.setAttribute("aria-current","page");
      return link;
    }));
    const pin=$("pin-page");
    pin.textContent=pinned?"★":"☆";
    pin.title=pinned?"取消釘選":"釘選目前功能";
    pin.setAttribute("aria-label",pin.title);
    pin.setAttribute("aria-pressed",String(pinned));
  }
  function search(){
    const term=$("nav-search").value.trim().toLowerCase(), nav=$("nav");
    const groups=[...nav.querySelectorAll("details")];
    if(term&&!filterState)filterState=groups.map(g=>g.open);
    for(const a of nav.querySelectorAll("a")){
      const group=a.closest("details")?.querySelector("summary").textContent||"";
      a.hidden=!(group+" "+a.textContent+" "+a.hash).toLowerCase().includes(term);
    }
    groups.forEach((g,i)=>{
      g.hidden=!g.querySelector("a:not([hidden])");
      if(term)g.open=!g.hidden;
      else if(filterState)g.open=filterState[i]||!!g.querySelector('[aria-current="page"]');
    });
    $("nav-empty").hidden=!!nav.querySelector("a:not([hidden])");
    if(!term)filterState=null;
    $("pinned").hidden=!!term||!pins.length;
  }
  function clearFilter(){
    if(!filterState)return;
    $("nav-search").value="";search();
  }
  function focusMode(on){
    document.body.classList.toggle("reading-only",on);
    $("focus-reading").setAttribute("aria-pressed",String(on));
    $("focus-reading").textContent=on?"離開專注":"專注閱讀";
  }
  function toTop(){
    pending="";destination=null;
    if(owner)put(owner,"");
    $("title").focus({preventScroll:true});
    window.scrollTo({top:0,behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"instant":"smooth"});
  }
  function shortcut(e){
    if(e.defaultPrevented||e.isComposing||e.repeat||document.querySelector("dialog[open]")||
       e.target.closest('input,textarea,select,[contenteditable]:not([contenteditable=false]),[role=textbox]'))return;
    if(e.key==="Escape"&&document.body.classList.contains("reading-only")){focusMode(false);return;}
    if(!e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    const task={
      KeyK:()=>{focusMode(false);if($("sidebar").hidden)$("menu-toggle").click();$("nav-search").select();},
      KeyF:()=>$("focus-reading").click(), KeyT:toTop, KeyJ:()=>$("section-jump").focus()
    }[e.code];
    if(task){e.preventDefault();task();}
  }
  function collect(){
    const view=document.querySelector(".view:not([hidden])"), items=[], ids=new Set();
    if(!view)return [];
    const add=(node,id,title)=>{
      if(!node.getClientRects().length||!title||ids.has(id)||node.matches("#bt-result:empty"))return;
      items.push({node,id,title});ids.add(id);
    };
    if(view.id==="overview"){
      for(const n of view.querySelectorAll("[data-section]"))add(n,n.dataset.section,n.dataset.heading);
    }else{
      const roots=[view];
      if(pageKey()==="assistant")roots.push($("manual"));
      for(const root of roots){
        for(const h of root.querySelectorAll("h2,h3,details > summary,[data-section]")){
          if(h.closest("dialog,table,[hidden]"))continue;
          const title=(h.dataset.heading||h.firstChild?.textContent||h.textContent).trim().slice(0,50);
          const id=h.dataset.section||h.id||(h.matches("summary")&&h.parentElement.id)||title;
          add(h,id,title);
        }
      }
    }
    return items;
  }
  function move(section,explicit){
    if(!section)return;
    pending="";
    const n=section.node;
    if(n.matches("details"))n.open=true;
    const top=section.id==="summary"?0:scrollY+n.getBoundingClientRect().top-document.querySelector(".bar").offsetHeight-12;
    window.scrollTo({top:Math.max(0,top),behavior:"instant"});
    // Neighbouring short sections can share one scroll offset near the bottom.
    destination={id:section.id,y:scrollY};
    if(owner&&explicit)put(owner,section.id);
    schedule();
  }
  function refresh(){
    frame=0;
    const picker=$("section-jump"), header=document.querySelector(".bar");
    if(dirty){
      dirty=false;
      sections=collect();
      const opts=sections.length?sections.map(s=>[s.id,s.title]):[["","頁首"]];
      if(opts.length!==picker.options.length||opts.some(([id,t],i)=>picker.options[i].value!==id||picker.options[i].text!==t))
        setOptions(picker,opts,current);
      picker.disabled=!sections.length;
      const dest=sections.find(s=>s.id===pending);
      if(pending&&dest)move(dest,false);
    }
    const height=document.documentElement.scrollHeight-innerHeight;
    $("to-top").hidden=scrollY<=300;
    $("read-progress").value=height>0?100*scrollY/height:100;
    const line=header.getBoundingClientRect().bottom+32;
    let active=sections[0];
    for(const item of sections){
      if(item.node.getBoundingClientRect().top<=line)active=item;
    }
    if(destination&&Math.abs(destination.y-scrollY)>1)destination=null;
    if(height>0&&scrollY>=height-2)active=sections.at(-1);
    if(destination)active=sections.find(s=>s.id===destination.id)||active;
    current=active?.id||"";
    picker.value=current;
    if(save&&owner&&!pending&&current){
      const position=scrollY<10?"":current;
      if(get(owner)!==position)put(owner,position);
    }
    save=false;
    const fact=active?.node.readingFact||active?.node.closest("#bt-result")?.readingFact||"資料缺口 · 本節缺少可核對的數值、單位、資料日或來源。";
    if($("section-fact").textContent!==fact)$("section-fact").textContent=fact;
  }
  function schedule(rebuild=false){
    if(rebuild)dirty=true;
    if(!frame)frame=requestAnimationFrame(refresh);
  }
  function sync(ctx,route=false){
    const next=ctx?.key&&ctx.stamp?JSON.stringify([pageKey(),ctx.key,ctx.stamp,ctx.version,ctx.run,ctx.basis,ctx.study]):"";
    const changed=next!==owner;
    if(changed||route){
      const q=new URLSearchParams(location.hash.split("?")[1]);
      owner=next;
      pending=q.get("section")||(owner&&!q.size&&!history.state?.showTransfer?get(owner):"");
      save=false;current="";destination=null;
      $("read-page").textContent=pages[pageKey()];
      $("section-fact").hidden=true;
      $("fact-toggle").setAttribute("aria-expanded","false");
      clearFilter();highlightPins();
      if(changed)window.scrollTo(0,0);
    }
    schedule(true);
  }
  function init(){
    history.scrollRestoration="manual";
    pins=[...new Set(get("pins").split(",").filter(k=>Object.hasOwn(pages,k)))];
    $("nav-search").oninput=search;
    $("nav-search").onkeydown=e=>{
      if(e.key==="Enter")$("nav").querySelector("a:not([hidden])")?.click();
      if(e.key==="Escape"&&filterState){e.preventDefault();e.stopPropagation();clearFilter();}
    };
    $("pin-page").onclick=()=>{
      const page=pageKey();
      pins=pins.includes(page)?pins.filter(k=>k!==page):[...pins,page];
      put("pins",pins.join(","));highlightPins();
    };
    $("focus-reading").onclick=()=>focusMode(!document.body.classList.contains("reading-only"));
    $("fact-toggle").onclick=()=>{
      const node=$("section-fact");node.hidden=!node.hidden;
      $("fact-toggle").setAttribute("aria-expanded",String(!node.hidden));
    };
    $("section-jump").onchange=e=>move(sections.find(s=>s.id===e.target.value),true);
    $("to-top").onclick=toTop;
    document.addEventListener("keydown",shortcut);
    window.addEventListener("scroll",()=>{save=true;schedule();},{passive:true});
    for(const type of ["wheel","pointerdown","keydown"])window.addEventListener(type,()=>{pending="";},{passive:true});
    const observer=new MutationObserver(()=>schedule(true));
    for(const view of document.querySelectorAll(".view,#manual")){
      observer.observe(view,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden","open"]});
    }
    const resize=new ResizeObserver(()=>schedule(true));
    resize.observe(document.querySelector("main"));
    resize.observe(document.querySelector(".bar"));
  }
  return {init,sync,clearFilter};
})();
