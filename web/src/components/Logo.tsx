export default function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden>
      <rect width="64" height="64" rx="14" fill="var(--accent)" />
      <path d="M14 22 32 13l18 9-18 9z" fill="#fff" opacity=".95" />
      <path d="M14 32l18 9 18-9" stroke="#fff" strokeWidth="4" fill="none" strokeLinejoin="round" opacity=".75" />
      <path d="M14 42l18 9 18-9" stroke="#fff" strokeWidth="4" fill="none" strokeLinejoin="round" opacity=".5" />
    </svg>
  )
}
