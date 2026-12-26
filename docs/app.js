// Paper Store viewer: reads a paper store from a GitHub repo in the browser, shows each
// PDF with its claims (quote- or box-anchored annotations), and saves edits back as commits.
// Same files as the paperstore CLI: references.bib, <Key>.pdf, thumbs/<Key>.jpg,
// annotations/<Key>.json. Views: #/ library, #/claims, #/<Key>[/<claim id>], and #/<Key>/p<page>/<quote> (a quote
// opened from elsewhere at its page and highlighted, with nothing saved: the explainer videos' sources link here).
import * as pdfjs from "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs";

pdfjs.GlobalWorkerOptions.workerSrc = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";

const CFG = window.PAPERSTORE || {};
const API = (CFG.api || "https://api.github.com").replace(/\/$/, "");   // tests point this at a fake GitHub
const params = new URLSearchParams(location.search);
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const store = {   // localStorage that survives a private window refusing it
	get(k, d = null) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
	set(k, v) { try { localStorage.setItem(k, v); } catch {} },
	del(k) { try { localStorage.removeItem(k); } catch {} },
};
function el(tag, attrs = {}, ...kids) {
	const e = document.createElement(tag);
	for (const [k, v] of Object.entries(attrs || {})) {
		if (v === undefined || v === null || v === false) continue;
		if (k === "class") e.className = v;
		else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
		else if (k === "html") e.innerHTML = v;
		else e.setAttribute(k, v === true ? "" : v);
	}
	for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k);
	return e;
}
const PATHS = {
	search: "M11 18a7 7 0 1 1 0-14 7 7 0 0 1 0 14zM20 20l-4-4", back: "M15 18l-6-6 6-6", plus: "M12 5v14M5 12h14", minus: "M5 12h14",
	box: "M4 4h16v16H4z", panel: "M3 4h18v16H3zM15 4v16", link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
	edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4", trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13", quote: "M7 7h4v4H8l-1 4M14 7h4v4h-3l-1 4",
	grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01",
	up: "M18 15l-6-6-6 6", down: "M6 9l6 6 6-6", close: "M6 6l12 12M18 6L6 18", copy: "M9 9h11v11H9zM5 15H4V4h11v1", out: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
	book: "M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2zM8 7h8",
	download: "M12 4v11M7 10l5 5 5-5M5 20h14", fit: "M4 12h16M7 9l-3 3 3 3M17 9l3 3-3 3M4 5v14M20 5v14",
	moon: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z", sun: "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
	auto: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM12 3v18", pages: "M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7",
};
const icon = (name) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "icon"); s.innerHTML = `<path d="${PATHS[name]}"/>`; return s; };
const btn = (name, title, onclick, extra = {}) => el("button", { class: "btn" + (extra.cls ? " " + extra.cls : ""), title, "aria-label": title, onclick, ...extra.attrs }, icon(name), extra.label || null);
const toast = (msg, ms = 2400) => { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ms); };
const small = () => matchMedia("(max-width: 760px)").matches;

// ---- theme: auto (the system's), dark, dark with pages in their own colours, light -----------

const THEMES = { auto: "Theme: follows the system", dark: "Theme: dark, pages dimmed", "dark-pages": "Theme: dark, pages in their own colours", light: "Theme: light" };
const theme = {
	get mode() { const m = store.get("ps.theme", "auto"); return m in THEMES ? m : "auto"; },
	apply() {   // index.html sets the same attributes before the page draws, so it never flashes white
		const m = this.mode, root = document.documentElement;
		if (m === "auto") delete root.dataset.theme; else root.dataset.theme = m === "light" ? "light" : "dark";
		if (m === "dark-pages") root.dataset.pages = "original"; else delete root.dataset.pages;
		const meta = $("meta[name=theme-color]");
		if (meta) meta.content = getComputedStyle(root).getPropertyValue("--bg").trim() || "#fbfaf7";
	},
	next() {
		const order = Object.keys(THEMES), m = order[(order.indexOf(this.mode) + 1) % order.length];
		if (m === "auto") store.del("ps.theme"); else store.set("ps.theme", m);
		this.apply();
		toast(THEMES[m]);
		$$(".themebtn").forEach((b) => b.replaceWith(themeBtn()));
	},
};
const themeIcon = { auto: "auto", dark: "moon", "dark-pages": "pages", light: "sun" };
const themeBtn = () => btn(themeIcon[theme.mode], THEMES[theme.mode] + " (tap to change)", () => theme.next(), { cls: "themebtn" });
theme.apply();
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => theme.apply());

// ---- sign-in ------------------------------------------------------------------------------

const auth = {
	get token() { return store.get("ps.token") || this.mem; },
	set(tok, refresh, expiresIn) {
		this.mem = tok;
		store.set("ps.token", tok);
		if (refresh) store.set("ps.refresh", refresh);
		if (expiresIn) store.set("ps.expires", String(Date.now() + expiresIn * 1000));
	},
	clear() { ["ps.token", "ps.refresh", "ps.expires"].forEach((k) => store.del(k)); this.mem = null; },
	takeFromFragment() {   // the sign-in helper returns once to #token=...&refresh=...&expires_in=...&then=/Key
		if (!location.hash.startsWith("#token=")) return;
		const p = new URLSearchParams(location.hash.slice(1));
		this.set(p.get("token"), p.get("refresh"), Number(p.get("expires_in")) || 0);
		history.replaceState(null, "", location.pathname + location.search + "#" + (p.get("then") || "/"));
	},
	async fresh() {
		const exp = Number(store.get("ps.expires", 0)), refresh = store.get("ps.refresh");
		if (this.token && exp && refresh && CFG.auth && Date.now() > exp - 5 * 60e3) {
			const r = await fetch(CFG.auth.replace(/\/$/, "") + "/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }) });
			if (r.ok) { const j = await r.json(); this.set(j.access_token, j.refresh_token, j.expires_in); }
		}
		return this.token;
	},
	login() {
		const back = location.origin + location.pathname + location.search;
		location.href = CFG.auth.replace(/\/$/, "") + "/login?then=" + encodeURIComponent(location.hash.slice(1) || "/") + "&back=" + encodeURIComponent(back);
	},
};

// ---- where the files come from -------------------------------------------------------------

class GitHubSource {
	constructor(repo, branch) { this.repo = repo; this.branch = branch || "main"; this.writable = true; }
	async req(path, opts = {}) {
		const r = await fetch(`${API}/repos/${this.repo}${path ? "/" + path : ""}`, {   // no trailing slash: GitHub 404s it
			...opts, headers: { Authorization: `Bearer ${await auth.fresh()}`, "X-GitHub-Api-Version": "2022-11-28", ...(opts.headers || {}) } });
		if (r.status === 401) { auth.clear(); throw new Error("signed out: sign in again"); }
		return r;
	}
	async user() {
		const r = await fetch(API + "/user", { headers: { Authorization: `Bearer ${await auth.fresh()}` } });
		if (!r.ok) throw new Error(r.status === 401 ? "GitHub refused the sign-in" : `GitHub said ${r.status}`);
		const login = (await r.json()).login;
		const repo = await this.req("");
		if (!repo.ok) throw new Error(`${login} cannot open ${this.repo}${repo.status === 404 ? " (no access, or no such repository)" : ""}`);
		const perms = (await repo.json()).permissions || {};
		this.canEdit = !!perms.push;     // a Read collaborator gets the viewer without its editing controls
		this.isAdmin = !!perms.admin;    // who may manage access, on GitHub's own page
		return login;
	}
	raw(path, ref = this.branch) { return this.req(`contents/${encodeURI(path)}?ref=${ref}`, { cache: "no-cache", headers: { Accept: "application/vnd.github.raw" } }); }   // revalidated, so a reload shows the latest save
	async text(path, ref) { const r = await this.raw(path, ref); if (r.status === 404) return null; if (!r.ok) throw new Error(`${path}: GitHub said ${r.status}`); return r.text(); }
	async bytes(path, ref) { const r = await this.raw(path, ref); if (!r.ok) throw Object.assign(new Error(`${path}: GitHub said ${r.status}`), { status: r.status }); return r.arrayBuffer(); }
	async blob(path) { const r = await this.raw(path); return r.ok ? r.blob() : null; }
	async list(dir) { const r = await this.req(`contents/${dir}?ref=${this.branch}`); return r.ok ? (await r.json()).map((f) => f.name) : []; }
	async putBytes(path, bytes, message) {   // a new binary file (a thumbnail); a file already there is left as it is
		let bin = "";
		for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
		const put = await this.req(`contents/${encodeURI(path)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message, content: btoa(bin), branch: this.branch }) });
		if (!put.ok && put.status !== 422) throw new Error(`save failed: GitHub said ${put.status}`);
	}
	async update(path, change, message) {   // read-modify-write on the file's sha; retried if someone saved in between
		for (let i = 0; i < 3; i++) {
			// no-store: a cached copy would be the raw file text() fetched (same URL, other Accept),
			// which has no sha or content, and a stale sha would only bounce the save
			const r = await this.req(`contents/${encodeURI(path)}?ref=${this.branch}`, { cache: "no-store", headers: { Accept: "application/vnd.github.object+json" } });
			let sha, old = null;
			if (r.ok) {
				const j = await r.json();
				if (!j.sha) throw new Error(`save failed: GitHub sent no version of ${path}; reload and try again`);
				sha = j.sha;
				old = j.content   // over 1 MB GitHub leaves content empty; read the raw file instead
					? new TextDecoder().decode(Uint8Array.from(atob(j.content.replace(/\n/g, "")), (c) => c.charCodeAt(0)))
					: await (await this.req(`contents/${encodeURI(path)}?ref=${this.branch}`, { cache: "no-store", headers: { Accept: "application/vnd.github.raw" } })).text();
			}
			const body = change(old), bytes = new TextEncoder().encode(body);
			let bin = ""; bytes.forEach((b) => (bin += String.fromCharCode(b)));
			const put = await this.req(`contents/${encodeURI(path)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message, content: btoa(bin), sha, branch: this.branch }) });
			if (put.ok) return body;
			if (put.status !== 409 && put.status !== 422) throw new Error(`save failed: GitHub said ${put.status}`);
		}
		throw new Error("save failed: the file kept changing; reload and try again");
	}
}

class StaticSource {   // a read-only store served beside the viewer (the demo); edits last until reload
	constructor(base) { this.base = base; this.mem = {}; this.writable = false; this.canEdit = true; this.repo = "demo"; }
	async user() { return "demo"; }
	async text(path) { if (path in this.mem) return this.mem[path]; const r = await fetch(this.base + path); return r.ok ? r.text() : null; }
	async bytes(path) { const r = await fetch(this.base + path); if (!r.ok) throw new Error(path + " not found"); return r.arrayBuffer(); }
	async blob(path) { const r = await fetch(this.base + path); return r.ok ? r.blob() : null; }
	async req() { return new Response(JSON.stringify({ permissions: { push: this.canEdit } })); }   // the demo study's "repository": only its permissions are asked
	async list(dir) { const t = await this.text(dir + "/index.txt"); return t ? t.split(/\s+/).filter(Boolean) : []; }
	async update(path, change) { this.mem[path] = change(await this.text(path)); return this.mem[path]; }
}

// ---- the store ----------------------------------------------------------------------------

function parseBib(text) {
	const out = [];
	const field = (body, name) => {
		const m = new RegExp(`(?:^|[,\\s])${name}\\s*=\\s*\\{`, "i").exec(body);
		if (!m) return "";
		let i = m.index + m[0].length, depth = 1, s = "";
		for (; i < body.length && depth; i++) { const c = body[i]; if (c === "{") depth++; else if (c === "}") depth--; if (depth) s += c; }
		return s.replace(/[{}]/g, "").replace(/\\&/g, "&").replace(/\\([%#_$])/g, "$1").replace(/---/g, "—").replace(/--/g, "–").replace(/\s+/g, " ").trim();
	};
	for (const m of text.matchAll(/@(\w+)\s*\{\s*([^,\s]+)\s*,([\s\S]*?)\n\}/g)) {
		const body = m[3];
		const authors = field(body, "author").split(/\s+and\s+/).filter(Boolean).map((a) => a.includes(",") ? a.split(",")[0].trim() : a.split(" ").pop());
		out.push({ kind: m[1].toLowerCase(), key: m[2], title: field(body, "title"), authors, authorsFull: field(body, "author"),
			year: Number((field(body, "date") || field(body, "year")).slice(0, 4)) || null,
			venue: field(body, "journaltitle") || field(body, "booktitle") || field(body, "institution") || field(body, "publisher"),
			doi: field(body, "doi"), url: field(body, "url"), file: field(body, "file"), volume: field(body, "volume"), pages: field(body, "pages") });
	}
	return out;
}
const byline = (p) => (p.authors.length > 2 ? `${p.authors[0]} et al.` : p.authors.join(" & ")) || "—";

const S = { src: null, me: "", papers: [], byKey: {}, notes: {}, loaded: false, thumbs: {}, thumbUrl: {}, boxing: false };

async function loadStore() {
	S.papers = parseBib((await S.src.text("references.bib")) || "");
	S.byKey = Object.fromEntries(S.papers.map((p) => [p.key, p]));
	S.annotated = (await S.src.list("annotations")).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
	S.loading = Promise.all(S.annotated.map((k) => notesOf(k))).then(() => (S.loaded = true));
}
async function notesOf(key) {
	if (!(key in S.notes)) {
		const t = await S.src.text(`annotations/${key}.json`);
		S.notes[key] = t ? JSON.parse(t).annotations : [];
	}
	return S.notes[key];
}
async function saveNotes(key, op, message) {   // op applies to the latest copy, so two people saving at once keep both edits
	const body = await S.src.update(`annotations/${key}.json`, (old) => JSON.stringify({ paper: key, annotations: op(old ? JSON.parse(old).annotations : []) }, null, 1) + "\n", message);
	S.notes[key] = JSON.parse(body).annotations;
	if (!S.annotated.includes(key)) S.annotated.push(key);
	if (!S.src.writable) toast("Demo: kept until you reload");
}
const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(3)), (b) => b.toString(16).padStart(2, "0")).join("");
const nowIso = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");
const claimLink = (key, id) => location.origin + location.pathname + (S.src.repo !== CFG.repo && !(S.src instanceof StaticSource) ? `?repo=${S.src.repo}` : location.search) + `#/${key}/${id}`;

async function thumb(key) {   // the first-page JPEG, fetched once per visit; drawn from the PDF where there is none
	if (!(key in S.thumbs)) S.thumbs[key] = S.src.blob(`thumbs/${key}.jpg`).then((b) => b || drawThumb(key)).then((b) => (S.thumbUrl[key] = b ? URL.createObjectURL(b) : null)).catch(() => null);
	return S.thumbs[key];
}

// a paper with no thumbs/<Key>.jpg yet (added without the command-line tool): its first page, drawn
// 240 px wide like the tool's, and saved to the store by whoever may edit it, so it is drawn once
async function drawThumb(key) {
	const p = S.byKey[key];
	if (!p?.file) return null;
	const doc = await pdfjs.getDocument({ data: await S.src.bytes(p.file) }).promise;
	try {
		const page = await doc.getPage(1), vp = page.getViewport({ scale: 240 / page.getViewport({ scale: 1 }).width });
		const c = el("canvas", { width: Math.round(vp.width), height: Math.round(vp.height) });
		await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
		const jpg = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.8));
		if (jpg && S.src.canEdit && S.src.putBytes)
			S.src.putBytes(`thumbs/${key}.jpg`, new Uint8Array(await jpg.arrayBuffer()), `Thumbnail of ${key}, drawn by the viewer`).catch(() => {});
		return jpg;
	} finally { doc.destroy(); }
}
const thumbObserver = new IntersectionObserver((es) => es.forEach(async (e) => {
	if (!e.isIntersecting) return;
	thumbObserver.unobserve(e.target);
	const url = await thumb(e.target.dataset.key);
	if (url) e.target.replaceChildren(el("img", { src: url, alt: "", loading: "lazy" }));
}), { rootMargin: "400px" });

// ---- the bar ------------------------------------------------------------------------------

function bar(kind, extra = []) {
	document.body.dataset.view = kind;
	const tab =(href, label, on) => el("a", { class: "tab" + (on ? " on" : ""), href }, label);
	$("#bar").replaceChildren(...[
		kind === "reader" ? btn("back", S.back === "#/" && S.study ? "Back to the manuscript" : "Back to the library", () => (location.hash = S.back || "#/")) : el("a", { class: "brand", href: "#/" }, icon("book"), el("span", { class: "hide-sm" }, "Paper Store")),
		kind === "reader" || !S.study ? null : tab("#/", small() ? "Paper" : "Manuscript", kind === "study"),
		kind === "reader" ? null : tab(S.study ? "#/library" : "#/", "Library", kind === "library"),
		kind === "reader" ? null : tab("#/claims", "Claims", kind === "claims"),
		...extra,
		kind === "reader" ? null : el("span", { class: "grow" }),
		kind !== "reader" && S.src?.isAdmin ? el("a", { class: "btn hide-sm", href: `https://github.com/${S.src.repo}/settings/access`, target: "_blank", rel: "noopener",
			title: "Invite people and set who can read or edit, on GitHub" }, icon("out"), "Share") : null,
		themeBtn(),
		el("span", { class: "who hide-sm", title: S.src?.repo }, !S.src?.writable ? "demo · edits not saved" : S.src.canEdit ? S.me : `${S.me} · read-only`)].filter(Boolean));
}

// ---- sign-in view -------------------------------------------------------------------------

function signinView(err) {
	$("#bar").replaceChildren(el("span", { class: "brand" }, icon("book"), "Paper Store"), el("span", { style: "flex:1" }), themeBtn());
	$("#panel").hidden = true;
	const repo = el("input", { value: store.get("ps.repo") || CFG.repo, placeholder: "owner/repository", spellcheck: "false" });
	const remember = () => { const v = repo.value.trim(); if (v && v !== CFG.repo) store.set("ps.repo", v); else store.del("ps.repo"); };
	$("#main").replaceChildren(el("div", { class: "signin" },
		el("h1", {}, "Paper Store"),
		el("p", {}, "Papers, claims and notes, read from a GitHub repository. Anyone who can open the repository can sign in."),
		err ? el("p", { style: "color:var(--bad)" }, err) : null,
		el("label", { class: "muted", style: "font-size:13px" }, "Store", repo),
		CFG.auth ? el("button", { class: "btn primary", style: "justify-content:center;padding:10px", onclick: () => { remember(); auth.login(); } }, "Sign in with GitHub") : null,
		CFG.auth ? el("button", { class: "btn", style: "justify-content:center;padding:10px;border:1px solid var(--line)", onclick: (e) => { remember(); codeSignin(e.target.closest(".signin")); } }, "Sign in with a code (from another device)") : null,
		el("details", {}, el("summary", { class: "muted", style: "font-size:13px;cursor:pointer" }, "Use an access token instead"),
			el("form", { style: "display:grid;gap:8px;margin-top:8px", onsubmit: (e) => { e.preventDefault(); remember(); auth.set(e.target.tok.value.trim()); start(); } },
				el("input", { name: "tok", type: "password", autocomplete: "off", placeholder: "fine-grained token: Contents read and write" }),
				el("button", { class: "btn", style: "justify-content:center;border:1px solid var(--line)" }, "Use token"))),
		el("p", { style: "font-size:13px" }, el("a", { href: "?demo" }, "Open the demo"), " — one open-access paper, no sign-in.")));
}

