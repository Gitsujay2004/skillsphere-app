import { useState, useContext, createContext } from "react";
import { Outlet } from "react-router-dom";
import Sidebar from "./Sidebar.jsx";
import TopHeader from "./TopHeader.jsx";

const TitleContext = createContext(() => {});

export function useSetTitle() {
  return useContext(TitleContext);
}

export default function ProtectedLayout() {
  const [title, setTitle] = useState("");
  return (
    <TitleContext.Provider value={setTitle}>
      <div className="min-h-screen dark:text-stone-100" style={{ backgroundColor: 'var(--bg-page)' }}>
        <Sidebar />
        <div className="ml-[230px] min-h-screen flex flex-col">
          <TopHeader title={title} />
          <main className="flex-1 p-8">
            <Outlet />
          </main>
        </div>
      </div>
    </TitleContext.Provider>
  );
}
