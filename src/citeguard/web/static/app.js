"use strict";
const sample = "@inproceedings{vaswani2017attention,\n  title={Attention Is All You Need},\n  author={Vaswani, Ashish and Shazeer, Noam and Parmar, Niki and Uszkoreit, Jakob},\n  booktitle={Advances in Neural Information Processing Systems},\n  year={2017}\n}\n\n@article{he2015resnet_wrong,\n  title={Deep Residual Learning for Image Recognition},\n  author={He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},\n  journal={CVPR},\n  year={2015}\n}\n\n@article{dosovitskiy2020vit,\n  title={An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale},\n  author={Dosovitskiy, Alexey and Beyer, Lucas and Kolesnikov, Alexander},\n  journal={arXiv preprint arXiv:2010.11929},\n  year={2020}\n}\n\n@article{fake2024hallucination,\n  title={Quantum Hyperbolic Graph Transformers for Autonomous Underwater Tea Brewing},\n  author={Smith, John and Doe, Jane},\n  journal={IEEE Transactions on Imaginary Robotics},\n  year={2024}\n}\n\n@article{zhang2023chinese,\n  title={基于多模态融合的在线学习情感识别研究},\n  author={张三 and 李四},\n  journal={计算机学报},\n  year={2023}\n}";
const $ = id => document.getElementById(id);
const input = $("input");
const demo = [
  {key:"lecun2015", title:"Deep learning", authors:["LeCun, Yann","Bengio, Yoshua","Hinton, Geoffrey"], venue:"Nature", year:"2015", volume:"521", number:"7553", pages:"436-444", doi:"10.1038/nature14539"},
  {key:"he2016", entry_type:"inproceedings", title:"Deep Residual Learning for Image Recognition", authors:["He, Kaiming","Zhang, Xiangyu","Ren, Shaoqing","Sun, Jian"], venue:"IEEE Conference on Computer Vision and Pattern Recognition", event_location:"Las Vegas, NV, USA", event_date:"2016-06-27/2016-06-30", year:"2016", pages:"770-778"}
];
const labels = {all:"全部", mismatch:"信息偏差", preprint_published:"正式发表", suspected_hallucination:"未匹配", unverified:"未能核实", verified:"已匹配", skipped_cjk:"中文跳过", duplicate:"可能重复"};
const fields = {title:"标题", authors:"作者", year:"年份", venue:"刊物/会议", pages:"页码", volume:"卷号", number:"期号", entry_type:"类型", doi:"DOI", url:"链接",event_location:"举办地",event_date:"会议日期",event_name:"会议名称",publisher:"出版者",publisher_place:"出版地"};
let entries = [], report = null, type = "rich", filter = "all";
let revision = 0, previewId = 0, timer, noticeTimer, checking;


function notify(message) {
  clearTimeout(noticeTimer);
  $("notice").textContent = message;
  $("notice").hidden = false;
  noticeTimer = setTimeout(() => $("notice").hidden = true, 4300);
}

async function post(path, body, signal) {
  const response = await fetch("/api/" + path, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 422 && Array.isArray(data.detail) && data.detail.some(error =>
      error.type === "extra_forbidden" && error.loc?.[1] === "layout" &&
      ["author_limit", "author_overrides"].includes(error.loc[2]))) {
      throw new Error("当前后台版本不支持作者数量设置。请保留此页面，重启 CiteGuard 服务后重新选择作者数量。");
    }
    throw new Error(typeof data.detail === "string" ? data.detail : "请检查输入和核查设置。");
  }
  return response;
}

function download(blob, filename) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 15000);
}

function invalidate() {
  previewId++;
  $("copy").disabled = $("download").disabled = true;
  $("preview").textContent = "";
}

