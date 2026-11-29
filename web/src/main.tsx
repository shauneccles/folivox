import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ApiProvider, httpApi } from "./api/client";
import { copy } from "./copy";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ApiProvider api={httpApi()}>
      <main>
        <h1>{copy.title}</h1>
        <p>{copy.tagline}</p>
      </main>
    </ApiProvider>
  </StrictMode>,
);