// GitHub's device flow: show a code, the person approves it at github.com/login/device on any
// device (a phone), and the token comes back here through the sign-in helper.
async function codeSignin(box) {
	const base = CFG.auth.replace(/\/$/, ""), post = (path, body) => fetch(base + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) }).then((r) => r.json());
	const out = el("div", { class: "codebox", style: "display:grid;gap:8px;text-align:center" }, el("p", { class: "muted" }, "Asking GitHub for a code…"));
	box.querySelector(".codebox")?.remove();
	box.append(out);
	let d;
	try { d = await post("/device"); } catch { d = {}; }
	if (!d.device_code) return out.replaceChildren(el("p", { style: "color:var(--bad)" }, "GitHub gave no code: " + (d.error_description || d.error || "the sign-in helper did not answer")));
	out.replaceChildren(
		el("p", {}, "On any device signed in to GitHub, open ", el("a", { href: d.verification_uri, target: "_blank", rel: "noopener" }, d.verification_uri.replace(/^https:\/\//, "")), " and enter"),
		el("div", { class: "usercode", style: "font:600 28px ui-monospace,monospace;letter-spacing:3px" }, d.user_code),
		el("p", { class: "muted", style: "font-size:13px" }, CFG.app ? `Check it says ${CFG.app} before approving. Waiting…` : "Waiting for your approval…"));
	let wait = (d.interval || 5) * 1000;
	const until = Date.now() + (d.expires_in || 900) * 1000;
	while (Date.now() < until && out.isConnected) {
		await new Promise((r) => setTimeout(r, wait));
		let t;
		try { t = await post("/device/poll", { device_code: d.device_code }); } catch { continue; }
		if (t.access_token) { auth.set(t.access_token, t.refresh_token, t.expires_in); return start(); }
		if (t.error === "slow_down") wait = ((t.interval || wait / 1000 + 5) * 1000);
		else if (t.error !== "authorization_pending") return out.replaceChildren(el("p", { style: "color:var(--bad)" }, t.error === "access_denied" ? "The code was declined." : "Sign-in failed: " + t.error));
	}
	if (out.isConnected) out.replaceChildren(el("p", { style: "color:var(--bad)" }, "The code expired. Try again."));
}

// ---- library ------------------------------------------------------------------------------

const F = JSON.parse(sessionStorage.getItem("ps.filters") || "null") || { q: "", from: "", to: "", venue: "", only: "", sort: "new", view: "grid" };
const saveF = () => sessionStorage.setItem("ps.filters", JSON.stringify(F));

function libraryView() {
	S.back = S.study ? "#/library" : "#/";
	bar("library");
	setPanel(false);
	const years = [...new Set(S.papers.map((p) => p.year).filter(Boolean))].sort();
	const venues = [...new Set(S.papers.map((p) => p.venue).filter(Boolean))].sort((a, b) => a.localeCompare(b));
	const q = el("input", { type: "search", placeholder: small() ? "Search papers" : "Search titles, authors, keys and venues", "aria-label": "Search titles, authors, keys and venues", value: F.q, autocomplete: "off" });
	const yearSel = (v, label) => el("select", { "aria-label": label }, el("option", { value: "" }, label), ...years.map((y) => el("option", { value: y, selected: String(y) === String(v) }, y)));
	const from = yearSel(F.from, "From"), to = yearSel(F.to, "To");
	const venue = el("select", { "aria-label": "Venue", style: "max-width:220px" }, el("option", { value: "" }, "Any venue"), ...venues.map((v) => el("option", { value: v, selected: v === F.venue }, v)));
	const chip = (val, label) => el("button", { class: "chip" + (F.only === val ? " on" : ""), onclick: () => { F.only = F.only === val ? "" : val; draw(); } }, label);
	const chips = el("span", { style: "display:contents" });
	const read = readPos(), readAt = (p) => read[posKey(p.key)]?.[2] || 0;
	const sort = el("select", { "aria-label": "Sort" }, ...[["new", "Newest"], ["old", "Oldest"], ["author", "Author"], ["claims", "Most claims"], ["recent", "Recently read"]].map(([v, l]) => el("option", { value: v, selected: F.sort === v }, l)));
	const viewBtn = btn(F.view === "grid" ? "list" : "grid", "Grid or list", () => { F.view = F.view === "grid" ? "list" : "grid"; draw(); });
	const count = el("span"), grid = el("div");
	const draw = () => {
		Object.assign(F, { q: q.value, from: from.value, to: to.value, venue: venue.value, sort: sort.value });
		saveF();
		chips.replaceChildren(chip("claims", "With claims"), chip("nopdf", "No PDF"));
		viewBtn.replaceChildren(icon(F.view === "grid" ? "list" : "grid"));
		const terms = F.q.toLowerCase().split(/\s+/).filter(Boolean);
		const n = (p) => (S.notes[p.key] || []).length;
		let rows = S.papers.filter((p) => {
			const hay = `${p.key} ${p.title} ${p.authorsFull} ${p.year} ${p.venue} ${p.doi}`.toLowerCase();
			return terms.every((t) => hay.includes(t)) && (!F.from || p.year >= +F.from) && (!F.to || p.year <= +F.to) && (!F.venue || p.venue === F.venue)
				&& (F.only !== "claims" || S.annotated.includes(p.key)) && (F.only !== "nopdf" || !p.file);
		});
		const cmp = { new: (a, b) => (b.year || 0) - (a.year || 0), old: (a, b) => (a.year || 9999) - (b.year || 9999), author: (a, b) => byline(a).localeCompare(byline(b)), claims: (a, b) => n(b) - n(a), recent: (a, b) => readAt(b) - readAt(a) }[F.sort] || ((a, b) => (b.year || 0) - (a.year || 0));
		rows = rows.sort((a, b) => cmp(a, b) || a.key.localeCompare(b.key));
		count.textContent = `${rows.length} of ${S.papers.length} papers`;
		grid.className = "grid" + (F.view === "list" ? " list" : "");
		grid.replaceChildren(...rows.map((p) => {
			const known = S.thumbUrl[p.key];   // already fetched: shown at once, so typing in the search does not blink the covers
			const th = el("div", { class: "thumb", "data-key": p.key }, known ? el("img", { src: known, alt: "" }) : p.file ? null : el("div", { class: "nopdf" }, p.kind === "book" ? "Book" : "No PDF"));
			if (p.file && !known) thumbObserver.observe(th);
			return el("a", { class: "card", href: p.file ? `#/${encodeURIComponent(p.key)}` : (p.doi ? `https://doi.org/${p.doi}` : p.url || "#/"), target: p.file ? null : "_blank", rel: p.file ? null : "noopener" },
				th,
				el("div", { class: "body" },
					el("div", { class: "t" }, p.title),
					el("div", { class: "m" }, `${byline(p)} · ${p.year || "n.d."}`),
					el("div", { class: "m" }, p.venue),
					el("div", { class: "foot" }, el("span", {}, p.key), el("span", { class: "grow", style: "flex:1" }), n(p) ? el("span", { class: "pill", title: "claims" }, icon("quote"), n(p)) : null)));
		}));
	};
	q.addEventListener("input", draw);
	[from, to, venue, sort].forEach((s) => s.addEventListener("change", draw));
	$("#main").replaceChildren(el("div", { class: "wrap" },
		el("div", { class: "search" }, icon("search"), q),
		el("div", { class: "filters" }, el("span", { class: "years" }, from, "–", to), venue, chips),
		el("div", { class: "count" }, count, el("span", { style: "display:flex;gap:6px;align-items:center" }, sort, viewBtn)),
		grid));
	draw();
	if (!S.loaded) S.loading.then(() => location.hash.replace(/^#\/?/, "") === "" && draw());
	if (!small()) q.focus({ preventScroll: true });
}

// ---- claims across papers -------------------------------------------------------------------

const C = JSON.parse(sessionStorage.getItem("ps.claims") || "null") || { q: "", tag: "", status: "", by: "", values: false, sort: "year", dir: -1 };

async function claimsView() {
	S.back = "#/claims";
	bar("claims");
	setPanel(false);
	$("#main").replaceChildren(el("div", { class: "wrap" }, el("p", { class: "muted" }, "Loading claims…")));
	await S.loading;
	const all = Object.entries(S.notes).flatMap(([key, ns]) => ns.map((n) => ({ key, n, p: S.byKey[key] || { title: key, authors: [], year: null } })));
	const tags = [...new Set(all.flatMap(({ n }) => n.tags || []))].sort();
	const people = [...new Set(all.map(({ n }) => n.creator).filter(Boolean))].sort();
	const q = el("input", { type: "search", placeholder: small() ? "Search claims" : "Search quotes, notes, quantities and papers", "aria-label": "Search quotes, notes, quantities and papers", value: C.q });
	const sel = (v, label, opts) => el("select", { "aria-label": label }, el("option", { value: "" }, label), ...opts.map((o) => el("option", { value: o, selected: o === v }, o)));
	const tag = sel(C.tag, "Any tag", tags), status = sel(C.status, "Any status", ["unchecked", "verified", "disputed"]), by = sel(C.by, "Anyone", people);
	const values = el("button", { class: "chip" + (C.values ? " on" : ""), onclick: () => { C.values = !C.values; values.classList.toggle("on", C.values); draw(); } }, "Numbers only");
	const out = el("div"), count = el("span");
	const draw = () => {
		Object.assign(C, { q: q.value, tag: tag.value, status: status.value, by: by.value });
		sessionStorage.setItem("ps.claims", JSON.stringify(C));
		const terms = C.q.toLowerCase().split(/\s+/).filter(Boolean);
		let rows = all.filter(({ key, n, p }) => {
			const hay = `${key} ${p.title} ${n.quote?.exact || ""} ${n.label || ""} ${n.note || ""} ${(n.tags || []).join(" ")} ${n.value?.what || ""} ${n.value?.unit || ""}`.toLowerCase();
			return terms.every((t) => hay.includes(t)) && (!C.tag || (n.tags || []).includes(C.tag)) && (!C.status || (n.status || "unchecked") === C.status)
				&& (!C.by || n.creator === C.by) && (!C.values || n.value);
		});
		count.textContent = `${rows.length} claim${rows.length === 1 ? "" : "s"}`;
		if (C.values) {   // a sortable table: quantity, value, unit, paper, year
			const keyOf = { what: (r) => r.n.value?.what || "", num: (r) => r.n.value?.number ?? -Infinity, unit: (r) => r.n.value?.unit || "", paper: (r) => r.key, year: (r) => r.p.year || 0 };
			rows = rows.sort((a, b) => { const x = keyOf[C.sort](a), y = keyOf[C.sort](b); return (x < y ? -1 : x > y ? 1 : 0) * C.dir; });
			const th = (k, label) => el("th", { onclick: () => { C.dir = C.sort === k ? -C.dir : 1; C.sort = k; draw(); } }, label + (C.sort === k ? (C.dir > 0 ? " ↑" : " ↓") : ""));
			out.replaceChildren(el("div", { class: "tablewrap" }, el("table", { class: "claims-table" },
				el("thead", {}, el("tr", {}, th("what", "Quantity"), th("num", "Value"), th("unit", "Unit"), th("paper", "Paper"), th("year", "Year"), el("th", {}, "Says"))),
				el("tbody", {}, ...rows.map(({ key, n, p }) => el("tr", { onclick: () => (location.hash = `#/${key}/${n.id}`) },
					el("td", {}, el("span", { style: "display:flex;gap:6px;align-items:center" }, el("span", { class: "dot " + (n.status || "unchecked") }), n.value.what || "—")),
					el("td", { class: "num" }, n.value.number), el("td", {}, n.value.unit || ""),
					el("td", {}, byline(p)), el("td", {}, p.year || ""),
					el("td", { class: "q" }, n.quote?.exact || n.label || "[box]")))))));
		} else {
			rows = rows.sort((a, b) => (b.p.year || 0) - (a.p.year || 0) || a.key.localeCompare(b.key) || a.n.page - b.n.page);
			out.replaceChildren(...rows.map(({ key, n, p }) => claimCard(key, n, { paper: p })));
			if (!rows.length) out.append(el("p", { class: "empty" }, all.length ? "No claims match." : "No claims yet. Open a paper, select a sentence and press Claim, or use paperstore annotate."));
		}
	};
	q.addEventListener("input", draw);
	[tag, status, by].forEach((s) => s.addEventListener("change", draw));
	$("#main").replaceChildren(el("div", { class: "wrap", style: "max-width:980px" },
		el("div", { class: "search" }, icon("search"), q),
		el("div", { class: "filters" }, tag, status, by, values),
		el("div", { class: "count" }, count), out));
	draw();
}

// ---- a claim card -------------------------------------------------------------------------

const STATUS = { unchecked: "Unchecked", verified: "Verified", disputed: "Disputed" };
function claimCard(key, n, opt = {}) {
	const st = n.status || "unchecked";
	const what = n.quote?.exact || (n.kind === "area" ? (n.label || "Box on the page") : "");
	const card = el("div", { class: `claim ${st} ${n.kind === "area" ? "area" : ""}`, "data-id": n.id,
		onclick: (e) => { if (e.target.closest("button, textarea, input, a")) return; opt.paper ? (location.hash = `#/${key}/${n.id}`) : selectClaim(n.id, true); } },
		el("div", { class: "head" },
			el("span", { class: "dot " + st, title: st }),
			opt.paper ? el("span", { class: "st" }, STATUS[st] || st) : null,   // in the reader the buttons below say it
			opt.paper ? el("span", { style: "font-weight:600;color:var(--ink)" }, `${byline(opt.paper)} ${opt.paper.year || ""}`) : null,
			el("span", {}, `p.${n.page}`), el("span", { class: "grow" }), el("span", {}, n.creator || "")),
		el("blockquote", {}, what),
		n.value ? el("div", { class: "value" }, n.value.what ? `${n.value.what} ` : "", el("span", { class: "num" }, `${n.value.number}${n.value.unit ? " " + n.value.unit : ""}`)) : null,
		n.note ? el("div", { class: "note" }, n.note) : null,
		n.tags?.length ? el("div", { class: "tags" }, ...n.tags.map((t) => el("span", { class: "tag" }, t))) : null);
	if (!opt.paper && !S.src.canEdit) {   // read-only: the link alone
		card.append(el("div", { class: "acts" }, el("span", { class: "grow", style: "flex:1" }),
			btn("link", "Copy a link to this claim", async () => { try { await navigator.clipboard.writeText(claimLink(key, n.id)); toast("Link copied"); } catch { prompt("Link to this claim", claimLink(key, n.id)); } })));
	} else if (!opt.paper) {   // in the reader: status, edit, link, delete
		const seg = el("div", { class: "seg", role: "group", "aria-label": "Status" }, ...Object.keys(STATUS).map((s) =>
			el("button", { class: s === st ? "on" : "", onclick: () => s !== st && edit(key, n.id, { status: s }, `mark ${s}`) }, STATUS[s])));
		card.append(el("div", { class: "acts" }, seg,
			btn("edit", "Edit note and tags", () => editInline(card, key, n)),
			btn("link", "Copy a link to this claim", async () => { try { await navigator.clipboard.writeText(claimLink(key, n.id)); toast("Link copied"); } catch { prompt("Link to this claim", claimLink(key, n.id)); } }),
			btn("trash", "Delete", () => confirm("Delete this claim?") && removeNote(key, n.id))));
	}
	return card;
}

function editInline(card, key, n) {
	R.edit?.box.remove();   // one note is edited at a time
	const note = el("textarea", { rows: 3, placeholder: "Note" }); note.value = n.note || "";
	const tags = el("input", { value: (n.tags || []).join(" "), placeholder: "Tags, space separated" });
	const done = () => { R.edit?.box.remove(); R.edit = null; };
	R.edit = { id: n.id, box: el("div", { class: "edit" }, note, tags, el("div", { class: "row" },
		el("button", { class: "btn", onclick: done }, "Cancel"),
		el("button", { class: "btn primary", onclick: () => { done(); edit(key, n.id, { note: note.value.trim(), tags: tags.value.split(/\s+/).filter(Boolean) }, "edit note"); } }, "Save"))) };
	card.append(R.edit.box);
	note.focus();
}
// an edit shows at once and is saved behind it: a paper's edits made within a moment of each other go
// to GitHub as one commit, and a save that fails puts the paper's claims back as GitHub has them
const pending = {};   // key -> { patches: Map(id -> patch), whats: [], timer, saving }
function edit(key, id, patch, what) {
	const p = { ...patch, modified: nowIso() };
	S.notes[key] = (S.notes[key] || []).map((x) => (x.id === id ? { ...x, ...p } : x));
	refreshReader(id);
	const q = (pending[key] ??= { patches: new Map(), whats: [] });
	q.patches.set(id, { ...(q.patches.get(id) || {}), ...p });
	q.whats.push(`${what} (${id})`);
	clearTimeout(q.timer);
	q.timer = setTimeout(() => flush(key), 900);
}
async function flush(key) {
	const q = pending[key];
	if (!q || q.saving || !q.patches.size) return;   // one save at a time per paper; the next starts when it ends
	const patches = q.patches, whats = q.whats;
	q.patches = new Map(); q.whats = []; q.saving = true;
	try {
		await saveNotes(key, (list) => list.map((x) => (patches.has(x.id) ? { ...x, ...patches.get(x.id) } : x)), `${key}: ${whats.join("; ")}`);
		for (const [id, x] of q.patches) S.notes[key] = S.notes[key].map((n) => (n.id === id ? { ...n, ...x } : n));   // edits made while it saved
	} catch (e) {
		q.patches = new Map(); q.whats = [];
		delete S.notes[key];
		await notesOf(key).catch(() => {});
		toast(`Not saved: ${e.message}`, 6000);
	} finally {
		q.saving = false;
		refreshReader();
		if (q.patches.size) flush(key);
	}
}
addEventListener("beforeunload", (e) => { if (S.study?.rv?.saving || Object.values(pending).some((q) => q.saving || q.patches.size)) e.preventDefault(); });
// live.js holds a reload of a new version while the reader is in the middle of something
window.liveBusy = () => Object.values(pending).some((q) => q.saving || q.patches.size) || !!document.querySelector("dialog[open]") || S.boxing || !!R?.edit || !!S.study?.rv?.saving || !!S.study?.rv?.drafts.size;
async function removeNote(key, id) {
	try { await saveNotes(key, (list) => list.filter((x) => x.id !== id), `${key}: delete claim ${id}`); refreshReader(); }
	catch (e) { toast(e.message, 5000); }
}

// ---- the reader ---------------------------------------------------------------------------

let R = null;   // {key, paper, doc, pages: [{div, w, h, done}], scale, tab, sel}

function setPanel(on) {
	$("#panel").hidden = !on;
	document.body.classList.toggle("paneled", on);
}

async function readerView(key, claimId, quote) {
	const paper = S.byKey[key];
	if (!paper) return libraryView();
	const at = /^p(\d+)$/.exec(claimId || "");   // #/<Key>/p<page>/<quote>: claim ids are hex, so never p<digits>
	if (at) claimId = null;
	if (!R || R.key !== key) {
		leaveReader();
		const r = R = { key, paper, tab: "claims", panel: !small() || !!claimId, zoom: 1 }, saved = readPos()[posKey(key)];
		readerBar();
		setPanel(R.panel);
		// a blank page the size the first one will be, so the paper does not jump in
		$("#main").replaceChildren(el("div", { id: "pages" }, el("div", { id: "sheet" },
			el("div", { class: "page skeleton", style: `width:${room()}px` }, el("span", {}, `Opening ${paper.title}…`)))));
		scrollTo(0, 0);
		const [data] = await Promise.all([S.src.bytes(paper.file || key + ".pdf"), notesOf(key)]);
		if (R !== r) return;
		r.doc = await pdfjs.getDocument({ data }).promise;
		if (R !== r) return void r.doc.destroy();
		await layout();
		if (R !== r) return;
		drawPanel();
		r.doc.getOutline().then((o) => { if (R === r && o?.length) { r.outline = o; drawPanel(); } }).catch(() => {});
		// back where the reader left this paper, unless the link names a claim or a quote
		const P = saved && r.pages[saved[0]];
		if (P && !claimId && !at && (saved[0] > 1 || saved[1] > 0.02)) scrollTo(0, P.div.offsetTop + saved[1] * P.h - 64);
	}
	if (claimId) { R.tab = "claims"; if (!R.panel) togglePanel(true); selectClaim(claimId, true); }
	if (at) await showQuote(Number(at[1]), quote ? decodeURIComponent(quote) : "");
}

// ---- a quote at its page, from a link ------------------------------------------------------
// Matched as the CLI matches a quote (case, spacing, ligatures and dashes ignored), on the page's text items, and
// highlighted over the part of each item it covers. Drawn until another link or a reload; never saved.
const qnorm = (s) => s.normalize("NFKC").toLowerCase().replace(/[‐-―−]/g, "-").replace(/­/g, "").replace(/\s+/g, "");
async function quoteRects(n, quote) {
	const page = await R.doc.getPage(n), vp = page.getViewport({ scale: 1 }), items = (await page.getTextContent()).items;
	const q = qnorm(quote);
	for (const dropHyphen of [false, true]) {   // "detec-" at a line end and "tor" on the next read as "detector"
		let s = ""; const owner = [], off = [];
		items.forEach((it, i) => {
			let t = qnorm(it.str);
			if (dropHyphen && it.hasEOL && t.endsWith("-")) t = t.slice(0, -1);
			for (let k = 0; k < t.length; k++) { owner.push(i); off.push(k / Math.max(t.length, 1)); }
			s += t;
		});
		const a = s.indexOf(q);
		if (a < 0 || !q) continue;
		const b = a + q.length - 1, out = [];
		for (const i of new Set(owner.slice(a, b + 1))) {
			const it = items[i], [x, y] = [it.transform[4], it.transform[5]], h = Math.hypot(it.transform[2], it.transform[3]) || it.height;
			const f0 = owner[a] === i ? off[a] : 0, f1 = owner[b] === i ? off[b] + 1 / Math.max(qnorm(it.str).length, 1) : 1;
			const [x0, y0, x1, y1] = vp.convertToViewportRectangle([x + it.width * f0, y - 0.22 * h, x + it.width * Math.min(f1, 1), y + 0.9 * h]);
			out.push([Math.min(x0, x1) / vp.width, Math.min(y0, y1) / vp.height, Math.max(x0, x1) / vp.width, Math.max(y0, y1) / vp.height]);
		}
		return out;
	}
	return [];
}
async function showQuote(n, quote) {
	n = Math.max(1, Math.min(R.doc.numPages, n || 1));
	R.quote = quote ? { page: n, text: quote, rects: await quoteRects(n, quote) } : null;
	drawHighlights();
	const P = R.pages[n], r = R.quote?.rects?.[0];
	if (!r) { goPage(n, false); if (quote) toast(`That quote is not on page ${n}`); return; }
	scrollTo({ top: Math.max(0, P.div.offsetTop + r[1] * P.h - (small() ? 90 : innerHeight / 3)), behavior: "auto" });
	setTimeout(() => $$(".hl.quote").forEach((h) => h.classList.add("flash")), 300);
}

function readerBar() {
	const page = el("input", { inputmode: "numeric", value: "1", "aria-label": "Page", onchange: (e) => goPage(Number(e.target.value)) });
	R.pageInput = page;
	const find = el("input", { type: "search", placeholder: "Find in paper", "aria-label": "Find in paper" });
	const findN = el("span", { class: "n" });
	R.find = { input: find, n: findN, hits: [], i: -1 };
	find.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.shiftKey ? stepFind(-1) : (find.value !== R.find.q ? runFind(find.value) : stepFind(1)); } if (e.key === "Escape") clearFind(); });
	const findbox = el("span", { class: "findbox", hidden: small() || null }, find, findN, btn("up", "Previous match", () => stepFind(-1)), btn("down", "Next match", () => stepFind(1)));
	const p = R.paper;
	bar(R.study ? "study" : "reader", [
		R.study ? studyPicker() : el("span", { class: "title", title: p.title }, el("span", {}, `${byline(p)} ${p.year || ""}`), el("span", { class: "muted hide-sm" }, ` — ${p.title}`)),
		el("span", { class: "pageno hide-sm" }, page, el("span", { class: "of" }, "/ …")),
		findbox,
		small() ? btn("search", "Find in paper", () => { findbox.hidden = !findbox.hidden; if (!findbox.hidden) find.focus(); }) : null,
		btn("minus", "Zoom out (-)", () => zoom(1 / 1.15), { cls: "hide-sm" }), btn("plus", "Zoom in (+)", () => zoom(1.15), { cls: "hide-sm" }),
		btn("fit", "Fit the width, or the whole page (0)", () => fitToggle(), { cls: "hide-sm" }),
		R.boxBtn = S.src.canEdit && !R.study ? btn("box", "Box a figure or table (B)", () => setBoxing(!S.boxing), { label: small() ? null : "Box" }) : null,
		btn("download", "Download the PDF", () => downloadPdf()),
		R.panelBtn = btn("panel", R.study ? "Facts, claims and checks" : "Claims and details", () => togglePanel(), { cls: R.panel ? "on" : "" }),
	].filter(Boolean));
}

async function downloadPdf() {   // the PDF as shown: a study's draft, with its facts and claims marked, or the paper itself
	if (!R?.doc) return;
	const name = (R.study ? S.study?.paper || "draft" : R.key) + ".pdf";
	const url = URL.createObjectURL(new Blob([await R.doc.getData()], { type: "application/pdf" }));
	el("a", { href: url, download: name }).click();
	setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function togglePanel(on = !R.panel) {
	const a = !small() && R.pages?.length ? anchorAt(viewMid(), 70) : null;
	R.panel = on;
	setPanel(on);
	R.panelBtn?.classList.toggle("on", on);
	if (a) rescaleAt(a, true);
	if (R.study) drawReviewMarks();
}

// ---- zoom: R.zoom is relative to the width of the screen, and 1 (a page as wide as the screen) is how every paper opens
const ZMIN = 0.25, ZMAX = 4;
const room = () => document.documentElement.clientWidth - (small() ? 4 : (R.panel ? 380 : 0) + 48);   // clientWidth: no scrollbar
const viewMid = () => (document.documentElement.clientWidth - (!small() && R.panel ? 380 : 0)) / 2;
const pageScale = () => room() / R.base * R.zoom;
function anchorAt(x, y) {   // the page under a point of the screen, and where on it, as fractions of its size
	let n = 1, best = Infinity;
	for (let k = 1; k < R.pages.length; k++) {
		const q = R.pages[k].div.getBoundingClientRect(), d = y < q.top ? q.top - y : y > q.bottom ? y - q.bottom : 0;
		if (d < best) { best = d; n = k; }
	}
	const q = R.pages[n].div.getBoundingClientRect();
	return { n, x, y, fx: (x - q.left) / q.width, fy: (y - q.top) / q.height };
}
function rescaleAt(a, vertical) {   // rescale, with the point of the paper that was under a.x, a.y still there
	rescale();
	const P = R.pages[a.n], q = P.div.getBoundingClientRect();
	if (!vertical) $("#pages").scrollLeft += q.left + a.fx * P.w - a.x;
	scrollBy(0, q.top + a.fy * P.h - a.y);
}
function zoomBy(ratio, a) {
	const z = Math.min(ZMAX, Math.max(ZMIN, R.zoom * ratio));
	if (Math.abs(z / R.zoom - 1) < 0.03) return;
	R.zoom = z;
	rescaleAt(a);
}
function zoom(f) { if (R?.pages?.length) zoomBy(f, anchorAt(viewMid(), innerHeight / 2)); }
function fitToggle() {   // the width of the screen; from there, the whole page on the screen
	if (!R?.pages?.length) return;
	const n = currentPage(), whole = (innerHeight - 64 - 24) / (R.baseH / R.base * room());
	R.zoom = Math.abs(R.zoom - 1) < 0.02 && whole < 0.97 ? Math.max(ZMIN, whole) : 1;
	rescale();
	goPage(n, false);
}

// every page to the current zoom without rebuilding: the old drawing is stretched at once and stays
// on top until the sharp one under it is done, so nothing goes blank
function rescale() {
	const k = pageScale() / R.scale;
	R.scale *= k;
	R.observer.disconnect();
	for (let n = 1; n < R.pages.length; n++) {
		const P = R.pages[n];
		P.w *= k; P.h *= k; P.done = false; P.gen++; P.task?.cancel();
		Object.assign(P.div.style, { width: `${P.w}px`, height: `${P.h}px` });
		P.div.style.setProperty("--scale-factor", R.scale);
		P.div.querySelectorAll(".textLayer").forEach((x) => x.remove());
		P.div.querySelectorAll("canvas").forEach((c) => c.classList.add("stale"));
		R.observer.observe(P.div);   // observing again reports the pages in range, which draws them
	}
}

function leaveReader() {   // a paper being closed: its pages stop being watched and its PDF is let go (a study's draft is kept)
	if (!R || R.study) return;
	R.observer?.disconnect(); R.far?.disconnect();
	R.doc?.destroy().catch?.(() => {});
}

async function layout() {
	const r = R, doc = r.doc;
	const pgs = await Promise.all(Array.from({ length: doc.numPages }, (_, i) => doc.getPage(i + 1)));   // all at once: a long paper opens no slower
	if (R !== r) return;
	const scroller = el("div", { id: "pages" }), box = el("div", { id: "sheet" });
	scroller.append(box);
	$("#main").replaceChildren(scroller);
	pinchZoom(box);
	r.observer?.disconnect(); r.far?.disconnect();
	// pages near the screen are drawn; pages far from it give their drawing back, so a long paper stays light
	const mine = (e) => R === r && r.pages[Number(e.target.dataset.n)]?.div === e.target;
	r.observer = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && mine(e) && renderPage(Number(e.target.dataset.n))), { rootMargin: `${Math.max(800, innerHeight)}px 0px` });
	r.far = new IntersectionObserver((es) => es.forEach((e) => !e.isIntersecting && mine(e) && evictPage(Number(e.target.dataset.n))), { rootMargin: `${Math.max(2400, innerHeight * 3)}px 0px` });
	const one = pgs[0].getViewport({ scale: 1 });
	r.base = one.width; r.baseH = one.height;
	r.scale = pageScale();
	r.pages = [];
	pgs.forEach((pg, i) => {
		const n = i + 1, vp = pg.getViewport({ scale: r.scale });
		const div = el("div", { class: "page", "data-n": n, style: `width:${vp.width}px;height:${vp.height}px;--scale-factor:${r.scale}` });
		box.append(div);
		r.pages[n] = { div, w: vp.width, h: vp.height, done: false, gen: 0 };
		r.observer.observe(div); r.far.observe(div);
		if (!r.study) boxDrawing(div, n);
	});
	$(".pageno .of")?.replaceChildren(`/ ${doc.numPages}`);
	if (r.study) drawLinks(); else drawHighlights();
}