function update() {
  clearTimeout(timer);
  checking?.abort();
  revision++;
  const current = revision;
  invalidate();
  report = null;
  entries = [];
  overrides = {};
  authorOverrides = {};
  $("scope").value="0";
  populateScope();
  showFields();
  $("mode").textContent = "本地排版";
  $("review").hidden = $("parseError").hidden = $("verify").disabled = true;
  $("selected").textContent = "";
  const text = input.value.trim();
  $("count").textContent = text ? "正在识别…" : "等待输入";
  if (!text) return preview();
  timer = setTimeout(async () => {
    try {
      const data = await (await post("parse", {text})).json();
      if (current !== revision) return;
      entries = data.entries;
      populateScope();
      $("count").textContent = (data.format === "bibtex" ? "BibTeX" : "纯文本") + " · " + entries.length + " 条";
      $("verify").disabled = false;
      preview();
    } catch (e) {
      if (current !== revision) return;
      $("count").textContent = "解析失败";
      $("parseError").textContent = e.message;
      $("parseError").hidden = false;
    }
  }, 200);
}

const preferenceKey = "citeguard.layout.v1";
const layoutIds = ["style","size","numbering","start","doiFormat","venueStyle","latinFont","eastFont","lineSpacing","after","indent","alignment"];
const fieldDefinitions = [
  ["authors","作者"], ["year","出版年份"], ["venue","期刊 / 会议名"],
  ["volume","卷号"], ["number","期号"], ["pages","页码"],
  ["article_number","文章编号"], ["doi","DOI"], ["url","无 DOI 时的网址"],
  ["event_date","会议日期"], ["event_location","会议地点"], ["publisher","出版者"],
  ["publisher_place","出版地"]
];
let globalFields = {}, overrides = {};
let authorLimit = "auto", authorOverrides = {};
const controls = new Map();
function currentEntries() {
  return report ? report.results.map(r => r.cleaned) : entries.length ? entries : demo;
}
function defaultField(field,entry) {
  const style = $("style").value;
  const conference = ["conference","inproceedings"].includes(entry.entry_type);
  const chapter = entry.entry_type === "incollection";
  const thesisOrReport = ["phdthesis","mastersthesis","techreport"].includes(entry.entry_type);
  if (field === "publisher") return entry.entry_type==="book" || (conference && style!=="ieee") ||
    (chapter && ["apa","gbt7714"].includes(style)) || thesisOrReport;
  if (field === "publisher_place") return style==="gbt7714" && (conference || entry.entry_type==="book" || chapter);
  return !["event_date","event_location"].includes(field);
}
function batchValue(field,entry) {
  return globalFields[field] ?? defaultField(field,entry);
}
function populateScope() {
  const select = $("scope"), prior = select.value;
  select.replaceChildren(new Option("全部文献","0"));
  currentEntries().forEach((entry,i) => select.add(new Option(
    (i+1)+" · "+(entry.title || entry.doi || entry.arxiv_id || entry.key), String(i+1))));
  select.value = Number(prior)<select.length ? prior : "0";
}
function showAuthorSettings(pos) {
  const limit = authorOverrides[pos] ?? authorLimit;
  const custom = Number.isInteger(limit);
  $("authorSettings").hidden = !controls.get("authors").checked;
  $("authorMode").value = custom ? "custom" : limit;
  $("authorMode").parentElement.classList.toggle("special", Object.hasOwn(authorOverrides,pos));
  const count = $("authorCount");
  if (!custom) count.value = "";
  else if (count.valueAsNumber !== limit) count.value = limit;
  $("fewerAuthors").disabled = limit === 1;
  $("moreAuthors").disabled = limit === Number(count.max);
  const hints = {
    gbt7714:"超过 3 位时列前 3 位。",
    ieee:"超过 6 位时只列首位。",
    apa:"超过 20 位时列前 19 位和末位。"
  };
  const hint = limit === "all" ? "列出所有已知作者。" : hints[$("style").value];
  $("authorHint").textContent = custom ? "超过 " + limit + " 位时，后续作者用“等”或“et al.”表示。"
    : hint + "直接输入人数即可自定义。";
}
function setAuthorLimit(value) {
  const pos = Number($("scope").value);
  if (pos) {
    if (value === authorLimit) delete authorOverrides[pos];
    else authorOverrides[pos] = value;
  } else {
    authorLimit = value;
    for (const [index,limit] of Object.entries(authorOverrides)) {
      if (limit === value) delete authorOverrides[index];
    }
  }
  preview();
}
function currentAuthorCount() {
  const count = $("authorCount");
  return count.value && count.validity.valid ? count.valueAsNumber : 3;
}
$("authorMode").onchange = () => {
  const mode = $("authorMode").value;
  if (mode !== "custom") return setAuthorLimit(mode);
  setAuthorLimit(currentAuthorCount());
  $("authorCount").focus();
  $("authorCount").select();
};
$("fewerAuthors").onclick = () => setAuthorLimit(currentAuthorCount() - 1);
$("moreAuthors").onclick = () => setAuthorLimit(currentAuthorCount() + 1);
$("authorCount").oninput = event => {
  const count = event.target;
  if (count.value && count.validity.valid) setAuthorLimit(count.valueAsNumber);
  else {
    invalidate();
    $("authorHint").textContent = "请输入 1 到 9999 之间的整数。";
  }
};
$("authorCount").onblur = event => {
  if (!event.target.value || !event.target.validity.valid) preview();
};
function showFields() {
  const pos = Number($("scope").value), list = currentEntries();
  const exceptions = new Set([...Object.keys(overrides), ...Object.keys(authorOverrides)]).size;
  const individual = overrides[pos] || {};
  let mixed = false;
  for (const [key,box] of controls) {
    const entry = list[pos ? pos-1 : 0];
    const base = batchValue(key,entry);
    const custom = Object.hasOwn(individual,key);
    box.checked = individual[key] ?? base;
    box.indeterminate = !pos && ["publisher","publisher_place"].includes(key) &&
      list.some(e=>batchValue(key,e)!==base);
    mixed ||= box.indeterminate;
    box.parentElement.classList.toggle("special",custom);
    box.parentElement.title = custom ? "此字段单独设置，点击可恢复跟随全部" : "";
  }
  showAuthorSettings(pos);
  $("resetFields").textContent = pos ? "跟随全部" : "恢复样式默认";
  $("clearExceptions").hidden = !exceptions || !!pos;
  $("fieldNote").textContent = pos ? "仅调整本条。带圆点的字段已单独设置。"
    : mixed ? "横线表示按文献类型显示。标题保留，缺失项跳过。"
    : "勾选要显示的字段。标题保留，缺失项跳过。";
  $("customState").textContent = exceptions ? exceptions+" 条单独设置" :
    Object.keys(globalFields).length || authorLimit !== "auto" ? "已自定义" : "跟随样式";
}
for (const [key,label] of fieldDefinitions) {
  const row = document.createElement("label"), box = document.createElement("input");
  box.type = "checkbox";
  box.id = {number:"showIssue",event_location:"showLocation",event_date:"showDate"}[key] || "field-"+key;
  box.autocomplete = "off";
  row.append(box,document.createTextNode(label));
  $("fieldGrid").append(row);
  controls.set(key,box);
  box.onchange = () => {
    const pos = Number($("scope").value);
    if (pos) {
      const individual = overrides[pos] || {};
      if (box.checked===batchValue(key,currentEntries()[pos-1])) delete individual[key];
      else individual[key]=box.checked;
      if (Object.keys(individual).length) overrides[pos]=individual;
      else delete overrides[pos];
    } else {
      globalFields[key]=box.checked;
      for (const [index,values] of Object.entries(overrides)) {
        if (values[key] === box.checked) delete values[key];
        if (!Object.keys(values).length) delete overrides[index];
      }
    }
    preview();
  };
}
function highlightEntry() {
  if (type !== "rich") return;
  const pos = Number($("scope").value), box = $("preview");
  const active = box.children[pos-1];
  box.querySelector(".activeRef")?.classList.remove("activeRef");
  if (active) {
    active.classList.add("activeRef");
    box.scrollTop += active.getBoundingClientRect().top - box.getBoundingClientRect().top - 14;
  }
}
function selectScope(pos) {
  $("scope").value = String(pos);
  showFields();
  highlightEntry();
}
$("scope").onchange = () => selectScope($("scope").value);
$("preview").onclick = event => {
  const paragraph = event.target.closest("p");
  if (type!=="rich" || !paragraph || !window.getSelection().isCollapsed) return;
  $("custom").open=true;
  selectScope(Array.from($("preview").children).indexOf(paragraph)+1);
};
$("resetFields").onclick = () => {
  const pos = Number($("scope").value);
  if (pos) { delete overrides[pos]; delete authorOverrides[pos]; }
  else { globalFields = {}; authorLimit="auto"; $("doiFormat").value="auto"; }
  preview();
};
$("clearExceptions").onclick = () => { overrides={}; authorOverrides={}; preview(); };
function settings() {
  return Object.fromEntries(layoutIds.map(id => {
    const el = $(id);
    return [id,el.type === "checkbox" ? el.checked : el.value];
  }));
}
const defaults = settings();
function applySettings(values) {
  for (const id of layoutIds) {
    const el = $(id);
    if (el.type === "checkbox") {
      el.checked = typeof values[id] === "boolean" ? values[id] : defaults[id];
    } else {
      el.value = values[id] ?? defaults[id];
      if (!el.validity.valid || el.selectedIndex === -1) el.value = defaults[id];
    }
  }
}
try {
  const stored = localStorage.getItem(preferenceKey);
  if (stored) {
    const prefs = JSON.parse(stored);
    applySettings(prefs);
    const limit = prefs.authorLimit;
    if (limit === "all" || (Number.isInteger(limit) && limit >= 1 && limit <= 9999)) authorLimit = limit;
    for (const [name] of fieldDefinitions) {
      if (typeof prefs.fields?.[name] === "boolean") globalFields[name]=prefs.fields[name];
    }
    if (prefs.doiFormat==="hidden") globalFields.doi=false;
    if (prefs.showIssue===false) globalFields.number=false;
    if (prefs.showLocation) globalFields.event_location=true;
    if (prefs.showDate) globalFields.event_date=true;
  }
} catch { /* Local storage can be disabled in private windows. */ }

