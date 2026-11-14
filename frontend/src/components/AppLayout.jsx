import Sidebar from "./Sidebar.jsx";
import TopHeader from "./TopHeader.jsx";

export default function AppLayout({ title, children }) {
  return (
    <div className="min-h-screen bg-stone-50 dark:bg-stone-900 dark:text-stone-100">
      <Sidebar />
      <div className="ml-[230px] min-h-screen flex flex-col">
        <TopHeader title={title} />
        <main className="flex-1 p-8">
          {children}
        </main>
      </div>
    </div>
  );
}
