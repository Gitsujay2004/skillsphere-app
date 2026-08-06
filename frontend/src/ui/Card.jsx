export default function Card({ className = "", interactive = false, children, ...props }) {
  return (
    <div
      className={`${interactive ? "card-interactive" : "card"} ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}

export function CardHeader({ className = "", children }) {
  return (
    <div className={`px-6 py-4 border-b border-stone-100 dark:border-stone-700/40 ${className}`}>
      {children}
    </div>
  );
}

export function CardBody({ className = "", children }) {
  return (
    <div className={`px-6 py-5 ${className}`}>
      {children}
    </div>
  );
}
