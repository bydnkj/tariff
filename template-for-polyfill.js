/**
 *  @license
 * Copyright 2026 Google LLC
 * SPDX-License-Identifier: Apache-2.0
 */
(()=>{
/* 本地适配：官方 template-for-polyfill 0.1.1 主体保持不变，只把守卫从
   「属性检测」改为「能力检测」。Chrome 148+ 暴露了 HTMLTemplateElement.prototype.htmlFor，
   但 <template for> 的无序流式传输仍需开启实验 flag；动态（streamHTMLUnsafe）
   插入的模板在原生实现里也不会替换现有文档的处理指令。仅靠属性检测会误判为
   「原生可用」→ 官方 polyfill 直接 return → 声明式部分更新静默失效。
   这里在一个 fragment 内放 <?marker> + <template for>：原生实现会在解析
   fragment 时就地替换 marker；没替换就加载官方 polyfill 的完整实现。 */
var __dpuNative=false;
try{
  if("htmlFor" in HTMLTemplateElement.prototype){
    /* 模拟本站真实用法：主文档里先有处理指令，之后才把 <template for>
       动态（流式）插入文档。原生实现若只支持在 fragment 内就地修补，
       这个探测就会失败并回落到 polyfill —— 正是本站需要的判定。 */
    var __dpuHost=document.createElement("div");
    __dpuHost.style.display="none";
    __dpuHost.innerHTML='<?marker name="__dpu_probe__">';
    document.body.appendChild(__dpuHost);
    var __dpuTpl='<template for="__dpu_probe__"><i data-dpu="1"></i></template>';
    if(typeof document.body.appendHTMLUnsafe==="function")document.body.appendHTMLUnsafe(__dpuTpl);
    else document.body.insertAdjacentHTML("beforeend",__dpuTpl);
    __dpuNative=!!__dpuHost.querySelector('i[data-dpu="1"]');
    __dpuHost.remove();
    document.querySelectorAll('template[for="__dpu_probe__"]').forEach(function(t){t.remove()});
  }
}catch(e){}
window.__dpuNative=__dpuNative;
if(__dpuNative)return;
console.log("Loading templates for polyfill...");const e=(e,t,o,n=null,r)=>{if(!(r.parentNode instanceof Document&&"loading"===document.readyState)||t.nextElementSibling&&o.nextElementSibling&&(!n||n.nextElementSibling)){if("marker"!==e){let e=o.nextSibling;for(;e;){if(e===n){e.remove();break}const t=e.nextSibling;e.remove(),e=t}}o.replaceWith(t.content.cloneNode(!0)),t.remove()}},t=t=>{if(!t||t.hasAttribute("data-no-patch")||!t.parentElement)return;const o=t.getAttribute("for");if(!o)return;const n=t.parentElement===document.body?document.documentElement:t.parentElement,r=document.createTreeWalker(n,NodeFilter.SHOW_COMMENT|NodeFilter.SHOW_PROCESSING_INSTRUCTION);let l,a=null,i=0,m=0;for(;l=r.nextNode();){let r=null;if(l.nodeType===Node.COMMENT_NODE?r=l.data.replace(/^\?(start|end|marker)\b/gi,e=>e.toLowerCase()):l.nodeType===Node.PROCESSING_INSTRUCTION_NODE&&(r=`?${l.target.toLowerCase()}`,l.data&&(r=`${r} ${l.data}`)),r&&!(r.length<=1))if(r.toLowerCase().startsWith("?marker")){if(new RegExp(`\\bname *= *(["']?)${o}\\1`).test(r))return void e("marker",t,l,null,n)}else if(r.toLowerCase().startsWith("?start")){i++;const e=new RegExp(`\\bname *= *(["']?)${o}\\1`);!a&&e.test(r)&&(a=l,m=i)}else if(r.toLowerCase().startsWith("?end")&&a){if(i<=m){const o=a.parentElement===l.parentElement?l:null;return void e("range",t,a,o,n)}i>1&&i--}}i>0&&a&&e("range",t,a,null,n)},o=Element.prototype.setHTML;function n(){document.querySelectorAll("template[for]").forEach(e=>{t(e)}),document.querySelectorAll("*").forEach(e=>{e.shadowRoot&&e.shadowRoot.querySelectorAll("template[for]").forEach(e=>{e.parentElement&&t(e)})})}Element.prototype.setHTML=function(e){const n=(e=>{const o=(new DOMParser).parseFromString(e,"text/html");return o.querySelectorAll("template[for]").forEach(e=>{t(e)}),o.querySelectorAll("template[for]").forEach(e=>e.setAttribute("data-no-patch","")),o.body.innerHTML})(e);o.call(this,n)},n(),window.addEventListener("DOMContentLoaded",()=>{n()});new MutationObserver(e=>{for(const o of e)for(const e of Array.from(o.addedNodes))e instanceof HTMLTemplateElement&&e.hasAttribute("for")?e.parentElement&&t(e):e instanceof HTMLElement&&e.shadowRoot?e.shadowRoot.querySelectorAll("template[for]").forEach(e=>{e.parentElement&&t(e)}):document.querySelectorAll("template[for]").forEach(e=>{e.parentElement&&t(e)})}).observe(document,{childList:!0,subtree:!0})})();
