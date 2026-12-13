import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ActiveProjectProvider } from "./context/ActiveProjectContext";
import { ProjectEventsProvider } from "./context/ProjectEventsContext";
import { ThemeProvider } from "./lib/ThemeContext";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <ThemeProvider>
        <AuthProvider>
          <ProjectEventsProvider>
            <ActiveProjectProvider>
              <ErrorBoundary>
                <App />
              </ErrorBoundary>
            </ActiveProjectProvider>
          </ProjectEventsProvider>
        </AuthProvider>
      </ThemeProvider>
    </BrowserRouter>
  </React.StrictMode>
);
