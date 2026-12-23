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
      },
      animation: {
        'modal-backdrop': 'modal-backdrop 0.3s ease-out',
        'modal-panel': 'modal-panel 0.2s ease-out',
      },
    },
  },
  plugins: [],
}
