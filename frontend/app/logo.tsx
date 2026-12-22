/**
 * The Portfolens mark: a "P" whose bowl is a lens. Decorative, because the name
 * is always written next to it. Same shapes as icon.svg (the browser tab icon).
 */
export default function Logo({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="13 3 46 57" fill="none" className={className}>
      <path d="M18 26v29" stroke="#f5f5f5" strokeWidth="10" strokeLinecap="round" />
      <circle cx="36" cy="26" r="18" stroke="#f5f5f5" strokeWidth="10" />
      <circle cx="36" cy="26" r="6" fill="#38bdf8" />
    </svg>
  );
}
