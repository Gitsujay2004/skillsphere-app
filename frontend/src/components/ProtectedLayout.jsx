import { useState, useContext, createContext, useEffect } from "react";
import { Outlet, useLocation } from "react-router-dom";
import Sidebar from "./Sidebar.jsx";
import TopHeader from "./TopHeader.jsx";

const TitleContext = createContext(() => {});

export function useSetTitle() {
  return useContext(TitleContext);
}

export default function ProtectedLayout() {
  const [title, setTitle] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { pathname } = useLocation();

  const openSidebar = () => setSidebarOpen(true);
  const closeSidebar = () => setSidebarOpen(false);

  // Close the drawer whenever the route changes
  useEffect(() => {
    setSidebarOpen(false);
  }, [pathname]);

  // Lock body scroll while the drawer is open
  useEffect(() => {
    if (sidebarOpen) {
      const prev = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      return () => {
        document.body.style.overflow = prev;
      };
    }
  }, [sidebarOpen]);

  // Close on Escape
  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e) => {
      if (e.key === "Escape") setSidebarOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);

  return (
    <TitleContext.Provider value={setTitle}>
      <div className="min-h-screen dark:text-stone-100" style={{ backgroundColor: 'var(--bg-page)' }}>
        <Sidebar mobileOpen={sidebarOpen} onClose={closeSidebar} />
        <div className="lg:ml-[230px] min-h-screen flex flex-col min-w-0 overflow-x-clip">
          <TopHeader title={title} onToggleSidebar={openSidebar} />
          <main className="flex-1 p-4 sm:p-6 lg:p-8 w-full max-w-full min-w-0">
            <Outlet />
          </main>
        </div>
      </div>
    </TitleContext.Provider>
  );
}
