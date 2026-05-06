# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev and build performance. To add it, see this documentation:

https://react.dev/learn/react-compiler/installation

## Expanding the ESLint configuration

If you are developing a production application, you can update the ESLint configuration to enable type aware lint rules.

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      tseslint.configs.recommendedTypeChecked,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
])
```

You can also install:
- eslint-plugin-react-x
- eslint-plugin-react-dom

for React specific lint rules.

```js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      reactX.configs['recommended-typescript'],
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
])
```

---

# PostHog Engineering Impact Dashboard

This project analyzes engineering impact in the PostHog GitHub repository over the last 90 days.

I built this for the Weave Founding ML Engineer take home assignment.

The goal was not to count commits or lines of code. I wanted to understand what meaningful engineering impact actually looks like.

The final dashboard ranks engineers using a multi dimensional scoring system focused on:

1. Leverage
2. Delivery
3. Quality
4. Ownership
5. Consistency

The dashboard also allows leaders to interactively change ranking dimensions and explore alternate definitions of impact.

---

# Problem Framing

I spent significant time defining what engineering impact should mean before writing code.

I intentionally avoided:
- lines of code
- commit count
- raw activity metrics

I focused instead on signals that compound team output.

I treated engineering impact as a combination of:
- shipping meaningful work
- improving team velocity
- maintaining quality
- owning systems
- contributing consistently

I optimized the ranking system for explainability because the audience is engineering leadership, not just individual contributors.

---

# Data Extraction Architecture

I designed the extraction pipeline in two layers.

## raw_prs.json

This stores lightweight metadata for all PRs in the 90 day window.

I kept this layer intentionally lightweight to:
- preserve the full activity universe
- support future backtracking
- allow rescoring later
- reduce API cost
- keep extraction fast

## deep_prs.json

This stores deeply enriched PR data for the top 400 high signal PRs.

It includes:
- reviews
- comments
- changed files
- commits
- collaboration metadata

I selected the top 400 PRs using provisional percentile style filtering instead of hard thresholds.

I intentionally separated:
- provisional filtering
- final ranking

because they solve different problems.

---

# Validation And Reliability Checks

Before building rankings, I validated the extracted data.

I treated this as a production reliability problem instead of assuming extraction correctness.

The validation pipeline checks:
- duplicate PRs
- missing fields
- merged state consistency
- raw and deep synchronization
- score distributions
- collaboration signal distributions

This stage helped catch silent extraction and aggregation issues early.

---

# Ranking Methodology

I explored multiple ranking approaches before selecting the final model.

I considered:
- percentile ranking
- weighted scoring
- clustering style approaches
- more ML heavy ranking systems

I intentionally rejected more complex ML approaches because:
- explainability mattered more
- the problem size did not justify model complexity
- the assignment had a strict time constraint
- leadership dashboards should remain interpretable

I selected weighted scoring because it was:
- explainable
- stable
- easy to debug
- leadership friendly

Final scoring weights:

| Metric | Weight |
|---|---|
| Leverage | 30% |
| Delivery | 25% |
| Quality | 20% |
| Ownership | 15% |
| Consistency | 10% |

I normalized all metrics before weighting.

I also:
- winsorized at the 95th percentile
- filtered bot accounts
- implemented deterministic tie handling
- separated raw coverage from deep enrichment responsibilities

---

# Important Reliability Bug I Found

While validating engineer level outputs, I noticed logically impossible values.

Some engineers had:
- merged_rate > 1.0

This happened because merged PRs were being double counted across:
- raw PR data
- deep enriched PR data

I redesigned the aggregation layer around:
- canonical PR indexing
- PR level deduplication
- unique PR aggregation

This significantly improved scoring correctness.

---

# Dashboard Design Decisions

I intentionally kept the frontend lightweight.

This assignment was time constrained and ML focused, so I prioritized:
- ranking quality
- extraction correctness
- explainability
- validation
- product reasoning

over frontend polish.

I used:
- React
- TypeScript
- Vite

because it aligns with Weave’s stack.

## Interactive Ranking Explorer

I did not want the dashboard to only say:

> “these are the top 5 engineers”

I also wanted leaders to explore:
- what happens when leverage matters more
- what happens when delivery matters more
- who ranks highest under different definitions of impact

So I added an interactive ranking explorer where users can:
- select any metric combination
- dynamically recompute rankings
- inspect alternate interpretations of impact

This made the dashboard more useful as a decision tool rather than just a static leaderboard.

---

# Tradeoffs And Future Improvements

If I had more time, I would explore:
- role aware weighting
- semantic PR understanding
- embedding based clustering
- reviewer influence graphs
- richer contribution attribution

I intentionally kept the current system simpler and more interpretable because I wanted the ranking logic to remain easy to validate and explain.

---

# Time Breakdown

Approximate breakdown:

| Task | Time |
|---|---|
| Extraction and scoring pipeline | ~35 min |
| Validation and debugging | ~20 min |
| Dashboard implementation | ~20 min |
| Deployment and packaging | ~15 min |

Total time stayed within the assignment scope.

---

# Tech Stack

Backend:
- Python

Frontend:
- React
- TypeScript
- Vite
- Tailwind
- shadcn/ui
- Recharts

Deployment:
- Vercel

---

# Running Locally

```bash
npm install
npm run dev
```

# Build

```bash
npm run build
```

# Deployment

The dashboard is deployed on Vercel.
