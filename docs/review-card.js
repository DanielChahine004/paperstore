/* review-card.js
 * review-card version: 1.0.0
 *
 * One review card: an item's boxes in full, Before and After with word marks, a tap on a box to
 * write in it, the buttons, the dots and the steps. One file: the styles are in it.
 *
 * Display and input only. The card fetches nothing, posts nothing and stores nothing; it knows
 * no file, server or person. The host passes the data in and gets every choice through the
 * functions it gave. No outside font, image or script; every style sits under the class "rv".
 *
 *   <script src="review-card.js"></script>            (or, from a module: import "./review-card.js")
 *   const card = ReviewCard.create({ on: { go, decide, edit, ask, say, change } });
 *   host.append(card.el);
 *   card.update(view);        // again on every redraw: the same data touches nothing
 *
 * The functions (each optional; id is the current item's):
 *   go(id)                 a dot or a step was tapped: the host makes that item current and updates
 *   decide(id, action)     a button with no note was tapped
 *   edit(id, texts)        Save on the boxes written in: { key: text } for every box the item lets
 *                          the person write in, changed or not, trimmed; an empty text is passed on
 *   ask(id, note, action)  Save on a button's note (ask for a change, a comment)
 *   say(text)              a short message for the person ("A comment needs a note"); without it
 *                          the card shows the message above its buttons
 *   change()               the person began or left writing; card.mode(id) says which: "boxes",
 *                          "note" or "". Only a host that shapes an item by it needs this.
 * decide, edit and ask may return a promise: the buttons wait for it. What was typed is dropped
 * when the function is done, and kept when it returns false or its promise rejects.
 *
 * The view (plain data, so the card can tell when nothing changed):
 *   steps    [{ id, title, state }]   the dots; state: "" | "approve" | "decline" | "comment" |
 *                                     "change" | "edit"
 *   current  id of the item shown
 *   of       text in place of "2 of 5" (optional)
 *   busy     true while the host saves: the buttons wait
 *   item     { id,
 *              head: { name, rest: [text], tag },  hue (a colour: a bar beside the head),  title,
 *              warnTop, warn                       lines of warning above and below the head
 *              parts: [part],
 *              state                               a line above the buttons ("Approved")
 *              done                                text: the item is closed, no buttons
 *              readonly                            true: no buttons, nothing to write in
 *              actions: [{ id, label, tone: "ok" | "primary" | "", disabled, title,
 *                          note: { value, placeholder, field, needs } }],   note: the button asks for one
 *              save, cancel }                      labels of the two buttons while writing
 *   part     { label,
 *              text: "words" | [[kind, words]]     kind "" | "ins" | "del": the word marks
 *              says: [{ by, text }]                or messages, each under its writer's name
 *              list: [text]                        or numbered lines
 *              none                                shown in place of an empty text
 *              footer                              a line under the text that cannot be edited
 *              mono, tone: "before" | "after"      code type; a coloured top edge
 *              edit: { key, value, tap, heading, field, prompt, placeholder } }
 *                 the box can be written in: value is the text the box to type in starts from,
 *                 tap names the box for a screen reader, heading labels it while written in, field
 *                 names the box to type in, prompt invites ("Tap to reply") while the text is empty
 *   or       { row: [part, part], stack }          side by side; stack: one under another when narrow
 *   or       { fold: "label", parts: [part] }      behind one tap
 *
 * Colours: the custom properties --rv-* on .rv (see the first rule of the styles); a host sets
 * them on .rv to match its page. The card takes its type from the page around it.
 * Height: .rv fills a column flex box and scrolls its middle; in any other box it grows.
 *
 * card.writing() says whether any item, shown or not, still holds what the person is writing.
 * ReviewCard.wordDiff(a, b) gives [[kind, words]] of b against a; ReviewCard.side(segs, "before" |
 * "after") keeps one side of them; ReviewCard.css is the style text.
 */
