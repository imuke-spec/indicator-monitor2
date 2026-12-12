/* Standard / Compact view toggle. Persists in localStorage under "im.view", the same key as indicator-monitor. */
(function(){
 'use strict';
 var KEY='im.view';
 function get(){try{return localStorage.getItem(KEY)==='compact'?'compact':'standard';}catch(e){return 'standard';}}
 function apply(v){
  var compact=v==='compact';
  document.documentElement.classList.toggle('compact',compact);
  var root=document.getElementById('view-toggle');
  if(root)root.querySelectorAll('[data-view]').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-view')===(compact?'compact':'standard')?'true':'false');});
 }
 function init(){
  var root=document.getElementById('view-toggle');
  apply(get());
  if(root)root.addEventListener('click',function(e){
   var b=e.target.closest('[data-view]');if(!b)return;
   var v=b.getAttribute('data-view');
   try{localStorage.setItem(KEY,v);}catch(x){}
   apply(v);
  });
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