function evictPage(n) {
	const P = R.pages[n];
	if (!P || !P.div.querySelector("canvas")) return;
	P.gen++; P.done = false; P.task?.cancel();
	P.div.querySelectorAll("canvas, .textLayer").forEach((x) => x.remove());
}

async function renderPage(n) {
	const r = R, P = r.pages[n];
	if (!P || P.done) return;
	P.done = true;
	const gen = P.gen, live = () => R === r && r.pages[n] === P && P.gen === gen;   // false once rescaled, evicted or closed
	let canvas;
	try {
		const page = await r.doc.getPage(n), vp = page.getViewport({ scale: r.scale });
		if (!live()) return;
		// sharp up to twice the screen's pixels, and never more pixels than a browser will give one canvas
		const ratio = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt((small() ? 16e6 : 32e6) / (vp.width * vp.height)));
		canvas = el("canvas", { width: Math.floor(vp.width * ratio), height: Math.floor(vp.height * ratio), class: P.div.querySelector("canvas") ? null : "fresh" });
		P.div.prepend(canvas);
		P.task = page.render({ canvasContext: canvas.getContext("2d"), viewport: vp, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null });
		await P.task.promise;
		if (!live()) return void canvas.remove();
		P.div.querySelectorAll("canvas, .textLayer").forEach((c) => c !== canvas && c.remove());
		const tl = el("div", { class: "textLayer" });
		P.div.append(tl);
		await new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: tl, viewport: vp }).render();
		if (!live()) return;
		if (r.find?.q) markFindOn(n);
		if (!r.study) pageLinks(page, P);
	} catch (e) {
		canvas?.remove();
		if (live()) { P.done = false; console.warn(`page ${n} was not drawn:`, e); }
	}
}

// the paper's own links (a citation to its reference, "Fig. 3" to the figure, a web address), once per page
async function pageLinks(page, P) {
	if (P.links) return;
	P.links = true;
	const vp = page.getViewport({ scale: 1 });
	for (const a of await page.getAnnotations()) {
		if (a.subtype !== "Link" || !(a.url || a.dest)) continue;
		const [x0, y0, x1, y1] = vp.convertToViewportRectangle(a.rect);
		P.div.append(el("a", { class: "plink", draggable: "false", href: a.url || null, target: a.url ? "_blank" : null, rel: a.url ? "noopener" : null,
			title: a.url || "Go to this place in the paper",
			style: `left:${Math.min(x0, x1) / vp.width * 100}%;top:${Math.min(y0, y1) / vp.height * 100}%;width:${Math.abs(x1 - x0) / vp.width * 100}%;height:${Math.abs(y1 - y0) / vp.height * 100}%`,
			onclick: a.url ? null : (e) => { e.preventDefault(); goDest(a.dest); } }));
	}
}

function drawHighlights() {
	$$(".hl").forEach((h) => h.remove());
	for (const n of S.notes[R.key] || []) {
		const P = R.pages[n.page];
		if (!P) continue;
		for (const [x0, y0, x1, y1] of n.rects || []) {
			P.div.append(el("div", { class: `hl ${n.status || "unchecked"} ${n.kind === "area" ? "area" : ""} ${R.sel === n.id ? "sel" : ""}`, "data-id": n.id, title: n.note || n.quote?.exact || "",
				style: `left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%`,
				onclick: () => { if (!R.panel) togglePanel(true); R.tab = "claims"; selectClaim(n.id, false); } }));
		}
	}
	const Q = R.quote, QP = Q && R.pages[Q.page];
	if (QP) for (const [x0, y0, x1, y1] of Q.rects) QP.div.append(el("div", { class: "hl quote sel", title: Q.text,
		style: `left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%` }));
}

const pageAt = (y) => { let best = 1; for (let n = 1; n < R.pages.length; n++) if (R.pages[n].div.offsetTop <= y) best = n; return best; };
const currentPage = () => pageAt(scrollY + innerHeight / 3);
function goPage(n, smooth = true) {
	n = Math.max(1, Math.min(R.doc.numPages, n || 1));
	scrollTo({ top: R.pages[n].div.offsetTop - 64, behavior: smooth ? "smooth" : "auto" });
}

// while reading: the page number, a line under the bar for how far through the paper, and (on a phone, where
// the bar has no page number) the page in a corner while the paper moves; once a frame at most
const progress = el("div", { id: "progress" }), pill = el("div", { id: "pagepill" });
document.body.append(progress, pill);
let scrollFrame = 0;
addEventListener("scroll", () => { scrollFrame ||= requestAnimationFrame(() => { scrollFrame = 0; onScroll(); }); }, { passive: true });
function onScroll() {
	if (!R?.pages?.length) return;
	const n = currentPage(), max = document.documentElement.scrollHeight - innerHeight;
	if (R.pageInput && document.activeElement !== R.pageInput) R.pageInput.value = n;
	progress.style.transform = `scaleX(${max > 0 ? Math.min(1, scrollY / max) : 0})`;
	if (small()) {
		pill.textContent = `${n} / ${R.doc.numPages}`;
		pill.classList.add("on");
		clearTimeout(pill.t); pill.t = setTimeout(() => pill.classList.remove("on"), 1200);
	}
	clearTimeout(savePos.t); savePos.t = setTimeout(savePos, 400);
}

// where each paper was left (on this device): the page at the top of the screen and how far down it
const posKey = (key) => `${S.src.repo}:${key}`;
const readPos = () => { try { return JSON.parse(store.get("ps.pos", "{}")) || {}; } catch { return {}; } };
function savePos() {
	if (!R?.pages?.length || R.study) return;
	const n = pageAt(scrollY + 64), P = R.pages[n], all = readPos();
	all[posKey(R.key)] = [n, Math.round(Math.max(0, Math.min(1, (scrollY + 64 - P.div.offsetTop) / P.h)) * 1e3) / 1e3, Date.now()];
	const keys = Object.keys(all);
	if (keys.length > 300) keys.sort((a, b) => all[a][2] - all[b][2]).slice(0, keys.length - 300).forEach((k) => delete all[k]);
	store.set("ps.pos", JSON.stringify(all));
}

