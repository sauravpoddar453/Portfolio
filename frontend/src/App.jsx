import React, { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { App as CapApp } from "@capacitor/app";
import { isNativeApp } from "./api/client";
import Layout from "./components/Layout";
import { ThemeProvider } from "./context/ThemeContext";
import ChatPage from "./pages/ChatPage";
import PortfolioPage from "./pages/PortfolioPage";

function AndroidBackButtonHandler() {
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (!isNativeApp()) return;
    let listenerHandle = null;
    CapApp.addListener("backButton", ({ canGoBack }) => {
      if (canGoBack && location.pathname !== "/") {
        navigate(-1);
      } else if (location.pathname !== "/") {
        navigate("/");
      } else {
        CapApp.exitApp();
      }
    }).then((h) => {
      listenerHandle = h;
    });
    return () => {
      listenerHandle?.remove?.();
    };
  }, [location.pathname, navigate]);

  return null;
}

export default function App() {
  return (
    <ThemeProvider>
      <AndroidBackButtonHandler />
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<PortfolioPage />} />
          <Route path="portfolio" element={<PortfolioPage />} />
          <Route path="chat" element={<ChatPage />} />
          <Route path="dashboard" element={<Navigate to="/" replace />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </ThemeProvider>
  );
}