(function (root) {
"use strict";
const VERSION = "1.0.0";

const CSS = `
:where(.rv) { --rv-ink: #1c1c1a; --rv-muted: #6d6c66; --rv-line: #e5e3dc; --rv-surface: #ffffff; --rv-sunk: #f2f1ec;
	--rv-accent: #3554d1; --rv-accent-ink: #ffffff; --rv-accent-soft: #e8ecfb; --rv-ok: #1d8a52; --rv-ok-soft: rgba(30, 160, 90, .28);
	--rv-bad: #c53b32; --rv-bad-soft: rgba(220, 60, 50, .28); --rv-text-font: inherit; --rv-hue: var(--rv-accent); }
@media (prefers-color-scheme: dark) {
	:where(.rv) { --rv-ink: #ecebe6; --rv-muted: #a3a29b; --rv-line: #34342f; --rv-surface: #1f1f1d; --rv-sunk: #2a2a27;
		--rv-accent: #8aa2ff; --rv-accent-ink: #10131f; --rv-accent-soft: #252c48; --rv-ok-soft: rgba(60, 200, 120, .30); --rv-bad-soft: rgba(240, 90, 80, .32); }
}
.rv { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 6px; color: var(--rv-ink); }
.rv, .rv * { box-sizing: border-box; }
.rv p { margin: 0; }
.rv button { font: inherit; color: inherit; background: none; border: 0; border-radius: 0; margin: 0; padding: 0; min-height: 0; box-shadow: none; text-transform: none; cursor: pointer; }
.rv textarea { font: inherit; color: var(--rv-ink); background: var(--rv-surface); border: 1px solid var(--rv-line); border-radius: 8px; padding: 8px 10px; width: 100%; }
.rv textarea:focus { outline: 2px solid var(--rv-accent-soft); border-color: var(--rv-accent); }
.rv .rv-hd { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; color: var(--rv-muted); }
.rv .rv-hd b { color: var(--rv-ink); font-weight: 600; }
.rv .rv-hd.rv-hued { border-left: 3px solid var(--rv-hue); padding-left: 8px; }
.rv .rv-title { font-size: 18px; line-height: 1.25; font-weight: 650; overflow-wrap: anywhere; }
.rv .rv-warn { font-size: 12.5px; color: var(--rv-bad); }
.rv .rv-mid { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
.rv .rv-part { display: flex; flex-direction: column; flex: none; min-width: 0; }
.rv .rv-lbl { font-size: 11px; font-weight: 650; letter-spacing: .04em; text-transform: uppercase; color: var(--rv-muted); }
.rv .rv-box { flex: none; border: 1px solid var(--rv-line); border-radius: 8px; padding: 5px 9px;
	font-size: 14px; line-height: 1.45; font-family: var(--rv-text-font); background: var(--rv-surface); overflow-wrap: anywhere; white-space: pre-wrap; }
.rv .rv-box ol { margin: 0; padding-left: 18px; white-space: normal; }
.rv .rv-box.rv-mono { font: 12px/1.5 ui-monospace, Consolas, monospace; }
.rv .rv-box.rv-before { border-top: 3px solid var(--rv-bad); }
.rv .rv-box.rv-after { border-top: 3px solid var(--rv-ok); }
.rv .rv-foot { display: block; margin-top: 8px; font-size: 12.5px; color: var(--rv-muted); }
.rv .rv-write .rv-foot { margin-top: 4px; }
.rv .rv-del { background: var(--rv-bad-soft); text-decoration: line-through; border-radius: 2px; }
.rv .rv-ins { background: var(--rv-ok-soft); border-radius: 2px; }
.rv .rv-rowbox { flex: none; container-type: inline-size; }
.rv .rv-row { flex: none; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.rv .rv-row .rv-box { flex: 1; }
.rv .rv-row.rv-stack { grid-template-columns: 1fr; }
@container (min-width: 700px) { .rv .rv-row.rv-stack { grid-template-columns: 1fr 1fr; } }
.rv .rv-fold { flex: none; border: 1px solid var(--rv-line); border-radius: 8px; background: var(--rv-surface); }
.rv .rv-fold summary { padding: 8px 10px; color: var(--rv-accent); cursor: pointer; }
.rv .rv-folded { display: flex; flex-direction: column; gap: 6px; padding: 0 8px 8px; }
.rv .rv-state { font-size: 12.5px; color: var(--rv-muted); max-height: 3em; overflow: auto; overflow-wrap: anywhere; }
.rv .rv-state:empty { display: none; }
.rv .rv-done { text-align: center; padding: 4px 0; font-weight: 600; }
.rv .rv-btn { display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 8px; color: var(--rv-muted); white-space: nowrap; }
.rv .rv-btn:hover { background: var(--rv-sunk); color: var(--rv-ink); }
.rv .rv-btn.rv-primary { background: var(--rv-accent); color: var(--rv-accent-ink); }
.rv .rv-btn.rv-primary:hover { filter: brightness(1.08); }
.rv .rv-btn:focus-visible { outline: 2px solid var(--rv-accent); outline-offset: 1px; }
.rv .rv-acts { display: flex; gap: 6px; margin-top: 4px; }
.rv .rv-acts .rv-btn { flex: 1; justify-content: center; padding: 9px 4px; border: 1px solid var(--rv-line); font-weight: 550; }
.rv .rv-acts .rv-btn:disabled { opacity: .45; cursor: default; }
.rv .rv-acts .rv-ok { background: var(--rv-ok); border-color: var(--rv-ok); color: #fff; }
.rv .rv-acts .rv-ok:hover { background: var(--rv-ok); color: #fff; filter: brightness(1.08); }
.rv .rv-write textarea { display: block; resize: none; font-size: 16px; }
.rv .rv-box.rv-can { cursor: text; border-style: dashed; }
.rv .rv-box.rv-before.rv-can, .rv .rv-box.rv-after.rv-can { border-top-style: solid; }
.rv .rv-box.rv-none { color: var(--rv-muted); }
.rv .rv-nav { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--rv-muted); }
.rv .rv-step { font-size: 18px; padding: 0 6px; }
.rv .rv-step:disabled { opacity: .3; cursor: default; }
.rv .rv-dots { flex: 1; display: flex; flex-wrap: wrap; justify-content: center; max-height: 44px; overflow-y: auto; }
.rv .rv-dot { width: 9px; height: 11px; display: grid; place-items: center; }
.rv .rv-dot::before { content: ""; width: 5px; height: 5px; border-radius: 50%; background: var(--rv-line); }
.rv .rv-dot.approve::before { background: var(--rv-ok); }
.rv .rv-dot.decline::before { background: var(--rv-bad); }
.rv .rv-dot.comment::before, .rv .rv-dot.change::before { background: var(--rv-accent); }
.rv .rv-dot.edit::before { background: var(--rv-ok); box-shadow: 0 0 0 1.5px var(--rv-accent); }
.rv .rv-dot.cur::before { background: var(--rv-ink); width: 7px; height: 7px; }
.rv .rv-of { white-space: nowrap; font-variant-numeric: tabular-nums; }
`;

function h(tag, attrs, ...kids) {
	const e = document.createElement(tag);
	for (const [k, v] of Object.entries(attrs || {})) {
		if (v === undefined || v === null || v === false) continue;
		if (k === "class") e.className = v;
		else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
		else e.setAttribute(k, v === true ? "" : v);
	}
	for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) e.append(k);
	return e;
}

// b set against a, word by word: [kind, text] segments (longest common run of words)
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
function side(segs, which) {   // Before drops the insertions, After the deletions
	if (which !== "before" && which !== "after") throw new Error(`ReviewCard.side: "${which}" is neither "before" nor "after"`);
	return segs.filter(([k]) => k !== (which === "before" ? "ins" : "del"));
}
const plain = (t) => (typeof t === "string" ? t : Array.isArray(t) ? t.map(([, s]) => s).join("") : "");

function addStyles(doc) {
	if (doc.getElementById("rv-card-styles")) return;
	const s = doc.createElement("style");
	s.id = "rv-card-styles";
	s.textContent = CSS;
	doc.head.append(s);
}

function create(opts = {}) {
	const on = opts.on || {};
	addStyles(document);
	const mid = h("div", { class: "rv-mid" });
	const el = h("div", { class: "rv" }, mid);
	// drafts: item id -> { boxes: { key: textarea }, which } while boxes are written in, or { note: textarea, action } for a button's note
	const S = { view: null, item: undefined, sig: {}, slots: { mid }, drafts: new Map(), pending: 0, midY: 0, want: null, sel: null, flash: "", open: new Set() };
	const ORDER = ["warnTop", "hd", "title", "warn", "mid", "acts", "nav"];

	mid.addEventListener("scroll", () => { if (el.isConnected) S.midY = mid.scrollTop; });
	el.addEventListener("focusin", (e) => { if (e.target.tagName === "TEXTAREA") { S.want = e.target; S.sel = null; } });
	el.addEventListener("focusout", (e) => {
		const t = e.target;
		if (t !== S.want) return;
		S.sel = [t.selectionStart, t.selectionEnd];
		// the person left the box, or a redraw took it off the page for a moment? A redraw has given the focus back
		// (settle) before this runs; a box still without it was left.
		setTimeout(() => { if (S.want === t && document.activeElement !== t && document.hasFocus()) S.want = null; });
	});
	// a tap on a control leaves the box at once: the host may redraw before the line above has run
	el.addEventListener("click", (e) => { if (e.target.closest("button, summary, [role=button]")) S.want = null; }, true);
	el.addEventListener("input", () => { if (S.flash) { S.flash = ""; draw(); } });

	function place(name, node) {
		const old = S.slots[name] || null;
		node = node || null;
		if (old === node) return;
		if (old && node) old.replaceWith(node);
		else if (old) old.remove();
		else {
			const after = ORDER.slice(ORDER.indexOf(name) + 1).map((n) => S.slots[n]).find(Boolean);
			if (after) after.before(node); else el.append(node);
		}
		S.slots[name] = node;
	}
	function zone(name, sig, build) {   // a part of the card is built again only when its data changed
		if (S.sig[name] === sig) return;
		S.sig[name] = sig;
		place(name, build());
	}

	const item = () => S.view?.item || null;
	const draftOf = (x) => (x ? S.drafts.get(x.id) : null);
	const busy = () => !!(S.view?.busy || S.pending);
	const editable = (parts, out = []) => {
		for (const p of parts || []) {
			if (p.row) editable(p.row, out);
			else if (p.fold != null) editable(p.parts, out);
			else if (p.edit) out.push(p);
		}
		return out;
	};
	function textarea(label, value, rows, placeholder) {
		const ta = h("textarea", { rows, "aria-label": label || null, placeholder: placeholder || null });
		ta.value = value ?? "";
		return ta;
	}
	function say(text) {
		if (on.say) on.say(text);
		else { S.flash = text; draw(); }
	}
	function changed() {   // the card drew its own new state (a box opened, a note begun or left); a host that shapes the item by it hears of it
		draw();
		if (on.change) on.change();
	}
	function drop(id) {
		const d = S.drafts.get(id);
		if (d && [d.note, ...Object.values(d.boxes || {})].includes(S.want)) S.want = null;
		S.drafts.delete(id);
	}
	// the host's function runs; the buttons wait for its promise; what was typed goes unless it says false
	function run(id, fn, drops) {
		S.flash = "";
		const end = (ok) => { if (ok && drops && S.drafts.has(id)) { drop(id); changed(); } else draw(); };
		const r = fn ? fn() : undefined;
		if (r && typeof r.then === "function") {
			S.pending++;
			draw();
			r.then((v) => { S.pending--; end(v !== false); }, (e) => { S.pending--; end(false); throw e; });
		} else end(r !== false);
	}

	function write(x, key) {   // a tap on a box: it becomes the place to type, starting from what it offers
		let d = S.drafts.get(x.id);
		if (!d?.boxes) { d = { boxes: {} }; S.drafts.set(x.id, d); }
		for (const p of editable(x.parts)) d.boxes[p.edit.key] ??= textarea(p.edit.field || p.edit.heading || p.label, p.edit.value, 5, p.edit.placeholder);
		d.which = key;
		S.flash = "";
		changed();
		keepPlace();
		d.boxes[key].focus();
		S.midY = mid.scrollTop;   // the focus may have scrolled the box into view: that is where the middle now is
	}

	function content(p) {
		if (p.says) return p.says.map((m) => h("p", {}, h("b", {}, m.by + " "), m.text));
		if (p.list) return h("ol", {}, p.list.map((t) => h("li", {}, t)));
		if (Array.isArray(p.text)) return p.text.map(([k, t]) => (k ? h("span", { class: "rv-" + k }, t) : t));
		return p.text ?? "";
	}
	function part(x, p, d, writes) {
		if (p.row) {
			const row = h("div", { class: "rv-row" + (p.stack ? " rv-stack" : "") }, p.row.map((q) => part(x, q, d, writes)));
			return p.stack ? h("div", { class: "rv-rowbox" }, row) : row;
		}
		if (p.fold != null) {
			const key = x.id + "\n" + p.fold;
			const fold = h("details", { class: "rv-fold", open: S.open.has(key), ontoggle: (e) => S.open[e.target.open ? "add" : "delete"](key) },
				h("summary", {}, p.fold), h("div", { class: "rv-folded" }, (p.parts || []).map((q) => part(x, q, d, writes))));
			fold.rvKey = key;
			return fold;
		}
		const ed = writes && p.edit ? p.edit : null, boxes = d?.boxes || null, label = (t) => (t ? h("p", { class: "rv-lbl" }, t) : null);
		if (ed && boxes && d.which === ed.key && boxes[ed.key])
			return h("div", { class: "rv-part rv-write" }, label(ed.heading || p.label), boxes[ed.key], p.footer ? h("p", { class: "rv-foot" }, p.footer) : null);
		const typed = ed && boxes?.[ed.key] ? boxes[ed.key].value : null;   // the other box keeps what was typed in it
		const blank = !p.says && !p.list && !(typed != null ? typed : plain(p.text)).trim();
		const prompt = blank && ed?.prompt ? ed.prompt : "", none = blank && !prompt && p.none ? p.none : "";   // an empty text says so, not an empty box
		const box = h("div", { class: "rv-box" + (ed ? " rv-can" : "") + (prompt || none ? " rv-none" : "") + (p.mono ? " rv-mono" : "") + (p.tone === "before" || p.tone === "after" ? " rv-" + p.tone : ""),
			role: ed ? "button" : null, "aria-label": ed ? ed.tap || p.label : null, onclick: ed ? () => write(x, ed.key) : null },
			prompt || none || (typed != null ? typed : content(p)), p.footer ? h("span", { class: "rv-foot" }, p.footer) : null);
		return h("div", { class: "rv-part" }, label(ed && !prompt && p.label ? `${p.label} · tap to edit` : p.label), box);
	}

	function actions(x, d) {
		const wait = busy() || null;
		const btn = (label, cls, onclick, extra = {}) => h("button", { class: "rv-btn" + (cls ? " " + cls : ""), disabled: wait, onclick, ...extra }, label);
		const flash = S.flash ? h("p", { class: "rv-state" }, S.flash) : null;
		const cancel = btn(x.cancel || "Cancel", "", () => { drop(x.id); S.flash = ""; changed(); });
		const save = (go) => btn(wait ? "Saving…" : x.save || "Save", "rv-primary", go);
		if (x.done) return h("div", { class: "rv-done" }, h("p", { class: "rv-state" }, x.state || ""), h("p", {}, x.done));
		if (x.readonly) return h("p", { class: "rv-state" }, x.state || "");
		if (d?.boxes) {   // the boxes above hold what is typed
			const acts = h("div", { class: "rv-acts" }, cancel, save(() => {
				const texts = {};
				for (const [k, ta] of Object.entries(d.boxes)) texts[k] = ta.value.trim();
				run(x.id, on.edit && (() => on.edit(x.id, texts)), true);
			}));
			return flash ? h("div", {}, flash, acts) : acts;
		}
		if (d?.note) return h("div", { class: "rv-write" }, flash, d.note, h("div", { class: "rv-acts" }, cancel, save(() => {
			const note = d.note.value.trim();
			if (!note) { say(d.action.note.needs || "A note is needed"); d.note.focus(); return; }
			run(x.id, on.ask && (() => on.ask(x.id, note, d.action.id)), true);
		})));
		return h("div", {}, h("p", { class: "rv-state" }, S.flash || (wait ? "Saving…" : x.state || "")),
			h("div", { class: "rv-acts" }, (x.actions || []).map((a) => btn(a.label, a.tone === "ok" ? "rv-ok" : a.tone === "primary" ? "rv-primary" : "", () => {
				if (!a.note) return run(x.id, on.decide && (() => on.decide(x.id, a.id)), false);
				const ta = textarea(a.note.field || a.note.placeholder || a.label, a.note.value, 3, a.note.placeholder);
				S.drafts.set(x.id, { note: ta, action: a });
				S.flash = "";
				changed();
				keepPlace();
				ta.focus();
				S.midY = mid.scrollTop;
			}, { disabled: wait || a.disabled || null, title: a.title || null }))));
	}

	function draw() {
		const v = S.view, x = item();
		if (!v) return;
		if (!x) {   // nothing to show: only the dots, if any
			for (const n of ["warnTop", "hd", "title", "warn", "acts"]) { place(n, null); delete S.sig[n]; }
			mid.replaceChildren();
			delete S.sig.mid;
		} else {
			if (S.item !== x.id) { S.item = x.id; S.midY = 0; S.flash = ""; }
			const d = draftOf(x), mode = d?.boxes ? "boxes:" + d.which : d?.note ? "note" : "";
			const writes = !x.readonly && !x.done && !d?.note;
			zone("warnTop", JSON.stringify(x.warnTop || ""), () => (x.warnTop ? h("p", { class: "rv-warn" }, x.warnTop) : null));
			zone("hd", JSON.stringify([x.head || null, x.hue || ""]), () => {
				if (!x.head) return null;
				const hd = h("div", { class: "rv-hd" + (x.hue ? " rv-hued" : "") },
					h("span", {}, h("b", {}, x.head.name || ""), (x.head.rest || []).filter(Boolean).map((t) => ` · ${t}`)), h("span", {}, x.head.tag || ""));
				if (x.hue) hd.style.setProperty("--rv-hue", x.hue);
				return hd;
			});
			zone("title", JSON.stringify(x.title || ""), () => (x.title ? h("p", { class: "rv-title" }, x.title) : null));
			zone("warn", JSON.stringify(x.warn || ""), () => (x.warn ? h("p", { class: "rv-warn" }, x.warn) : null));
			const midSig = JSON.stringify([x.id, x.parts || [], writes, mode]);
			if (S.sig.mid !== midSig) {
				S.sig.mid = midSig;
				for (const f of mid.querySelectorAll("details")) S.open[f.open ? "add" : "delete"](f.rvKey);   // a fold opened a moment ago stays open
				mid.replaceChildren(...(x.parts || []).map((p) => part(x, p, d, writes)));
				if (el.isConnected) mid.scrollTop = S.midY;
			}
			zone("acts", JSON.stringify([x.id, x.state || "", x.done || "", !!x.readonly, x.actions || [], x.save || "", x.cancel || "", busy(), mode, S.flash]), () => actions(x, d));
		}
		const steps = v.steps || [], k = steps.findIndex((y) => y.id === v.current);
		zone("nav", JSON.stringify([steps, v.current ?? null, v.of || ""]), () => {
			if (!steps.length) return null;
			const go = (id) => on.go && on.go(id);
			const step = (by, label, name) => h("button", { class: "rv-step", "aria-label": name, disabled: !steps[k + by] || k < 0 || null, onclick: () => go(steps[k + by].id) }, label);
			return h("div", { class: "rv-nav" }, step(-1, "‹", "Previous item"),
				h("div", { class: "rv-dots" }, steps.map((y, i) => h("button", { class: `rv-dot ${y.state || ""}${i === k ? " cur" : ""}`, "aria-label": `Item ${i + 1}: ${y.title || ""}`, onclick: () => go(y.id) }))),
				h("span", { class: "rv-of" }, v.of || `${k + 1} of ${steps.length}`), step(1, "›", "Next item"));
		});
	}

	// a host that moves the card sends the middle to the top: back to where it was (before a focus() scrolls from there)
	function keepPlace() {
		if (mid.scrollTop !== S.midY) mid.scrollTop = S.midY;
	}

	// After a host moved the card (a whole redraw takes it off the page and puts it back), the middle is
	// where it was and the box being typed in has the focus and the caret again.
	function settle() {
		if (!el.isConnected) return;
		keepPlace();
		const t = S.want, at = document.activeElement;
		if (t && t.isConnected && at !== t && (!at || at === document.body)) {
			t.focus({ preventScroll: true });
			if (S.sel) t.setSelectionRange(S.sel[0], S.sel[1]);
		}
	}

	function update(view) {
		if (!view || typeof view !== "object") throw new Error("ReviewCard: update needs a view object");
		if (view.item && view.item.id == null) throw new Error("ReviewCard: the item has no id");
		if (el.isConnected) {   // where the person is now, read before anything moves
			// 0 is also what a box reads just after a host moved it: the scroll events say if the person went to the top
			if (mid.scrollTop > 0) S.midY = mid.scrollTop;
			const at = document.activeElement;
			if (at && at.tagName === "TEXTAREA" && el.contains(at)) { S.want = at; S.sel = [at.selectionStart, at.selectionEnd]; }
			else if (at && at !== document.body) S.want = null;   // the person is somewhere else
		}
		S.view = view;
		draw();
		queueMicrotask(settle);
	}

	const mode = (id) => { const d = S.drafts.get(id); return d?.boxes ? "boxes" : d?.note ? "note" : ""; };   // what the person is writing on an item
	const writing = () => S.drafts.size > 0;
	return { el, update, settle, mode, writing, version: VERSION };
}

root.ReviewCard = { version: VERSION, css: CSS, create, wordDiff, side };
})(globalThis);
