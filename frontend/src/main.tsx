import { StrictMode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { createRoot } from "react-dom/client";
import "./global.css";
import { StudentPortal } from "./v2/StudentPortal";
import { DeepResearchPage } from "./v2/DeepResearchPage";
import { MarketSandboxPage } from "./v2/MarketSandboxPage";
import { CounselorHarnessConsole } from "./v2/CounselorHarnessConsole";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter basename={import.meta.env.BASE_URL}>
      <Routes>
        <Route path="/" element={<StudentPortal />} />
        <Route path="/runs/:runId" element={<StudentPortal />} />
        <Route path="/sandbox" element={<MarketSandboxPage />} />
        <Route path="/sandbox/:runId" element={<MarketSandboxPage />} />
        <Route path="/research" element={<DeepResearchPage />} />
        <Route path="/console" element={<CounselorHarnessConsole />} />
        <Route path="/console/runs/:runId" element={<CounselorHarnessConsole />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