function selectClaim(id, scroll) {
	R.sel = id;
	drawPanel();
	$$(".hl").forEach((h) => h.classList.toggle("sel", h.dataset.id === id));
	const n = (S.notes[R.key] || []).find((x) => x.id === id);
	if (!n) return;
	$(`#panel .claim[data-id="${id}"]`)?.scrollIntoView({ block: "nearest" });
	if (scroll) {
		const P = R.pages[n.page];
		const y = P.div.offsetTop + (n.rects?.[0]?.[1] || 0) * P.h;
		scrollTo({ top: Math.max(0, y - (small() ? 90 : innerHeight / 3)), behavior: "smooth" });
	}
	setTimeout(() => $$(`.hl[data-id="${id}"]`).forEach((h) => { h.classList.remove("flash"); void h.offsetWidth; h.classList.add("flash"); }), scroll ? 350 : 0);
	if (location.hash !== `#/${R.key}/${id}`) history.replaceState(null, "", `#/${R.key}/${id}`);
}

function refreshReader(selId) {
	if (!R) return;
	if (selId) R.sel = selId;
	drawPanel();
	drawHighlights();
}

// A panel is redrawn whole, also when someone else's edit arrives: the focus, the caret and the scroll
// stay where they were. The note being edited is the same element, moved to its new card (R.edit).
function fillPanel(tabs, body) {
	const panel = $("#panel"), at = document.activeElement, was = $(".pbody", panel);
	const held = panel.contains(at) && at.matches("input, textarea") ? { el: at, find: at.classList.contains("pfind"), a: at.selectionStart, b: at.selectionEnd } : null;
	const y = was && panel.dataset.tab === R.tab ? was.scrollTop : 0;
	const pbody = el("div", { class: "pbody" }, body);
	if (R.edit && !R.study) $$(".claim", pbody).find((c) => c.dataset.id === R.edit.id)?.append(R.edit.box);
	panel.dataset.tab = R.tab;
	panel.replaceChildren(el("div", { class: "grip", onclick: () => panel.classList.toggle("tall") }), tabs, pbody);
	pbody.scrollTop = y;
	const to = held && (held.find ? $(".pfind", pbody) : held.el.isConnected ? held.el : null);
	if (to) { to.focus({ preventScroll: true }); to.setSelectionRange(held.a, held.b); }
}

function drawPanel() {
	if (!R) return;
	if (R.study) return drawStudyPanel();
	const p = R.paper, notes = (S.notes[R.key] || []).slice().sort((a, b) => a.page - b.page || (a.rects?.[0]?.[1] || 0) - (b.rects?.[0]?.[1] || 0));
	const tab = (id, label) => el("button", { class: "ptab" + (R.tab === id ? " on" : ""), onclick: () => { R.tab = id; drawPanel(); } }, label);
	let body;
	if (R.tab === "contents" && !R.outline) R.tab = "claims";
	if (R.tab === "contents") {   // the PDF's own outline: a tap goes to the section
		const rows = (items, depth) => items.flatMap((it) => [
			it.dest ? el("button", { class: "toc d" + depth, onclick: () => { if (small()) togglePanel(false); goDest(it.dest); } }, it.title) : el("div", { class: "toc d" + depth }, it.title),
			...(depth < 3 ? rows(it.items || [], depth + 1) : [])]);
		body = el("div", { class: "tocs" }, rows(R.outline, 0));
	} else if (R.tab === "details") {
		const row = (k, v) => v ? [el("dt", {}, k), el("dd", {}, v)] : [];
		body = el("div", { class: "details" },
			el("h2", {}, p.title),
			el("div", { class: "muted", style: "font-size:14px" }, p.authorsFull.replace(/ and /g, "; ")),
			el("dl", {}, ...row("Year", p.year), ...row("Venue", p.venue), ...row("Volume", p.volume), ...row("Pages", p.pages),
				...row("DOI", p.doi ? el("a", { href: `https://doi.org/${p.doi}`, target: "_blank", rel: "noopener" }, p.doi) : null),
				...row("Key", el("span", {}, p.key, " ", btn("copy", "Copy the key", async () => { try { await navigator.clipboard.writeText(p.key); toast("Key copied"); } catch {} }))),
				...row("Length", R.doc ? `${R.doc.numPages} pages` : null)));
	} else {
		body = el("div", {}, notes.length ? notes.map((n) => { const c = claimCard(R.key, n); if (n.id === R.sel) c.classList.add("sel"); return c; })
			: el("p", { class: "empty" }, "No claims on this paper yet.", S.src.canEdit ? [el("br"), "Select a sentence and press ", el("b", {}, "Claim"), ", or press ", el("b", {}, "Box"), " to mark a figure or table."] : null));
	}
	fillPanel(el("div", { class: "ptabs" }, tab("claims", `Claims${notes.length ? " · " + notes.length : ""}`), R.outline ? tab("contents", "Contents") : null, tab("details", "Details"), el("span", { class: "grow" }),
		small() ? btn("close", "Close", () => togglePanel(false)) : null), body);
}

// ---- find in the paper --------------------------------------------------------------------

const fold = (s) => s.normalize("NFKC").toLowerCase().replace(/[‐-—−]/g, "-").replace(/\s+/g, " ");
async function runFind(q) {
	clearFind(true);
	R.find.q = q.trim();
	if (!R.find.q) return;
	const want = fold(R.find.q);
	const r = R, texts = (r.texts ??= []);   // each page's text is read once, so a second search is immediate
	for (let n = 1; n <= r.doc.numPages; n++) {
		const text = await (texts[n] ??= r.doc.getPage(n).then((p) => p.getTextContent()).then((tc) => fold(tc.items.map((i) => i.str + (i.hasEOL ? " " : "")).join(""))));
		if (R !== r) return;
		let i = -1, k = 0;
		while ((i = text.indexOf(want, i + 1)) !== -1) R.find.hits.push({ page: n, k: k++ });
	}
	for (let n = 1; n < R.pages.length; n++) if (R.pages[n].done) markFindOn(n);
	R.find.n.textContent = R.find.hits.length ? `0/${R.find.hits.length}` : "none";
	if (R.find.hits.length) stepFind(1);
}
function markFindOn(n) {   // marks the text-layer spans that hold the term (a term split across spans is still counted, not marked)
	const want = fold(R.find.q);
	$$(".textLayer span", R.pages[n].div).forEach((s) => s.classList.toggle("findhit", fold(s.textContent).includes(want)));
}
function stepFind(d) {
	const F = R.find;
	if (!F.hits.length) return;
	F.i = (F.i + d + F.hits.length) % F.hits.length;
	const h = F.hits[F.i];
	F.n.textContent = `${F.i + 1}/${F.hits.length}`;
	goPage(h.page);
	setTimeout(() => { $$(".findhit.cur").forEach((s) => s.classList.remove("cur")); const spans = $$(".findhit", R.pages[h.page].div); const s = spans[Math.min(h.k, spans.length - 1)]; if (s) { s.classList.add("cur"); s.scrollIntoView({ block: "center", behavior: "smooth" }); } }, 500);
}
function clearFind(keepInput) {
	$$(".findhit").forEach((s) => s.classList.remove("findhit", "cur"));
	Object.assign(R.find, { hits: [], i: -1, q: "" });
	R.find.n.textContent = "";
	if (!keepInput) R.find.input.value = "";
}

// ---- making claims ------------------------------------------------------------------------

function selectionTarget() {
	const sel = getSelection();
	if (!sel || sel.isCollapsed || !R || !sel.rangeCount) return null;
	const range = sel.getRangeAt(0).cloneRange();   // widened to whole words: "than", not "han"
	const word = /[\p{L}\p{N}]/u;
	if (range.startContainer.nodeType === 3) { const t = range.startContainer.data; let i = range.startOffset; while (i > 0 && word.test(t[i - 1])) i--; range.setStart(range.startContainer, i); }
	if (range.endContainer.nodeType === 3) { const t = range.endContainer.data; let i = range.endOffset; while (i < t.length && word.test(t[i])) i++; range.setEnd(range.endContainer, i); }
	const node = range.commonAncestorContainer;
	const pageDiv = (node.nodeType === 1 ? node : node.parentElement)?.closest(".page");
	if (!pageDiv) return null;
	const n = Number(pageDiv.dataset.n), box = pageDiv.getBoundingClientRect(), lines = [];
	for (const r of range.getClientRects()) {
		if (r.width < 1 || r.height < 1) continue;
		const f = [(r.left - box.left) / box.width, (r.top - box.top) / box.height, (r.right - box.left) / box.width, (r.bottom - box.top) / box.height];
		const same = lines.find((l) => Math.abs((l[1] + l[3]) / 2 - (f[1] + f[3]) / 2) < (f[3] - f[1]) / 2);
		if (same) { same[0] = Math.min(same[0], f[0]); same[2] = Math.max(same[2], f[2]); same[1] = Math.min(same[1], f[1]); same[3] = Math.max(same[3], f[3]); }
		else lines.push(f);
	}
	const text = range.toString().replace(/\s+/g, " ").trim();
	if (!text || !lines.length) return null;
	return { kind: "quote", page: n, text, rects: lines.map((l) => l.map((x) => Math.round(Math.min(1, Math.max(0, x)) * 1e4) / 1e4)), at: sel.getRangeAt(0).getBoundingClientRect() };
}

function placePop() {
	const t = selectionTarget(), pop = $("#pop");
	if (!t) { pop.hidden = true; return; }
	pop.replaceChildren(
		S.src.canEdit && !R.study ? el("button", { class: "btn", onpointerdown: (e) => e.preventDefault(), onclick: () => { const t2 = selectionTarget(); if (t2) compose(t2); } }, icon("quote"), "Claim") : "",
		el("button", { class: "btn", onpointerdown: (e) => e.preventDefault(), onclick: async () => { try { await navigator.clipboard.writeText(t.text); toast("Copied"); } catch {} pop.hidden = true; } }, icon("copy"), "Copy"));
	pop.hidden = false;
	const w = pop.offsetWidth, below = t.at.bottom + 10, above = t.at.top - pop.offsetHeight - 10;
	pop.style.left = `${Math.min(innerWidth - w - 8, Math.max(8, t.at.left + t.at.width / 2 - w / 2))}px`;
	// on phones the system's own selection menu sits above the text, so ours goes below
	pop.style.top = `${small() || above < 60 ? Math.min(below, innerHeight - 60) : above}px`;
}

async function compose(target) {
	$("#pop").hidden = true;
	const d = $("#composer");
	const note = el("textarea", { rows: 3, placeholder: "What it says, why it matters, what to check" });
	const tags = el("input", { placeholder: "e.g. timing leaderboard" });
	const num = el("input", { inputmode: "decimal", placeholder: "214" }), unit = el("input", { placeholder: "ps" }), what = el("input", { placeholder: "CTR" });
	const guess = target.text?.match(/(-?\d+(?:\.\d+)?)\s*(ps|ns|mm|cm|%|keV|MeV|kcps\/MBq|cps\/kBq|MBq|kBq)\b/);
	if (guess) { num.value = guess[1]; unit.value = guess[2]; }
	const form = el("form", { class: "compose", method: "dialog" },
		el("h3", {}, target.kind === "area" ? `Box on page ${target.page}` : `Claim on page ${target.page}`),
		target.kind === "area" ? null : el("blockquote", {}, target.text),
		el("label", {}, "Note", note), el("label", {}, "Tags", tags),
		el("details", { open: guess ? true : null }, el("summary", {}, "A number this reports"), el("div", { class: "row", style: "margin-top:8px" },
			el("label", {}, "Value", num), el("label", {}, "Unit", unit), el("label", {}, "Quantity", what))),
		el("div", { class: "acts" }, el("button", { class: "btn", value: "cancel", formnovalidate: true }, "Cancel"), el("button", { class: "btn primary", value: "save" }, "Save")));
	d.replaceChildren(form);
	d.showModal();
	if (!small()) note.focus();
	const v = await new Promise((res) => d.addEventListener("close", () => res(d.returnValue), { once: true }));
	if (v !== "save") return;
	const n = { id: newId(), created: nowIso(), creator: S.me, kind: target.kind, page: target.page,
		...(target.kind === "quote" ? { quote: { exact: target.text } } : {}),
		rects: target.rects, note: note.value.trim(), tags: tags.value.split(/\s+/).filter(Boolean), status: "unchecked" };
	const x = parseFloat(num.value);
	if (!Number.isNaN(x)) n.value = { number: x, ...(unit.value ? { unit: unit.value.trim() } : {}), ...(what.value ? { what: what.value.trim() } : {}) };
	try {
		await saveNotes(R.key, (list) => [...list, n], `${R.key}: claim p.${n.page} (${n.id})`);
		getSelection()?.removeAllRanges();
		R.tab = "claims";
		if (!R.panel) togglePanel(true);
		refreshReader(n.id);
		selectClaim(n.id, false);
		if (S.src.writable) toast("Saved");
	} catch (e) { toast(e.message, 5000); }
}

function boxDrawing(div, n) {
	let start = null, box = null;
	const at = (e) => { const r = div.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
	div.addEventListener("pointerdown", (e) => {
		if (!S.boxing) return;
		e.preventDefault();
		start = at(e);
		box = el("div", { class: "drawing" }); div.append(box);
		div.setPointerCapture(e.pointerId);
	});
	div.addEventListener("pointermove", (e) => {
		if (!start) return;
		const [x, y] = at(e);
		Object.assign(box.style, { left: `${Math.min(x, start[0]) * 100}%`, top: `${Math.min(y, start[1]) * 100}%`, width: `${Math.abs(x - start[0]) * 100}%`, height: `${Math.abs(y - start[1]) * 100}%` });
	});
	div.addEventListener("pointerup", (e) => {
		if (!start) return;
		const [x, y] = at(e);
		const rect = [Math.min(x, start[0]), Math.min(y, start[1]), Math.max(x, start[0]), Math.max(y, start[1])].map((v) => Math.round(Math.min(1, Math.max(0, v)) * 1e4) / 1e4);
		start = null; box.remove();
		if (rect[2] - rect[0] > 0.01 && rect[3] - rect[1] > 0.005) { setBoxing(false); compose({ kind: "area", page: n, rects: [rect] }); }
	});
}
function setBoxing(on) {
	S.boxing = on;
	R?.boxBtn?.classList.toggle("on", on);
	document.body.classList.toggle("boxing", on);
	if (on) toast(small() ? "Drag over the figure" : "Drag a box over the figure or table · Esc to stop");
}
// two fingers on the pages zoom the paper, not the site: the pages scale with the fingers, and on
// release they are drawn again, sharp, at the new size, with the point under the fingers kept in place
function pinchZoom(box) {
	let g = null;
	const mid = (t) => [(t[0].clientX + t[1].clientX) / 2, (t[0].clientY + t[1].clientY) / 2];
	const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
	box.addEventListener("touchstart", (e) => {
		if (e.touches.length !== 2 || S.boxing || !R?.pages.length) return;
		const [x, y] = mid(e.touches), r = box.getBoundingClientRect();
		g = { d0: dist(e.touches), ratio: 1, a: anchorAt(x, y) };
		box.style.transformOrigin = `${x - r.left}px ${y - r.top}px`;
		box.style.willChange = "transform";
	}, { passive: true });
	box.addEventListener("touchmove", (e) => {
		if (!g || e.touches.length !== 2) return;
		e.preventDefault();
		g.ratio = Math.min(ZMAX / R.zoom, Math.max(ZMIN / R.zoom, dist(e.touches) / g.d0));
		if (!g.frame) g.frame = requestAnimationFrame(() => { if (g) { box.style.transform = `scale(${g.ratio})`; g.frame = 0; } });
	}, { passive: false });
	const end = async () => {
		if (!g) return;
		const { a, ratio, frame } = g;
		g = null;
		cancelAnimationFrame(frame);
		box.style.transform = ""; box.style.willChange = "";
		zoomBy(ratio, a);
	};
	box.addEventListener("touchend", end);
	box.addEventListener("touchcancel", end);
}

// Ctrl and the wheel (a trackpad's pinch arrives as the same) zoom the paper about the pointer: the pages
// scale as the wheel turns and are drawn sharp once it rests
let wheelZoom = null;
addEventListener("wheel", (e) => {
	const box = e.ctrlKey && R?.pages?.length && e.target.closest?.("#sheet");
	if (!box) return;
	e.preventDefault();
	if (!wheelZoom) {
		const r = box.getBoundingClientRect();
		wheelZoom = { a: anchorAt(e.clientX, e.clientY), ratio: 1 };
		box.style.transformOrigin = `${e.clientX - r.left}px ${e.clientY - r.top}px`;
	}
	const w = wheelZoom;
	w.ratio = Math.min(ZMAX / R.zoom, Math.max(ZMIN / R.zoom, w.ratio * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0022))));
	box.style.transform = `scale(${w.ratio})`;
	clearTimeout(w.t);
	w.t = setTimeout(() => { wheelZoom = null; box.style.transform = ""; if (box.isConnected) zoomBy(w.ratio, w.a); }, 160);
}, { passive: false });

// ---- a study's manuscript (?study=owner/repo) ----------------------------------------------
// A repository laid out like the study template: step3_outputs/sources.py writes
// report/sources-<paper>.json (every \fact with the code and the files behind it, every
// \claim with the annotations it names), and its CI publishes the draft PDF, in which each
// fact and claim is a link, to the `drafts` branch. This shows that PDF with every link
// opening its source in the panel, and checks each claim against this store as it is now.

const INSTALL = CFG.app ? `https://github.com/apps/${CFG.app}/installations/new` : "https://github.com/settings/installations";   // where the app is given more repositories

async function loadStudy() {
	const st = S.study;
	const r = await st.src.req("");
	if (!r.ok) throw Object.assign(new Error(`${S.me} cannot open ${st.repo}` + (r.status === 404 ? "" : ` (GitHub said ${r.status})`)), { install: r.status === 404 });
	st.canEdit = !!((await r.json()).permissions || {}).push;
	st.papers = (await st.src.list("report")).map((f) => /^sources-(.+)\.json$/.exec(f)?.[1]).filter(Boolean).sort();
	if (!st.papers.length) throw new Error(`${st.repo} has no report/sources-<paper>.json yet: run step3_outputs/sources.py there and push`);
	st.paper = st.papers.includes(params.get("paper")) ? params.get("paper") : st.papers[0];
	const sheets = await Promise.all(st.papers.map((p) => st.src.text(`report/sources-${p}.json`).then((t) => JSON.parse(t)).catch(() => ({ paper: p }))));
	st.titles = Object.fromEntries(sheets.map((d, i) => [st.papers[i], d.title || ""]));
	st.data = sheets[st.papers.indexOf(st.paper)];
	if (!st.data.facts) throw new Error(`report/sources-${st.paper}.json could not be read`);
	st.bySlug = Object.fromEntries(Object.entries(st.data.facts).map(([name, f]) => [f.slug, name]));
	// report/edits-<paper>.json (written by study-kit at each Overleaf pull): the sentences other people wrote there. No file: no feature.
	const et = await st.src.text(`report/edits-${st.paper}.json`);
	st.edits = null;
	if (et != null) {
		try { st.edits = JSON.parse(et); } catch (e) { throw new Error(`report/edits-${st.paper}.json could not be read (${e.message})`); }
		if (!Array.isArray(st.edits.edits)) throw new Error(`report/edits-${st.paper}.json has no "edits" list`);
	}
	st.rv = { cur: null, full: false, fullY: 0, drafts: new Map(), saving: false };   // the Review tab's place, kept across redraws and a rebuilt draft
	await loadReview();
}

