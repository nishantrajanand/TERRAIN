import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@/styles/tokens.css";
import "@/styles/global.css";
import "@/styles/layout.css";
import "@/styles/step1.css";
import "@/styles/traffic.css";
import "@/styles/environment.css";
import "@/styles/disaster.css";
import "@/styles/polish.css";
import App from "@/App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
