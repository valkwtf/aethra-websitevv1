const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)]
const discordInvite='https://discord.gg/K3Z9QDzE2d'
const discordIcon='<svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor" stroke="none"><path fill-rule="evenodd" d="M20 5a18 18 0 0 0-4.6-1.5l-.6 1.2a18 18 0 0 0-5.6 0l-.6-1.2A18 18 0 0 0 4 5C1.7 8.6.7 12.8 1 17.2a18 18 0 0 0 5.7 2.9l1.2-2-2-1.1.5-.4a13 13 0 0 0 11.2 0l.5.4-2 1.1 1.2 2a18 18 0 0 0 5.7-2.9C23.3 12.8 22.3 8.6 20 5ZM10 12.4a1.8 2.1 0 1 1-3.6 0 1.8 2.1 0 1 1 3.6 0Zm7.6 0a1.8 2.1 0 1 1-3.6 0 1.8 2.1 0 1 1 3.6 0Z"/></svg>'
const readStore=key=>{try{return localStorage.getItem(key)}catch{return null}}
const writeStore=(key,value)=>{try{localStorage.setItem(key,value)}catch{}}
const savedLanguage=readStore('lang')||(()=>{try{return sessionStorage.getItem('lang')}catch{return null}})()
const initialLanguage=savedLanguage==='ru'||savedLanguage==='en'
 ?savedLanguage:((navigator.language||'en').toLowerCase().startsWith('ru')?'ru':'en')