function studyError(e) {
	$("#main").replaceChildren(el("div", { class: "wrap" }, el("p", {}, "Could not open the study: " + e.message + "."),
		e.install ? el("p", { class: "muted" }, "If you can open it on GitHub, the Paper Store app is not allowed to read it yet: ",
			el("a", { href: INSTALL, target: "_blank", rel: "noopener" }, "add the repository to the app"), ", then reload.") : null,
		el("a", { href: "#/library" }, "Open the library instead")));
}

function studyPicker() {
	// each paper in the repository by its title; choosing one reloads with ?paper=, so a link names it
	const st = S.study, name = st.repo.split("/").pop(), label = (p) => plainTitle(st.titles[p]) || p;
	if (st.papers.length < 2) return small() ? null : el("span", { class: "title", title: `${st.repo}: ${label(st.paper)}` }, el("span", {}, st.paper), el("span", { class: "muted" }, ` — ${label(st.paper)}`));
	return el("select", { class: "paperpick", "aria-label": "Which paper", title: `The papers in ${name}`,
		onchange: (e) => { const p = new URLSearchParams(location.search); p.set("paper", e.target.value); location.href = location.pathname + "?" + p + "#/"; } },
		...st.papers.map((p) => el("option", { value: p, selected: p === st.paper }, small() ? p : `${p}: ${label(p)}`)));
}

async function studyView(kind, ref) {
	S.back = "#/";
	const st = S.study;
	if (!st.data) {
		bar("study");
		setPanel(false);
		$("#main").replaceChildren(el("div", { class: "wrap muted" }, `Opening ${st.repo}…`));
		try { await Promise.all([loadStudy(), S.loading]); } catch (e) { return studyError(e); }
	}
	if (S.studyR) {   // back from a paper: the same draft, where it was
		if (R !== S.studyR) { leaveReader(); R = S.studyR; readerBar(); setPanel(R.panel); if (R.doc) { await layout(); scrollTo(0, R.y || 0); } drawPanel(); }
	} else {
		leaveReader();
		R = S.studyR = { study: true, key: "", paper: {}, tab: st.keep?.tab || "facts", panel: st.keep?.panel ?? (!small() || !!kind), pages: [], links: [], zoom: 1 };
		readerBar();
		setPanel(R.panel);
		drawPanel();
		$("#main").replaceChildren(el("div", { class: "wrap muted" }, `Opening the draft of ${st.paper}…`));
		try { R.doc = await pdfjs.getDocument({ data: await st.drafts.bytes(st.data.draft) }).promise; }
		catch (e) {
			if (R !== S.studyR) return;
			$("#main").replaceChildren(el("div", { class: "wrap" },
				el("p", {}, e.status === 404 ? `No draft PDF of ${st.paper} yet: ${st.data.draft} is not on the repository's drafts branch.` : "Could not open the draft: " + e.message),
				el("p", { class: "muted" }, "The study's CI builds the draft (every \\fact and \\claim marked and linked) on each push to main and publishes it there. Until then its facts, claims and checks are in the panel.",
					small() ? [" ", el("button", { class: "btn", onclick: () => togglePanel(true) }, "Open the panel")] : null)));
			return;
		}
		R.links = await scanLinks();
		await placeReview();
		if (R !== S.studyR) return;
		await layout();
		drawPanel();
	}
	if (kind) pick(kind, ref, true);
}

async function scanLinks() {   // every link in the draft: a fact, a claim, a place in the paper, or a web address
	const out = [], st = S.study;
	const eds = (st.edits?.edits || []).filter((e) => e.intact && e.tex);
	for (const e of eds) { e.runs = runsOf(e.tex, true); e.bands = []; e.open = false; e.done = !e.runs.length; }
	let before = null;   // the page before: { n, page, vp, T (its text, read when first needed) }
	for (let n = 1; n <= R.doc.numPages; n++) {
		const page = await R.doc.getPage(n), vp = page.getViewport({ scale: 1 });
		for (const a of await page.getAnnotations()) {
			if (a.subtype !== "Link") continue;
			const [x0, y0, x1, y1] = vp.convertToViewportRectangle(a.rect);
			const rect = [Math.min(x0, x1) / vp.width, Math.min(y0, y1) / vp.height, Math.max(x0, x1) / vp.width, Math.max(y0, y1) / vp.height];
			const f = a.url && /\/report\/sources-[^#]*\.md#(.+)$/.exec(a.url), c = a.url && /#\/([^/#?]+)\/([^/#?]+)$/.exec(a.url);
			if (f && st.bySlug[decodeURIComponent(f[1])]) out.push({ page: n, rect, kind: "fact", ref: st.bySlug[decodeURIComponent(f[1])] });
			else if (c) out.push({ page: n, rect, kind: "claim", ref: `${decodeURIComponent(c[1])}/${decodeURIComponent(c[2])}` });
			else if (a.url) out.push({ page: n, rect, kind: "link", ref: a.url });
			else if (a.dest) out.push({ page: n, rect, kind: "dest", ref: a.dest, pdf: a.rect });
			if (c) out.at(-1).pdf = a.rect;
		}
		const claims = out.filter((L) => L.page === n && L.kind === "claim");
		const T = claims.length || eds.length ? pageStream(await page.getTextContent()) : null;
		if (T && eds.length) { findEdits(eds, T, vp, n); (st.edgeLeft ??= {})[n] = textLeft(T, vp); }
		if (claims.length) {   // each claim's sentence, highlighted in the text as the paper store highlights a quote
			const text = T;
			for (const L of claims) {
				const uses = S.study.data.claims.flatMap((u, i) => (u.refs.includes(L.ref) ? [i] : []));
				let found = null;
				for (const i of uses) { L.use = i; const r = sentenceLines(text, L, vp); if (r && r !== "earlier") { found = r; break; } }
				if (!found && before) for (const i of uses) {   // begun on the page before: both parts
					L.use = i;
					before.T ??= pageStream(await before.page.getTextContent());
					found = splitSentenceLines(text, L, vp, before);
					if (found) break;
				}
				if (found) { L.lines = found.lines; L.prevLines = found.prev; } else L.use = uses[0];
			}
		}
		before = { n, page, vp, T };
	}
	return out;
}

// where each edited sentence stands in the draft: found by its runs of plain words, in order, as a claim's
// sentence is (here with no mark to start from). A candidate counts only if every run follows the one before
// within a short gap, so a sentence that merely begins like another is not taken for it. One that runs over a
// page break is marked on both pages.
const GAP = 300;   // characters of math, citations or numbers between two runs of words
function matchEdit(text, runs, pend) {   // { start, end }: the whole sentence on this page; { start, open: k }: run k and the rest are on the next page; or null
	const first = runs[0].slice(0, 30);
	for (let start = text.indexOf(first); start >= 0; start = text.indexOf(first, start + 1)) {
		let pos = start;
		for (let k = 0; k < runs.length; k++) {
			const r = runs[k], a = text.indexOf(r.slice(0, 24), pos);
			if (a < 0 || a - pos > GAP) {   // the page ends inside this run or between two runs: the rest is on the next page
				if (pend - pos < r.length + GAP) return { start, open: k };
				break;
			}
			if (k === runs.length - 1 || r.length > 24) {
				const t = text.indexOf(r.slice(-24), a);
				const tl = Math.min(24, r.length);
				if (t < 0 || t + tl - a > r.length + 40) {
					if (pend - a < r.length + 40) return { start, open: k };   // this run is cut by the page's end
					break;
				}
				pos = t + tl;
			} else pos = a + r.length;
			if (k === runs.length - 1) return { start, end: pos };
		}
	}
	return null;
}
function textLeft(T, vp) {   // where the page's text block starts, as a fraction of the page width: the 5th percentile of the left ends of its text
	const xs = T.items.filter((it) => (it.str || "").trim()).map((it) => vp.convertToViewportPoint(it.transform[4], it.transform[5])[0] / vp.width).sort((a, b) => a - b);
	return xs.length ? xs[Math.floor(xs.length * 0.05)] : 0.1;
}
function findEdits(eds, T, vp, n) {
	let pend = T.text.length;
	while (pend > 0 && /[0-9]/.test(T.text[pend - 1])) pend--;   // the page number at its foot
	for (const e of eds) {
		if (e.done) continue;
		if (e.open !== false) {   // begun on the page before: the rest is at the top of this page
			const k = e.open, rest = e.runs.slice(k), tail = e.runs.at(-1).slice(-24);
			let pos = 0, ok = true;
			for (let j = 1; j < rest.length; j++) {
				const a = T.text.indexOf(rest[j].slice(0, 24), pos);
				if (a < 0 || a - pos > 2000) { ok = false; break; }
				pos = a;
			}
			const t = ok ? T.text.indexOf(tail, pos) : -1;
			e.open = false; e.done = true;
			if (t >= 0 && t < 2000 + pos) e.bands.push({ page: n, lines: rangeLines(T, vp, 0, t + Math.min(24, e.runs.at(-1).length)) });
			else e.bands = [];
			continue;
		}
		const m = matchEdit(T.text, e.runs, pend);
		if (!m) continue;
		if (m.end !== undefined) { e.bands.push({ page: n, lines: rangeLines(T, vp, m.start, m.end) }); e.done = true; }
		else { e.bands.push({ page: n, lines: rangeLines(T, vp, m.start, pend) }); e.open = m.open; }
	}
}

// the page's text as lowercase letters and digits, each knowing which character of which text item
// it came from: so a sentence is found whatever the PDF did to its spaces, hyphens and ligatures
function pageStream(tc) {
	const chars = [], at = [];
	tc.items.forEach((it, i) => {
		for (let k = 0; k < (it.str || "").length; k++)
			for (const ch of it.str[k].normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g, "")) { chars.push(ch); at.push([i, k]); }
	});
	return { text: chars.join(""), at, items: tc.items };
}

// a claim's sentence as the PDF prints its words: facts filled in; math, citations and references
// cut out (the PDF prints them differently), leaving the runs of plain words to look for
function proseRuns(u) { return runsOf(u.sentence); }
function runsOf(sentence, bracesBreak) {   // bracesBreak: a brace ends a run too (an edit's text may span the end of one command and the start of another)
	const s0 = sentence.replace(/\\fact\{([^}]*)\}/g, (_, n) => S.study.data.facts[n]?.value ?? "")
		.replace(/\$[^$]*\$/g, "|").replace(/\\(?:claim\*?|cite[a-z]*\*?|ref|eqref|autoref|cref|Cref)(?:\[[^\]]*\])*\{[^}]*\}/g, "|")
		.replace(/\\[A-Za-z]+/g, " ").replace(/\\./g, " ");
	const s = bracesBreak ? s0.replace(/[{}]/g, "|") : s0;
	return s.split("|").map((x) => x.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g, "")).filter((x) => x.length >= 8);
}

function sentenceLines(T, L, vp) {
	const u = S.study.data.claims[L.use ?? useOf(L.ref)];
	const runs = u ? proseRuns(u) : [];
	if (!runs.length) return null;
	// where the mark is in the text: after the last character left of it on its line
	const [mx, my0, , my1] = L.pdf, charX = (j) => { const [i, k] = T.at[j], it = T.items[i]; return it.transform[4] + it.width * k / it.str.length; };
	let m = -1;
	for (let j = 0; j < T.at.length; j++) {
		const it = T.items[T.at[j][0]], y = it.transform[5];
		if (y > my0 - 6 && y < my1 + 1 && charX(j) < mx + 1) m = j;   // the mark's own line only: the next is ~12 pt lower
	}
	if (m < 0) return null;
	let head = runs[0].slice(0, 30), start = T.text.lastIndexOf(head, m);
	if (start < 0) { head = runs[0].slice(0, 14); start = T.text.lastIndexOf(head, m); }
	if (start < 0 || m - start > 1500) return "earlier";   // begins on the page before, or not found here
	const tail = runs.at(-1).slice(-24), t = T.text.indexOf(tail, start);
	const end = t >= 0 && t - start < 2000 ? Math.max(t + tail.length, m + 1) : m + 1;
	return { lines: rangeLines(T, vp, start, end) };
}

// a sentence carried over a page break: its head runs to the foot of the page before (the page number
// left out), and the rest from the top of this page to the mark; null if the head is not there either
function splitSentenceLines(T, L, vp, before) {
	const u = S.study.data.claims[L.use ?? useOf(L.ref)], runs = u ? proseRuns(u) : [];
	if (!runs.length) return null;
	const P = before.T.text;
	let pend = P.length;
	while (pend > 0 && /[0-9]/.test(P[pend - 1])) pend--;   // the page number at its foot
	// the head: the longest start of the sentence the page ends with (a page may end a few words in),
	// else its first words further up
	let start = -1;
	for (let k = Math.min(runs[0].length, 1500); k >= 6 && start < 0; k--) if (P.slice(0, pend).endsWith(runs[0].slice(0, k))) start = pend - k;
	if (start < 0) start = P.lastIndexOf(runs[0].slice(0, 30));
	if (start < 0) start = P.lastIndexOf(runs[0].slice(0, 14));
	if (start < 0 || pend - start > 1500) return null;
	const [mx, my0, , my1] = L.pdf, charX = (j) => { const [i, k] = T.at[j], it = T.items[i]; return it.transform[4] + it.width * k / it.str.length; };
	let m = -1;
	for (let j = 0; j < T.at.length; j++) {
		const it = T.items[T.at[j][0]], y = it.transform[5];
		if (y > my0 - 6 && y < my1 + 1 && charX(j) < mx + 1) m = j;
	}
	if (m < 0 || m > 1500) return null;
	return { lines: rangeLines(T, vp, 0, m + 1), prev: { page: before.n, lines: rangeLines(before.T, before.vp, start, pend) } };
}

// the characters start..end of a page's text as one band per line, at the height of the line's body text
function rangeLines(T, vp, start, end) {
	// the characters' extent on each line, as one band at the height of the line's body text (a
	// superscript or a subscript joins its line rather than making a box of its own)
	const spans = new Map();
	for (let j = start; j < end; j++) { const [i, k] = T.at[j], s = spans.get(i); if (s) { s[0] = Math.min(s[0], k); s[1] = Math.max(s[1], k); } else spans.set(i, [k, k]); }
	const lines = [];
	for (const [i, [a, b]] of spans) {
		const it = T.items[i], [, , c, d, x, y] = it.transform, fs = Math.hypot(c, d) || it.height || 10, w = it.width / it.str.length;
		let line = lines.find((l) => Math.abs(l.y - y) < Math.max(l.fs, fs) * 0.6);
		if (!line) lines.push(line = { y, fs, x0: Infinity, x1: -Infinity });
		if (fs > line.fs) { line.fs = fs; line.y = y; }
		line.x0 = Math.min(line.x0, x + w * a); line.x1 = Math.max(line.x1, x + w * (b + 1));
	}
	return lines.map((l) => {
		const [X0, Y0, X1, Y1] = vp.convertToViewportRectangle([l.x0, l.y - 0.24 * l.fs, l.x1, l.y + 0.76 * l.fs]);
		return [Math.min(X0, X1) / vp.width, Math.min(Y0, Y1) / vp.height, Math.max(X0, X1) / vp.width, Math.max(Y0, Y1) / vp.height];
	});
}

// ---- edits by other people on Overleaf (report/edits-<paper>.json) ---------------------------
// one quiet underline per sentence, in one hue per person, named on hover and in the Edits tab

