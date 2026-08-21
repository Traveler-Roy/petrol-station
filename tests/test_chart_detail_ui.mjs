import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(
  new URL("../src/petrol_station_app/static/app.js", import.meta.url),
  "utf8",
);

function functionSource(name) {
  const start = source.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `${name} must exist`);
  const next = source.indexOf("\nfunction ", start + 1);
  assert.notEqual(next, -1, `${name} must be followed by another function`);
  return source.slice(start, next);
}

class FakeClassList {
  constructor() {
    this.values = new Set();
  }
  add(...names) {
    names.forEach((name) => this.values.add(name));
  }
  remove(...names) {
    names.forEach((name) => this.values.delete(name));
  }
  contains(name) {
    return this.values.has(name);
  }
}

class FakeNode {
  constructor(name) {
    this.name = name;
    this.attributes = new Map();
    this.children = [];
    this.parentElement = null;
    this.classList = new FakeClassList();
    this.focused = false;
    this.panel = null;
  }
  appendChild(child) {
    child.parentElement = this;
    this.children.push(child);
    return child;
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }
  hasAttribute(name) {
    return this.attributes.has(name);
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  querySelectorAll(selector) {
    const all = [];
    const visit = (node) => {
      node.children.forEach((child) => {
        if (matches(child, selector)) all.push(child);
        visit(child);
      });
    };
    visit(this);
    return all;
  }
  closest(selector) {
    if (selector === '.chart-panel[data-chart-detail], [role="button"][data-chart-detail]') return this.panel;
    return null;
  }
  focus() {
    this.focused = true;
  }
}

function matches(node, selector) {
  if (selector === "[data-chart-detail-tabindex]") return node.hasAttribute("data-chart-detail-tabindex");
  return selector.split(",").some((part) => matchesSimple(node, part.trim()));
}

function matchesSimple(node, selector) {
  if (selector === "button" || selector === "input" || selector === "select" || selector === "textarea") return node.name === selector;
  if (selector === "[href]") return node.hasAttribute("href");
  if (selector === "[tabindex]") return node.hasAttribute("tabindex");
  return false;
}

function loadHelpers() {
  const context = {
    document: {
      activeElement: null,
      querySelector() {
        return null;
      },
    },
    Array,
  };
  vm.createContext(context);
  vm.runInContext(
    `${functionSource("setChartDetailBackgroundInert")}\n${functionSource("chartDetailFocusReturnTarget")}`,
    context,
  );
  return context;
}

function backgroundFixture() {
  const section = new FakeNode("section");
  const withoutTabindex = new FakeNode("button");
  const withTabindex = new FakeNode("button");
  withTabindex.setAttribute("tabindex", "0");
  section.appendChild(withoutTabindex);
  section.appendChild(withTabindex);
  return { section, withoutTabindex, withTabindex };
}

test("background inert snapshots survive repeated opens and restore original values", () => {
  const context = loadHelpers();
  const { section, withoutTabindex, withTabindex } = backgroundFixture();
  section.setAttribute("aria-hidden", "false");
  context.chartDetailBackgroundSections = () => [section];

  context.setChartDetailBackgroundInert(true);
  context.setChartDetailBackgroundInert(true);

  assert.equal(section.getAttribute("aria-hidden"), "true");
  assert.equal(section.getAttribute("data-chart-detail-aria-hidden"), "false");
  assert.equal(withoutTabindex.getAttribute("tabindex"), "-1");
  assert.equal(withoutTabindex.getAttribute("data-chart-detail-tabindex"), "__none__");
  assert.equal(withTabindex.getAttribute("tabindex"), "-1");
  assert.equal(withTabindex.getAttribute("data-chart-detail-tabindex"), "0");

  context.setChartDetailBackgroundInert(false);

  assert.equal(section.getAttribute("aria-hidden"), "false");
  assert.equal(section.hasAttribute("data-chart-detail-aria-hidden"), false);
  assert.equal(withoutTabindex.hasAttribute("tabindex"), false);
  assert.equal(withoutTabindex.hasAttribute("data-chart-detail-tabindex"), false);
  assert.equal(withTabindex.getAttribute("tabindex"), "0");
  assert.equal(withTabindex.hasAttribute("data-chart-detail-tabindex"), false);
});

test("background inert removes aria-hidden that was originally absent", () => {
  const context = loadHelpers();
  const { section, withoutTabindex } = backgroundFixture();
  context.chartDetailBackgroundSections = () => [section];

  context.setChartDetailBackgroundInert(true);
  assert.equal(section.getAttribute("data-chart-detail-aria-hidden"), "__none__");
  context.setChartDetailBackgroundInert(false);

  assert.equal(section.hasAttribute("aria-hidden"), false);
  assert.equal(withoutTabindex.hasAttribute("tabindex"), false);
});

test("focus return target prefers the stable chart panel over a redrawn trigger", () => {
  const context = loadHelpers();
  const active = new FakeNode("button");
  const trigger = new FakeNode("button");
  const panel = new FakeNode("section");
  trigger.panel = panel;
  context.document.activeElement = active;

  assert.equal(context.chartDetailFocusReturnTarget(trigger), panel);
  assert.equal(context.chartDetailFocusReturnTarget(active), active);
});
