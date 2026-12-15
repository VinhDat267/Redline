// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, test } from "vitest";

import viteConfig from "../vite.config.js";

const frontendDir = process.cwd();
const srcDir = resolve(frontendDir, "src");

describe("5B.1 bundle splitting and fonts configuration", () => {
  test("configures Rollup manualChunks separating React vendor and Recharts", () => {
    const manualChunks = viteConfig?.build?.rollupOptions?.output?.manualChunks;
    expect(manualChunks).toBeDefined();

    if (typeof manualChunks === "function") {
      const reactChunk = manualChunks("/repo/node_modules/react/index.js");
      const reactDomChunk = manualChunks("/repo/node_modules/react-dom/client.js");
      const routerChunk = manualChunks("/repo/node_modules/react-router-dom/dist/index.js");
      const rechartsChunk = manualChunks("/repo/node_modules/recharts/es6/index.js");
      const winRechartsChunk = manualChunks("C:\\repo\\node_modules\\recharts\\es6\\index.js");
      const appChunk = manualChunks("/repo/src/pages/ProjectListPage.jsx");

      expect(reactChunk).toBeTruthy();
      expect(reactDomChunk).toBe(reactChunk);
      expect(routerChunk).toBe(reactChunk);
      expect(rechartsChunk).toBeTruthy();
      expect(winRechartsChunk).toBe(rechartsChunk);
      expect(rechartsChunk).not.toBe(reactChunk);
      expect(appChunk).toBeUndefined();
    } else {
      const entries = Object.entries(manualChunks);
      const reactEntry = entries.find(([, pkgs]) => pkgs.includes("react") && pkgs.includes("react-dom"));
      const rechartsEntry = entries.find(([, pkgs]) => pkgs.includes("recharts"));
      expect(reactEntry).toBeDefined();
      expect(rechartsEntry).toBeDefined();
      expect(reactEntry[0]).not.toBe(rechartsEntry[0]);
    }
  });

  test("consolidates Google Fonts into one link with preconnect in index.html and removes JSX @import tags", () => {
    const indexHtml = readFileSync(resolve(frontendDir, "index.html"), "utf-8");
    expect(indexHtml).toMatch(/rel="preconnect"\s+href="https:\/\/fonts\.googleapis\.com"/);
    expect(indexHtml).toMatch(/rel="preconnect"\s+href="https:\/\/fonts\.gstatic\.com"/);

    const fontLinkMatches = indexHtml.match(/<link[^>]+href="https:\/\/fonts\.googleapis\.com\/css2[^"]+"[^>]*>/g) ?? [];
    expect(fontLinkMatches).toHaveLength(1);
    // The app, the landing page and the login page all set Geist for words and Geist Mono for ids.
    expect(fontLinkMatches[0]).toContain("family=Geist:wght@400..700");
    expect(fontLinkMatches[0]).toContain("Geist+Mono");
    expect(fontLinkMatches[0]).not.toMatch(/Inter|Plus\+Jakarta\+Sans|JetBrains\+Mono/);

    const pagesDir = resolve(srcDir, "pages");
    const jsxPages = readdirSync(pagesDir).filter((name) => name.endsWith(".jsx") && !name.endsWith(".test.jsx"));
    for (const fileName of jsxPages) {
      const content = readFileSync(resolve(pagesDir, fileName), "utf-8");
      expect(content, `${fileName} should not @import Google Fonts`).not.toMatch(/@import\s+url\([^)]*fonts\.googleapis\.com/i);
    }
  });
});
