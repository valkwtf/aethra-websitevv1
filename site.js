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
   row.querySelector('button').firstChild.nodeValue=faq[i][ru?2:0]
   row.querySelector('p').textContent=faq[i][ru?3:1]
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
function plans(){
 const names=tr(['1 Month','3 Months','Lifetime'],['1 месяц','3 месяца','Навсегда'])
 const terms=tr(['30 days','90 days','One-time purchase'],['30 дней','90 дней','Разовая покупка'])
 const updates=tr(['30 days of updates','90 days of updates','Lifetime updates'],['30 дней обновлений','90 дней обновлений','Обновления навсегда'])
 const support=tr(['Community support','Priority support','Priority support'],['Поддержка в сообществе','Приоритетная поддержка','Приоритетная поддержка'])
 const access=tr('Full client access','Полный доступ к клиенту')
 const modules=tr('All visual modules','Все визуальные модули')
 const included=tr('Included','Включено')
 const amounts=currency==='USD'?[9.99,19.99,29.99].map(v=>'$'+v):[899,1799,2699].map(v=>v+' ₽')
 const icons=['M4 5h16v16H4zM4 10h16M8 3v4m8-4v4','M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5','M2 6l5 5 5-8 5 8 5-5-3 12H5zM6 21h12']
 all('.currency button').forEach(b=>b.ariaPressed=String(b.textContent===currency))
 const compare=$('.plan-compare')
 if(compare)compare.innerHTML=`
 <table>
  <caption>${tr('Compare plans','Сравнение тарифов')}<span class="compare-hint">${tr('Swipe to compare','Проведите, чтобы сравнить')}</span></caption>
  <thead><tr><th scope="col">${tr('Feature','Функция')}</th>${names.map((name,i)=>`<th scope="col">${name}${i===2?`<span class="compare-badge">${tr('Best value','Выгоднее всего')}</span>`:''}</th>`).join('')}</tr></thead>
  <tbody>
   <tr><th scope="row">${tr('Client access','Доступ к клиенту')}</th><td>${included}</td><td>${included}</td><td>${included}</td></tr>
   <tr><th scope="row">${tr('Visual modules','Визуальные модули')}</th><td>${included}</td><td>${included}</td><td>${included}</td></tr>
   <tr><th scope="row">${tr('Updates','Обновления')}</th>${updates.map(v=>`<td>${v}</td>`).join('')}</tr>
   <tr><th scope="row">${tr('Support','Поддержка')}</th>${support.map(v=>`<td>${v}</td>`).join('')}</tr>
   <tr><th scope="row">${tr('Price','Цена')}</th>${amounts.map(v=>`<td>${v}</td>`).join('')}</tr>
  </tbody>
 </table>`
 names.forEach((name,i)=>{
 const amount=amounts[i]
 const card=$('.plans').children[i]||document.createElement('article')
 const planIcon=`<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[i]}"/></svg>`
 const perks=[access,modules,updates[i],support[i]]
 card.innerHTML=`
 <div class="plan-cover">
  <h3>${name}</h3>
  <span class="plan-index" aria-hidden="true">0${i+1}</span>
 </div>
 <div class="plan-details">
  <div class="plan-charge"><strong>${amount}</strong><small>${terms[i]}</small></div>
  <ul class="plan-perks">
   ${perks.map(perk=>`<li><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m5 12 4.5 4.5L19 7"/></svg>${perk}</li>`).join('')}
  </ul>
  <button class="btn ${i===2?'primary':''}">${discordIcon}${tr('Buy via Discord','Купить через Discord')}</button>
 </div>`
 card.querySelector('button').onclick=()=>{
 const box=$('dialog')
 box.classList.add('order')
 box.addEventListener('close',()=>box.classList.remove('order'),{once:true})
 $('#content').innerHTML=`
 <div class="order-brand"><i class="logo"></i>Aethra Client</div>
 <h2 id="modal-title">${tr('Buy via','Покупка в')} <em>Discord</em></h2>
 <div class="order-plan">
  ${planIcon}
  <div><b>${name}</b><small>${terms[i]}</small></div>
  <div class="order-price"><b>${amount}</b><small>${currency}</small></div>
 </div>
 <p>${tr('Join our Discord server and <strong>open a ticket to buy</strong>. Share your plan and confirm the price and payment method in the ticket.','Вступите в наш Discord и <strong>создайте тикет</strong>. Укажите тариф и уточните цену и способ оплаты в тикете.')}</p>
 <a class="btn primary" href="${discordInvite}" target="_blank" rel="noopener noreferrer">
  ${discordIcon}
  ${tr('Join Discord','Вступить в Discord')}
 </a>
 <form method="dialog"><button class="back-plans">${tr('Back to plans','Вернуться к тарифам')}</button></form>`
 $('.close').ariaLabel=tr('Close','Закрыть')
 box.showModal()
 }
 if(!card.parentNode)$('.plans').append(card)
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
function positionIndicator(){
 indicator.style.transform='translateX('+currentLink.offsetLeft+'px)'
 indicator.style.width=currentLink.offsetWidth+'px'
}
function track(){
 const marker=Math.max(header.offsetHeight+1,innerHeight*.38)
 const atBottom=scrollY+innerHeight>=document.documentElement.scrollHeight-2
 const active=atBottom?links.at(-1):links.findLast(a=>$(a.hash).getBoundingClientRect().top<=marker)||links[0]
 if(active!==currentLink){
  currentLink?.removeAttribute('aria-current')
  currentLink=active
  active.setAttribute('aria-current','location')
  positionIndicator()
 }
 header.classList.toggle('scrolled',scrollY>48)
 canvas.style.opacity=Math.max(0,1-scrollY/innerHeight)
}
const canvas=$('canvas'),ctx=canvas.getContext('2d')
let w,h,mx=0,my=0,x=0,y=0,last=0
const motion=matchMedia('(prefers-reduced-motion: reduce)')
const stars=Array.from({length:350},()=>[Math.random(),Math.random(),Math.random()])
let heroCenter
function resize(){
 heroCenter=$("#home").offsetHeight*.48+header.offsetHeight
 track()
 positionIndicator()
 w=innerWidth;h=innerHeight
 const d=Math.min(devicePixelRatio,1.6)
 canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0)
 paint(performance.now())
}
function paint(ms){
 const t=motion.matches?0:ms*.001
 x+=((motion.matches?0:mx)-x)*.055
 y+=((motion.matches?0:my)-y)*.055
 ctx.clearRect(0,0,w,h)
 ctx.fillStyle='#9ddaff'
 for(const [a,b,k] of stars){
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
 for(let j=0;j<54;j++){
  const v=j/54
  ctx.beginPath()
  for(let i=0;i<=150;i++){
   const u=i/75-1,a=Math.abs(u)*(w<650?.69:1),phase=t*.84+v*4
   const z=.31-.44*a*a+.13*a*Math.sin(u*8+phase)+.055*a*Math.cos(u*14-phase)+.16*v+.033*Math.sin(u*7-t+v*3)
   ctx.lineTo(i*w/150,base+height*z+y*30+x*35*u)
  }
  ctx.globalAlpha=alpha*(.12+.48*Math.pow(1-v,9)+.15*Math.pow(.5+.5*Math.sin(v*13-t*2),5))
  ctx.lineWidth=j===0?1.8:.85;ctx.stroke()
 }
 ctx.globalAlpha=1
}
function animate(ms){
 if(!motion.matches && scrollY<h){paint(ms);last=ms}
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
