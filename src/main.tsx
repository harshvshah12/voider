import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import App from "./App";
import { VoiceHudView } from "./views/VoiceHudView";

const isHudRoute =
  typeof window !== "undefined" && window.location.hash.startsWith("#/hud");

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>{isHudRoute ? <VoiceHudView /> : <App />}</React.StrictMode>
);
