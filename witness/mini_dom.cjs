"use strict";
// Only the app's single-select, click and CSV paths. No rendering or native save.
module.exports = function dom() {
  const downloads = [], blobs = new Map();
  let serial = 0;
  class Blob {
    constructor(parts, {type = ""} = {}) { this.body = parts.join(""); this.type = type; }
    async text() { return this.body; }
  }
  const URL = {
    createObjectURL(blob) { const key = "blob:mock/" + ++serial; blobs.set(key, blob); return key; },
    revokeObjectURL(key) { blobs.delete(key); }
  };
  class Element {
    constructor(tag) {
      this.tagName = tag.toUpperCase();
      this.nodes = []; this.style = {}; this.files = [];
      this.hidden = this.disabled = false;
    }
    get children() { return this.nodes.filter(n => n instanceof Element); }
    get firstChild() { return this.nodes[0] ?? null; }
    get options() { return this.children.filter(n => n.tagName === "OPTION"); }
    get selectedIndex() { return this.options.indexOf(this.choice); }
    set selectedIndex(i) { this.choice = this.options[i]; }
    get value() {
      if (this.tagName === "SELECT") return this.choice?.value ?? "";
      return this.input ?? (this.tagName === "OPTION" ? this.textContent : "");
    }
    set value(v) {
      if (this.tagName === "SELECT") this.choice = this.options.find(n => n.value === String(v));
      else this.input = String(v);
    }
    get textContent() { return this.nodes.map(n => n.textContent ?? n).join(""); }
    set textContent(t) { this.replaceChildren(String(t ?? "")); }
    replaceChildren(...nodes) {
      for (const n of this.children) n.parentNode = null;
      this.nodes = []; this.choice = undefined; this.append(...nodes);
    }
    append(...nodes) {
      for (const n of nodes) {
        if (n instanceof Element) { n.remove(); n.parentNode = this; }
        this.nodes.push(n);
      }
      if (nodes.length && this.tagName === "SELECT") this.choice ??= this.options.find(n => !n.disabled);
    }
    remove() {
      const p = this.parentNode;
      if (!p) return;
      p.nodes.splice(p.nodes.indexOf(this), 1); this.parentNode = null;
      if (p.choice === this) p.choice = p.options.find(n => !n.disabled);
    }
    querySelectorAll(selector) {
      if (selector === ".trio > div") return this.firstChild.children.filter(e => e.tagName === "DIV");
      if (selector !== "a[download]") throw Error("Unsupported fixture selector");
      return this.children.flatMap(n => n.tagName === "A" && n.download ? [n] : n.querySelectorAll(selector));
    }
    setAttribute(key, v) { this[key] = String(v); }
    getContext() { return {createImageData:(w,h) => ({data:new Uint8ClampedArray(4*w*h)}), putImageData(){}}; }
    click() {
      if (this.disabled) return;
      if (this.tagName !== "A") return this.onclick?.({type:"click", target:this, currentTarget:this});
      const blob = blobs.get(this.href);
      if (!blob) throw Error("Missing fixture blob");
      downloads.push({name:this.download, text:blob.body, type:blob.type});
    }
  }
  const document = {head:new Element("head"), body:new Element("body"), createElement:t => new Element(t)};
  const window = {document, Blob, URL, AbortController, navigator:{gpu:{}}, performance:{now:() => 0},
    setTimeout:fn => queueMicrotask(fn), fetch:() => { throw Error("No fixture network"); }};
  window.window = window;
  return {document, window, downloads, Blob, URL};
};
