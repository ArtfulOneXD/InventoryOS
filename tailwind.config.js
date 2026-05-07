/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './templates/**/*.html',
    './static/**/*.js',
  ],
  theme: {
    extend: {
      colors: {
        cream: {
          50:  '#faf9f7',
          100: '#f4f3ee',
          200: '#ece9e1',
          300: '#e8e3dc',
          400: '#d4cdc6',
        }
      },
      fontFamily: {
        sans:  ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        serif: ['"Cormorant Garamond"', 'Georgia', 'serif'],
      },
      boxShadow: {
        'soft':  '0 2px 12px rgba(28,25,23,0.05)',
        'hover': '0 8px 32px rgba(28,25,23,0.10)',
      },
      letterSpacing: {
        'widest2': '0.14em',
      }
    }
  },
  plugins: [],
}