function customLayout() {
  const number = id => $(id).value === "" ? null : Number($(id).value);
  return {
    fields:globalFields, overrides,
    ...(authorLimit !== "auto" ? {author_limit:authorLimit} : {}),
    ...(Object.keys(authorOverrides).length ? {author_overrides:authorOverrides} : {}),
    numbering:$("numbering").value, start:type==="latex" || $("start").disabled ? 1 : number("start"),
    doi:$("doiFormat").value, venue_style:$("venueStyle").value,
    latin_font:$("latinFont").value, east_asia_font:$("eastFont").value,
    ...(type === "rich" ? {line_spacing:number("lineSpacing"), space_after:number("after"),
      indent_cm:number("indent"), alignment:$("alignment").value} : {})
  };
}

function displaySettings(word,bib,tex) {
  const apa = $("style").value === "apa";
  const numbered = $("numbering").value === "auto" ? !apa : $("numbering").value !== "none";
  $("custom").hidden = $("typography").hidden = bib;
  showFields();
  $("wordSettings").hidden = !word;
  $("numberBox").hidden = $("startBox").hidden = tex;
  $("start").disabled = !numbered;
  $("startBox").style.opacity = numbered ? "1" : "0.55";
  $("venueBox").hidden = type === "text";
  $("lineSpacing").placeholder = apa ? "默认 2" : "默认 1.2";
  $("after").placeholder = apa ? "默认 0" : "默认 6";
  $("indent").placeholder = numbered ? "按最长编号对齐" : apa ? "默认 1.27" : "默认 0";
  $("layoutNote").textContent = tex ? "编号与字体由 LaTeX 模板控制。"
    : word && numbered ? "缩进过小时，自动为最长编号留出空间。" : "留空时使用样式默认值。";
}

