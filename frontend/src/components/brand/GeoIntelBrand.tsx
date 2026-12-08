interface GeoIntelMarkProps {
  className?: string
}

export function GeoIntelMark({ className = '' }: GeoIntelMarkProps): JSX.Element {
  return (
    <img
      className={`geointel-mark ${className}`.trim()}
      src="/geointel-icon.svg"
      alt=""
      aria-hidden="true"
    />
  )
}
