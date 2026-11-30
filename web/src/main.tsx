import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ApiProvider, httpApi } from "./api/client";
import { App } from "./App";
import { Preferences } from "@ui-sdk/react/preferences";
import { colorScheme } from "./shell/scheme";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Preferences preferences={[colorScheme]}>
      <ApiProvider api={httpApi()}>
        <App />
      </ApiProvider>
    </Preferences>
  </StrictMode>,
);
