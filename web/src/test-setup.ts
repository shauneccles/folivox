import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// vitest runs without globals, so Testing Library does not unmount between tests on its own.
afterEach(cleanup);
// the studio remembers the open book in localStorage: no test opens with the last one's
afterEach(() => localStorage.clear());

// jsdom has no Web Animations; the UI SDK's popups ask an element for its running animations.
if (!Element.prototype.getAnimations) Element.prototype.getAnimations = () => [];
// jsdom doesn't implement inert yet (its focusing.js has a TODO): an inert element can't take focus, as in browsers.
const focus = HTMLElement.prototype.focus;
HTMLElement.prototype.focus = function (this: HTMLElement, options?: FocusOptions) {
  if (!this.closest("[inert]")) focus.call(this, options);
};
// ...and scrolls the highlighted item into view.
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};
// jsdom can't play media (it logs "not implemented"); in a test nothing ever sounds.
HTMLMediaElement.prototype.play = () => Promise.resolve();