function validateLayout() {
  const invalid = [...$("typography").querySelectorAll("input:invalid")].find(el => !el.closest("[hidden]"));
  if (!invalid) return true;
  const name = invalid.parentElement.firstChild.textContent;
  const message = name + "请输入 " + invalid.min + " 至 " + invalid.max + " 之间的值，步长为 " + (invalid.step || 1) + "。";
  $("preview").textContent = message;
  $("preview").classList.add("error");
  return false;
}

$("saveLayout").onclick = () => {
  if (!validateLayout()) return;
  try {
    localStorage.setItem(preferenceKey,JSON.stringify({...settings(),fields:globalFields,authorLimit}));
    notify("已在此浏览器记住排版设置");
  } catch { notify("浏览器无法保存偏好，当前排版仍然有效。"); }
};
$("resetLayout").onclick = () => {
  globalFields = {}; overrides={};
  authorLimit = "auto"; authorOverrides = {};
  selectScope(0);
  applySettings({...defaults,style:$("style").value});
  try { localStorage.removeItem(preferenceKey); } catch { /* No storage available. */ }
  preview();
};

function payload(format) {
  const chosen = report ? report.results.map(r => r.cleaned) : entries;
  return {entries: chosen.length ? chosen : demo, format, style:$("style").value,
    layout:format === "bibtex" ? {} : customLayout(),
    font_size:Number($("size").value), normalize_keys:$("normalize").checked};
}