const EDIT_HUES = ["#0072b2", "#d55e00", "#aa4499", "#009e73", "#56b4e9", "#8c6d1f"];   // colour-blind safe; none is the claims' yellow, green or red
function editors() {   // the people, each with a hue: the file's order, then anyone only the edits name
	const E = S.study.edits, names = [...(E.authors || []).filter((a) => !a.own).map((a) => a.name), ...E.edits.map((e) => e.by)];
	return [...new Set(names)].map((name, i) => ({ name, hue: EDIT_HUES[i % EDIT_HUES.length] }));
}
// A bar in the margin beside the lines of each run of sentences by one person; sentences that follow each other
// by the same person make one bar. Never over the words. A tap or hover on the bar (or on the sentence's card)
// tints that one sentence for a few seconds.
const EDIT_SLOTS = 3;   // bars of different people stand side by side in the margin, so none lies on another
function editBars() {   // per page: [{ by, hue, slot, t, d, parts: [{ i, t, d }] }]
	const E = S.study.edits, ppl = editors(), out = {};
	E.edits.forEach((e, i) => {
		for (const b of e.bands || []) {
			if (!b.lines.length) continue;
			const t = Math.min(...b.lines.map((l) => l[1])), d = Math.max(...b.lines.map((l) => l[3])), lh = (d - t) / b.lines.length;
			(out[b.page] ??= []).push({ i, by: e.by, t, d, lh });
		}
	});
	const bars = {};
	for (const [pg, list] of Object.entries(out)) {
		for (const person of ppl.keys()) {
			const mine = list.filter((x) => x.by === ppl[person].name).sort((x, y) => x.t - y.t);
			let cur = null;
			for (const x of mine) {
				if (cur && x.t < cur.d + 0.3 * x.lh) { cur.d = Math.max(cur.d, x.d); cur.parts.push(x); }   // follows on, or shares a line
				else (bars[pg] ??= []).push(cur = { by: x.by, hue: ppl[person].hue, slot: person % EDIT_SLOTS, t: x.t, d: x.d, parts: [x] });
			}
		}
	}
	return bars;
}
function drawEditMarks() {
	const E = S.study.edits;
	if (!E || R.edHide) return;
	for (const [pg, bars] of Object.entries(editBars())) {
		const P = R.pages[pg];
		if (!P) continue;
		const left = S.study.edgeLeft?.[pg] ?? 0.1;
		for (const m of bars) {
			const first = E.edits[m.parts[0].i];
			P.div.append(el("div", { class: `edmark${m.parts.some((x) => x.i === R.edSel) ? " sel" : ""}`, "data-eds": m.parts.map((x) => x.i).join(","),
				title: `${m.by}, ${first.date}: wrote or changed this on Overleaf`,
				style: `left:max(1px, calc(${left * 100}% - ${9 + 5 * m.slot}px));top:${m.t * 100}%;height:${(m.d - m.t) * 100}%;--ed:${m.hue}`,
				onclick: (ev) => { ev.stopPropagation(); const y = (ev.clientY - P.div.getBoundingClientRect().top) / P.h, part = m.parts.find((x) => y >= x.t && y <= x.d) || m.parts[0]; pickEdit(part.i, false); },
				onmouseenter: (ev) => { const y = (ev.clientY - P.div.getBoundingClientRect().top) / P.h; showExtent((m.parts.find((x) => y >= x.t && y <= x.d) || m.parts[0]).i, true); },
				onmouseleave: () => clearExtent() }));
		}
	}
	if (R.edShown != null) showExtent(R.edShown, false);
}
// the exact sentence, lightly tinted in its person's hue; it fades by itself and clears on the next tap
function clearExtent() { R.edShown = null; $$(".edext").forEach((x) => x.remove()); }
function showExtent(i, hover) {
	$$(".edext").forEach((x) => x.remove());
	const e = S.study.edits.edits[i], hue = editors().find((p) => p.name === e.by)?.hue;
	R.edShown = i;
	for (const b of e.bands || []) {
		const P = R.pages[b.page];
		if (P) for (const [a, t, c, d] of b.lines)
			P.div.append(el("div", { class: "edext", style: `left:${a * 100}%;top:${t * 100}%;width:${(c - a) * 100}%;height:${(d - t) * 100}%;--ed:${hue}` }));
	}
	clearTimeout(showExtent.t);
	if (hover) return;
	showExtent.t = setTimeout(clearExtent, 5000);
	setTimeout(() => addEventListener("pointerdown", clearExtent, { once: true, capture: true }), 300);
}
function pickEdit(i, scroll) {
	R.edSel = i;
	R.tab = "edits";
	if (!R.panel) togglePanel(true);
	drawStudyPanel();
	$$(".edmark").forEach((m) => m.classList.toggle("sel", m.dataset.eds.split(",").includes(String(i))));
	showExtent(i, false);
	$("#panel .edcard.sel")?.scrollIntoView({ block: "nearest" });
	const e = S.study.edits.edits[i], b = e.bands?.[0];
	if (!scroll) return;
	if (!b || !R.pages[b.page]) return toast("That sentence is not found in the draft (a table, a formula or the preamble?)", 4000);
	const P = R.pages[b.page], y = scrollY;
	scrollTo({ top: Math.max(0, P.div.offsetTop + b.lines[0][1] * P.h - (small() ? 90 : innerHeight / 3)), behavior: "smooth" });
	backTo(y);
}
function editsPanel() {
	const E = S.study.edits, people = editors();
	if (!E.edits.length) return el("p", { class: "empty" }, "No sentence was written or changed by anyone else on Overleaf.");
	const shown = el("input", { type: "checkbox", id: "edshow", "aria-label": "Show the marks in the draft", checked: !R.edHide,
		onchange: (ev) => { R.edHide = !ev.target.checked; drawLinks(); } });
	const card = (e, i) => el("div", { class: `edcard${R.edSel === i ? " sel" : ""}`, onclick: () => pickEdit(i, true), title: "Find it in the draft" },
		el("div", { class: "muted edwhen" }, `${e.date} · ${e.file ? `${e.file}:${e.line}` : "text since changed"}`), el("div", { class: "edtext" }, texText(e.sentence)));
	return [el("label", { class: "edswitch" }, shown, " Show the marks in the draft"),
		...people.map((p) => {
			const mine = E.edits.map((e, i) => [e, i]).filter(([e]) => e.by === p.name), live = mine.filter(([e]) => e.intact), gone = mine.filter(([e]) => !e.intact);
			if (!mine.length) return null;
			return el("section", { class: "edgroup", style: `--ed:${p.hue}` },
				el("h3", {}, el("span", { class: "edbar" }), p.name, el("span", { class: "muted" }, ` · ${live.length} sentence${live.length === 1 ? "" : "s"} in the draft`)),
				...live.map(([e, i]) => card(e, i)),
				gone.length ? el("details", {}, el("summary", {}, `${gone.length} since changed`),
					...gone.map(([e]) => el("div", { class: "edcard gone" }, el("div", { class: "muted edwhen" }, e.date), el("div", { class: "edtext" }, texText(e.sentence))))) : null);
		})];
}

// ---- review: a supervisor's Overleaf suggestions and comments, decided by the author -------------
// report/review-items-<paper>.json (written by study-kit) holds them; a tap writes
// report/review-decisions-<paper>.json in the study repository. Nothing here talks to Overleaf.

const reviewFile = (kind) => `report/review-${kind}-${S.study.paper}.json`;
function parseNamed(path, text) {
	try { return JSON.parse(text); } catch (e) { throw new Error(`${path} could not be read (${e.message})`); }
}
function decisionsIn(path, text) {   // {item id: {action, note, at, by, done?}}; action "edit" adds after (the author's wording of the text), reply (the author's reply), or both
	const d = parseNamed(path, text);
	if (!d || typeof d !== "object" || Array.isArray(d)) throw new Error(`${path} is not an object of decisions by item id`);
	return d;
}
async function loadReview() {
	const st = S.study, ip = reviewFile("items"), dp = reviewFile("decisions");
	const it = await st.src.text(ip);
	if (it == null) { st.review = null; return; }   // no file: no feature
	const items = parseNamed(ip, it)?.items;
	if (!Array.isArray(items)) throw new Error(`${ip} has no "items" list`);
	for (const x of items) {
		const bad = !x.id || !["suggestion", "comment"].includes(x.kind) ? "has no id or a kind that is neither suggestion nor comment"
			: x.page != null && !(Array.isArray(x.boxes) && x.boxes.length) ? "names a page and no boxes"
			: x.kind === "suggestion" && !Array.isArray(x.full) ? "has no full segments"
			: x.kind === "comment" && !Array.isArray(x.messages) ? "has no messages"
			: x.draft && !["fix", "reply", "structural"].includes(x.draft.kind) ? "has a draft of an unknown kind"
			: x.draft?.kind === "fix" && !Array.isArray(x.draft.full) ? "has a fix with no full segments" : "";
		if (bad) throw new Error(`${ip}: item ${x.id || "?"} ${bad}`);
	}
	const dt = await st.src.text(dp);
	st.decisions = dt == null ? {} : decisionsIn(dp, dt);
	st.review = items;
}

// Each item's place is where its quote's words stand, in order, on its page of the draft shown. The draft is
// another build than the one its boxes came from (lines move), so the boxes only choose between two places
// that read the same; an item whose words are not there gets no mark and says so.
const WORD_GAP = 40;   // characters the draft may print between two of the quote's words (a number, a mark, a subscript)
function wordsInOrder(text, quote) {   // every [start, end) of the page's text holding all the words in order
	const words = String(quote || "").split(/\s+/).map((w) => w.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g, "")).filter(Boolean), out = [];
	if (!words.length) return out;
	for (let start = text.indexOf(words[0]); start >= 0; start = text.indexOf(words[0], start + 1)) {
		let pos = start + words[0].length, k = 1;
		for (; k < words.length; k++) {
			const a = text.indexOf(words[k], pos);
			if (a < 0 || a - pos > WORD_GAP) break;
			pos = a + words[k].length;
		}
		if (k === words.length) out.push([start, pos]);
	}
	return out;
}
async function placeReview() {   // R.rvFound: item id -> { left: its page's text block, lines: the boxes to mark }, only for items found
	const r = R, items = S.study.review;
	if (!items || !r?.study || !r.doc) return;
	const found = new Map(), pages = {};
	for (const x of items) {
		if (x.page == null || x.page > r.doc.numPages) continue;
		pages[x.page] ??= r.doc.getPage(x.page).then(async (page) => {
			const T = pageStream(await page.getTextContent()), vp = page.getViewport({ scale: 1 });
			return { T, vp, left: textLeft(T, vp) };
		});
		const P = await pages[x.page], at = x.boxes[0][1];
		const lines = wordsInOrder(P.T.text, x.quote).map(([a, b]) => rangeLines(P.T, P.vp, a, b)).sort((a, b) => Math.abs(a[0][1] - at) - Math.abs(b[0][1] - at))[0];
		if (!lines) continue;
		// text that is not in the PDF (commented out) is marked just above the words that follow it
		found.set(x.id, { left: P.left, lines: x.near ? [[lines[0][0], lines[0][1] - 0.004, lines[0][2], lines[0][1] - 0.001]] : lines });
	}
	r.rvFound = found;
}

const reviewItem = () => {
	const st = S.study;
	return st.review.find((x) => x.id === st.rv.cur) || st.review.find((x) => !st.decisions[x.id]) || st.review[0];
};
const openCount = () => S.study.review.filter((x) => !S.study.decisions[x.id]).length;
function reviewHue(by) {   // the person's hue as in the edit bars; someone with no edit bar takes the next one
	const known = S.study.edits ? editors() : [], at = known.find((p) => p.name === by);
	if (at) return at.hue;
	const others = [...new Set(S.study.review.map((x) => x.by))].filter((n) => !known.some((p) => p.name === n));
	return EDIT_HUES[(known.length + others.indexOf(by)) % EDIT_HUES.length];
}

// on the page: the open item tinted with a bar in the margin, every other undecided one a short tick
// there to tap; further out than the edit bars (EDIT_SLOTS), so neither lies on the other
function drawReviewMarks() {
	$$(".rv-tint, .rv-bar, .rv-tick").forEach((x) => x.remove());
	const st = S.study;
	if (!st?.review || !R?.study || !R.rvFound) return;
	const open = R.tab === "review" && R.panel ? reviewItem() : null, last = {};
	const margin = (left) => `left:max(1px, calc(${left * 100}% - 28px))`;
	const top1 = (x) => R.rvFound.get(x.id).lines[0][1];
	for (const x of st.review.filter((y) => R.rvFound.has(y.id)).sort((a, b) => a.page - b.page || top1(a) - top1(b))) {
		const P = R.pages[x.page], { left, lines } = R.rvFound.get(x.id);
		if (!P) continue;
		const hue = reviewHue(x.by), top = Math.min(...lines.map((b) => b[1])), bottom = Math.max(...lines.map((b) => b[3]));
		if (x === open) {
			for (const [a, b, c, d] of lines) P.div.append(el("div", { class: "rv-tint", style: `left:${a * 100}%;top:${b * 100}%;width:${(c - a) * 100}%;height:${(d - b) * 100}%;--ed:${hue}` }));
			P.div.append(el("div", { class: "rv-bar", style: `${margin(left)};top:${top * 100}%;height:${(bottom - top) * 100}%;--ed:${hue}` }));
		} else if (!st.decisions[x.id]) {
			const y = Math.max(top, (last[x.page] ?? -1) + 0.014);   // ticks of items that start on one line stand one under another
			last[x.page] = y;
			P.div.append(el("button", { class: "rv-tick", "data-id": x.id, title: `${x.by}: ${x.title}`, "aria-label": `Review: ${x.title}`,
				style: `${margin(left)};top:${y * 100}%;--ed:${hue}`, onclick: (e) => { e.stopPropagation(); goReview(x.id); } }));
		}
	}
}

function goReview(id) {   // an item: its card in the panel, its place in the draft above the sheet
	const st = S.study;
	if (st.rv.cur !== id) Object.assign(st.rv, { cur: id, full: false, fullY: 0 });
	R.tab = "review";
	if (!R.panel) togglePanel(true);
	drawStudyPanel();
	const x = reviewItem(), at = x && R.rvFound?.get(x.id), P = at && R.pages[x.page];
	if (P) scrollTo({ top: Math.max(0, P.div.offsetTop + at.lines[0][1] * P.h - (small() ? 80 : innerHeight / 3)), behavior: "smooth" });
}

async function decide(x, action, note, own) {   // own: { after?, reply? } of an edit
	const st = S.study, path = reviewFile("decisions");
	st.rv.saving = true;
	drawStudyPanel();
	try {
		const body = await st.src.update(path, (old) => {
			const all = old == null ? {} : decisionsIn(path, old);
			if (all[x.id]?.done) throw new Error(`this item was done on ${all[x.id].done} and can no longer be changed`);
			all[x.id] = { action, note, ...(own || {}), at: new Date().toISOString(), by: S.me };
			return JSON.stringify(all, null, 1) + "\n";
		}, `${st.paper}: ${action} ${x.id}`);
		st.decisions = decisionsIn(path, body);
		st.rv.drafts.delete(x.id);
		st.rv.saving = false;
		if (!st.src.writable) toast("Demo: kept until you reload");
		const next = st.review[st.review.indexOf(x) + 1];
		if (next && st.rv.cur === x.id && R?.study) return goReview(next.id);
	} catch (e) {
		st.rv.saving = false;
		toast(`Not saved: ${e.message}`, 6000);
		await loadReview().catch((err) => toast(err.message, 6000));
	}
	if (R?.study) { drawStudyPanel(); drawReviewMarks(); }
}

// Before and After keep 6 words either side of each change (as study-kit's review page does)
function tight(f, N = 6) {
	return f.map(([k, x], i) => {
		if (k) return [k, x];
		const w = x.split(/(\s+)/);
		if (w.filter((y) => y.trim()).length <= 2 * N + 1) return ["", x];
		const head = w.join("").match(new RegExp("^(\\s*\\S+){" + N + "}\\s*"))[0], tail = w.join("").match(new RegExp("(\\s*\\S+){" + N + "}\\s*$"))[0];
		return ["", i === 0 ? "…" + tail : i === f.length - 1 ? head + "…" : head + " … " + tail];
	});
}
const sideOf = (segs, drop) => segs.filter(([k]) => k !== drop).map(([k, t]) => (k ? el("span", { class: "rv-" + k }, t) : t));   // Before drops the insertions, After the deletions
const beforeAfter = (segs, whole) => { const f = whole ? segs : tight(segs); return [["Before", sideOf(f, "ins")], ["After", sideOf(f, "del")]]; };
// The author's own wording set against Before, word by word: [kind, text] segments like a suggestion's (longest common run of words)
function wordDiff(a, b) {
	const A = a.split(/(\s+)/).filter(Boolean), B = b.split(/(\s+)/).filter(Boolean), n = A.length, m = B.length;
	const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
	for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
	const out = [], put = (k, t) => { const last = out[out.length - 1]; if (last && last[0] === k) last[1] += t; else out.push([k, t]); };
	let i = 0, j = 0;
	while (i < n || j < m) {
		if (i < n && j < m && A[i] === B[j]) { put("", A[i]); i++; j++; }
		else if (j < m && (i === n || L[i][j + 1] >= L[i + 1][j])) put("ins", B[j++]);
		else put("del", A[i++]);
	}
	// a space between two changed words is not a change worth its own mark: it stays plain
	return out.map(([k, t]) => (k && !t.trim() ? ["", k === "del" ? "" : t] : [k, t])).filter(([, t]) => t);
}
const beforeOf = (segs) => segs.filter(([k]) => k !== "ins").map(([, t]) => t).join("");
const afterOf = (segs) => segs.filter(([k]) => k !== "del").map(([, t]) => t).join("");
function targets(x) {   // what the author may write by hand: after, the text a suggestion or a drafted fix leaves (null: none); reply, starting from a drafted one
	const d = x.draft;
	return { after: x.kind === "suggestion" ? afterOf(x.full) : d?.kind === "fix" ? afterOf(d.full) : null, reply: (d?.kind === "fix" || d?.kind === "reply") && d.reply ? d.reply : "" };
}
const ownOf = (d) => (d?.action !== "edit" ? null   // an edit saved before both could be written held { of, text }
	: { after: d.after ?? (d.of === "after" ? d.text : null), reply: d.reply ?? (d.of === "reply" ? d.text : null) });
function reviewParts(x, whole, own, ask) {   // [label, content, key] of each box of an item's card; key ("after" | "reply") marks a box the author may write in
	// own: the author's edit, shown in place of what it rewords; ask: also an empty box for a reply not yet written
	const mine = (segs) => {   // Before and After of the text on offer, or Before and the author's version marked against it
		if (own?.after == null) { const [b, a] = beforeAfter(segs, whole); return [b, [...a, "after"]]; }
		const [b, a] = beforeAfter(wordDiff(beforeOf(segs), own.after), whole);
		return [b, ["Your version", a[1], "after"]];
	};
	const reply = (label, text) => (own?.reply != null ? [["Your reply", own.reply, "reply"]] : text ? [[label, text, "reply"]] : ask ? [["Your reply", "", "reply"]] : []);
	if (x.kind === "suggestion") return [...mine(x.full), ...reply()];
	const d = x.draft, out = [["Comment", x.messages.map((m) => el("p", {}, el("b", {}, m.by + " "), m.text))]];
	if (x.anchor && d?.kind !== "fix") out.push(["On the text", x.anchor]);   // a fix's Before already shows it
	if (!d) out.push(...(own?.reply != null || ask ? reply() : [["Drafted answer", "None yet."]]));
	else if (d.kind === "fix") out.push(...mine(d.full), ...reply("Reply to post, then resolve", d.reply));
	else if (d.kind === "structural") out.push(["Plan", el("ol", {}, (d.plan || []).map((p) => el("li", {}, p)))], ...reply());
	else out.push(...reply(d.resolve === false ? "Reply to post" : "Reply to post, then resolve", d.reply));
	return out;
}

const day = (s) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || ""); return m ? `${+m[3]} ${"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[m[2] - 1]}` : s || ""; };
const SAID = { approve: "Approved", decline: "Declined", comment: "Comment", edit: "Your version kept" };
const cutWatch = new ResizeObserver((es) => es.forEach(({ target: t }) => t.classList.toggle("cut", t.scrollHeight > t.clientHeight + 2)));

