// The Redline mark: one line drawn as an R whose leg runs out along the baseline as the rule, on the yellow tile.
// Decorative wherever it sits beside the name; the link or heading around it carries the accessible name.
export default function BrandMark({ size = 24, className = "" }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 32 32"
      aria-hidden="true"
      focusable="false"
      style={{ display: "block", flex: "none" }}
    >
      <rect width="32" height="32" rx="7" fill="#F0B90B" />
      <path
        d="M8.05 24.88V8.97H12.86A4.255 4.255 0 0 1 12.86 17.48H11L16.56 23.03H25.8"
        fill="none"
        stroke="#0A0A0A"
        strokeWidth="3.7"
      />
    </svg>
  );
}