let ru=false,currency=readStore('currency')==='RUB'?'RUB':'USD'
const tr=(en,other)=>ru?other:en
const faq=[
['What is Aethra Client?','Aethra is a Fabric client for Minecraft Java Edition that lets you customize the HUD, visuals and camera.','Что такое Aethra Client?','Это клиент на Fabric для Minecraft Java Edition с настройками интерфейса, графики и камеры.'],
['What are the system requirements for Aethra Client?','The current build targets Minecraft Java Edition 1.21.11, Fabric Loader 0.19.3 and Fabric API 0.141.6. Bedrock Edition is unsupported.','Каковы системные требования Aethra Client?','Текущая сборка рассчитана на Minecraft Java Edition 1.21.11, Fabric Loader 0.19.3 и Fabric API 0.141.6. Bedrock Edition не поддерживается.'],
['How can I use Aethra Client?','Start with a compatible Fabric profile. The client download and installation guide are not available in this preview. Check server rules before playing online.','Как начать пользоваться Aethra Client?','Подготовьте совместимый профиль Fabric. В этой версии сайта загрузка клиента и инструкция пока недоступны. Перед игрой проверьте правила сервера.'],
['What features does Aethra Client offer?','Adjust fog and time of day with Ambience, look around with FreeLook or reposition held items with ViewModel.','Какие функции есть в Aethra Client?','Настраивайте туман и время суток в Ambience, осматривайтесь с FreeLook и меняйте положение предметов через ViewModel.'],
['Is my data safe when using Aethra Client?','This preview asks for no account credentials or payment details. The website privacy notice covers this page only. Review the client’s own data practices before installing it.','В безопасности ли мои данные при использовании Aethra Client?','Эта версия сайта не запрашивает пароли или платёжные данные. Политика сайта касается только этой страницы. Перед установкой изучите правила обработки данных самого клиента.'],
['How do I buy a license?','Choose a plan, join our Discord server and open a ticket. Confirm the price and payment method there. No payments are taken on this website.','Как купить лицензию?','Выберите тариф, вступите в наш Discord-сервер и создайте тикет. Уточните цену и способ оплаты там. Сайт не принимает платежи.']]
function questions(){
 const existing=all('.questions > div')
 if(existing.length){
  existing.forEach((row,i)=>{
   const item=faq[i]
   if(!item)return
   const btn=row.querySelector('button'),panel=row.querySelector('[role=region]')
   btn.firstChild.nodeValue=item[ru?2:0]
   panel.querySelector('p').textContent=item[ru?3:1]
   if(!row.dataset.enhanced){
    row.dataset.enhanced='1'
    btn.ariaExpanded='false'
    panel.inert=true
    btn.onclick=()=>{const open=btn.ariaExpanded==='true';btn.ariaExpanded=String(!open);panel.inert=open}
   }
  })
  return
 }
 for(const [i,item] of faq.entries()){
 const el=document.createElement('div')
 const question='faq-question-'+i,panel='faq-panel-'+i
 el.innerHTML='<button id="'+question+'" aria-expanded="false" aria-controls="'+panel+'">'+item[ru?2:0]+'<i aria-hidden="true">+</i></button><div id="'+panel+'" role="region" aria-labelledby="'+question+'" inert><p>'+item[ru?3:1]+'</p></div>'
 const btn=el.firstChild
 btn.onclick=()=>{const open=btn.ariaExpanded==='true';btn.ariaExpanded=String(!open);el.lastChild.inert=open}
 $('.questions').append(el)
 }
}
function modal(title,message,body=''){
 $('#content').innerHTML='<h2 id="modal-title">'+title+'</h2>'+body+'<p>'+message+'</p>'
 $('.close').ariaLabel=tr('Close','Закрыть')
 $('dialog').showModal()
}
function orderModal(name,term,amount,featured){
 const box=$('dialog')
 box.classList.add('order')
 box.addEventListener('close',()=>box.classList.remove('order'),{once:true})
 $('#content').innerHTML=`
 <div class="order-head"><span class="order-brand"><i class="logo"></i>Aethra Client</span></div>
 <h2 id="modal-title">${tr('Complete your purchase','Завершите покупку')}</h2>
 <div class="order-plan">
  <div class="order-plan-copy">
   <small>${tr('Selected plan','Выбранный тариф')}</small>
   <div class="order-plan-name"><strong>${name}</strong>${featured?`<span class="order-badge">${tr('Best value','Выгоднее всего')}</span>`:''}</div>
   <span>${term}</span>
  </div>
  <div class="order-price"><strong>${amount}</strong><small>${currency}</small></div>
 </div>
 <ol class="order-steps">
  <li><span aria-hidden="true">1</span><b>${tr('Join Discord','Вступите в Discord')}</b></li>
  <li><span aria-hidden="true">2</span><b>${tr('Open a ticket','Создайте тикет')}</b></li>
  <li><span aria-hidden="true">3</span><b>${tr('Confirm payment','Подтвердите оплату')}</b></li>
 </ol>
 <a class="btn primary order-cta" href="${discordInvite}" target="_blank" rel="noopener noreferrer">${discordIcon}${tr('Continue in Discord','Продолжить в Discord')}</a>
 <button class="back-plans" type="button">${tr('Back to plans','Вернуться к тарифам')}</button>
 <p class="order-note">${tr('Mention your plan in the ticket. No card details are entered on this site.','Укажите тариф в тикете. Платёжные данные на сайте не вводятся.')}</p>`
 $('.close').ariaLabel=tr('Close','Закрыть')
 $('.back-plans').onclick=()=>box.close()
 box.showModal()
}
function plans(){
 const cards=[...$('.plans').children]
 const access=tr('Full client access','Полный доступ к клиенту')
 const modules=tr('All visual modules','Все визуальные модули')
 const data=cards.map(card=>({
  name:tr(card.dataset.nameEn,card.dataset.nameRu),
  term:tr(card.dataset.termEn,card.dataset.termRu),
  updates:tr(card.dataset.updatesEn,card.dataset.updatesRu),
  support:tr(card.dataset.supportEn,card.dataset.supportRu),
  amount:currency==='USD'?'$'+card.dataset.usd:card.dataset.rub+' ₽'
 }))
 all('.currency button').forEach(b=>b.ariaPressed=String(b.textContent===currency))
 data.forEach((plan,i)=>{
 const card=cards[i]
 const perks=[access,modules,plan.updates,plan.support]
 card.innerHTML=`
 <div class="plan-cover">
  <h3>${plan.name}</h3>
  <span class="plan-index" aria-hidden="true">0${i+1}</span>
 </div>
 <div class="plan-details">
  <div class="plan-charge"><strong>${plan.amount}</strong><small>${plan.term}</small></div>
  <ul class="plan-perks">
   ${perks.map(perk=>`<li><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m5 12 4.5 4.5L19 7"/></svg>${perk}</li>`).join('')}
  </ul>
  <a class="btn ${i===data.length-1?'primary':''} plan-buy" href="${discordInvite}" target="_blank" rel="noopener noreferrer" aria-haspopup="dialog" aria-controls="modal" aria-label="${tr('Buy','Купить')} ${plan.name} ${tr('via Discord','через Discord')}">${discordIcon}${tr('Buy via Discord','Купить через Discord')}</a>
 </div>`
 card.querySelector('.plan-buy').onclick=e=>{
  if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  orderModal(plan.name,plan.term,plan.amount,i===data.length-1)
 }
 })
}
all('.currency button').forEach(b=>b.onclick=()=>{currency=b.textContent;writeStore('currency',currency);plans()})
$('a[href="#privacy"]').onclick=e=>{
 e.preventDefault();modal(e.target.textContent,tr('Language and currency choices are saved in this browser. This preview uses no analytics or payment forms. The host may log IP addresses and file requests. This notice covers only the website preview.','Выбор языка и валюты сохраняется в этом браузере. Сайт не использует аналитику или формы оплаты. Хостинг может регистрировать IP-адреса и запросы файлов. Политика относится только к предварительной версии сайта.'))
}
$('a[href="#terms"]').onclick=e=>{
 e.preventDefault();modal(e.target.textContent,tr('Listed prices are indicative; confirm the final price and payment method in a Discord ticket. This website does not take payments or grant a client license. Follow Minecraft’s terms and each server’s rules on modifications.','Указанные цены ориентировочные; уточняйте итоговую цену и способ оплаты в тикете Discord. Сайт не принимает платежи и не выдает лицензии. Соблюдайте условия Minecraft и правила серверов.'))
}
const trigger=$('.language .btn')
function menu(open){
 trigger.ariaExpanded=String(open)
 $('#languages').inert=!open
}
trigger.onclick=()=>menu($('#languages').inert)
document.addEventListener('click',e=>{if(!e.target.closest('.language'))menu(false)})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#languages').inert){menu(false);trigger.focus()}})
$('.language').onfocusout=e=>{if(!e.currentTarget.contains(e.relatedTarget))menu(false)}
const originals=all('[data-ru]').map(el=>[el,el.innerHTML])
function language(lang){
 const top=scrollY
 const bottom=top+innerHeight>=document.documentElement.scrollHeight-1
 const anchor=all('#home,#features,#pricing,article,#faq,.questions > div,footer')
  .filter(el=>el.getBoundingClientRect().top<innerHeight*.42).at(-1)
 const before=anchor?.getBoundingClientRect().top
 ru=lang==='ru'
 document.documentElement.lang=lang
 $('.language span').textContent=tr('English','Русский')
 $('.currency').ariaLabel=tr('Currency','Валюта')
 all('#languages button').forEach(el=>el.ariaPressed=String(el.lang===lang))
 originals.forEach(([el,en])=>el.innerHTML=tr(en,el.dataset.ru))
 questions();plans();menu(false)
 writeStore('lang',lang)
 const shift=anchor?anchor.getBoundingClientRect().top-before:0
 scrollTo({top:bottom?document.documentElement.scrollHeight:top+shift,behavior:'instant'})
 resize()
}
all('#languages button').forEach(b=>b.onclick=()=>{trigger.focus({preventScroll:true});language(b.lang)})
const links=all('nav a')
const indicator=$('nav i')
const header=$('header')
let currentLink
let glide
function positionIndicator(animate=false){
 const left=currentLink.offsetLeft+'px'
 const width=currentLink.offsetWidth+'px'
 if(!motion.matches && indicator.style.left===left && indicator.style.width===width) return
 // Start from the visible lens, even when a new section interrupts a glide.
 const from=indicator.getBoundingClientRect()
 glide?.cancel()
 indicator.style.left=left
 indicator.style.width=width
 if(!animate || motion.matches || !from.width) return

 const to=currentLink.getBoundingClientRect()
 const distance=from.left+from.width/2-(to.left+to.width/2)
 if(!to.width || !to.height || Math.abs(distance)<1) return
 const stretch=(from.width+to.width)/2+Math.min(54,Math.abs(distance)*.44)
 const overshoot=-Math.sign(distance)*4
 const movingRight=distance<0
 glide=indicator.animate([
  {transform:`translateX(${distance}px) scale(${from.width/to.width},${from.height/to.height})`,
   backgroundPositionX:movingRight?'100%':'0%',easing:'ease-in'},
  {offset:.35,transform:`translateX(${distance*.5}px) scale(${stretch/to.width},.84)`,easing:'ease-out'},
  {offset:.72,transform:`translateX(${overshoot}px) scale(.96,1.06)`,easing:'ease-in-out'},
  {transform:'none',backgroundPositionX:movingRight?'0%':'100%'}
 ],{duration:480})
}
function track(){
 const marker=Math.max(header.offsetHeight+1,innerHeight*.38)
 const atBottom=scrollY+innerHeight>=document.documentElement.scrollHeight-2
 const active=atBottom?links.at(-1):links.findLast(a=>$(a.hash).getBoundingClientRect().top<=marker)||links[0]
 if(active!==currentLink){
  currentLink?.removeAttribute('aria-current')
  currentLink=active
  active.setAttribute('aria-current','location')
  positionIndicator(true)
 }
 header.classList.toggle('scrolled',scrollY>48)
 canvas.style.opacity=Math.max(0,1-scrollY/innerHeight)
}
const canvas=$('canvas'),ctx=canvas.getContext('2d')
let w,h,mx=0,my=0,x=0,y=0,lastPaint=0
const motion=matchMedia('(prefers-reduced-motion: reduce)')
const stars=Array.from({length:350},()=>[Math.random(),Math.random(),Math.random()])
let heroCenter
function resize(){
 heroCenter=$("#home").offsetHeight*.48+header.offsetHeight
 track()
 positionIndicator()
 w=innerWidth;h=innerHeight
 const d=Math.min(devicePixelRatio,w<650?1.35:1.6)
 canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0)
 lastPaint=performance.now()
 paint(lastPaint)
}
function paint(ms){
 const t=motion.matches?0:ms*.001
 const small=w<650,curves=small?28:54,steps=small?70:150,starCount=small?180:stars.length
 x+=((motion.matches?0:mx)-x)*.055
 y+=((motion.matches?0:my)-y)*.055
 ctx.clearRect(0,0,w,h)
 ctx.fillStyle='#9ddaff'
 for(let s=0;s<starCount;s++){
  const [a,b,k]=stars[s]
  ctx.globalAlpha=.13+.63*(.5+.5*Math.sin(t*1.7+a*70))
  ctx.fillRect(a*w+x*k*32,((b*h-t*9*k)%h+h)%h+y*k*25,1.9*k+.45,1.9*k+.45)
 }
 const base=heroCenter-scrollY*.64
 const height=Math.min(740,h*.79)
 ctx.globalAlpha=1*Math.max(0,1-scrollY/h*1.8)
 const fade=ctx.createLinearGradient(0,base-height*.4,0,base+height*.48)
 fade.addColorStop(0,'#2fdcff');fade.addColorStop(.58,'#147bff');fade.addColorStop(1,'#334dff00')
 ctx.strokeStyle=fade
 const alpha=ctx.globalAlpha
 for(let j=0;j<curves;j++){
  const v=j/curves
  ctx.beginPath()
  for(let i=0;i<=steps;i++){
   const u=i/(steps/2)-1,a=Math.abs(u)*(small?.69:1),phase=t*.84+v*4
   const z=.31-.44*a*a+.13*a*Math.sin(u*8+phase)+.055*a*Math.cos(u*14-phase)+.16*v+.033*Math.sin(u*7-t+v*3)
   ctx.lineTo(i*w/steps,base+height*z+y*30+x*35*u)
  }
  ctx.globalAlpha=alpha*(.12+.48*Math.pow(1-v,9)+.15*Math.pow(.5+.5*Math.sin(v*13-t*2),5))
  ctx.lineWidth=j===0?1.8:.85;ctx.stroke()
 }
 ctx.globalAlpha=1
}
function animate(ms){
 if(!motion.matches && !document.hidden && scrollY<h && ms-lastPaint>=(w<650?33:0)){
  paint(ms);lastPaint=ms
 }
 requestAnimationFrame(animate)
}
window.onpointermove=e=>{mx=e.clientX/w-.5;my=e.clientY/h-.5}
language(initialLanguage)
document.fonts.ready.then(resize)
window.onresize=resize
window.onscroll=track
motion.onchange=resize
requestAnimationFrame(animate)
const observer=new IntersectionObserver(entries=>entries.forEach(({target,isIntersecting})=>{
 if(isIntersecting){target.classList.add('in');observer.unobserve(target)}
}),{rootMargin:'0px 0px -3% 0px'})
all('article,.questions>div,#feature-title,#pricing h2,#faq h2').forEach((el,i)=>{
 el.classList.add('reveal');el.style.setProperty('--delay',(i%3)*65+'ms');observer.observe(el)
})
