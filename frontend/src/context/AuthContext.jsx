import { createContext, useContext, useState, useEffect } from "react";
import { api, saveToken, clearToken } from "../lib/api.js";

const AuthContext = createContext(null);

function clearUserCaches() {
  try {
    const keys = Object.keys(sessionStorage);
    keys.forEach((k) => {
      if (k.startsWith("user_matches_") || k.startsWith("dashboard_recs_")) {
        sessionStorage.removeItem(k);
      }
    });
  } catch {}
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem("token");
    if (!token) {
      setLoading(false);
      return;
    }
    api
      .getProfile()
      .then((u) => setUser(u))
      .catch(() => clearToken())
      .finally(() => setLoading(false));
  }, []);

  async function login(email, password) {
    const data = await api.login({ email, password });
    saveToken(data.access_token);
    const fullUser = await api.getProfile();
    setUser(fullUser);
    return fullUser;
  }

  async function register(details) {
    const data = await api.register(details);
    saveToken(data.access_token);
    setUser(data.user);
    return data.user;
  }

  function logout() {
    clearToken();
    clearUserCaches();
    setUser(null);
  }

  async function refreshUser() {
    const u = await api.getProfile();
    setUser(u);
    return u;
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
