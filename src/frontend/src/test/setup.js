import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// findBy*/waitFor give up after 1s by default. Shared CI runners (and local runs where the
// whole suite executes in parallel) regularly need longer to mount the heavier workspace
// pages, which made otherwise-correct tests fail at random. Real ordering races must still
// be fixed in the test itself, e.g. by waiting for a button to be enabled before clicking.
configure({ asyncUtilTimeout: 3000 });

class DummyEventSource {
    constructor(url, options) {
        this.url = url;
        this.options = options;
        this.listeners = {};
    }
    addEventListener(type, listener) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(listener);
    }
    removeEventListener(type, listener) {
        if (this.listeners[type]) {
            this.listeners[type] = this.listeners[type].filter(l => l !== listener);
        }
    }
    dispatchEvent(event) {
        const list = this.listeners[event.type] || [];
        list.forEach(l => l(event));
    }
    close() { }
}

globalThis.EventSource = DummyEventSource;

