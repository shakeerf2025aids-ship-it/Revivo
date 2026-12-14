export default function MountingBracket({ redesigned = false }) {
  const prefix = redesigned ? 'redesigned' : 'original'
  const label = redesigned
    ? 'Illustrative redesigned mounting bracket concept'
    : 'Illustrative original mounting bracket concept'

  return (
    <svg
      aria-label={label}
      className="mounting-bracket"
      role="img"
      viewBox="0 0 420 300"
    >
      <defs>
        <linearGradient id={`${prefix}-metal-face`} x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="#f4fbff" />
          <stop offset=".24" stopColor="#c5d5df" />
          <stop offset=".53" stopColor="#718b9b" />
          <stop offset=".78" stopColor="#d8e6ed" />
          <stop offset="1" stopColor="#728895" />
        </linearGradient>
        <linearGradient id={`${prefix}-metal-side`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#748b98" />
          <stop offset="1" stopColor="#233b47" />
        </linearGradient>
        <linearGradient id={`${prefix}-metal-rib`} x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="#effaff" />
          <stop offset=".48" stopColor="#91a9b5" />
          <stop offset="1" stopColor="#3a5663" />
        </linearGradient>
        <radialGradient id={`${prefix}-hole`}>
          <stop offset=".72" stopColor="#020a0d" />
          <stop offset="1" stopColor="#6b8491" />
        </radialGradient>
        <filter
          height="150%"
          id={`${prefix}-shadow`}
          width="150%"
          x="-25%"
          y="-20%"
        >
          <feGaussianBlur stdDeviation="7" />
        </filter>
      </defs>

      <ellipse
        cx="210"
        cy="263"
        fill="#000"
        filter={`url(#${prefix}-shadow)`}
        opacity=".7"
        rx="163"
        ry="17"
      />

      <path
        d="M173 187V76c0-25 16-42 41-46l22-4c28-4 48 15 48 43v119l-37 16-39-5Z"
        fill={`url(#${prefix}-metal-face)`}
        stroke="#e1f4fb"
        strokeOpacity=".72"
        strokeWidth="2"
      />
      <path
        d="m274 47 17 9c8 5 12 14 12 25v105l-19 9V69c0-9-3-16-10-22Z"
        fill={`url(#${prefix}-metal-side)`}
        stroke="#94aebb"
        strokeOpacity=".7"
      />
      <path
        d="M188 72c0-17 10-28 26-31l20-4c20-3 34 10 34 31v2c-11-9-24-14-39-14-14 0-28 5-41 16Z"
        fill="#fff"
        opacity=".18"
      />

      <ellipse
        cx="239"
        cy="81"
        fill={`url(#${prefix}-hole)`}
        rx="28"
        ry="33"
        stroke="#e9f8ff"
        strokeWidth="5"
      />
      <ellipse
        cx="239"
        cy="81"
        fill="#02090c"
        rx="19"
        ry="24"
        stroke="#344f5b"
        strokeWidth="2"
      />
      <path
        d="M174 170c11 9 23 14 38 16 24 3 48-5 73-21v25l-38 17-39-5-34-4Z"
        fill="#49616d"
        opacity=".8"
      />

      {redesigned && (
        <g>
          <path
            d="m163 187 61-87 5 99-35 16-31-8Z"
            fill={`url(#${prefix}-metal-rib)`}
            stroke="#e5f6fc"
            strokeOpacity=".8"
            strokeWidth="2"
          />
          <path
            d="m224 100 8 4 3 92-10 3Z"
            fill="#445f6c"
            opacity=".86"
          />
          <path
            d="m307 185-74-84 1 98 37 16 36-13Z"
            fill={`url(#${prefix}-metal-rib)`}
            stroke="#dff3fa"
            strokeOpacity=".72"
            strokeWidth="2"
          />
          <path
            d="m234 101 8 8 1 86-9 4Z"
            fill="#607985"
            opacity=".8"
          />
          <path
            d="m179 176 41-59 3 73-31 13Z"
            fill="#18323d"
            opacity=".78"
          />
          <path
            d="m286 175-45-57 2 72 31 12Z"
            fill="#18323d"
            opacity=".76"
          />
        </g>
      )}

      <path
        d="m32 193 143-54 211 54-147 60Z"
        fill={`url(#${prefix}-metal-face)`}
        stroke="#e0f6ff"
        strokeOpacity=".78"
        strokeWidth="2"
      />
      <path
        d="m32 193 207 54v22L32 215Z"
        fill={`url(#${prefix}-metal-side)`}
        stroke="#8ca7b4"
        strokeOpacity=".65"
        strokeWidth="1.5"
      />
      <path
        d="m239 247 147-54v22l-147 54Z"
        fill="#304955"
        stroke="#91a9b5"
        strokeOpacity=".65"
        strokeWidth="1.5"
      />
      <path
        d="m47 191 128-48 205 50-143 57Z"
        fill="none"
        stroke="#fff"
        strokeOpacity=".36"
        strokeWidth="2"
      />

      <ellipse
        cx="92"
        cy="190"
        fill={`url(#${prefix}-hole)`}
        rx="23"
        ry="10"
        transform="rotate(-16 92 190)"
      />
      <ellipse
        cx="92"
        cy="190"
        fill="#02090c"
        rx="13"
        ry="5.5"
        transform="rotate(-16 92 190)"
      />
      <ellipse
        cx="330"
        cy="199"
        fill={`url(#${prefix}-hole)`}
        rx="22"
        ry="9"
        transform="rotate(-16 330 199)"
      />
      <ellipse
        cx="330"
        cy="199"
        fill="#02090c"
        rx="12"
        ry="5"
        transform="rotate(-16 330 199)"
      />
      <path
        d="m58 211 174 45m24-3 105-40"
        fill="none"
        stroke="#f4fbff"
        strokeOpacity=".44"
        strokeWidth="2"
      />
    </svg>
  )
}
