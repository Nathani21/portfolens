const LINKS = [
  { label: "GitHub", href: "https://github.com/Nathani21" },
  { label: "X", href: "https://x.com/NoobLabs_21" },
];

/** Site footer with links to the author's profiles; layout.tsx shows it on every page. */
export default function Footer() {
  return (
    <footer className="mt-auto flex w-full flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-neutral-800 px-4 py-4 text-sm text-neutral-400 sm:px-6 lg:px-10 2xl:px-16">
      <p>Built by Nathaniel Luwaji</p>
      <nav aria-label="Author links" className="flex gap-6">
        {LINKS.map(({ label, href }) => (
          // New tab, so the visitor keeps the dashboard and any answer on it.
          <a
            key={label}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="py-2 hover:text-neutral-100 hover:underline"
          >
            {label}
          </a>
        ))}
      </nav>
    </footer>
  );
}
