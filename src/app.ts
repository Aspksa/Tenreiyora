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