async function preview() {
  invalidate();
  const current = previewId;
  const word = type === "rich", bib = type === "bibtex", tex = type === "latex";
  const ext = {rich:"docx", bibtex:"bib", latex:"tex", text:"txt"}[type];
  displaySettings(word,bib,tex);
  $("sizeBox").hidden = !word;
  $("styleBox").hidden = bib;
  $("keyBox").hidden = !(bib || tex);
  $("hint").textContent = word ? $("latinFont").value + " · " + $("eastFont").value + " · 粘贴时选择“保留源格式”"
    : (bib || tex) && $("normalize").checked ? "引用键会改变，请同步更新正文中的 \\cite 命令。"
    : bib ? "保留原引用键，文献样式由论文模板控制。"
    : tex ? "带编号的 thebibliography 片段。作者年份制请使用 BibTeX。"
    : "纯文本保留标点和编号，斜体与缩进请选 Word。";
  $("copy").querySelector("span").textContent = word ? "复制到 Word" : "复制内容";
  $("download").querySelector("span").textContent = "下载 ." + ext;
  $("previewLabel").textContent = entries.length ? "导出预览 · " + entries.length + " 条" : "示例预览";
  $("selected").textContent = report ? "已更新 " + report.results.filter(r => r.diffs.length).length + " 条" : "";
  const box = $("preview");
  box.className = word ? "" : "code";
  if (!bib && !validateLayout()) return;
  if (!entries.length && input.value.trim()) return;
  try {
    const data = await (await post("export", payload(type === "text" ? $("style").value : type))).text();
    if (current !== previewId) return;
    // Only rich_text returns HTML. Literal citation values are escaped on the server.
    if (word) {
      box.innerHTML = data;
      highlightEntry();
    }
    else box.textContent = data;
    $("copy").disabled = $("download").disabled = !entries.length;
  } catch (e) {
    if (current !== previewId) return;
    box.classList.add("error");
    box.textContent = e.message;
  }
}

$("copy").onclick = async () => {
  const box = $("preview");
  try {
    if (type === "rich") {
      const plain = Array.from(box.children, p => p.textContent).join("\n");
      const clean = box.cloneNode(true);
      clean.querySelector(".activeRef")?.classList.remove("activeRef");
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([clean.innerHTML], {type:"text/html"}),
        "text/plain": new Blob([plain], {type:"text/plain"})
      })]);
      notify("已复制，粘贴到 Word 时请选择“保留源格式”。");
    } else {
      await navigator.clipboard.writeText(box.textContent);
      notify("已复制");
    }
  } catch {
    window.getSelection().selectAllChildren(box);
    notify("浏览器未允许自动复制。已选中预览，可手动复制或下载。");
  }
};
$("download").onclick = async () => {
  try {
    const ext = {rich:"docx", bibtex:"bib", latex:"tex", text:"txt"}[type];
    const blob = type === "rich" ? await (await post("export", payload("docx"))).blob()
      : new Blob([$("preview").textContent], {type:"text/plain;charset=utf-8"});
    download(blob, "references." + ext);
  } catch (e) { notify(e.message); }
};

function element(parent, tag, text, className="") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  parent.append(node);
  return node;
}

function matches(r, key) {
  return key === "all" || key === r.status || (key === "duplicate" && r.duplicate_of);
}

function external(parent,href,label,cls="") {
  const link = element(parent,"a",label,cls);
  link.href=href;
  link.target="_blank";
  link.rel="noopener noreferrer";
}

