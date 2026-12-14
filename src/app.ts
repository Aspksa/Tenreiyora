type Message = { id: number; role: "user" | "assistant"; content: string; created_at: string };
type Health = { status: string; version: string; database: string };
const el = <T extends HTMLElement>(id: string): T => {
  const node = document.getElementById(id);
  if (!node) throw new Error("Missing element: " + id);
  return node as T;
};
const log = el<HTMLDivElement>("messages");
const form = el<HTMLFormElement>("composer");
const field = el<HTMLTextAreaElement>("message");
const error = el<HTMLParagraphElement>("error");
const button = form.querySelector("button")!;
async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json() as Promise<T>;
}
function append(message: Message): void {
  const article = document.createElement("article");
  article.className = "message " + message.role;
  const title = document.createElement("small");
  title.textContent = (message.role === "user" ? "Вы" : "ИИ") + " · " + new Date(message.created_at).toLocaleString("ru-RU");
  const content = document.createElement("p");
  content.textContent = message.content;
  article.append(title, content);
  log.append(article);
  log.scrollTop = log.scrollHeight;
}
async function initialize(): Promise<void> {
  button.disabled = true;
  try {
    const health = await api<Health>("/api/health");
    el("health").textContent = "SQLite · " + health.status + " · v" + health.version;
    (await api<Message[]>("/api/messages")).forEach(append);
    button.disabled = false;
  } catch {
    el("health").textContent = "Ядро недоступно";
    error.textContent = "Не удалось загрузить историю. Обновите страницу.";
  }
}
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (button.disabled || !field.value.trim()) return;
  button.disabled = true;
  error.textContent = "";
  try {
    const message = await api<Message>("/api/messages", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({content:field.value})});
    append(message);
    field.value = "";
  } catch {
    error.textContent = "Сообщение не удалось сохранить.";
  } finally { button.disabled = false; }
});
const svg = document.getElementById("atlas")!;
const ns = "http://www.w3.org/2000/svg";
["Агенты","Скиллы","Душа","Память","ВКонтакте","Модели"].forEach((label,i,all) => {
  const angle = -Math.PI / 2 + i * Math.PI * 2 / all.length;
  const x = 320 + 220 * Math.cos(angle), y = 320 + 220 * Math.sin(angle);
  const group = document.createElementNS(ns,"g");
  const line = document.createElementNS(ns,"line");
  for (const [k,v] of Object.entries({x1:320,y1:320,x2:x,y2:y})) line.setAttribute(k,String(v));
  line.setAttribute("class","link");
  svg.insertBefore(line,svg.querySelector(".core"));
  const circle = document.createElementNS(ns,"circle");
  circle.setAttribute("cx",String(x)); circle.setAttribute("cy",String(y)); circle.setAttribute("r","49"); circle.setAttribute("class","sphere");
  const text = document.createElementNS(ns,"text");
  text.setAttribute("x",String(x)); text.setAttribute("y",String(y+4)); text.setAttribute("class","node-label"); text.textContent = label;
  group.append(circle,text); svg.append(group);
});
void initialize();

type CloudState = {has_key:boolean; models:string[]; selected:Record<string,string>};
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
const modelFields = el("model-fields");
const modules = [["chat","Чат"],["agents","Агенты"],["skills","Скиллы"],["soul","Душа"],["memory","Память"]];
let cloud:CloudState = {has_key:false,models:[],selected:{}};
let busy = false;
let expanded = false;
type Rect = {x:number;y:number;w:number;h:number};
let restore:Rect|null = null;
const selections = new Map<string,HTMLSelectElement>();
for (const [module,label] of modules) {
  const wrapper = document.createElement("label"); wrapper.className="model-field";
  const name = document.createElement("span"); name.textContent=label;
  const select = document.createElement("select"); select.setAttribute("aria-label",label);
  select.addEventListener("change",()=>{void perform("selection",{module,model:select.value},"Выбор сохранён.");});
  wrapper.append(name,select); modelFields.append(wrapper); selections.set(module,select);
}
function report(message:string,isError=false):void {
  notice.textContent=message; notice.dataset.error=String(isError);
}
function renderCloud():void {
  const state=el("cloud-state"); state.textContent=cloud.has_key?"Ключ сохранён":"Не подключено"; state.dataset.ok=String(cloud.has_key);
  keyInput.placeholder=cloud.has_key?"Ключ сохранён · введите новый для замены":"Введите API-ключ";
  el("model-count").textContent=cloud.models.length+" доступно";
  for (const [module,select] of selections) {
    select.replaceChildren(new Option("Не выбрана",""),...cloud.models.map(id=>new Option(id,id)));
    select.value=cloud.selected[module]||""; select.disabled=busy||!cloud.has_key||!cloud.models.length;
  }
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
  busy=true; renderCloud(); report(action==="key"||action==="refresh"?"Загрузка моделей Cloud.ru…":"Сохранение…");
  try {
    cloud=await cloudRequest(action,payload);
    if(action==="key"||action==="clear"){keyInput.value="";keyInput.type="password";reveal.setAttribute("aria-pressed","false");}
    report(message);
  } catch(e) {report(e instanceof Error?e.message:"Ошибка подключения",true);}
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
clearKey.addEventListener("click",()=>{if(confirm("Удалить сохранённый ключ и выбранные модели?"))void perform("clear",{},"Ключ удалён.");});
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
  win.removeAttribute("style");win.hidden=false;expanded=false;restore=null;expandSettings.textContent="□";
  gear.setAttribute("aria-expanded","true");closeSettings.focus();void loadCloud();
}
function closeWindow():void{
  win.hidden=true;gear.setAttribute("aria-expanded","false");keyInput.value="";keyInput.type="password";reveal.setAttribute("aria-pressed","false");gear.focus();
}
gear.addEventListener("click",openSettings);
closeSettings.addEventListener("click",closeWindow);
document.addEventListener("keydown",event=>{if(event.key==="Escape"&&!win.hidden)closeWindow();});
function toggleExpand():void{
  if(expanded&&restore){position(restore);expanded=false;expandSettings.textContent="□";}
  else{restore=rect();position({x:8,y:8,w:innerWidth-16,h:innerHeight-16});expanded=true;expandSettings.textContent="❐";}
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
