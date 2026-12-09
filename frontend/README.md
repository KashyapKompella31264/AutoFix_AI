# AutoFix AI Frontend

Next.js + Tailwind dashboard for AutoFix AI.

## Quick Start

```bash
cd frontend
npm install
npm run dev
```

Opens at http://localhost:3000

## Pages

| Route | Description |
|-------|-------------|
| `/` | Overview dashboard |
| `/repair/new` | Create new repair job |
| `/jobs` | Job list |
| `/jobs/[id]` | Job detail with live SSE timeline |
| `/benchmarks` | Benchmark Lab |
| `/experiments` | Experiment comparison |
| `/settings` | System configuration |

## Development

```bash
npm run typecheck  # TypeScript check
npm run build      # Production build
npm run lint       # ESLint
```

## Architecture

- **app/** - Next.js App Router pages
- **components/** - Reusable React components
- **lib/** - API client, utilities, types
- **globals.css** - Tailwind + custom styles

## API Integration

Proxies `/api/*` to backend at `http://localhost:8000` via `next.config.js` rewrites.