function reviewPanel() {
	const st = S.study, items = st.review;
	if (!items.length) return el("p", { class: "empty" }, "No suggestion or comment is open.");
	const x = reviewItem(), k = items.indexOf(x), d = st.decisions[x.id];
	st.rv.cur = x.id;
	const lost = R.rvFound ? items.filter((y) => y.page != null && !R.rvFound.has(y.id)).length : 0;
	const where = x.page == null ? "Not in the PDF (commented out or removed)" : R.rvFound && !R.rvFound.has(x.id) ? `Not found on this draft's page ${x.page}`
		: x.near ? "Not in the PDF; it sat just above the mark" : "";
	const open = (full) => { st.rv.full = full; st.rv.fullY = 0; drawStudyPanel(); };
	const own = ownOf(d), can = targets(x), who = (x.by || "them").split(" ")[0];
	const draft = st.rv.drafts.get(x.id), busy = st.rv.saving || null, writes = st.canEdit && !d?.done && !(draft && !draft.edit);
	const edit = (key) => {   // a tap on the After box or the reply box: that box becomes the place to type, starting from what it shows
		const box = (label, value) => { const ta = el("textarea", { rows: 5, "aria-label": label }); ta.value = value; return ta; };
		const e = draft?.edit ? draft : { edit: true, after: can.after == null ? null : box("Your version of the text", own?.after ?? can.after), reply: box("Your reply", own?.reply ?? can.reply) };
		e.which = key;
		st.rv.drafts.set(x.id, e);
		st.rv.full = false;
		drawStudyPanel();
		e[key].focus();
	};
	const part = ([label, content, key], whole) => {
		const mine = writes && key, e = draft?.edit ? draft : null;
		if (mine && e?.which === key) return el("div", { class: "rv-part rv-write" }, el("p", { class: "rv-lbl" }, key === "after" ? "Your version" : `Your reply to ${who}`), e[key]);
		const typed = mine && e ? e[key].value : null;   // the other box keeps what was typed in it
		const shown = typed != null ? typed : content, empty = mine && key === "reply" && !(typed != null ? typed.trim() : content);
		const gone = key === "after" && !(typed != null ? typed : own?.after != null ? own.after : can.after ?? " ").trim();   // a deletion leaves nothing: say so, not an empty box
		const box = el("div", { class: "rv-box" + (mine ? " rv-can" : "") + (empty || gone ? " rv-none" : ""), role: mine ? "button" : null, "aria-label": mine ? (key === "after" ? "Edit the text" : "Write a reply") : null,
			onclick: mine ? (ev) => { ev.stopPropagation(); edit(key); } : whole ? null : () => open(true) }, empty ? `Tap to reply to ${who}` : gone ? "Nothing: the text is removed" : shown);
		if (!whole) cutWatch.observe(box);
		return el("div", { class: "rv-part" }, el("p", { class: "rv-lbl" }, mine && !empty ? `${label} · tap to edit` : label), box);
	};
	cutWatch.disconnect();
	const mid = st.rv.full
		? el("div", { class: "rv-mid rv-full", title: "Tap to close", onclick: () => { if (!String(getSelection())) open(false); }, onscroll: (e) => (st.rv.fullY = e.target.scrollTop) },
			el("p", { class: "rv-lbl rv-close" }, "Whole sentence · tap to close"), reviewParts(x, true, own, writes).map((p) => part(p, true)))
		: el("div", { class: "rv-mid" }, reviewParts(x, false, own, writes).map((p) => part(p, false)));

	const state = d ? `${SAID[d.action] || d.action}${d.note ? `: ${d.note}` : ""}` : "";
	const act = (label, cls, onclick, extra = {}) => el("button", { class: "btn " + cls, disabled: busy, onclick, ...extra }, label);
	let acts;
	if (d?.done) acts = el("div", { class: "rv-done" }, el("p", { class: "rv-state" }, state), el("p", {}, `Done on ${day(d.done)}`));
	else if (!st.canEdit) acts = el("p", { class: "rv-state" }, state || "Not decided");
	else if (draft?.edit) acts = el("div", { class: "rv-acts" },   // the boxes above hold what is typed
		act("Cancel", "", () => { st.rv.drafts.delete(x.id); drawStudyPanel(); }),
		act(busy ? "Saving…" : "Save", "primary", () => {
			const after = draft.after?.value.trim(), reply = draft.reply.value.trim(), kept = {};
			if (draft.after && !after && can.after.trim()) { toast("Empty text: tap Decline instead"); return; }   // a text on offer that is itself empty (a deletion) may stay empty
			if (draft.after && after !== can.after.trim()) kept.after = after;
			if (reply && reply !== can.reply.trim()) kept.reply = reply;
			if (!Object.keys(kept).length) { toast("Nothing changed: tap Approve instead"); return; }
			decide(x, "edit", "", kept);
		}));
	else if (draft) acts = el("div", { class: "rv-write" }, draft, el("div", { class: "rv-acts" },
		act("Cancel", "", () => { st.rv.drafts.delete(x.id); drawStudyPanel(); }),
		act(busy ? "Saving…" : "Save", "primary", () => {
			const note = draft.value.trim();
			if (!note) { toast("A comment needs a note"); draft.focus(); return; }
			decide(x, "comment", note);
		})));
	else acts = el("div", {}, el("p", { class: "rv-state" }, busy ? "Saving…" : state),
		el("div", { class: "rv-acts" },
			// a comment with no drafted answer has nothing to approve
			act("✓ Approve", "rv-ok", () => decide(x, "approve", ""), x.kind === "comment" && !x.draft ? { disabled: true, title: "No drafted answer to approve yet" } : {}),
			act("✗ Decline", "", () => decide(x, "decline", "")),
			act("Comment", "", () => {
				const ta = el("textarea", { rows: 3, placeholder: "Your comment", "aria-label": "Your comment" });
				ta.value = d?.action === "comment" ? d.note : "";
				st.rv.drafts.set(x.id, ta);
				drawStudyPanel();
				ta.focus();
			})));

	const step = (by, label, name) => el("button", { class: "rv-step", "aria-label": name, disabled: !items[k + by] || null, onclick: () => goReview(items[k + by].id) }, label);
	const nav = el("div", { class: "rv-nav" }, step(-1, "‹", "Previous item"),
		el("div", { class: "rv-dots" }, items.map((y, i) => el("button", { class: `rv-dot ${st.decisions[y.id]?.action || ""}${y === x ? " cur" : ""}`, "aria-label": `Item ${i + 1}: ${y.title}`, onclick: () => goReview(y.id) }))),
		el("span", { class: "rv-of" }, `${k + 1} of ${items.length}`), step(1, "›", "Next item"));
	if (st.rv.full) requestAnimationFrame(() => (mid.scrollTop = st.rv.fullY));
	return el("div", { class: "rv", style: `--ed:${reviewHue(x.by)}` },
		lost ? el("p", { class: "rv-warn" }, `${lost} item${lost === 1 ? "" : "s"} not found on this draft`) : null,
		el("div", { class: "rv-hd" }, el("span", {}, el("b", {}, x.by || "Someone"), [day(x.date), x.section].filter(Boolean).map((t) => ` · ${t}`)), el("span", {}, x.kind)),
		where ? el("p", { class: "rv-warn" }, where) : null,
		mid, acts, nav);
}

const useOf = (ref) => S.study.data.claims.findIndex((u) => u.refs.includes(ref));
const linkOn = (L) => R.sel && L.kind === R.sel.kind && (L.kind === "fact" ? L.ref === R.sel.ref : S.study.data.claims[R.sel.use]?.refs.includes(L.ref));

function drawLinks() {
	$$(".srclink, .srchl, .edmark, .edext").forEach((h) => h.remove());
	drawEditMarks();
	drawReviewMarks();
	const drawn = new Set();   // a sentence that several \claim marks name is filled once, not once per mark
	for (const L of R.links) {
		const P = R.pages[L.page];
		if (!P) continue;
		const pad = L.kind === "claim" ? 0.005 : 0, [x0, y0, x1, y1] = L.rect;
		// a claim's one mark stands for every annotation it names: red if any fails, green when all are verified
		const u = L.kind === "claim" ? S.study.data.claims[L.use ?? useOf(L.ref)] : null, sts = u ? u.refs.map((r) => claimState(r, u)) : L.kind === "claim" ? [claimState(L.ref)] : [];
		const look = sts.some((x) => x.problem) ? " bad" : sts.length && sts.every((x) => x.n?.status === "verified") ? " verified" : "";
		const once = L.kind === "claim" && L.lines?.length ? `${L.page}:${L.lines.map((r) => r.map((v) => v.toFixed(3)).join(",")).join(";")}` : null, skip = once !== null && drawn.has(once);   // the same lines, however many marks name them
		if (once !== null) drawn.add(once);
		for (const [div, lines] of skip ? [] : [[P.div, L.lines], [R.pages[L.prevLines?.page]?.div, L.prevLines?.lines]])   // the sentence itself, on one page or two
			for (const [a, b, c, d] of (div && lines) || [])
				div.append(el("div", { class: `srchl${look}${linkOn(L) ? " sel" : ""}`, "data-kind": "claim", "data-ref": L.ref, title: `${L.ref}: the passage it rests on`,
					style: `left:${a * 100}%;top:${b * 100}%;width:${(c - a) * 100}%;height:${(d - b) * 100}%`, onclick: () => pick("claim", L.ref, false) }));
		// a claim whose sentence was found is shown by its highlight alone; its link stays, invisible, as the anchor
		P.div.append(el("a", { class: `srclink k-${L.kind}${look}${linkOn(L) ? " sel" : ""}${L.kind === "claim" && L.lines?.length ? " anchor" : ""}`,
			"data-kind": L.kind, "data-ref": typeof L.ref === "string" ? L.ref : "",
			title: L.kind === "fact" ? `${L.ref}: where it comes from` : L.kind === "claim" ? `${L.ref}: the passage it rests on` : L.kind === "link" ? L.ref : null,
			href: L.kind === "link" ? L.ref : null, target: L.kind === "link" ? "_blank" : null, rel: L.kind === "link" ? "noopener" : null,
			style: `left:${(x0 - pad) * 100}%;top:${(y0 - pad) * 100}%;width:${(x1 - x0 + 2 * pad) * 100}%;height:${(y1 - y0 + 2 * pad) * 100}%`,
			onclick: (e) => { if (L.kind === "link") return; e.preventDefault(); if (L.kind === "dest") goDest(L.ref); else pick(L.kind, L.ref, false); } }));
	}
}

async function goDest(dest) {   // a \ref or a citation: the place in this PDF it points to
	const d = typeof dest === "string" ? await R.doc.getDestination(dest) : dest;
	if (!d) return;
	const n = (await R.doc.getPageIndex(d[0])) + 1, P = R.pages[n];
	if (!P) return;
	const top = d[1]?.name === "XYZ" ? d[3] : /^FitB?H$/.test(d[1]?.name) ? d[2] : null;   // how far up the page it lands, where the PDF says
	let y = 0;
	if (top != null) y = (await R.doc.getPage(n)).getViewport({ scale: R.scale }).convertToViewportPoint(0, top)[1];
	backTo(scrollY);
	scrollTo({ top: P.div.offsetTop + y - 80, behavior: "smooth" });
	if (top != null) {   // once the scroll has landed, so the highlight is seen
		let last = -1, still = 0, t0 = performance.now();
		const wait = () => {   // until the page has not moved for a few frames (scrollend is not reliable here)
			still = scrollY === last ? still + 1 : 0; last = scrollY;
			if (still >= 6 || performance.now() - t0 > 6000) markDest(n, top, y); else requestAnimationFrame(wait);
		};
		requestAnimationFrame(wait);
	}
}

async function markDest(n, top, y) {   // a brief highlight on the place a jump lands: a reference entry runs to the next anchor below it
	R.dests ??= await R.doc.getDestinations();
	let below = null;
	for (const e of Object.values(R.dests)) {
		if (e?.[1]?.name !== "XYZ" || e[3] == null || e[3] >= top - 1 || (below != null && e[3] <= below)) continue;
		if ((await R.doc.getPageIndex(e[0])) + 1 === n) below = e[3];
	}
	const P = R.pages[n], h = below != null && top - below < 120 ? top - below : 14;
	const v = (await R.doc.getPage(n)).getViewport({ scale: R.scale });
	const b = v.convertToViewportPoint(0, top - h)[1];
	P.div.querySelector(".destmark")?.remove();
	const m = el("div", { class: "destmark", style: `top:${y - 2}px;height:${b - y + 4}px` });
	P.div.append(m);
	setTimeout(() => m.remove(), 2400);
}

function backTo(y) {   // after a jump (a citation, a reference, a sentence found): one tap returns to where the reader was
	$("#backto")?.remove();
	const b = el("button", { id: "backto", class: "btn backto", onclick: () => { scrollTo({ top: y, behavior: "smooth" }); b.remove(); } }, icon("back"), "Back to where you were reading");
	document.body.append(b);
}

function pick(kind, ref, scroll) {   // a fact or a claim, in the panel and in the PDF
	R.sel = kind === "fact" ? { kind, ref } : { kind, ref, use: useOf(ref) };
	R.tab = kind === "fact" ? "facts" : "claims";
	if (!R.panel) togglePanel(true);
	drawStudyPanel();
	$$(".srclink, .srchl").forEach((h) => h.classList.toggle("sel", linkOn({ kind: h.dataset.kind, ref: h.dataset.ref })));
	$("#panel .src.sel")?.scrollIntoView({ block: "nearest" });
	const L = R.links.find((x) => linkOn(x));
	if (scroll && L && R.pages[L.page]) {
		const P = R.pages[L.prevLines?.page ?? L.page], top = (L.prevLines?.lines ?? L.lines)?.[0]?.[1] ?? L.rect[1];
		scrollTo({ top: Math.max(0, P.div.offsetTop + top * P.h - (small() ? 90 : innerHeight / 3)), behavior: "smooth" });
	}
	setTimeout(() => $$(".srclink.sel, .srchl.sel").forEach((h) => { h.classList.remove("flash"); void h.offsetWidth; h.classList.add("flash"); }), scroll ? 350 : 0);
	const hash = kind === "fact" ? `#/fact/${encodeURIComponent(ref)}` : `#/claim/${ref}`;
	if (location.hash !== hash) history.replaceState(null, "", hash);
}

const plainTitle = (t) => (t || "").replace(/---/g, "—").replace(/--/g, "–").replace(/\\[A-Za-z]+\*?/g, "").replace(/[{}$]/g, "").replace(/\s+/g, " ").trim();

// a sentence of LaTeX as plain text: facts filled in, citations as [Key]
const texText = (s) => s
	.replace(/\\fact\{([^}]*)\}/g, (_, n) => (S.study.data.facts[n] ? texText(S.study.data.facts[n].value) : `[${n}?]`))
	.replace(/\\claim\*?\{[^}]*\}/g, "")
	.replace(/\\cite[a-z]*\*?(?:\[[^\]]*\])*\{([^}]*)\}/g, (_, k) => `[${k.replace(/\s*,\s*/g, ", ")}]`)
	.replace(/\\(?:ref|eqref|autoref|cref|Cref)\{[^}]*\}/g, "#")
	.replace(/\\(?:,|;|:|!|\s)/g, " ").replace(/~/g, " ").replace(/\\times(?![A-Za-z])/g, "×").replace(/\\pm(?![A-Za-z])/g, "±").replace(/\\(?:approx|sim)(?![A-Za-z])/g, "≈")
	.replace(/\\(?:le|leq)(?![A-Za-z])/g, "≤").replace(/\\(?:ge|geq)(?![A-Za-z])/g, "≥").replace(/\\%/g, "%").replace(/---/g, "—").replace(/--/g, "–")
	.replace(/\\[A-Za-z]+\*?/g, "").replace(/[{}$]/g, "").replace(/\s+/g, " ").trim();

function claimState(ref, u) {   // the annotation a \claim names, as the store has it now, and whether it holds
	const [key, id] = ref.split("/"), out = { key, id, n: (S.notes[key] || []).find((x) => x.id === id) };
	if (!S.byKey[key]) out.problem = `${key} is not in ${S.src.repo}`;
	else if (!out.n) out.problem = "no such annotation";
	else if (out.n.status === "disputed") out.problem = "the annotation is marked disputed";
	else if (out.n.value != null && u) {
		const v = Number(typeof out.n.value === "object" ? out.n.value.number : out.n.value), unit = out.n.value.unit ? " " + out.n.value.unit : "";
		if (!Number.isNaN(v) && u.said.length) {
			if (u.said.some((x) => Math.abs(x - v) <= 1e-9 * Math.max(1, Math.abs(v)))) out.ok = `the sentence states ${v}${unit}, as the paper does`;
			else out.problem = `the paper says ${v}${unit}, the sentence says ${u.said.join(", ")}`;
		}
	}
	return out;
}

function studyChecks() {
	const d = S.study.data, problems = d.problems.map((text) => ({ text }));
	let unchecked = 0;
	d.claims.forEach((u, i) => u.refs.forEach((ref) => {
		const r = claimState(ref, u);
		if (r.problem) problems.push({ text: `${u.file}:${u.line}: \\claim{${ref}}: ${r.problem}`, ref });
		else if ((r.n.status || "unchecked") === "unchecked") unchecked++;
	}));
	return { problems, unchecked };
}

const ghUrl = (at) => `${S.study.data.repo}/blob/${at.commit || "main"}/${at.path}${at.line ? "#L" + at.line : ""}`;
const ghLine = (fileLine) => { const [path, line] = fileLine.split(":"); return el("a", { href: ghUrl({ path, line }), target: "_blank", rel: "noopener" }, fileLine); };

const peeked = {};
// the number a fact prints, and how many decimals it shows: "0.224" -> {v: 0.224, dec: 3}; null for "$50 \\times 50$"
const printed = (value) => { const m = /^\s*([+-]?\d+(?:\.(\d+))?)\s*$/.exec(texText(value).replace(/−/g, "-")); return m ? { v: Number(m[1]), dec: (m[2] || "").length } : null; };
const roundsTo = (x, w) => [x, 100 * x, -x, -100 * x].some((y) => y.toFixed(w.dec) === w.v.toFixed(w.dec));

async function peek(at, pre, code, want) {   // a file as it was at the commit that made the number: the function, or the lines around a constant, or the file
	pre.dataset.loaded = "1";
	pre.textContent = "Loading…";
	const id = `${at.commit || "main"}:${at.path}`;
	try {
		peeked[id] ??= S.study.src.raw(at.path, at.commit || "main").then(async (r) => { if (!r.ok) throw new Error(`GitHub said ${r.status}`); return new Uint8Array(await r.arrayBuffer()); });
		const bytes = await peeked[id];
		if (bytes.subarray(0, 4096).includes(0)) { pre.textContent = `A binary file of ${(bytes.length / 1024).toFixed(0)} kB: open it on GitHub.`; return; }
		let text = new TextDecoder().decode(bytes.subarray(0, 400_000));
		if (!at.line && /\.json$/i.test(at.path)) try { text = JSON.stringify(JSON.parse(text), null, 1); } catch {}
		const lines = text.split("\n"), row = (i) => el("span", { class: "ln" + (i + 1 === at.line ? " mark" : "") }, el("i", {}, String(i + 1)), lines[i] || " ");
		let a = 0, b = Math.min(lines.length, 400);
		if (at.line && code) {   // the function: its decorators, its def, and every line indented under it
			a = at.line - 1; b = a;
			while (b < lines.length && /^@/.test(lines[b])) b++;
			b++;
			while (b < lines.length && b - a < 120 && (!lines[b].trim() || /^[\s)\]}]/.test(lines[b]))) b++;
			while (b > a + 1 && !lines[b - 1].trim()) b--;
		} else if (at.line) { a = Math.max(0, at.line - 4); b = Math.min(lines.length, at.line + 3); }
		// a file the fact read: mark every line holding a number that rounds to the printed one (as is, or as a percentage)
		const hits = want && !at.line ? lines.flatMap((l, i) => ((l.match(/-?\d+\.?\d*(?:e[+-]?\d+)?/gi) || []).some((x) => roundsTo(Number(x), want)) ? [i] : [])) : [];
		if (hits.length) { a = Math.max(0, hits[0] - 3); b = Math.min(lines.length, a + 400); }
		const marked = new Set(hits), note = !want || at.line ? null
			: el("span", { class: "ln more" }, hits.length ? `${hits.length} line${hits.length === 1 ? "" : "s"} hold a number that rounds to ${want.v} (marked)` : `no number here rounds to ${want.v}: it is computed from this file's numbers`);
		pre.replaceChildren(note || "", a ? el("span", { class: "ln more" }, `… ${a} lines above`) : "",
			...Array.from({ length: b - a }, (_, k) => { const r = row(a + k); if (marked.has(a + k)) r.classList.add("mark"); return r; }),
			!at.line && lines.length > b ? el("span", { class: "ln more" }, `… ${lines.length - b} more lines: open it on GitHub`) : "");
		pre.querySelector(".ln.mark")?.scrollIntoView({ block: "nearest" });
	} catch (e) { pre.textContent = "Could not read it: " + e.message; }
}