function render() {
  const {results} = report;
  $("filters").replaceChildren();
  for (const [key,label] of Object.entries(labels)) {
    const count = results.filter(r => matches(r,key)).length;
    if (!count) continue;
    const b = element($("filters"), "button", label + " " + count);
    b.setAttribute("aria-pressed", filter === key);
    b.onclick = () => { filter = key; render(); };
  }
  const query = $("search").value.trim().toLowerCase();
  const list = $("results");
  list.replaceChildren();
  for (const r of results) {
    const e = r.cleaned;
    if (!matches(r,filter) || ![e.title,...e.authors,e.key,e.doi,e.venue,e.publication_type,r.original.title].join(" ").toLowerCase().includes(query)) continue;
    const card = element(list, "article", "");
    const head = element(card,"div","","row");
    element(head,"small","[" + r.index + "] " + e.key);
    element(head,"span",labels[r.status],"badge " + r.status);
    if (r.duplicate_of) element(head,"span","与第 " + r.duplicate_of + " 条可能重复","badge mismatch");
    element(head,"span",e.publication_type,"badge kind");
    const edit = element(head,"button","编辑显示字段","ghost");
    edit.onclick=()=>{
      if (type==="bibtex") document.querySelector('[data-type="rich"]').click();
      $("custom").open=true;
      selectScope(r.index);
      $("custom").scrollIntoView({behavior:"smooth",block:"start"});
    };
    if (r.matched_source) element(head, "small", "来源 · " + r.matched_source);
    const primary = e.paper_url || (r.status !== "unverified" && r.matched_url);
    if (primary && /^https?:\/\//i.test(primary)) {
      external(head, primary, "打开文献 ↗", "openPaper");
    } else if (r.status === "unverified" && /^https?:\/\//i.test(r.matched_url)) {
      external(head, r.matched_url, "查看候选记录 ↗", "openPaper");
    } else if (e.title) {
      external(head,"https://scholar.google.com/scholar?q="+encodeURIComponent(e.title),"按标题检索 ↗","searchPaper");
    }
    element(card,"h3",e.title || e.doi || e.arxiv_id || e.key);
    const meta = element(card,"div","","metadata");
    function detail(label,value,wide=false) {
      if (!value) return;
      const pair = element(meta,"div","",wide ? "wide" : "");
      element(pair,"span",label);
      element(pair,"b",value);
    }
    detail("作者",e.authors.join(" · ") + (e.truncated_authors ? " 等" : ""),true);
    detail(e.publication_type==="会议论文" ? "论文集" : e.publication_type==="期刊论文" ? "期刊" : "出处",e.venue,true);
    const doiRow = element(meta,"div","","wide identifier");
    element(doiRow,"span","DOI");
    if (e.doi && e.paper_url && e.paper_url.startsWith("https://doi.org/")) {
      external(doiRow,e.paper_url,e.doi);
    } else element(doiRow,"b",e.doi || "未提供");
    detail("出版年",e.year);
    detail("卷",e.volume);
    detail("期",e.number);
    detail("文章编号",e.article_number);
    if (e.pages !== e.article_number) detail("页码",e.pages);
    if (e.event_name !== e.venue) detail("会议",e.event_name,true);
    if (e.event_date || e.event_location || e.publication_type==="会议论文") {
      detail("会议日期",e.event_date?.replace("/", " 至 ") || "未提供");
      detail("举办地",e.event_location || "未提供");
    }
    detail("出版者",e.publisher);
    detail("出版地",e.publisher_place);
    if (e.url && e.url !== primary && /^https?:\/\//i.test(e.url)) external(meta,e.url,"其他来源 ↗");
    if (r.status==="unverified" && primary && r.matched_url!==primary && /^https?:\/\//i.test(r.matched_url)) {
      external(meta,r.matched_url,"查看候选记录 ↗");
    }
    element(card,"p",r.summary);
    if (r.failed_sources.length) element(card,"small","不可用 · " + r.failed_sources.join(", "));
    if (r.diffs.length) {
      const changes = element(card,"details","","changes");
      element(changes,"summary","查看 " + r.diffs.length + " 项自动更新");
      for (const d of r.diffs) {
        const row = element(changes,"div","","diff");
        element(row,"b",fields[d.field] || d.field);
        element(row,"span",d.original || "缺失");
        element(row,"span","→");
        element(row,"strong",d.suggested || "已移除");
      }
    }
  }
  if (!list.children.length) element(list,"p","没有符合条件的文献。");
}

async function verify() {
  if (checking || $("verify").disabled) return;
  if (!$("email").checkValidity() || !$("threads").checkValidity() || !$("threads").value) {
    document.querySelector("details").open = true;
    return notify("请检查并发数（1 至 12）和联系邮箱。");
  }
  document.querySelector("details").open = false;
  checking = new AbortController();
  const {signal} = checking;
  $("verify").hidden = true;
  $("progressBox").hidden = $("cancel").hidden = false;
  const bar = document.querySelector("progress");
  bar.max = entries.length;
  bar.value = 0;
  $("progressText").textContent = "正在查询…";
  try {
    const response = await post("verify/stream", {text:input.value, use_cache:$("cache").checked,
      concurrency:Number($("threads").value), mailto:$("email").value || null}, signal);
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = "", result;
    while (true) {
      const {done,value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value,{stream:true});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const data = JSON.parse(line);
        if (data.error) throw new Error(data.error);
        if (data.results) result = data;
        else {
          bar.value = data.done;
          $("progressText").textContent = data.done + " / " + data.total;
        }
      }
    }
    if (signal.aborted) return;
    if (!result) throw new Error("核查连接中断，请重试。");
    report = result;
    populateScope();
    filter = "all";
    $("search").value = "";
    $("review").hidden = false;
    $("mode").textContent = "已核查 · 自动排版";
    render();
    await preview();
    if (!signal.aborted) {
      $("output").scrollIntoView({behavior:"smooth",block:"start"});
      notify("已刷新导出预览，下方可查看文献详情和链接。");
    }
  } catch (e) {
    if (!signal.aborted) notify(e.message);
  } finally {
    checking = null;
    $("verify").hidden = false;
    $("progressBox").hidden = $("cancel").hidden = true;
  }
}

