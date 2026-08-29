/** @type {import('tailwindcss').Config} */

// CRN design tokens — light theme only.
//
// Section 7: the patient-facing UI is deliberately unclinical. It should
// read as a quiet journal, not an assessment instrument, because the
// observer effect is a real signal-quality constraint: a user who feels
// evaluated changes their behaviour and the measurement degrades.
//
// Practically that means: warm near-white paper, hairline rules instead
// of heavy borders, one calm accent, and no red/green "score" semantics
// anywhere a patient can see. The data-dense treatment is allowed on the
// clinician surfaces and the device/signals view, which are tools, not
// therapy rooms.
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        // --- Surfaces -----------------------------------------------
        canvas: "#F7F7F4", // page background — warm near-white, not clinical grey
        surface: "#FFFFFF", // cards, panels
        sunken: "#F1F0EC", // inset wells, table headers, chart plots
        // --- Text ---------------------------------------------------
        ink: "#1B1B19", // primary
        "ink-2": "#57574F", // secondary
        "ink-3": "#8B8A81", // tertiary / captions
        // --- Structure ----------------------------------------------
        line: "#E6E4DE", // hairline dividers
        "line-strong": "#D3D1C8", // input borders, emphasised rules
        // --- Accent -------------------------------------------------
        accent: "#3F7D6E", // grounding, not clinical, not alarming
        "accent-dark": "#2F6155",
        "accent-soft": "#E9F1EE", // tinted fills, selected states
        // --- Live-session glow (Section 7) --------------------------
        // Reserved for the ambient glow ONLY, so their appearance always
        // means "the system is listening / speaking" and never anything
        // else. Not available as general UI accents.
        "glow-ai": "#4A90D9",
        "glow-user": "#F5A623",
        // --- Emergency route only -----------------------------------
        alert: "#B54A3F",
        "alert-soft": "#FBEDEA",
        // --- Signal channels ----------------------------------------
        // One hue per measured channel, used consistently across the 3D
        // glove, the sparklines and the clinician charts so a colour
        // always means the same sensor. Deliberately distinct from both
        // glow colours.
        // Validated with the data-viz palette validator, not chosen by eye —
        // see the note in src/lib/signals.ts for why the first set failed.
        "sig-hrv": "#e34948", // MAX30102 — autonomic load (categorical)
        "sig-clench": "#4a3aa7", // flex sensors — grip (categorical)
        "sig-fidget": "#1baf7a", // MPU6050 — restlessness (categorical)
        "sig-composite": "#2a78d6", // fused glove channel (sequential)
        "sig-pose": "#57574f", // MediaPipe — neutral ink, lone series
        "sig-pos": "#e34948", // suppression, positive arm (diverging)
        "sig-neg": "#2a78d6", // suppression, negative arm (diverging)
        // --- Mode ---------------------------------------------------
        // Demo mode must be unmistakable at a glance (Section 0.3).
        demo: "#8A5CF6",
        "demo-soft": "#F3EEFE",
        "demo-line": "#DDD0FB",
        // --- Nexus Dark Editorial Palette --------------------------
        "arsenic-dark": "#0E1415",
        "arsenic": "#2B3738",
        "almond": "#CFD0CD",
        "morning-blue": "#8A9992",
        "liver-chestnut": "#55443A",
      },
      fontFamily: {
        script: ["'Imperial Script'", "'Great Vibes'", "cursive"],
        editorial: ["'Newsreader'", "'Fraunces'", "Georgia", "serif"],
        display: ["'Newsreader'", "'Fraunces'", "Lora", "Georgia", "serif"],
        sans: ["'Inter'", "'Plus Jakarta Sans'", "system-ui", "-apple-system", "sans-serif"],
        mono: ["'JetBrains Mono'", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      fontSize: {
        "2xs": ["0.6875rem", { lineHeight: "1rem", letterSpacing: "0.02em" }],
      },
      boxShadow: {
        card: "0 1px 2px rgba(27,27,25,0.04), 0 6px 20px -8px rgba(27,27,25,0.08)",
        lifted: "0 2px 4px rgba(27,27,25,0.05), 0 16px 40px -12px rgba(27,27,25,0.14)",
        inset: "inset 0 1px 2px rgba(27,27,25,0.05)",
      },
      borderRadius: {
        card: "1rem",
        panel: "1.25rem",
      },
      keyframes: {
        "fade-up": {
          "0%": { opacity: "0", transform: "translateY(6px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        "soft-pulse": {
          "0%, 100%": { opacity: "0.55" },
          "50%": { opacity: "1" },
        },
        "ring-out": {
          "0%": { transform: "scale(0.85)", opacity: "0.55" },
          "100%": { transform: "scale(1.35)", opacity: "0" },
        },
      },
      animation: {
        "fade-up": "fade-up 0.4s cubic-bezier(0.16, 1, 0.3, 1) both",
        "soft-pulse": "soft-pulse 2.4s ease-in-out infinite",
        "ring-out": "ring-out 2.2s cubic-bezier(0.16, 1, 0.3, 1) forwards",
      },
    },
  },
  plugins: [],
};
