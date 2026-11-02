/**
 * jsdom 全局环境先行注入。
 * 每个测试文件必须第一个 import "./setup",保证 window/document 等全局在 src 模块
 * (markdownRenderer / RendererAdapter 等 import 期引用 window)加载前就绪。
 *
 * Node 24 中部分全局(navigator / Event 等)是只读 getter,统一走 defineProperty 注入。
 */
import { JSDOM } from "jsdom";

const dom = new JSDOM("<!DOCTYPE html><html><body></body></html>", {
  url: "http://localhost/",
});
const w = dom.window as any;

function setGlobal(key: string, value: any): void {
  Object.defineProperty(globalThis, key, {
    value,
    configurable: true,
    writable: true,
  });
}

setGlobal("window", w);
setGlobal("document", w.document);
setGlobal("navigator", w.navigator);
setGlobal("Node", w.Node);
setGlobal("HTMLElement", w.HTMLElement);
setGlobal("HTMLInputElement", w.HTMLInputElement);
setGlobal("HTMLSelectElement", w.HTMLSelectElement);
setGlobal("HTMLTextAreaElement", w.HTMLTextAreaElement);
setGlobal("Event", w.Event);
setGlobal("CustomEvent", w.CustomEvent);
setGlobal("getComputedStyle", w.getComputedStyle.bind(w));
setGlobal("requestAnimationFrame", (cb: FrameRequestCallback) =>
  setTimeout(() => cb(performance.now()), 0)
);
setGlobal("cancelAnimationFrame", (handle: number) => clearTimeout(handle));
if (typeof w.ResizeObserver !== "undefined") {
  setGlobal("ResizeObserver", w.ResizeObserver);
}
