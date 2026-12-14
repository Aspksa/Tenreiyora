import { marked } from "marked";
import DOMPurify from "dompurify";
import renderMathInElement from "katex/contrib/auto-render";
import "katex/dist/katex.min.css";

type Message = { id: number; role: "user" | "assistant"; content: string; created_at: string; status?: "complete"|"streaming"|"interrupted"; reply_to?: number }; 
type MessagePage = {messages:Message[];has_more:boolean};
type Health = { status: string; version: string; database: string };
type Attachment = {name:string;text:string};
const el = <T extends HTMLElement>(id: string): T => {
  const node = document.getElementById(id);
  if (!node) throw new Error("Missing element: " + id);
  return node as T;
};
const log = el<HTMLDivElement>("messages");
const form = el<HTMLFormElement>("composer");
const field = el<HTMLTextAreaElement>("message");
const error = el<HTMLParagraphElement>("error");
const button = el<HTMLButtonElement>("send");
const attachButton = el<HTMLButtonElement>("attach");
const inputFiles = el<HTMLInputElement>("file-input");
const skills = el("skill-list");
const skillButton = el<HTMLButtonElement>("skill-menu");
const attachments:Attachment[] = [];
let sending = false;
let ready = false;
let reading = false;
async function api<T>(path:string):Promise<T>{
  const r=await fetch(path);
  if(!r.ok)throw new Error("HTTP "+r.status);
  return r.json() as Promise<T>;
}
function renderMarkdown(target:HTMLElement, text:string):void {
  // Extract math before Markdown so backslashes and underscores survive.
  const math:string[]=[];
  const prefix="TENREIYORAMATH"+Math.random().toString(36).slice(2)+"X";
  const protectedText=text.replace(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)|(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$[^$\n]+?\$)/g,(match,code,formula)=>{
    if(code)return match;
    const i=math.push(formula)-1;return prefix+i+"END";
  });
  const html=marked.parse(protectedText,{async:false,gfm:true}) as string;
  target.innerHTML=DOMPurify.sanitize(html,{FORBID_TAGS:["img","svg","math","iframe","form","input","button","style"],FORBID_ATTR:["style","target"]});
  const walker=document.createTreeWalker(target,NodeFilter.SHOW_TEXT);
  let node:Node|null;const token=new RegExp(prefix+"(\\d+)END","g");
  while((node=walker.nextNode()))node.nodeValue=(node.nodeValue||"").replace(token,(_,i)=>math[Number(i)]||"");
  renderMathInElement(target,{delimiters:[{left:"$$",right:"$$",display:true},{left:"\\[",right:"\\]",display:true},{left:"\\(",right:"\\)",display:false},{left:"$",right:"$",display:false}],throwOnError:false,trust:false});
}
// Follow the end only while the reader is at the bottom.
let following=true;
let scrollTimer:number|undefined;
let wheelTarget=0, wheelAt=0;
const reducedMotion=window.matchMedia("(prefers-reduced-motion: reduce)");
function nearEnd():boolean{return log.scrollHeight-log.scrollTop-log.clientHeight<=48;}
function bottom(force=false):void{
  if(force){following=true;wheelAt=0;}
  if(following)log.scrollTop=log.scrollHeight;
}
log.addEventListener("scroll",()=>{
  following=nearEnd()&&!(performance.now()-wheelAt<300&&wheelTarget<log.scrollTop-1);
  log.dataset.scrolling="true";
  window.clearTimeout(scrollTimer);
  scrollTimer=window.setTimeout(()=>{delete log.dataset.scrolling;},850);
},{passive:true});
log.addEventListener("pointerdown",()=>{wheelAt=0;},{passive:true});
log.addEventListener("wheel",event=>{
  if(event.ctrlKey||event.shiftKey||!event.deltaY||Math.abs(event.deltaX)>Math.abs(event.deltaY))return;
  let target=event.target instanceof Element?event.target:null;
  while(target&&target!==log){
    const style=getComputedStyle(target);
    if(/auto|scroll/.test(style.overflowY)&&target.scrollHeight>target.clientHeight+1){
      if((event.deltaY<0&&target.scrollTop>0)||(event.deltaY>0&&target.scrollTop+target.clientHeight<target.scrollHeight-1))return;
    }
    target=target.parentElement;
  }
  if(event.deltaY<0)following=false;
  // Preserve native touchpad gestures and reduced-motion behavior.
  if(reducedMotion.matches||(event.deltaMode===0&&(Math.abs(event.deltaY)<80||!Number.isInteger(event.deltaY)))){wheelAt=0;return;}
  if(!event.cancelable||log.scrollHeight<=log.clientHeight)return;
  event.preventDefault();
  const now=performance.now();
  const delta=event.deltaY*(event.deltaMode===1?20:event.deltaMode===2?log.clientHeight:1);
  const base=now-wheelAt<180&&wheelAt>0?wheelTarget:log.scrollTop;
  wheelTarget=Math.min(Math.max(0,base+delta),Math.max(0,log.scrollHeight-log.clientHeight));
  wheelAt=now;
  log.scrollTo({top:wheelTarget,behavior:"smooth"});
},{passive:false});
new ResizeObserver(()=>{if(following)bottom();}).observe(log);
function append(message:Message,streaming=false,batch?:DocumentFragment):HTMLElement{
  const article=document.createElement("article");
  article.className="message "+message.role+(streaming?" streaming":"");
  article.dataset.id=String(message.id);
  const title=document.createElement("small");
  title.textContent=message.role==="user"?"Вы":"Tenreiyora";
  const content=document.createElement("div");content.className="message-content";
  if(message.role==="assistant"&&!streaming)renderMarkdown(content,message.content);
  else content.textContent=message.content;
  article.append(title,content);if(batch)batch.append(article);else log.append(article);
  applyReplyState(article,message,streaming);if(!batch)bottom();return article;
}
let oldest=0, loadingOlder=false;
const older=el<HTMLButtonElement>("older");
function applyReplyState(article:HTMLElement,message:Message,live=false):void{
  article.querySelector(".reply-state")?.remove();
  article.classList.toggle("streaming",live);
  if(message.role!=="assistant"||live||!message.status||message.status==="complete")return;
  const line=document.createElement("div");line.className="reply-state";
  const label=document.createElement("span");label.textContent=message.status==="interrupted"?"Ответ прерван":"Ответ ещё формируется";line.append(label);
  if(message.status==="interrupted"&&message.reply_to){
    const resume=document.createElement("button");resume.type="button";resume.className="resume-btn";resume.textContent=message.content?"Продолжить":"Повторить";
    resume.title="Отправить новый запрос в Cloud.ru; может тарифицироваться";
    resume.onclick=()=>{if(!sending&&!reading&&article===log.lastElementChild)void sendChat({id:message.id,consent:true},article);};
    line.append(resume);
  }
  article.append(line);syncResume();
}
function syncResume():void{
  log.querySelectorAll<HTMLButtonElement>(".resume-btn").forEach(b=>{b.hidden=b.closest("article")!==log.lastElementChild;b.disabled=sending||reading;});
}
function insertPage(page:MessagePage,prepend=false):void{
  const priorHeight=log.scrollHeight,priorTop=log.scrollTop;
  const viewportTop=log.getBoundingClientRect().top;
  const anchor=prepend?Array.from(log.children).find(node=>node.getBoundingClientRect().bottom>viewportTop):undefined;
  const anchorTop=anchor?.getBoundingClientRect().top;
  const batch=document.createDocumentFragment();
  for(const message of page.messages)append(message,false,batch);
  if(prepend)log.prepend(batch);else log.append(batch);
  if(page.messages.length)oldest=page.messages[0].id;
  older.hidden=!page.has_more;
  if(prepend){
    following=false;wheelAt=0;
    if(anchor&&anchorTop!==undefined){
      const offset=anchor.getBoundingClientRect().top-log.getBoundingClientRect().top-(anchorTop-viewportTop);
      log.scrollTop+=offset;
    }else log.scrollTop=priorTop+log.scrollHeight-priorHeight;
    following=nearEnd();
  }else bottom(true);
  syncResume();
}
older.onclick=async()=>{
  if(loadingOlder||!oldest)return;
  loadingOlder=true;older.disabled=true;
  try{insertPage(await api<MessagePage>("/api/messages?limit=40&before="+oldest),true);}
  catch{error.textContent="Не удалось загрузить предыдущие сообщения.";}
  finally{loadingOlder=false;older.disabled=false;}
};
function renderFiles():void{
  const host=el("attachments");host.replaceChildren();
  attachments.forEach((file,i)=>{
    const chip=document.createElement("span");chip.className="attachment";
    const text=document.createElement("span");text.textContent=file.name;
    const remove=document.createElement("button");remove.type="button";remove.textContent="×";remove.setAttribute("aria-label","Удалить "+file.name);remove.disabled=sending||reading;
    remove.onclick=()=>{attachments.splice(i,1);renderFiles();};
    chip.append(text,remove);host.append(chip);
  });
}
function sync():void{button.disabled=!ready||sending||reading;attachButton.disabled=sending||reading;skillButton.disabled=sending;field.readOnly=sending;renderFiles();syncResume();}
attachButton.onclick=()=>inputFiles.click();
inputFiles.onchange=async()=>{
  if(reading||sending)return;
  reading=true;sync();error.textContent="";
  try{
    for(const file of Array.from(inputFiles.files||[])){
      if(attachments.length>=3)throw new Error("До трёх файлов.");
      if(!/\.(txt|md|csv|json|log|py|ts|js|css|html|xml|ya?ml)$/i.test(file.name)||file.size>96000)throw new Error("Только небольшие текстовые файлы.");
      const text=await file.text();
      if(text.includes("\u0000")||text.length+attachments.reduce((n,f)=>n+f.text.length,0)>24000)throw new Error("До 24 000 символов вложений суммарно.");
      attachments.push({name:file.name,text});
    }
  }catch(e){error.textContent=e instanceof Error?e.message:"Не удалось прочитать файл.";}
  finally{inputFiles.value="";reading=false;sync();}
};
function closeSkills():void{skills.hidden=true;skillButton.setAttribute("aria-expanded","false");}
skillButton.onclick=()=>{skills.hidden=!skills.hidden;skillButton.setAttribute("aria-expanded",String(!skills.hidden));};
skills.querySelectorAll<HTMLButtonElement>("button").forEach(b=>b.onclick=()=>{field.value=b.dataset.command||"";closeSkills();field.focus();});
field.addEventListener("keydown",event=>{if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing){event.preventDefault();form.requestSubmit();}});
async function initialize():Promise<void>{
  sync();
  try{
    const health=await api<Health>("/api/health");
    el("health").textContent="SQLite · "+health.status+" · v"+health.version;
    insertPage(await api<MessagePage>("/api/messages?limit=40"));
    if(log.lastElementChild?.querySelector(".reply-state")?.textContent==="Ответ ещё формируется")void reconcilePending();
    ready=true;sync();
  }catch{el("health").textContent="Ядро недоступно";error.textContent="Не удалось загрузить историю.";}
}
form.addEventListener("submit",event=>{
  event.preventDefault();
  if(!ready||sending||reading||(!field.value.trim()&&!attachments.length))return;
  void sendChat({content:field.value.trim(),attachments,consent:true});
});
async function reconcilePending():Promise<void>{
  for(let i=0;i<60&&!sending;i++){
    await new Promise(resolve=>setTimeout(resolve,2000));
    if(sending)return;
    try{
      const page=await api<MessagePage>("/api/messages?limit=1");
      const message=page.messages[0],last=log.lastElementChild as HTMLElement|null;
      if(!message||!last||last.dataset.id!==String(message.id))return;
      if(message.status==="streaming")continue;
      last.remove();append(message);syncResume();return;
    }catch{return;}
  }
}
async function sendChat(payload:object,existing?:HTMLElement):Promise<void>{
  if(sending||reading)return;
  bottom(true);
  sending=true;sync();closeSkills();error.textContent="";
  let article:HTMLElement|null=existing||null, text="", accepted=!!existing, finished=false, source="";
  const replyState:{current:Message|null}={current:null};
  let frame=0;
  function paint():void{
    if(frame){cancelAnimationFrame(frame);frame=0;}
    if(!article)return;
    article.querySelector<HTMLElement>(".message-content")!.textContent=text;
    bottom();
  }
  try{
    const response=await fetch(existing?"/api/chat/resume":"/api/chat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    if(!response.ok){const data=await response.json();throw new Error(data.error||"HTTP "+response.status);}
    if(!response.body)throw new Error("Поток недоступен.");
    const reader=response.body.getReader(),decoder=new TextDecoder();let buffer="";
    function eventLine(line:string):void{
      if(!line.trim())return;
      const event=JSON.parse(line);
      if(event.type==="user"){append(event.message);accepted=true;field.value="";attachments.length=0;renderFiles();}
      if(event.type==="start"){
        source=event.source;const current=event.message as Message;replyState.current=current;text=current.content;
        if(!article)article=append(current,true);
        else{article.dataset.id=String(current.id);applyReplyState(article,current,true);paint();}
      }
      if(event.type==="delta"){
        text+=event.text;
        if(source==="cloud"&&connection!=="online")setConnection("online");
        if(!frame)frame=requestAnimationFrame(paint);
      }
      if(event.type==="done"||event.type==="interrupted"){
        const current=event.message as Message;replyState.current=current;text=current.content;paint();
        if(!article)article=append(current);
        else{renderMarkdown(article.querySelector<HTMLElement>(".message-content")!,current.content);applyReplyState(article,current);}
        finished=event.type==="done";bottom();
      }
      if(event.type==="error"){if(event.source==="cloud")setConnection("error",event.error);throw new Error(event.error||"Генерация прервана.");}
    }
    try{
      while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});let i:number;while((i=buffer.indexOf("\n"))>=0){eventLine(buffer.slice(0,i));buffer=buffer.slice(i+1);}}
      buffer+=decoder.decode();if(buffer.trim())eventLine(buffer);
    }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
    if(!finished)throw new Error("Поток завершился без подтверждения.");
  }catch(e){
    error.textContent=(e instanceof Error?e.message:"Ошибка запроса")+(accepted?" Сообщение сохранено.":"");
    if(source==="cloud")setConnection("error",error.textContent);
    if(frame)paint();
    const current=replyState.current;
    if(article&&current&&article.classList.contains("streaming"))applyReplyState(article,{...current,content:text,status:"interrupted"});
  }finally{if(frame)cancelAnimationFrame(frame);sending=false;sync();indicator.disabled=busy||connection==="checking";field.focus();}
}
type CloudState = {has_key:boolean; models:string[]; model:string};
const win = el<HTMLElement>("settings-window");
const gear = el<HTMLButtonElement>("settings-open");
const closeSettings = el<HTMLButtonElement>("settings-close");
const expandSettings = el<HTMLButtonElement>("settings-expand");
const grip = el<HTMLButtonElement>("settings-resize");
const drag = el<HTMLDivElement>("settings-drag");
const keyInput = el<HTMLInputElement>("cloud-key");
const reveal = el<HTMLButtonElement>("cloud-reveal");
const saveKey = el<HTMLButtonElement>("cloud-save");
const refresh = el<HTMLButtonElement>("cloud-refresh");
const clearKey = el<HTMLButtonElement>("cloud-clear");
const notice = el("cloud-notice");
const modelSelect = el<HTMLSelectElement>("cloud-model");
let cloud:CloudState = {has_key:false,models:[],model:""};
let busy = false;
let expanded = false;
let connection:"unknown"|"checking"|"online"|"error"|"offline"="unknown";
const indicator=el<HTMLButtonElement>("cloud-indicator");
function setConnection(state:typeof connection, detail=""):void{
  connection=state;indicator.dataset.state=state;
  const labels={unknown:"Не проверено",checking:"Проверка…",online:"Cloud.ru доступен",error:"Ошибка Cloud.ru",offline:"Не подключено"};
  el("cloud-indicator-text").textContent=labels[state];
  indicator.title=(detail||labels[state])+" · нажмите для проверки";
  indicator.disabled=state==="checking"||busy||sending;
}
indicator.onclick=()=>{if(cloud.has_key)void perform("refresh",{},"Список моделей обновлён.");else openSettings();};
type Rect = {x:number;y:number;w:number;h:number};
let restore:Rect|null = null;
modelSelect.addEventListener("change",()=>{void perform("selection",{model:modelSelect.value},"Общая модель сохранена.");});
function report(message:string,isError=false):void {
  notice.textContent=message; notice.dataset.error=String(isError);
}
function renderCloud():void {
  win.setAttribute("aria-busy",String(busy));
  if(!cloud.has_key&&connection!=="checking")setConnection("offline");
  indicator.disabled=busy||sending||connection==="checking";
  el("chat-model").textContent=cloud.model||"Модель не выбрана";
  const state=el("cloud-state"); state.textContent=cloud.has_key?"Ключ сохранён":"Не подключено"; state.dataset.ok=String(cloud.has_key);
  keyInput.placeholder=cloud.has_key?"Ключ сохранён · введите новый для замены":"Введите API-ключ";
  el("model-count").textContent=cloud.models.length+" доступно";
  modelSelect.replaceChildren(new Option("Выбрать модель",""),...cloud.models.map(id=>new Option(id,id)));
  modelSelect.value=cloud.model; modelSelect.disabled=busy||!cloud.has_key||!cloud.models.length;
  saveKey.disabled=busy; keyInput.disabled=busy; reveal.disabled=busy;
  refresh.disabled=busy||!cloud.has_key; clearKey.disabled=busy||!cloud.has_key;
}
async function cloudRequest(action?:string,payload:object={}):Promise<CloudState> {
  const response=await fetch("/api/settings/cloud"+(action?"/"+action:""), action?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}:undefined);
  const data=await response.json();
  if (!response.ok) throw new Error(typeof data.error==="string"?data.error:"HTTP "+response.status);
  return data as CloudState;
}
async function perform(action:string,payload:object,message:string):Promise<void> {
  if(busy)return;
  busy=true; if(action==="key"||action==="refresh")setConnection("checking"); renderCloud(); report(action==="key"||action==="refresh"?"Загрузка моделей Cloud.ru…":"Сохранение…");
  try {
    cloud=await cloudRequest(action,payload);
    if(action==="key"||action==="refresh")setConnection("online");
    if(action==="clear")setConnection("offline");
    if(action==="key"||action==="clear"){keyInput.value="";keyInput.type="password";reveal.setAttribute("aria-pressed","false");}
    report(message);
  } catch(e) {if(action==="key"||action==="refresh")setConnection("error",e instanceof Error?e.message:"Ошибка подключения");report(e instanceof Error?e.message:"Ошибка подключения",true);}
  finally{busy=false;renderCloud();}
}
async function loadCloud():Promise<void>{
  if(busy)return;
  busy=true;renderCloud();report("Загрузка настроек…");
  try{
    cloud=await cloudRequest();
    report(cloud.has_key?"Ключ сохранён.":"Введите API-ключ Cloud.ru.");
  }catch(e){report(e instanceof Error?e.message:"Ошибка загрузки",true);return;}
  finally{busy=false;renderCloud();}
  if(cloud.has_key&&!win.hidden)await perform("refresh",{},"Список моделей обновлён.");
}
el<HTMLFormElement>("cloud-key-form").addEventListener("submit",event=>{
  event.preventDefault(); const key=keyInput.value.trim(); if(!key){report("Введите API-ключ.",true);return;}
  void perform("key",{key},"Ключ сохранён. Список моделей загружен.");
});
refresh.addEventListener("click",()=>{void perform("refresh",{},"Список моделей обновлён.");});
clearKey.addEventListener("click",()=>{if(confirm("Удалить сохранённый ключ и общую модель?"))void perform("clear",{},"Ключ удалён.");});
reveal.addEventListener("click",()=>{keyInput.type=keyInput.type==="password"?"text":"password";reveal.setAttribute("aria-pressed",String(keyInput.type==="text"));});
function rect():Rect{const r=win.getBoundingClientRect();return{x:r.left,y:r.top,w:r.width,h:r.height};}
const clamp=(v:number,min:number,max:number)=>Math.min(Math.max(v,min),Math.max(min,max));
function position(r:Rect):void{
  const w=clamp(r.w,Math.min(300,innerWidth-16),innerWidth-16);
  const h=clamp(r.h,Math.min(220,innerHeight-16),innerHeight-16);
  Object.assign(win.style,{transform:"none",left:clamp(r.x,8,innerWidth-w-8)+"px",top:clamp(r.y,8,innerHeight-h-8)+"px",width:w+"px",height:h+"px"});
}
function openSettings():void{
  if(!win.hidden){closeWindow();return;}
  win.removeAttribute("style");win.hidden=false;expanded=false;restore=null;expandSettings.setAttribute("aria-pressed","false");
  gear.setAttribute("aria-expanded","true");closeSettings.focus();void loadCloud();
}
function closeWindow():void{
  win.hidden=true;gear.setAttribute("aria-expanded","false");keyInput.value="";keyInput.type="password";reveal.setAttribute("aria-pressed","false");gear.focus();
}
gear.addEventListener("click",openSettings);
closeSettings.addEventListener("click",closeWindow);
document.addEventListener("keydown",event=>{if(event.key==="Escape"&&!win.hidden)closeWindow();});
function toggleExpand():void{
  if(expanded&&restore){position(restore);expanded=false;expandSettings.setAttribute("aria-pressed","false");}
  else{restore=rect();position({x:8,y:8,w:innerWidth-16,h:innerHeight-16});expanded=true;expandSettings.setAttribute("aria-pressed","true");}
}
expandSettings.addEventListener("click",toggleExpand);
drag.addEventListener("dblclick",event=>{if(!(event.target as Element).closest("button"))toggleExpand();});
function pointerControl(target:HTMLElement,resize:boolean):void{
  let start:{id:number;x:number;y:number;r:Rect}|null=null;
  target.addEventListener("pointerdown",event=>{
    if(event.button!==0||expanded||(!resize&&(event.target as Element).closest("button")))return;
    start={id:event.pointerId,x:event.clientX,y:event.clientY,r:rect()};
    target.setPointerCapture(event.pointerId);event.preventDefault();
  });
  target.addEventListener("pointermove",event=>{
    if(!start||event.pointerId!==start.id)return;
    const dx=event.clientX-start.x,dy=event.clientY-start.y,r=start.r;
    position(resize?{...r,w:r.w+dx,h:r.h+dy}:{...r,x:r.x+dx,y:r.y+dy});
  });
  target.addEventListener("lostpointercapture",()=>{start=null;});
  target.addEventListener("pointerup",()=>{start=null;});
  target.addEventListener("pointercancel",()=>{start=null;});
}
pointerControl(drag,false);pointerControl(grip,true);
grip.addEventListener("keydown",event=>{
  if(expanded||!["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(event.key))return;
  event.preventDefault();const r=rect();position({...r,w:r.w+(event.key==="ArrowRight"?24:event.key==="ArrowLeft"?-24:0),h:r.h+(event.key==="ArrowDown"?24:event.key==="ArrowUp"?-24:0)});
});
window.addEventListener("resize",()=>{if(!win.hidden)position(expanded?{x:8,y:8,w:innerWidth-16,h:innerHeight-16}:rect());});
renderCloud();
void initialize();
void cloudRequest().then(state=>{if(!busy){cloud=state;renderCloud();if(cloud.has_key)void perform("refresh",{},"Список моделей обновлён.");}}).catch(()=>setConnection("error","Локальный сервер недоступен"));
