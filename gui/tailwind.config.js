/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      // The resting styles stay visible when the opening animation finishes.
      // Avoid a JS animation handoff that can briefly restore opacity: 0.
      keyframes: {
        'modal-backdrop': {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
        'modal-panel': {
          from: { opacity: '0', transform: 'translateY(20px) scale(0.95)' },
          to: { opacity: '1', transform: 'translateY(0) scale(1)' },
        },
        'tour-nudge-x': { '0%, 100%': { transform: 'translateX(0)' }, '50%': { transform: 'translateX(8px)' } },
        'tour-nudge-y': { '0%, 100%': { transform: 'translateY(0)' }, '50%': { transform: 'translateY(8px)' } },
      },
      animation: {
        'modal-backdrop': 'modal-backdrop 0.3s ease-out',
        'modal-panel': 'modal-panel 0.2s ease-out',
        'tour-nudge-x': 'tour-nudge-x 1s ease-in-out infinite',
        'tour-nudge-y': 'tour-nudge-y 1s ease-in-out infinite',
      },
    },
  },
  plugins: [],
}
