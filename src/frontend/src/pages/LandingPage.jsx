import { useLayoutEffect, useRef } from "react";

import landingHtml from "./landing/landing.html?raw";
import ownCss from "./landing/own.css?raw";

/*
 * The public landing page is built on the tasteskill kit, which is served as plain files from
 * /assets (public/assets) and owns the markup it starts on. The kit's stylesheets and scripts are
 * loaded only while this page is mounted, so none of them reach the signed-in app. Links from the
 * page to /login are plain hrefs: each kit page is a full page load, as the kit expects.
 */
const KIT_STYLES = [
  "/assets/system.css",
  "/assets/ui/cards.css",
  "/assets/motion/motion.css",
  "/assets/backgrounds/backgrounds.css",
  "/assets/layout/layout.css",
  "/assets/icons/icon.css",
  "/landing/field.css",
];
const KIT_MODULES = ["/assets/system.js", "/assets/motion/motion.js", "/assets/layout/layout.js"];
const KIT_SCRIPTS = [
  "/assets/motion/parts/demo-loop/part.js",
  "/assets/motion/parts/video-inview/part.js",
  "/landing/film.js",
];
const GROUND_SCRIPT = "/assets/backgrounds/backgrounds.js";

/* The client's own palette and typeface, as start.mjs brand prints them (Geist, ink on white). */
const ROOT_TOKENS = `:root {
  --p-bg: #ffffff; --p-surface: #f6f6f6; --p-ink: #0a0a0a; --p-muted: #4a4a4a;
  --p-accent: #141414; --p-accent-ink: #ffffff; --p-action: #141414; --p-action-ink: #ffffff;
  --p-inv-bg: #0a0a0a; --p-inv-surface: #171717; --p-inv-ink: #ffffff; --p-inv-muted: #aeaeae;
  --p-inv-accent: #ffffff; --p-inv-accent-ink: #0a0a0a; --p-inv-action: #ffffff; --p-inv-action-ink: #0a0a0a;
  --font-display: "Geist", system-ui, sans-serif;
  --font-text: "Geist", system-ui, sans-serif;
  --font-mono: "Geist Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  --display-weight: 500;
  --display-tracking: -0.012em;
  --display-tracking-xl: -0.012em;
}`;

const HTML_ATTRS = {
  lang: "en",
  "data-type": "software",
  "data-radius": "soft",
  "data-action": "accent",
  "data-ground": "sage",
  "data-buttons": "tonal",
  "data-density": "compact",
  "data-pictures": "square",
  "data-motion": "",
};

const PAGE_TITLE = "Redline: contract review software for comparing drafts";
const PAGE_META = {
  description:
    "Compare two versions of a contract clause by clause, read an AI draft note on each change and decide every one yourself.",
  "site-kind": "software",
  "page-type": "software",
  "theme-color": "#ffffff",
};

function appendStylesheet(href, added) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = href;
  link.dataset.landingKit = "";
  const loaded = new Promise((resolve) => {
    link.addEventListener("load", resolve, { once: true });
    link.addEventListener("error", resolve, { once: true });
  });
  document.head.append(link);
  added.push(link);
  return loaded;
}

function appendStyle(text, added, id) {
  const style = document.createElement("style");
  if (id) style.id = id;
  style.dataset.landingKit = "";
  style.textContent = text;
  document.head.append(style);
  added.push(style);
}

function appendScript(src, added, { module = false } = {}) {
  if (document.querySelector(`script[src="${src}"]`)) return Promise.resolve();
  const script = document.createElement("script");
  if (module) script.type = "module";
  script.src = src;
  script.async = false;
  const loaded = new Promise((resolve) => {
    script.addEventListener("load", resolve, { once: true });
    script.addEventListener("error", resolve, { once: true });
  });
  document.body.append(script);
  added.push(script);
  return loaded;
}

/* The starter's screen-height line: --vh100 and the vh-800/720/700 classes the kit reads. */
function trackScreenHeight(root) {
  const touch = window.matchMedia?.("(pointer: coarse)").matches ?? false;
  let width = window.innerWidth;
  let held = false;
  const read = () => {
    const height = window.innerHeight;
    root.style.setProperty("--vh100", `${height}px`);
    for (const limit of [800, 720, 700]) root.classList.toggle(`vh-${limit}`, height <= limit);
  };
  const onResize = () => {
    if (!touch || !held || window.innerWidth !== width) {
      width = window.innerWidth;
      read();
    }
  };
  const onScroll = () => {
    held = true;
  };
  root.classList.add("vh-js");
  read();
  window.addEventListener("resize", onResize);
  if (touch) window.addEventListener("scroll", onScroll, { once: true, passive: true });
  return () => {
    window.removeEventListener("resize", onResize);
    window.removeEventListener("scroll", onScroll);
    root.classList.remove("vh-js", "vh-800", "vh-720", "vh-700");
    root.style.removeProperty("--vh100");
  };
}

function setMeta(name, content, restore) {
  let meta = document.head.querySelector(`meta[name="${name}"]`);
  if (!meta) {
    meta = document.createElement("meta");
    meta.name = name;
    document.head.append(meta);
    restore.push(() => meta.remove());
  } else {
    const previous = meta.content;
    restore.push(() => {
      meta.content = previous;
    });
  }
  meta.content = content;
}

export function LandingPage() {
  const pageRef = useRef(null);

  useLayoutEffect(() => {
    const root = document.documentElement;
    const added = [];
    const restore = [];
    let cancelled = false;

    for (const [name, value] of Object.entries(HTML_ATTRS)) {
      const previous = root.getAttribute(name);
      root.setAttribute(name, value);
      restore.push(() => {
        if (previous === null) root.removeAttribute(name);
        else root.setAttribute(name, previous);
      });
    }

    const previousTitle = document.title;
    document.title = PAGE_TITLE;
    restore.push(() => {
      document.title = previousTitle;
    });
    for (const [name, content] of Object.entries(PAGE_META)) setMeta(name, content, restore);

    root.classList.add("m-enter");
    const enterTimer = window.setTimeout(() => root.classList.add("m-enter-done"), 700);
    const stopTracking = trackScreenHeight(root);

    const styles = KIT_STYLES.map((href) => appendStylesheet(href, added));
    appendStyle(ROOT_TOKENS, added);
    appendStyle(ownCss, added, "own-css");
    const ground = appendScript(GROUND_SCRIPT, added);

    Promise.all([...styles, ground]).then(() => {
      if (cancelled) return;
      if (pageRef.current) pageRef.current.style.visibility = "";
      for (const src of KIT_MODULES) appendScript(src, added, { module: true });
      for (const src of KIT_SCRIPTS) appendScript(src, added);
    });

    return () => {
      cancelled = true;
      window.clearTimeout(enterTimer);
      stopTracking();
      for (const node of added) node.remove();
      root.classList.remove("m-enter", "m-enter-done", "mo-js", "mo-safe");
      for (const undo of restore.reverse()) undo();
    };
  }, []);

  return (
    <div
      className="landing-kit"
      // The kit renders the page from plain markup and owns it after it starts; React never updates it.
      dangerouslySetInnerHTML={{ __html: landingHtml }}
      ref={pageRef}
      style={{ visibility: "hidden" }}
    />
  );
}