$("verify").onclick = verify;
$("cancel").onclick = () => checking?.abort();
$("search").oninput = render;
$("report").onclick = async () => {
  try { download(await (await post("report/html",{report})).blob(), "citeguard-report.html"); }
  catch (e) { notify(e.message); }
};
$("back").onclick = () => $("output").scrollIntoView({behavior:"smooth",block:"center"});
$("tabs").onclick = event => {
  if (!event.target.dataset.type) return;
  type = event.target.dataset.type;
  for (const b of $("tabs").children) b.setAttribute("aria-pressed", b.dataset.type === type);
  preview();
};
for (const id of [...layoutIds, "normalize"]) {
  const el = $(id);
  if (el.type === "number") el.oninput = preview;
  else el.onchange = preview;
}
$("help").onclick = () => $("guide").showModal();
$("close").onclick = () => $("guide").close();
input.oninput = update;
input.onkeydown = e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); verify(); }
};
function replaceInput(value) {
  if (input.value.trim() && !confirm("替换输入会清空当前核查结果，是否继续？")) return;
  input.value = value;
  update();
}
$("sample").onclick = () => replaceInput(sample);
$("clear").onclick = () => replaceInput("");
async function readFile(file) {
  if (!file) return;
  if (!/\.(bib|txt)$/i.test(file.name)) return notify("请导入 .bib 或 .txt 文件。Word 文献可直接粘贴。");
  try {
    const bytes = await file.arrayBuffer();
    let content;
    try { content = new TextDecoder("utf-8",{fatal:true}).decode(bytes); }
    catch { content = new TextDecoder("gb18030",{fatal:true}).decode(bytes); }
    replaceInput(content);
  } catch { notify("无法读取文件，请另存为 UTF-8 后重试。"); }
}
$("file").onchange = e => { readFile(e.target.files[0]); e.target.value = ""; };
$("drop").onclick = () => $("file").click();
$("drop").ondragover = e => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = e => {
  e.preventDefault();
  $("drop").classList.remove("over");
  readFile(e.dataTransfer.files[0]);
};
update();
