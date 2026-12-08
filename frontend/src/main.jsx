import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";
import { startMasking } from "./shot.js";

createRoot(document.getElementById("root")).render(<App />);
startMasking();
