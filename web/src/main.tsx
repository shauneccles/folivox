import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ApiProvider, httpApi, type Api } from "./api/client";
import { App } from "./App";
import { Preferences } from "@ui-sdk/react/preferences";
import { DemoBanner } from "./shell/DemoBanner";
import { colorScheme } from "./shell/scheme";
import "./styles.css";

// `npm run demo` answers every call in the browser (src/api/demo.ts); otherwise the page asks the server's /api/v2.
const demo = import.meta.env.MODE === "demo";

function start(api: Api) {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <Preferences preferences={[colorScheme]}>
        <ApiProvider api={api}>
          {demo ? <DemoBanner /> : null}
          <App />
        </ApiProvider>
      </Preferences>
    </StrictMode>,
  );
}

if (demo) void import("./api/demo").then(({ demoApi }) => start(demoApi()));
else start(httpApi());