function fileRow(at, code, want) {
	const pre = el("pre", { class: "peek", hidden: !code || null });
	const show = code ? null : el("button", { class: "btn mini", onclick: () => { pre.hidden = !pre.hidden; show.textContent = pre.hidden ? "show" : "hide"; if (!pre.hidden && !pre.dataset.loaded) peek(at, pre, false, want); } }, "show");
	if (code) peek(at, pre, true);
	return [el("div", { class: "file" }, el("a", { href: ghUrl(at), target: "_blank", rel: "noopener" }, at.path + (at.line ? `:${at.line}` : "")),
		el("span", { class: "muted" }, at.commit ? ` @ ${at.commit}` : " (uncommitted)"), show), pre];
}

function factCard(name) {
	const f = S.study.data.facts[name], on = R.sel?.kind === "fact" && R.sel.ref === name;
	const placed = R.links.some((L) => L.kind === "fact" && L.ref === name);
	return el("div", { class: "src fact" + (on ? " sel" : ""), "data-ref": name, onclick: (e) => { if (!on && !e.target.closest("a, button")) pick("fact", name, true); } },
		el("div", { class: "head" }, el("span", { class: "name" }, name), el("span", { class: "grow" }), el("code", { class: "val" }, texText(f.value))),
		el("div", { class: "where" }, f.used.length ? ["used at ", ...f.used.flatMap((u, i) => [i ? ", " : "", ghLine(u)])] : "not used", R.doc && f.used.length && !placed ? " (not linked in the draft: is it older than this sheet?)" : ""),
		on ? el("div", {}, el("div", { class: "lbl" }, "Computed by"), ...fileRow(f.code, true),
			el("div", { class: "lbl" }, f.reads.length ? `Reads ${f.reads.length === 1 ? "one file" : f.reads.length + " files"}` : "Reads no file"),
			...f.reads.flatMap((r) => fileRow(r, false, printed(f.value)))) : null);
}

function claimUseCard(u, i) {
	const on = R.sel?.kind === "claim" && R.sel.use === i, refs = u.refs.map((ref) => claimState(ref, u));
	const st = refs.some((r) => r.problem) ? "disputed" : refs.every((r) => r.n?.status === "verified") ? "verified" : "unchecked";
	return el("div", { class: `src claimuse ${st}` + (on ? " sel" : ""), onclick: (e) => { if (!on && !e.target.closest("a, button")) pick("claim", u.refs[0], true); } },
		el("div", { class: "head" }, el("span", { class: "dot " + st }), ghLine(`${u.file}:${u.line}`), u.star ? el("span", { title: "\\claim*: the sentence cites the paper itself" }, "· claim*") : null),
		el("div", { class: "sentence" }, texText(u.sentence)),
		...refs.map((r) => el("div", { class: "ref" },
			el("div", { class: "head" }, el("span", { class: "dot " + (r.problem ? "disputed" : r.n.status || "unchecked") }),
				el("b", {}, S.byKey[r.key] ? `${byline(S.byKey[r.key])} ${S.byKey[r.key].year || ""}` : r.key), r.n ? el("span", {}, `p.${r.n.page}`) : null,
				el("span", { class: "grow" }), r.n ? el("a", { href: `#/${encodeURIComponent(r.key)}/${r.id}`, title: "Open the paper at this passage" }, "open", icon("out")) : null),
			on || !r.n ? (r.n ? el("blockquote", { class: r.n.kind === "area" ? "area" : "" }, r.n.quote?.exact || r.n.label || "A box on the page") : null) : null,
			on && r.n?.note ? el("div", { class: "note" }, r.n.note) : null,
			r.problem ? el("div", { class: "problem" }, r.problem) : on && r.ok ? el("div", { class: "ok" }, r.ok) : null)));
}

// the facts in the order the draft first prints them; any it does not print last, by name
const factOrder = () => {
	const first = {};
	R.links.forEach((L, i) => { if (L.kind === "fact" && !(L.ref in first)) first[L.ref] = i; });
	return Object.keys(S.study.data.facts).sort((a, b) => (first[a] ?? 1e9) - (first[b] ?? 1e9) || a.localeCompare(b, undefined, { sensitivity: "base" }));
};
const factMatch = (name, q) => !q || fold(name).includes(fold(q)) || fold(texText(S.study.data.facts[name].value)).includes(fold(q));
function filterFacts(q) { R.fq = q; $$("#panel .src.fact").forEach((c) => (c.hidden = !factMatch(c.dataset.ref, q))); }

// a sentence of the manuscript, found in the draft by its longest run of plain words
async function findSentence(s) {
	const words = texText(s).replace(/[^A-Za-zÀ-ɏ' -]+/g, "|").split("|").map((x) => x.trim()).sort((a, b) => b.length - a.length)[0] || "";
	const q = words.split(/\s+/).slice(0, 7).join(" ");
	if (q.length < 8 || !R.find) return toast("Could not find that sentence in the draft");
	const y = scrollY;
	R.find.input.value = q;
	R.find.input.closest(".findbox").hidden = false;
	await runFind(q);
	if (R.find.hits.length) backTo(y); else toast("Could not find that sentence in the draft");
}

async function markGiven(x) {   // a sentence that states given numbers, off the list: a line in the study's report/given-<paper>.txt
	const d = S.study.data, line = x.sentence.split(/\s+/).join(" ");
	try {
		await S.study.src.update(d.given_file, (old) => (old ?? "# Sentences that state given numbers (a design input, a label, a threshold), not results.\n# step3_outputs/sources.py leaves them off the list of numbers with no source; editing one puts it back.\n") + line + "\n",
			`Mark as given: ${x.file}:${x.line}`);
		d.unsourced = d.unsourced.filter((y) => y !== x);
		(d.given ??= []).push(x);
		drawStudyPanel();
		toast("Marked as given");
	} catch (e) { toast(e.message, 5000); }
}

function drawStudyPanel() {
	const d = S.study.data, checks = studyChecks();
	const tab = (id, label) => el("button", { class: "ptab" + (R.tab === id ? " on" : ""), onclick: () => { R.tab = id; drawStudyPanel(); } }, label);
	// with a Review tab there are five: the others show their count only while open, so the row fits
	const counted = (id, name, n) => tab(id, S.study.review && R.tab !== id ? name : `${name} · ${n}`);
	let body;
	if (R.tab === "facts") body = Object.keys(d.facts).length
		? [el("input", { type: "search", class: "pfind", placeholder: "Filter by name or value", "aria-label": "Filter facts", value: R.fq || "", oninput: (e) => filterFacts(e.target.value) }),
			...factOrder().map((name) => { const c = factCard(name); c.hidden = !factMatch(name, R.fq); return c; })]
		: el("p", { class: "empty" }, "No facts yet: a number from the study is \\fact{name}, computed in step3_outputs/facts.py.");
	else if (R.tab === "edits" && S.study.edits) body = editsPanel();
	else if (R.tab === "review" && S.study.review) body = reviewPanel();
	else if (R.tab === "claims") body = d.claims.length ? d.claims.map(claimUseCard) : el("p", { class: "empty" }, "No claims yet: a sentence that rests on a passage of a paper carries \\claim{Key/id}.");
	else {
		const item = (p) => el("li", { class: p.ref ? "go" : "", onclick: p.ref ? () => pick("claim", p.ref, true) : null }, p.text);
		body = el("div", { class: "checks" },
			el("h3", {}, checks.problems.length ? `${checks.problems.length} problem${checks.problems.length === 1 ? "" : "s"}` : "No problems"),
			checks.problems.length ? el("ul", { class: "bad" }, ...checks.problems.map(item))
				: el("p", { class: "muted" }, "Every fact is defined and used, and every claim names an annotation that is not disputed and agrees with its sentence."),
			checks.unchecked ? el("p", { class: "muted" }, `${checks.unchecked} claimed passage${checks.unchecked === 1 ? " is" : "s are"} not yet marked verified: open each, read it, and mark it.`) : null,
			el("h3", {}, `${d.unsourced.length} sentence${d.unsourced.length === 1 ? "" : "s"} with a number and no source`),
			el("p", { class: "muted" }, "No \\fact, \\claim or \\cite in them. A typed result could go stale: make it a fact. A number that is given (a design input, a label, a threshold) can be marked so, and leaves this list.",
				" Tap a sentence to find it in the draft."),
			el("ul", { class: "loose" }, ...d.unsourced.map((x) => el("li", {}, ghLine(`${x.file}:${x.line}`), " ",
				el("span", { class: "go", title: "Find it in the draft", onclick: () => findSentence(x.sentence) }, texText(x.sentence)),
				S.study.canEdit && d.given_file ? [" ", el("button", { class: "btn mini", title: `Add it to ${d.given_file}`, onclick: () => markGiven(x) }, "given")] : null))),
			d.given?.length ? el("details", {}, el("summary", {}, `${d.given.length} marked as given`),
				el("ul", { class: "loose" }, ...d.given.map((x) => el("li", {}, ghLine(`${x.file}:${x.line}`), " ", texText(x.sentence))))) : null,
			// a citation with no \claim: the reader cannot follow it to the passage it rests on (books and unpublished work excepted)
			d.unclaimed ? [el("h3", {}, `${d.unclaimed.reduce((n, x) => n + x.keys.length, 0)} citation${d.unclaimed.reduce((n, x) => n + x.keys.length, 0) === 1 ? "" : "s"} with no claim`),
				el("p", { class: "muted" }, "A citation that names no passage. A \\claim{Key/id} in its place points at the passage of the paper it rests on. Tap a sentence to find it in the draft."),
				el("ul", { class: "loose" }, ...d.unclaimed.map((x) => el("li", {}, ghLine(`${x.file}:${x.line}`), " ", el("b", {}, x.keys.join(", ")), " ",
					el("span", { class: "go", title: "Find it in the draft", onclick: () => findSentence(x.sentence) }, texText(x.sentence)))))] : null);
	}
	const rvTab = S.study.review ? el("button", { class: "ptab" + (R.tab === "review" ? " on" : ""), onclick: () => goReview(reviewItem()?.id) }, `Review · ${openCount()}`) : null;
	fillPanel(el("div", { class: "ptabs" }, counted("facts", "Facts", Object.keys(d.facts).length), counted("claims", "Claims", d.claims.length),
		tab("checks", checks.problems.length ? `Checks · ${checks.problems.length} ✗` : "Checks ✓"),
		S.study.edits ? counted("edits", "Edits", S.study.edits.edits.length) : null, rvTab, el("span", { class: "grow" }),
		small() ? btn("close", "Close", () => togglePanel(false)) : null), body);
	drawReviewMarks();
}

// ---- live: what others change, seen without reloading ---------------------------------------
// GitHub sends a page nothing, so an open page asks every few seconds whether a branch has moved. An
// unchanged branch answers 304, which costs nothing against the rate limit; when it has moved, the
// files that changed are read again and the view redrawn. A paper with an edit of this page's still
// being saved is left alone: its own save brings it up to date.

const LIVE_MS = 8000;
const heads = {};   // "repo@branch" -> { sha, etag }
async function moved(src) {   // the files a branch changed since last asked, or null
	const k = `${src.repo}@${src.branch}`, h = (heads[k] ??= {});
	const r = await src.req(`commits/${src.branch}`, { cache: "no-store", headers: { Accept: "application/vnd.github.sha", ...(h.etag ? { "If-None-Match": h.etag } : {}) } });
	if (r.status === 304 || !r.ok) return null;
	h.etag = r.headers.get("ETag");
	const sha = (await r.text()).trim(), before = h.sha;
	h.sha = sha;
	if (!before || before === sha) return null;
	const c = await src.req(`compare/${before}...${sha}`);
	return c.ok ? ((await c.json()).files || []).map((f) => f.filename) : ["*"];
}

async function followStore() {
	const files = await moved(S.src);
	if (!files) return;
	const all = files.includes("*");
	if (all || files.includes("references.bib")) {
		S.papers = parseBib((await S.src.text("references.bib")) || "");
		S.byKey = Object.fromEntries(S.papers.map((p) => [p.key, p]));
	}
	const keys = all ? S.annotated : files.flatMap((f) => (/^annotations\/(.+)\.json$/.exec(f) || []).slice(1));
	let changed = false;
	for (const key of keys) {
		const q = pending[key];
		if (q && (q.saving || q.patches.size)) continue;
		const text = await S.src.text(`annotations/${key}.json`);
		S.notes[key] = text ? JSON.parse(text).annotations : [];
		if (text && !S.annotated.includes(key)) S.annotated.push(key);
		changed = true;
	}
	if (!changed && !files.includes("references.bib")) return;
	if (R?.study) { drawStudyPanel(); drawLinks(); }
	else if (R) refreshReader();
	else {   // the library or the claims page, where it was, the search box as it was
		const y = scrollY, at = document.activeElement, q = at?.matches?.(".search input") ? [at.selectionStart, at.selectionEnd] : null;
		await route();
		const box = $(".search input");
		if (q && box) { box.focus({ preventScroll: true }); box.setSelectionRange(...q); }
		else if (box && document.activeElement === box) box.blur();
		scrollTo(0, y);
	}
}

async function followStudy() {
	const st = S.study;
	if (!st?.data) return;
	const files = await moved(st.src);
	if (files && (files.includes("*") || files.includes(`report/sources-${st.paper}.json`))) {
		st.data = JSON.parse(await st.src.text(`report/sources-${st.paper}.json`));
		st.bySlug = Object.fromEntries(Object.entries(st.data.facts).map(([name, f]) => [f.slug, name]));
		if (R?.study) drawStudyPanel();
	}
	if (files && (files.includes("*") || files.includes(reviewFile("items")) || files.includes(reviewFile("decisions")))) {
		await loadReview().catch((e) => toast(e.message, 8000));   // follow() is quiet about a missed beat; a bad file is not one
		if (R?.study) { await placeReview(); drawStudyPanel(); drawLinks(); }
	}
	const drafts = await moved(st.drafts);
	if (drafts && (drafts.includes("*") || drafts.includes(st.data.draft)) && R?.study && R === S.studyR) {   // a new draft: open it where the reader was
		const y = scrollY;
		st.keep = { tab: R.tab, panel: R.panel };
		S.studyR = null;
		await studyView(null, null);
		st.keep = null;
		scrollTo(0, y);
		toast("The draft was rebuilt");
	}
}

async function follow() {
	if (document.visibilityState === "visible" && S.src instanceof GitHubSource && S.loaded !== false) {
		try { await followStore(); await followStudy(); } catch {}   // a missed beat is caught up on the next
	}
	clearTimeout(follow.t);
	follow.t = setTimeout(follow, LIVE_MS);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") follow(); });

// ---- wiring -------------------------------------------------------------------------------

async function route() {
	$("#pop").hidden = true;
	$("#backto")?.remove();
	if (S.boxing) setBoxing(false);
	if (R?.study) R.y = scrollY;
	const [, a, b, c] = location.hash.replace(/^#/, "").split("/");
	try {
		if (S.study && (!a || a === "fact" || a === "claim")) return await studyView(a ? a : null, a === "fact" ? decodeURIComponent(b) : a === "claim" ? `${decodeURIComponent(b)}/${c}` : null);
		if (!a || a === "library") { leaveReader(); R = null; return libraryView(); }
		if (a === "claims") { leaveReader(); R = null; return await claimsView(); }
		return await readerView(decodeURIComponent(a), b, c);
	} catch (e) { $("#main").replaceChildren(el("div", { class: "wrap" }, el("p", {}, "Could not open this: " + e.message), el("a", { href: "#/" }, "Back to the library"))); }
}

async function start() {
	auth.takeFromFragment();
	if (params.get("repo")) store.set("ps.repo", params.get("repo"));
	if (params.has("demo")) {
		S.src = new StaticSource(CFG.demo || "demo/");
		if (params.get("study")) S.study = { repo: "demo", src: S.src, drafts: S.src };   // ?demo&study=demo: the demo manuscript
	} else {
		if (!auth.token) return signinView();
		S.src = new GitHubSource(store.get("ps.repo") || CFG.repo, CFG.branch);
		const study = params.get("study");
		if (study) S.study = { repo: study, src: new GitHubSource(study, "main"), drafts: new GitHubSource(study, "drafts") };
	}
	try { S.me = await S.src.user(); await loadStore(); }
	catch (e) { if (/sign/.test(e.message)) auth.clear(); return signinView(e.message); }
	await route();
	follow();
}

addEventListener("hashchange", route);
document.addEventListener("selectionchange", () => { clearTimeout(placePop.t); placePop.t = setTimeout(placePop, 180); });
addEventListener("keydown", (e) => {
	if (e.target.closest?.("input, textarea, select, dialog")) return;
	if (!R) {   // the library and the claims page: / goes to the search
		const q = e.key === "/" && $(".search input");
		if (q) { e.preventDefault(); q.focus(); }
		return;
	}
	if (!e.ctrlKey && !e.metaKey && !e.altKey) {
		if (e.key === "+" || e.key === "=") zoom(1.15);
		else if (e.key === "-") zoom(1 / 1.15);
		else if (e.key === "0") fitToggle();
	}
	if ((e.key === "b" || e.key === "B") && S.src.canEdit && !R.study) setBoxing(!S.boxing);
	if (e.key === "Escape") { setBoxing(false); $("#pop").hidden = true; }
	if ((e.ctrlKey || e.metaKey) && e.key === "f" && R.find) { e.preventDefault(); R.find.input.closest(".findbox").hidden = false; R.find.input.focus(); }
});
let lastW = innerWidth;
let resizeT = 0;   // a new width (a window resized, a phone turned): the pages follow it, at the same place in the paper
addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => { if (R?.pages?.length && innerWidth !== lastW) { lastW = innerWidth; rescaleAt(anchorAt(viewMid(), 70), true); } }, 200); });
start();
