import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "./global.css";
import App from "./App.tsx";
import { HarnessWorkspace } from "./features/harness/HarnessWorkspace";

const params = new URLSearchParams(window.location.search);
// Harness is the product's execution layer. Keep its operator console out of
// the normal family-facing flow; it remains available for internal verification.
const showHarnessOperator =
  params.get("surface") === "harness" && params.get("mode") === "operator";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      {showHarnessOperator ? <HarnessWorkspace /> : <App />}
    </BrowserRouter>
  </StrictMode>
);
