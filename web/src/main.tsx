import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@ui-sdk/core/web.css";
import { ApiProvider, httpApi } from "./api/client";
import { App } from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ApiProvider api={httpApi()}>
      <App />
    </ApiProvider>
  </StrictMode>,
);
