import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// vitest runs without globals, so Testing Library does not unmount between tests on its own.
afterEach(cleanup);

// jsdom has no Web Animations; the UI SDK's popups ask an element for its running animations.
if (!Element.prototype.getAnimations) Element.prototype.getAnimations = () => [];
// ...and scrolls the highlighted item into view.
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};
